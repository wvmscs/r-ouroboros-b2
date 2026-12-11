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
import collections
import json
import os
import pathlib
import time
from typing import Any

import httpx

from .lib import bridge, commands, presence
from .lib.mcp_client import B2Error, B2ToolError, McpClient, image_of
from .lib.people import CORRESPONDENT, OWNER, People, invitation_link, invitation_text, load_manifests
from .lib.store import Settings, SettingsError, load_cursor, load_settings, save_cursor, save_settings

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
# How long an owner's group order waits for its answer (the one that may be posted).
ORDER_SEC = 1800.0
# Least time between two warnings to the owners that the b2 place is not open.
PLACE_TOLD_SEC = 3600.0
# Presence work of the place: polled every FOLLOW_SEC seconds for its answers, at most
# FOLLOW_MAX_SEC seconds; the last SPOKEN_KEPT output references are kept to post each once.
FOLLOW_SEC = 3.0
FOLLOW_MAX_SEC = 3600.0
SPOKEN_KEPT = 500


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
        # Last log line per refused peer (one per hour), and what owners asked of servers.
        self.refused_logged: dict[str, float] = {}
        self.server_requests: dict[str, str] = {}
        self.links_answered: set[str] = set()
        # The group order of each owner that waits for its answer: where it may be posted.
        self.orders: dict[str, dict[str, Any]] = {}
        self.place_closed_told = 0.0
        # Presence work followed for its answers: reference -> (conversation, start time).
        # Its words are posted in that conversation once, by their output_ref.
        self.follows: dict[str, tuple[str, float]] = {}
        self.spoken: collections.OrderedDict[str, None] = collections.OrderedDict()
        self.follower: asyncio.Task[None] | None = None
        self.closed = False
        # The event being handled, and how many times the host did not take it.
        self.handling: int | None = None
        self.refusals = 0
        self.cursor: int | None = load_cursor(self.state_dir)

    # --- settings -------------------------------------------------------------------

    def settings(self) -> Settings:
        return load_settings(self.state_dir)

    def people(self) -> People:
        return People.load(self.state_dir)

    def owners(self, settings: Settings | None = None, people: People | None = None) -> frozenset[str]:
        """The owners: those of the settings, and those bound by invitation."""
        settings = settings or self.settings()
        return settings.owners | (people or self.people()).owner_set()

    def admission(self, people: People | None = None) -> presence.Admission:
        people = people or self.people()
        return presence.Admission(correspondents=people.correspondent_set(), groups=people.group_set())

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
        self.ready.set()
        return client

    def kill(self) -> None:
        self.closed = True
        if self.follower is not None:
            self.follower.cancel()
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

    async def handle(self, client: McpClient, event: dict[str, Any]) -> None:
        settings = self.settings()
        people = self.people()
        owners = self.owners(settings, people)
        if await self.dialogue(event, settings, people, owners):
            return
        message = bridge.owner_message(event, owners)
        if message is not None:
            command = commands.parse(message.text)
            if command is not None:
                await self.command(client, message.fingerprint, *command)
                return
            # A new message of the owner: an earlier group order no longer waits.
            self.orders.pop(message.fingerprint, None)
            await self.inject(bridge.inject_payload(message))
            return
        file = bridge.owner_file(event, owners)
        if file is not None:
            if not settings.takes_image(file.mime):
                self.api.log(
                    "info",
                    "b2 bridge: a file of the owner that is not an image the model reads "
                    "(setting image_types) stays in the node.",
                )
                return
            try:
                whole = await client.call_whole("b2_file", {"id": file.file_id})
            except B2ToolError:
                self.api.log("warning", "b2 bridge: a photo of the owner could not be read from the node.")
                return
            image = image_of(whole)
            if image is None:
                self.api.log("warning", "b2 bridge: the node gave a photo of the owner without its type: not read.")
                return
            # The node's answer gives the type the model gets: the setting applies to it too.
            if not settings.takes_image(image["mime"]):
                self.api.log(
                    "info",
                    "b2 bridge: a file of the owner that is not an image the model reads "
                    "(setting image_types) stays in the node.",
                )
                return
            await self.inject(bridge.inject_image_payload(file, image["mime"], image["data"]))
            return
        kind = event.get("event")
        if kind == "server_invitation":
            invitation = bridge.owner_server_invitation(event, owners)
            if invitation is not None:
                await self.join_server(client, invitation[1], bridge.normalise_fingerprint(event.get("from")), invitation[0])
            return
        if kind in ("server_join_refused", "server_left"):
            await self.server_gone(event)
            return
        if self.node is not None:
            place_event = presence.place_event(event, self.node, owners, self.admission(people))
            if place_event is not None:
                await self.submit_turn(place_event)
                return
        if bridge.is_private_from_other(event, owners) and not self.is_correspondent_event(event, people):
            await self.refuse(client, event)

    def is_correspondent_event(self, event: dict[str, Any], people: People) -> bool:
        kind, peer = presence.conversation_of(event)
        return kind == "private" and peer in people.correspondent_set()

    # --- invitations and dialogue (b2-dialog/1) -------------------------------------

    async def dialogue(self, event: dict[str, Any], settings: Settings, people: People, owners: frozenset[str]) -> bool:
        """A dialogue line in private (an app's hello, a ping): answered here, never given to
        Ouroboros. True when the event was one."""
        if event.get("event") != "message" or event.get("outgoing") is True:
            return False
        kind, peer = presence.conversation_of(event)
        line = bridge.dialog(str(event.get("text") or "")) if kind == "private" and peer else None
        if line is None:
            return False
        if line.get("kind") == "hello":
            role = OWNER if peer in owners else CORRESPONDENT if peer in people.correspondent_set() else ""
            code = str(line.get("code") or "").strip()
            if not role and code:
                role = people.accept(peer, code, int(time.time()))
                if role:
                    people.save(self.state_dir)
                    self.api.log("info", f"b2 bridge: an invitation was used ({role}).")
            if role:
                name = f"{settings.name} {settings.owner_mark}".strip() if role == OWNER else settings.name
                await self.send(peer, bridge.dialog_answer({"kind": "hello"}, name, 0, None))
            return True  # an unknown or used code gets no answer
        if peer in owners:
            written = event.get("timestamp_ms") if isinstance(event.get("timestamp_ms"), int) else None
            answer = bridge.dialog_answer(line, settings.name, int(time.time() * 1000), written)
            if answer:
                await self.send(peer, answer)
        return True

    async def refuse(self, client: McpClient, event: dict[str, Any]) -> None:
        """Someone neither owner nor correspondent: b2's refusal (code 1, takes no new
        correspondents). The model is not called; the node forgets the conversation."""
        _, peer = presence.conversation_of(event)
        self.ignored_private += 1
        if not peer:
            # A private message from a location channel (geo:<hash>/<key>): b2_refuse works only on a
            # b2 private session, so it is left unanswered.
            self.api.log("info", "b2 bridge: ignored a private message from a location channel (b2 cannot refuse it).")
            return
        try:
            await client.call("b2_refuse", {"peer": peer, "code": 1})
        except B2ToolError as exc:
            self.api.log("warning", f"b2 bridge: b2 did not refuse someone not invited ({peer[:8]}…): {type(exc).__name__}.")
            return
        now = time.monotonic()
        if now - self.refused_logged.get(peer, -3600.0) >= 3600:
            self.refused_logged[peer] = now
            self.api.log("info", f"b2 bridge: refused someone not invited ({peer[:8]}…).")

    # --- owners' commands -----------------------------------------------------------

    async def command(self, client: McpClient, owner: str, name: str, rest: str) -> None:
        settings = self.settings()
        words = commands.texts(settings.language)
        people = self.people()
        now = int(time.time())
        answer = ""
        if name == "help":
            answer = commands.say(words, "help")
        elif name in ("owner", "invite"):
            kind = OWNER if name == "owner" else CORRESPONDENT
            signed = load_manifests(self.state_dir).get(kind)
            if not isinstance(signed, dict):
                answer = commands.say(words, "no_manifest")
            else:
                note = " ".join(commands.words_of(rest)) if kind == CORRESPONDENT else ""
                number, code = people.invite(kind, note, now)
                people.save(self.state_dir)
                text = invitation_text(signed, code)
                key = "invite_owner" if kind == OWNER else "invite_correspondent"
                answer = commands.say(words, key, n=number, note=note or "-", text=text, link=invitation_link(text))
        elif name == "invitations":
            answer = commands.invitations(people, words, now)
        elif name == "revoke":
            try:
                number = int(rest.strip().lstrip("#n°"))
            except ValueError:
                answer = commands.say(words, "usage_revoke")
            else:
                done = people.revoke(number)
                if done:
                    people.save(self.state_dir)
                answer = commands.say(words, "revoked" if done else "not_revoked", n=number)
        elif name == "owners":
            answer = commands.owners(people, settings.owners, words)
        elif name == "correspondents":
            answer = commands.correspondents(people, words)
        elif name == "remove":
            answer, changed = commands.remove(people, settings.owners, rest, words)
            if changed:
                people.save(self.state_dir)
        elif name == "groups":
            try:
                servers = await client.call("b2_servers", {})
            except B2ToolError:
                servers = None
            answer = commands.groups(people, words, servers)
        elif name == "join":
            answer = await self.join(client, owner, rest, words)
        elif name == "leave":
            answer = await self.leave(client, rest, words)
        elif name == "order":
            answer = await self.order(client, owner, rest, words)
        if answer:
            await self.send(owner, answer)

    async def join(self, client: McpClient, owner: str, rest: str, words: dict[str, str]) -> str:
        parts = commands.words_of(rest)
        if not parts:
            return commands.say(words, "usage_join")
        target = parts[0]
        if target.lower().startswith(commands.SERVER_LINK):
            return await self.join_server(client, target, owner)
        channel = commands.channel_of(target)
        arguments = {"channel": channel}
        if len(parts) > 1 and not target.lower().startswith(commands.CHANNEL_LINK):
            arguments["password"] = " ".join(parts[1:])
        try:
            result = await client.call("b2_join", arguments)
        except B2ToolError as exc:
            return commands.say(words, "join_failed", reason=str(exc)[:200])
        joined = result.get("channel") if isinstance(result, dict) and isinstance(result.get("channel"), str) else channel
        people = self.people()
        people.add_group(commands.channel_of(joined), joined, int(time.time()))
        people.save(self.state_dir)
        return commands.say(words, "joined_channel", name=joined)

    async def join_server(self, client: McpClient, link: str, owner: str, server: str = "") -> str:
        """Enters a server by its link: pasted alone, after `/joindre`, or an owner's invitation
        from the app (`server_invitation`, which also follows a link pasted in private). The
        owner gets one answer per link. Returns "" (the answer is sent here)."""
        words = commands.texts(self.settings().language)
        silent = link in self.links_answered
        already = False
        try:
            result = await client.call("b2_server_join", {"link": link})
        except B2ToolError as exc:
            if "already" not in str(exc).lower():
                if not silent:
                    self.links_answered.add(link)
                    await self.send(owner, commands.say(words, "join_failed", reason=str(exc)[:200]))
                return ""
            already, result = True, {}
        if isinstance(result, dict):
            server = str(result.get("server") or result.get("id") or server)
            name = str(result.get("name") or "")
        else:
            name = ""
        if server:
            people = self.people()
            people.add_group(f"srv:{server}", name, int(time.time()))
            people.save(self.state_dir)
            self.server_requests[server] = owner
        if not silent and owner:
            self.links_answered.add(link)
            key = "already_in_server" if already else "joining_server"
            await self.send(owner, commands.say(words, key, name=name or server or "…"))
        return ""

    async def server_gone(self, event: dict[str, Any]) -> None:
        server = str(event.get("server") or "")
        people = self.people()
        group = people.find_group(f"srv:{server}")
        if group is None:
            return
        people.remove_group(group["id"])
        people.save(self.state_dir)
        owner = self.server_requests.pop(server, "")
        if owner:
            words = commands.texts(self.settings().language)
            if event.get("event") == "server_join_refused":
                text = commands.say(words, "server_refused", name=group.get("name"), reason=event.get("reason") or "refused")
            else:
                text = commands.say(words, "server_left", name=group.get("name"))
            await self.send(owner, text)
        self.api.log("warning", f"b2 bridge: the node is out of a server ({event.get('event')}).")

    async def leave(self, client: McpClient, rest: str, words: dict[str, str]) -> str:
        word = rest.strip().strip('"')
        if not word:
            return commands.say(words, "usage_leave")
        people = self.people()
        group = people.find_group(word) or people.find_group(commands.channel_of(word)) or people.find_group(f"srv:{word}")
        if group is None:
            names = await self.known_names(client, people)
            near = commands.near_names(word, names)
            return commands.unknown_group(words, "leave_unknown", word, near, "retry_leave")
        group_id = str(group["id"])
        try:
            if group_id.startswith("srv:") and "/" not in group_id:
                await client.call("b2_server_leave", {"server": group_id[4:]})
            else:
                await client.call("b2_leave", {"channel": group_id})
        except B2ToolError as exc:
            return commands.say(words, "join_failed", reason=str(exc)[:200])
        people.remove_group(group_id)
        people.save(self.state_dir)
        return commands.say(words, "left", name=group.get("name"))

    # --- owners' group orders (/groupe) ------------------------------------------------

    async def order(self, client: McpClient, owner: str, rest: str, words: dict[str, str]) -> str:
        """`/groupe <group>[#channel] <order>`, as in ouroboros-rs: the order goes to Ouroboros
        as the owner's message; its answer comes back to the owner in private, and only an
        answer that starts with the public mark is posted in the channel (`on_outbound`).
        Returns the answer to the owner now ("" when the order went to Ouroboros)."""
        target = commands.order_target(rest)
        if target is None:
            return commands.say(words, "usage_order")
        group_word, channel_name, text = target
        people = self.people()
        if group_word.startswith(("#", "geo:")):
            group = people.find_group(group_word)
            if group is None:
                # A name close to a known group is a typing slip (geo:uo for geo:u0): the
                # owner is told, nothing is joined nor ordered.
                near = commands.near_names(group_word, await self.known_names(client, people))
                if near or commands.bad_geohash(group_word):
                    answer = commands.unknown_group(words, "order_unknown", group_word, near, "retry_order", order=text)
                    if near and group_word.startswith("#"):
                        answer += "\n" + commands.say(words, "order_new_channel", name=group_word)
                    return answer
            if group is None and group_word.startswith("#"):
                # A public plain channel the node is not in: it joins first, as `/joindre #name`.
                note = await self.join(client, owner, group_word, words)
                people = self.people()
                group = people.find_group(group_word)
                if group is None:
                    return note
            if group is None:
                return commands.say(words, "order_unknown", name=group_word)
            conversation, name = str(group["id"]), str(group.get("name") or group["id"])
        else:
            try:
                servers = await client.call("b2_servers", {})
            except B2ToolError as exc:
                return commands.say(words, "order_failed", reason=str(exc)[:200])
            group = self.find_server(people, group_word) or self.find_server_by_b2_name(people, servers, group_word)
            if group is None:
                typed = f"{group_word}#{channel_name}" if channel_name else group_word
                names = commands.group_names(people, servers, with_servers=True)
                near = commands.near_names(typed, names) or [
                    f"{n}#{channel_name}" if channel_name and "#" not in n else n for n in commands.near_names(group_word, names)
                ]
                return commands.unknown_group(words, "order_unknown", typed, near, "retry_order", order=text)
            server_id = str(group["id"])[4:]
            label = commands.server_name(servers, server_id) or str(group.get("name") or group["id"])
            channels = commands.server_channels(servers, server_id)
            names = ", ".join("#" + n.lstrip("#") for _, n in channels) or "-"
            picked = commands.pick_channel(channels, channel_name)
            if picked is None:
                key = "order_no_channel" if channel_name else "order_choose_channel"
                return commands.say(words, key, name=label, channel=channel_name, channels=names)
            conversation, name = picked[0], f"{label}#{picked[1].lstrip('#')}"
        self.orders[owner] = {"conversation": conversation, "name": name, "until": time.time() + ORDER_SEC}
        frame = commands.say(words, "order_frame", name=name, conversation=conversation, order=text)
        await self.inject(bridge.inject_payload(bridge.OwnerMessage(owner, "", frame, "", 0)))
        return ""

    async def known_names(self, client: McpClient, people: People) -> list[str]:
        """The group names of `/groupes`, and each server's own name; without the servers'
        names when b2 cannot give them now."""
        servers = None
        if any(str(g.get("id")).startswith("srv:") for g in people.groups):
            try:
                servers = await client.call("b2_servers", {})
            except B2ToolError:
                servers = None
        return commands.group_names(people, servers, with_servers=True)

    @staticmethod
    def find_server(people: People, word: str) -> dict[str, Any] | None:
        """A server group by its name (case ignored), its id, or the start of its id (4+)."""
        group = people.find_group(word) or people.find_group(f"srv:{word}")
        if group is not None:
            return group if str(group.get("id")).startswith("srv:") else None
        if len(word) >= 4:
            found = [g for g in people.groups if str(g.get("id")).startswith(f"srv:{word}")]
            if len(found) == 1:
                return found[0]
        return None

    @staticmethod
    def find_server_by_b2_name(people: People, servers: Any, word: str) -> dict[str, Any] | None:
        """A server group by the name b2 gives it now (`b2_servers`), case ignored."""
        known = {str(g.get("id")): g for g in people.groups}
        found = [
            known[f"srv:{server_id}"]
            for server_id, name in commands.server_names(servers)
            if name.lower() == word.lower() and f"srv:{server_id}" in known
        ]
        return found[0] if len(found) == 1 else None

    async def post_order(self, owner: str, order: dict[str, Any], text: str) -> None:
        """Posts the answer of an owner's order in its channel; the owner is told in private:
        the b2 message ids and the text, or the node's error (never "posted" then)."""
        words = commands.texts(self.settings().language)
        result = await self.place_send(order["conversation"], text)
        if result.get("ok"):
            ids = ", ".join(i for i in result.get("message_ids") or [] if i) or "?"
            await self.send(owner, commands.say(words, "order_posted", name=order["name"], ids=ids, text=text))
        else:
            error = str(result.get("error") or "?")
            await self.send(owner, commands.say(words, "order_post_failed", name=order["name"], error=error, text=text))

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
            await self.take_answer(answer, str(event.get("conversation_id") or ""))
            return
        if answer.get("disposition") == "retry" or response.status_code == 429 or response.status_code >= 500:
            wait = answer.get("retry_after")
            raise HostNotReady(str(answer.get("code") or response.status_code), wait if isinstance(wait, (int, float)) else None)
        # Rejected or blocked for good (place not connected, skill not granted): never sent again.
        self.api.log("warning", f"b2 bridge: the b2 place refused a message ({answer.get('code') or response.status_code}).")
        await self.tell_place_closed()

    async def take_answer(self, answer: dict[str, Any], conversation_id: str) -> None:
        """What the host answered for a turn of the place, or a poll of its work. The answer
        is the place's speech (the connector declares no door): each selected output is
        posted once in the conversation; work still running is followed."""
        outputs = answer.get("outputs") if isinstance(answer.get("outputs"), list) else []
        final = {"output_ref": answer.get("output_ref"), "outcome": answer.get("outcome"), "text": answer.get("text")}
        for output in [*outputs, final]:
            if isinstance(output, dict):
                await self.speak(conversation_id, output, str(answer.get("turn_ref") or answer.get("work_ref") or ""))
        status = str(answer.get("status") or "")
        for key in ("continuation_ref", "work_ref", "child_work_ref"):
            ref = str(answer.get(key) or "")
            running = status in ("continuing", "pending") or answer.get("outcome") == "deferred" or key == "child_work_ref"
            if ref and running and ref not in self.follows and not self.done(ref):
                self.follows[ref] = (conversation_id, time.monotonic())

    def done(self, ref: str) -> bool:
        return f"done:{ref}" in self.spoken

    def remember(self, key: str) -> None:
        self.spoken[key] = None
        while len(self.spoken) > SPOKEN_KEPT:
            self.spoken.popitem(last=False)

    async def speak(self, conversation_id: str, output: dict[str, Any], work: str) -> None:
        """Posts one selected output (outcome `message`) in its conversation, at most once."""
        text = str(output.get("text") or "").strip()
        if output.get("outcome", "message") != "message" or not text or not conversation_id:
            return
        key = str(output.get("output_ref") or "") or f"{work}:{len(text)}:{hash(text)}"
        if key in self.spoken:
            return
        self.remember(key)
        result = await self.place_send(conversation_id, text)
        if not result.get("ok"):
            self.api.log("warning", f"b2 bridge: an answer of the place was not posted ({result.get('error')}).")

    async def follow_once(self) -> None:
        """One poll of each followed work: its new outputs are posted; a terminal ends it."""
        for ref, (conversation_id, since) in list(self.follows.items()):
            if time.monotonic() - since > FOLLOW_MAX_SEC:
                self.follows.pop(ref, None)
                self.api.log("warning", "b2 bridge: a work of the place gave no end in time; it is no longer followed.")
                continue
            try:
                response = await self._host("GET", f"/presence/work/{ref}")
                answer = response.json()
            except (httpx.HTTPError, ValueError):
                continue  # the host is busy or restarting: the next poll asks again
            if not isinstance(answer, dict):
                continue
            if response.status_code >= 400:
                self.follows.pop(ref, None)
                self.api.log(
                    "warning", f"b2 bridge: a work of the place cannot be read ({answer.get('code') or response.status_code})."
                )
                continue
            terminal = response.status_code != 202 and str(answer.get("status") or "") != "pending"
            if terminal:
                self.follows.pop(ref, None)
                self.remember(f"done:{ref}")
            await self.take_answer(answer, conversation_id)

    async def follow(self) -> None:
        """The follower: polls the followed work of the place until the skill is unloaded."""
        while not self.closed:
            if self.follows:
                try:
                    await self.follow_once()
                except Exception as exc:  # one bad answer never stops the follower
                    self.api.log("warning", f"b2 bridge: following the place's work failed ({type(exc).__name__}).")
            await asyncio.sleep(FOLLOW_SEC)

    async def tell_place_closed(self) -> None:
        """Owners learn, at most once an hour, that correspondents and groups cannot reach
        Ouroboros, and what to do. Only then: an open place needs no word."""
        now = time.time()
        if now - self.place_closed_told < PLACE_TOLD_SEC:
            return
        self.place_closed_told = now
        text = commands.say(commands.texts(self.settings().language), "place_closed")
        for owner in sorted(self.owners()):
            await self.send(owner, text)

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
        if account_id and (node is None or presence.node_id(account_id) != node.fingerprint):
            return {"ok": False, "error": "account_id is not this b2 node."}
        settings = self.settings()
        target = conversation_id.strip()
        kind = "private" if bridge.normalise_fingerprint(target) else "channel"
        target = bridge.normalise_fingerprint(target) or (target.lower() if target.startswith("#") else target)
        people = self.people()
        if target in self.owners(settings, people) or not self.admission(people).admits(kind, target):
            return {"ok": False, "error": "This conversation is not a listed correspondent or group of the b2 place."}
        # The public mark belongs to an owner's order only: an answer of the place never shows it.
        text = commands.public(text) or text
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
                await self.handle(client, event)  # HostNotReady: the position stays here
                self.refusals = 0
            self.advance(bridge.event_seq(event))

    async def run(self) -> None:
        """The supervised task: reads the node's events until the skill is unloaded."""
        self.loop = asyncio.get_running_loop()
        if self.follower is None or self.follower.done():
            self.follower = asyncio.create_task(self.follow())
        while not self.closed:
            settings = self.settings()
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
        to = bridge.outbound_target(event, self.owners())
        if not to:
            return
        text = bridge.outbound_text(event)
        if not text:
            return
        order = self.orders.get(to)
        if order is not None and order["until"] < time.time():
            self.orders.pop(to, None)
            order = None
        posted = commands.public(text)
        if posted is not None:
            if order is not None and posted:
                self.orders.pop(to, None)
                await self.post_order(to, order, posted)
                return
            # No order waits: the mark is dropped and the words stay private.
            text = posted or text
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
        del saved
        return JSONResponse({"ok": True, "message": "Saved. The bridge uses them within 15 seconds."})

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
        description=commands.reply_tool_description(),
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
                        "computer, under the same account. Owners are bound by invitation (`tools/invite.py`, "
                        "then `/proprietaire`) or listed below. Owners invite correspondents (`/inviter`) and "
                        "bring the node into groups (`/joindre`), in private; send `/aide` for the list. "
                        "Correspondents and groups reach Ouroboros through the b2 place (Places)."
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
                            "label": "Owners set by hand (b2 fingerprints)",
                            "type": "textarea",
                            "placeholder": "64 hexadecimal characters, one per device",
                            "help": "Besides the owners bound by invitation. Separated by spaces or lines. Default: none.",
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
                        {
                            "name": "owner_mark",
                            "label": "Owner mark",
                            "type": "text",
                            "default": "👑",
                            "help": "Default: 👑. After the name in an owner's welcome. Empty: none.",
                        },
                        {
                            "name": "image_types",
                            "label": "Image types the model reads",
                            "type": "text",
                            "placeholder": "image/png image/jpeg",
                            "help": (
                                "Default: empty, every image type goes to the model. What a model reads depends "
                                "on the model: if it refuses a type (for example image/svg+xml), list only the "
                                "types it reads, separated by spaces."
                            ),
                        },
                        {
                            "name": "language",
                            "label": "Language of the bridge's answers",
                            "type": "text",
                            "default": "fr",
                            "help": "Default: fr. fr or en: the answers of /inviter, /groupes…",
                        },
                    ],
                    "submit_label": "Save",
                },
            ]
        },
    )
