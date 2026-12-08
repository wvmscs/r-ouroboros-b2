# SPDX-FileCopyrightText: 2026 William VITAL, FR (wvmscs)
# SPDX-License-Identifier: GPL-3.0-or-later
"""b2 bridge: the owner talks with Ouroboros in private messages of b2 (NodusRetis).

- A supervised task runs `b2 mcp --allow-send` beside the b2 node of this computer, reads
  its events (`b2_events`, long wait, never a fixed interval) and gives the owner's private
  messages and photos to Ouroboros (`POST /chat/inject`).
- A subscriber of `chat.outbound` sends Ouroboros's answers of those conversations back to
  the owner (`b2_private`).
- Only the owner's fingerprints set in the settings (one per device) give orders.
- The correspondents and groups listed in the settings (and the servers the owner sends
  the node) reach Ouroboros as events of the b2 place (`POST /presence/turn`); Ouroboros
  answers them with the tool `b2_reply`. Anyone else is counted, never read.
- Nothing of a message is written to disk or to the logs."""

from __future__ import annotations

import asyncio
import json
import os
import pathlib
import time
from typing import Any

import httpx

from .lib import bridge, presence
from .lib.mcp_client import B2Error, B2ToolError, McpClient, image_of
from .lib.store import Settings, SettingsError, add_group, load_cursor, load_settings, save_cursor, save_settings

# Longest wait asked of b2_events: under the call's own limit.
EVENTS_WAIT_MS = 45_000
EVENTS_TIMEOUT_SEC = 75.0
# Events read at most per call.
EVENTS_MAX = 100
# Pause before a new try when the settings are missing or b2 cannot be started.
IDLE_SEC = 15.0
# Pause when the host does not take messages now (grant missing, host starting).
HOST_WAIT_SEC = 30.0
# Tries of one message the host keeps refusing (about 20 minutes) before it is left aside.
HOST_TRIES = 40
# Tries of one send to b2 before it is given up.
SEND_TRIES = 3
# Longest wait of the tool `b2_reply` for its sends (pieces of a long answer included).
REPLY_TIMEOUT_SEC = 90.0
# Photos only: other files stay in the node (`b2_files`).
IMAGE_PREFIX = "image/"


class HostNotReady(Exception):
    """The host did not take the message now; the same message is sent again later."""

    def __init__(self, reason: str, wait: float | None = None) -> None:
        super().__init__(reason)
        self.wait = wait


class Runtime:
    """The bridge of one load of the skill."""

    def __init__(self, api: Any) -> None:
        self.api = api
        self.state_dir = pathlib.Path(api.get_state_dir())
        self.client: McpClient | None = None
        self.client_key: tuple[str, str] | None = None
        # The node this bridge speaks for, read from b2_status at each start of b2 mcp.
        self.node: presence.Node | None = None
        # The extension loop: the tool's calls run their b2 work there.
        self.loop: asyncio.AbstractEventLoop | None = None
        # The continuation version the host offers for Presence turns (read once).
        self.continuation: int | None = None
        self.ready = asyncio.Event()
        self.state = "starting"
        self.ignored_private = 0
        self.closed = False
        # The event being handled, and how many times the host did not take it.
        self.handling: int | None = None
        self.refusals = 0
        self.cursor: int | None = load_cursor(self.state_dir)

    # --- settings -------------------------------------------------------------------

    def settings(self) -> Settings:
        return load_settings(self.state_dir)

    # --- b2 mcp ---------------------------------------------------------------------

    async def connect(self, settings: Settings) -> McpClient:
        """The running b2 mcp for these settings; started again when they changed or it stopped."""
        key = (settings.command, settings.home)
        client = self.client
        if client is not None and client.alive and self.client_key == key:
            return client
        if client is not None:
            self.ready.clear()
            await client.close()
            self.client = None
        client = await McpClient.start(settings.command, settings.home)
        self.client, self.client_key = client, key
        self.node = presence.node_of(await client.call("b2_status", {}))
        for group in sorted(settings.groups):
            if group.startswith(("#", "geo:")):  # plain channels: the node joins them; servers join by link
                try:
                    await client.call("b2_join", {"channel": group})
                except B2ToolError:
                    self.api.log("warning", "b2 bridge: a listed channel could not be joined.")
        self.ready.set()
        return client

    def kill(self) -> None:
        self.closed = True
        if self.client is not None:
            self.client.kill()

    # --- host service ---------------------------------------------------------------

    def _host_url(self, path: str) -> str:
        port = int(os.environ.get("OUROBOROS_HOST_SERVICE_PORT", "8767"))
        if not 1 <= port <= 65535:
            raise RuntimeError("Host Service port is invalid.")
        return f"http://127.0.0.1:{port}{path}"

    def _headers(self) -> dict[str, str]:
        return {"X-Skill-Token": self.api.get_skill_token().use_in_request()}

    async def inject(self, payload: dict[str, Any]) -> None:
        """Gives one message to the host. Raises HostNotReady when it must be sent again later;
        returns when the host took it, or refused it for good (logged)."""
        try:
            async with httpx.AsyncClient(timeout=60, trust_env=False, follow_redirects=False) as http:
                response = await http.post(self._host_url("/chat/inject"), headers=self._headers(), json=payload)
        except httpx.HTTPError as exc:
            # Unknown outcome: the same message id joins the first delivery if it arrived.
            raise HostNotReady(type(exc).__name__) from exc
        status = response.status_code
        if status in (200, 202):
            return
        if status in (403, 429, 503) or status >= 500:
            raise HostNotReady(f"HTTP {status}")
        self.api.log("warning", f"b2 bridge: the host refused a message of the owner (HTTP {status}).")

    # --- inbound --------------------------------------------------------------------

    async def handle(self, client: McpClient, event: dict[str, Any], owners: frozenset[str]) -> None:
        message = bridge.owner_message(event, owners)
        if message is not None:
            line = bridge.dialog(message.text)
            if line is None:
                await self.inject(bridge.inject_payload(message))
                return
            answer = bridge.dialog_answer(line, self.settings().name, int(time.time() * 1000), message.written_ms)
            if answer:
                await self.send(message.fingerprint, answer)
            return
        file = bridge.owner_file(event, owners)
        if file is not None:
            if not file.mime.startswith(IMAGE_PREFIX):
                self.api.log("info", "b2 bridge: a file of the owner that is not a photo stays in the node.")
                return
            try:
                whole = await client.call_whole("b2_file", {"id": file.file_id})
            except B2ToolError:
                self.api.log("warning", "b2 bridge: a photo of the owner could not be read from the node.")
                return
            image = image_of(whole)
            if image is not None:
                await self.inject(bridge.inject_image_payload(file, image["mime"], image["data"]))
            return
        invitation = bridge.owner_server_invitation(event, owners)
        if invitation is not None:
            await self.join_server(client, *invitation)
            return
        if event.get("event") == "server_join_refused":
            self.api.log("warning", f"b2 bridge: a server refused the node ({event.get('reason') or 'refused'}).")
            return
        settings = self.settings()
        if self.node is not None:
            place_event = presence.place_event(event, self.node, owners, settings.admission)
            if place_event is not None:
                await self.submit_turn(place_event)
                return
        if bridge.is_private_from_other(event, owners):
            self.ignored_private += 1
            self.api.log("info", "b2 bridge: a private message from someone not listed was not read.")

    async def join_server(self, client: McpClient, server: str, link: str) -> None:
        """The owner sent the node a server's invitation: it joins, and the server is listed."""
        try:
            await client.call("b2_server_join", {"link": link})
        except B2ToolError as exc:
            if "already" not in str(exc).lower():
                self.api.log("warning", "b2 bridge: the node could not join a server the owner sent.")
                return
        add_group(self.state_dir, f"srv:{server}")
        self.api.log("info", "b2 bridge: the node joined a server the owner sent; it is now listed.")

    # --- the b2 place (Presence) ----------------------------------------------------

    async def _host(self, method: str, path: str, payload: dict[str, Any] | None = None) -> httpx.Response:
        async with httpx.AsyncClient(timeout=120, trust_env=False, follow_redirects=False) as http:
            if method == "GET":
                return await http.get(self._host_url(path), headers=self._headers())
            return await http.post(self._host_url(path), headers=self._headers(), json=payload)

    async def continuation_version(self) -> int:
        """2 when the host lists it (it answers as soon as the author takes the event), else 1."""
        if self.continuation is None:
            try:
                identity = (await self._host("GET", "/identity")).json()
            except (httpx.HTTPError, ValueError):
                identity = {}
            versions = identity.get("presence_continuation_versions") if isinstance(identity, dict) else None
            self.continuation = 2 if isinstance(versions, list) and 2 in versions else 1
        return self.continuation

    async def submit_turn(self, event: dict[str, Any]) -> None:
        """Gives one event to the b2 place. Raises HostNotReady when it must go again later."""
        body = {"event": event, "continuation_version": await self.continuation_version()}
        try:
            response = await self._host("POST", "/presence/turn", body)
        except httpx.HTTPError as exc:
            raise HostNotReady(type(exc).__name__) from exc
        try:
            answer = response.json()
        except ValueError:
            answer = {}
        answer = answer if isinstance(answer, dict) else {}
        if response.status_code < 300:
            return
        if answer.get("disposition") == "retry" or response.status_code == 429 or response.status_code >= 500:
            wait = answer.get("retry_after")
            raise HostNotReady(str(answer.get("code") or response.status_code), wait if isinstance(wait, (int, float)) else None)
        # Rejected or blocked for good (place not connected, skill not granted): never sent again.
        self.api.log("warning", f"b2 bridge: the b2 place refused a message ({answer.get('code') or response.status_code}).")

    async def place_send(
        self, conversation_id: str, text: str, account_id: str = "", client: McpClient | None = None
    ) -> dict[str, Any]:
        """The tool's work: writes `text` in a listed conversation. With `client`, through that
        b2 mcp (the tool runs in another process than the poller); else through the poller's."""
        if not str(text or "").strip():
            return {"ok": False, "error": "Nothing to send: text is empty."}
        node = self.node
        if client is not None:
            node = presence.node_of(await client.call("b2_status", {}))
        if account_id and (node is None or bridge.normalise_fingerprint(account_id) != node.fingerprint):
            return {"ok": False, "error": "account_id is not this b2 node."}
        settings = self.settings()
        target = conversation_id.strip()
        kind = "private" if bridge.normalise_fingerprint(target) else "channel"
        target = bridge.normalise_fingerprint(target) or (target.lower() if target.startswith("#") else target)
        if target in settings.owners or not settings.admission.admits(kind, target):
            return {"ok": False, "error": "This conversation is not a listed correspondent or group of the b2 place."}
        try:
            tool, arguments = presence.send_arguments(target, text)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        sent: list[str] = []
        for piece in bridge.pieces(str(text).strip()):
            arguments["text"] = piece
            try:
                if client is None:
                    await asyncio.wait_for(self.ready.wait(), IDLE_SEC * 2)
                via = client or self.client
                if via is None:
                    raise B2Error("b2 mcp is not running")
                result = await via.call(tool, dict(arguments))
            except (B2Error, asyncio.TimeoutError) as exc:
                # The pieces already sent stay sent: say so, never claim the rest.
                answer: dict[str, Any] = {"ok": False, "error": f"b2 did not send ({type(exc).__name__})."}
                if sent:
                    answer.update(observed_effect=True, conversation_id=target, message_ids=sent, sent_pieces=len(sent))
                return answer
            sent.append(str(result.get("msg_id") or "") if isinstance(result, dict) else "")
        return {"ok": True, "observed_effect": True, "conversation_id": target, "message_ids": sent}

    async def place_send_alone(self, conversation_id: str, text: str, account_id: str) -> dict[str, Any]:
        """The tool in a process without the poller (the host runs tools in a worker): its own
        short b2 mcp, closed after the send. It reads no events."""
        settings = self.settings()
        if not settings.ready:
            return {"ok": False, "error": "The b2 bridge has no settings yet."}
        try:
            client = await McpClient.start(settings.command, settings.home)
        except (B2Error, OSError) as exc:
            return {"ok": False, "error": f"b2 mcp could not start ({type(exc).__name__})."}
        try:
            return await self.place_send(conversation_id, text, account_id, client=client)
        except B2Error as exc:
            return {"ok": False, "error": f"b2 did not answer ({type(exc).__name__})."}
        finally:
            await client.close()

    def reply_tool(self, ctx: Any = None, conversation_id: str = "", text: str = "", account_id: str = "") -> str:
        """The tool `b2_reply`, on a tool thread. Where the poller runs (same process), the send
        goes through its b2 mcp; elsewhere through a b2 mcp of its own."""
        loop = self.loop
        late = {"ok": False, "error": "b2 did not answer in time; the message may or may not be sent."}
        if loop is None or not loop.is_running():
            work = asyncio.wait_for(self.place_send_alone(conversation_id, text, account_id), REPLY_TIMEOUT_SEC)
            try:
                return json.dumps(asyncio.run(work))
            except TimeoutError:
                return json.dumps(late)
        future = asyncio.run_coroutine_threadsafe(self.place_send(conversation_id, text, account_id), loop)
        try:
            return json.dumps(future.result(REPLY_TIMEOUT_SEC))
        except TimeoutError:
            future.cancel()
            return json.dumps(late)

    async def first_position(self, client: McpClient) -> int | None:
        """On the very first start: the number of the node's last event, so that the
        history kept by the node is not given to Ouroboros as new messages."""
        events = await client.call("b2_events", {"after": 0, "max": 1000}, timeout=EVENTS_TIMEOUT_SEC)
        seqs = (
            [s for s in (bridge.event_seq(e) for e in events if isinstance(e, dict)) if s is not None]
            if isinstance(events, list)
            else []
        )
        return max(seqs) if seqs else None

    def advance(self, seq: int | None) -> None:
        """Keeps the position after an event handled (or left aside for good)."""
        if seq is not None and (self.cursor is None or seq > self.cursor):
            self.cursor = seq
            save_cursor(self.state_dir, seq)

    async def poll_once(self, settings: Settings) -> None:
        """Reads one batch of events and handles it, in order. A message the host does not
        take now stops the batch: the next batch starts with it again."""
        client = await self.connect(settings)
        if self.cursor is None:
            self.advance(await self.first_position(client))
        arguments: dict[str, Any] = {"max": EVENTS_MAX, "wait_ms": EVENTS_WAIT_MS}
        if self.cursor is not None:
            arguments["after"] = self.cursor
        events = await client.call("b2_events", arguments, timeout=EVENTS_TIMEOUT_SEC)
        self.state = "connected"
        for event in events if isinstance(events, list) else []:
            if not isinstance(event, dict):
                continue
            if bridge.is_events_lost(event):
                self.api.log("warning", "b2 bridge: some events of the node were lost (node restarted or journal full).")
            else:
                self.handling = bridge.event_seq(event)
                await self.handle(client, event, settings.owners)  # HostNotReady: the position stays here
                self.refusals = 0
            self.advance(bridge.event_seq(event))

    async def run(self) -> None:
        """The supervised task: reads the node's events until the skill is unloaded."""
        self.loop = asyncio.get_running_loop()
        while not self.closed:
            settings = self.settings()
            if not settings.ready:
                self.state = "waiting for settings"
                await asyncio.sleep(IDLE_SEC)
                continue
            try:
                await self.poll_once(settings)
            except HostNotReady as exc:
                self.state = "waiting for Ouroboros"
                self.refusals += 1
                if self.refusals >= HOST_TRIES:
                    self.api.log("error", "b2 bridge: Ouroboros kept refusing a message of the owner; it is left aside.")
                    self.advance(self.handling)
                    self.refusals = 0
                else:
                    self.api.log("warning", f"b2 bridge: Ouroboros did not take a message now ({exc}); it is sent again.")
                await asyncio.sleep(min(exc.wait, HOST_WAIT_SEC) if exc.wait else HOST_WAIT_SEC)
            except (B2Error, OSError) as exc:
                self.state = "b2 unavailable"
                self.api.log("warning", f"b2 bridge: b2 mcp is unavailable ({type(exc).__name__}: {exc}).")
                if self.client is not None:
                    self.ready.clear()
                    await self.client.close()
                    self.client = None
                await asyncio.sleep(IDLE_SEC)

    # --- outbound -------------------------------------------------------------------

    async def send(self, to: str, text: str) -> None:
        for piece in bridge.pieces(text):
            for attempt in range(1, SEND_TRIES + 1):
                try:
                    await asyncio.wait_for(self.ready.wait(), IDLE_SEC * 2)
                    assert self.client is not None
                    await self.client.call("b2_private", {"to": to, "text": piece})
                    break
                except (B2Error, AssertionError, asyncio.TimeoutError) as exc:
                    if attempt == SEND_TRIES:
                        self.api.log("error", f"b2 bridge: an answer to the owner could not be sent ({type(exc).__name__}).")
                        return
                    await asyncio.sleep(2.0 * attempt)

    async def on_outbound(self, event: dict[str, Any]) -> None:
        to = bridge.outbound_target(event, self.settings().owners)
        if not to:
            return
        text = bridge.outbound_text(event)
        if text:
            await self.send(to, text)


def _settings_route(runtime: Runtime):
    from starlette.responses import JSONResponse

    async def handle(request):
        if str(getattr(request, "method", "POST")).upper() == "GET":
            return JSONResponse(runtime.settings().form())
        try:
            data = await request.json()
        except (TypeError, ValueError):
            data = None
        if not isinstance(data, dict):
            return JSONResponse({"ok": False, "message": "Invalid settings."}, status_code=400)
        try:
            saved = save_settings(runtime.state_dir, data)
        except SettingsError as exc:
            return JSONResponse({"ok": False, "message": str(exc)}, status_code=400)
        message = (
            "Saved. The bridge uses them within 15 seconds."
            if saved.ready
            else "Saved. The bridge waits for the owner's fingerprints."
        )
        return JSONResponse({"ok": True, "message": message})

    return handle


def _status_route(runtime: Runtime):
    from starlette.responses import JSONResponse

    async def handle(_request):
        return JSONResponse({"state": runtime.state, "ignored_private": str(runtime.ignored_private)})

    return handle


def register(api) -> None:
    runtime = Runtime(api)
    api.on_unload(runtime.kill)
    api.register_supervised_task("poller", runtime.run, restart_policy="on_failure", max_restarts=10)
    api.subscribe_event("chat.outbound", runtime.on_outbound)
    api.register_route("settings/save", handler=_settings_route(runtime), methods=("GET", "POST"))
    api.register_route("status", handler=_status_route(runtime), methods=("POST",))
    api.register_tool(
        "b2_reply",
        runtime.reply_tool,
        description=(
            "Write a message in a conversation of the b2 place: a listed correspondent (fingerprint) or a listed "
            "group (srv:<server>/<channel>, #name, geo:<hash>). Use the conversation_id of the event you answer."
        ),
        schema={
            "type": "object",
            "properties": {
                "conversation_id": {"type": "string", "description": "The conversation of the b2 place."},
                "text": {"type": "string", "description": "The words to send."},
                "account_id": {"type": "string", "description": "The b2 node (optional; the event's account_id)."},
            },
            "required": ["conversation_id", "text"],
        },
        timeout_sec=int(REPLY_TIMEOUT_SEC) + 15,
    )
    api.register_settings_section(
        "b2",
        title="b2 (NodusRetis)",
        schema={
            "components": [
                {
                    "type": "markdown",
                    "text": (
                        "Talk with Ouroboros in private messages of b2. The b2 node (`b2 run`) must run on this "
                        "computer, under the same account. Only the owner's fingerprints below give orders. "
                        "The correspondents and groups listed below reach Ouroboros through the b2 place "
                        "(Places); nobody else is read."
                    ),
                },
                {
                    "type": "form",
                    "route": "status",
                    "fields": [
                        {"name": "state", "label": "Bridge", "type": "text", "disabled": True, "default": "unknown"},
                        {
                            "name": "ignored_private",
                            "label": "Private messages of others not read",
                            "type": "text",
                            "disabled": True,
                            "default": "0",
                        },
                    ],
                    "submit_label": "Check again",
                },
                {
                    "type": "form",
                    "route": "settings/save",
                    "method": "POST",
                    "fields": [
                        {
                            "name": "owners",
                            "label": "Owner's b2 fingerprints",
                            "type": "textarea",
                            "placeholder": "64 hexadecimal characters, one per device",
                            "help": "The fingerprint of each of your b2 devices (phone, computer), separated by spaces "
                            "or lines. Required.",
                        },
                        {
                            "name": "correspondents",
                            "label": "Correspondents heard (b2 place)",
                            "type": "textarea",
                            "placeholder": "64 hexadecimal characters each",
                            "help": "The b2 fingerprints of the people Ouroboros may talk with, besides you. They "
                            "give no orders. Empty: nobody.",
                        },
                        {
                            "name": "groups",
                            "label": "Groups heard (b2 place)",
                            "type": "textarea",
                            "placeholder": "srv:<server>, srv:<server>/<channel>, #name or geo:<hash>",
                            "help": "The groups Ouroboros reads. What is said there is never an order. A server "
                            "link you send in private is added here. Empty: none.",
                        },
                        {
                            "name": "command",
                            "label": "b2 program",
                            "type": "text",
                            "default": "b2",
                            "help": "Default: b2 (found in the PATH).",
                        },
                        {
                            "name": "home",
                            "label": "b2 data folder (B2_HOME)",
                            "type": "text",
                            "help": "Empty: b2's default folder.",
                        },
                        {
                            "name": "name",
                            "label": "Name in b2",
                            "type": "text",
                            "default": "Ouroboros",
                            "help": "Default: Ouroboros. The name in the node's invitation and its welcome.",
                        },
                    ],
                    "submit_label": "Save",
                },
            ]
        },
    )
