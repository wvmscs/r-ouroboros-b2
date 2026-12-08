# SPDX-FileCopyrightText: 2026 William VITAL, FR (wvmscs)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The bridge end to end, with a stand-in b2 node (fake_b2.py) and a stand-in host service."""

import asyncio
import contextlib
import json
import pathlib
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from b2_bridge import plugin
from b2_bridge.lib import store

OWNER = "ab" * 32
OTHER = "cd" * 32
FAKE = pathlib.Path(__file__).with_name("fake_b2.py")


class Host:
    """Records each /chat/inject; answers `status` (202 by default)."""

    def __init__(self):
        self.injected, self.status = [], [202]
        host = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                assert self.headers["X-Skill-Token"] == "token"
                code = host.status.pop(0) if len(host.status) > 1 else host.status[0]
                if code == 202:
                    host.injected.append(body)
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b"{}")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.port = self.server.server_address[1]


class Token:
    def use_in_request(self):
        return "token"


class Api:
    def __init__(self, state_dir):
        self.state_dir, self.logs, self.tasks, self.subscribers, self.routes = state_dir, [], {}, {}, {}

    def get_state_dir(self):
        return str(self.state_dir)

    def get_skill_token(self):
        return Token()

    def log(self, level, message, **_):
        self.logs.append((level, message))

    def on_unload(self, callback):
        self.unload = callback

    def register_supervised_task(self, name, factory, **_):
        self.tasks[name] = factory

    def subscribe_event(self, topic, handler):
        self.subscribers[topic] = handler

    def register_route(self, path, handler, methods=("GET",)):
        self.routes[path] = handler

    def register_settings_section(self, *args, **kwargs):
        pass


def message(seq, peer, text, msg_id=None):
    return {
        "event": "message",
        "seq": seq,
        "msg_id": msg_id or f"m{seq}",
        "conversation": {"type": "private", "id": peer},
        "from_peer": "0011",
        "from_nick": "william",
        "text": text,
        "outgoing": False,
    }


@pytest.fixture
def node(tmp_path, monkeypatch):
    events, sent = tmp_path / "events.jsonl", tmp_path / "sent.jsonl"
    events.write_text("")
    monkeypatch.setenv("FAKE_B2_EVENTS", str(events))
    monkeypatch.setenv("FAKE_B2_SENT", str(sent))
    host = Host()
    monkeypatch.setenv("OUROBOROS_HOST_SERVICE_PORT", str(host.port))
    monkeypatch.setattr(plugin, "EVENTS_WAIT_MS", 300)
    monkeypatch.setattr(plugin, "IDLE_SEC", 0.2)
    monkeypatch.setattr(plugin, "HOST_WAIT_SEC", 0.2)
    command = tmp_path / "b2"
    command.write_text(f'#!/bin/sh\nexec {sys.executable} {FAKE} "$@"\n')
    command.chmod(0o755)
    state = tmp_path / "state"
    state.mkdir()
    store.save_settings(state, {"owners": f"{OWNER.upper()} {'ef' * 32}", "command": str(command)})

    def append(*items):
        with events.open("a") as f:
            for item in items:
                f.write(json.dumps(item) + "\n")

    def sent_lines():
        return [json.loads(line) for line in sent.read_text().splitlines()] if sent.exists() else []

    yield type("Node", (), {"state": state, "host": host, "append": staticmethod(append), "sent": staticmethod(sent_lines)})
    host.server.shutdown()


async def until(check, timeout=10.0):
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not check():
        assert loop.time() < end, "timed out"
        await asyncio.sleep(0.05)


def start(node):
    api = Api(node.state)
    plugin.register(api)
    return api, asyncio.ensure_future(api.tasks["poller"]())


async def stop(api, task):
    api.unload()
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


def test_history_is_not_replayed_and_the_owner_is_heard(node):
    async def run():
        node.append(message(1, OWNER, "vieux message"))  # in the node before the first start
        api, task = start(node)
        await until(lambda: store.load_cursor(node.state) == 1)
        node.append(message(2, OTHER, "inconnu"), message(3, OWNER, "Bonjour"))
        await until(lambda: len(node.host.injected) == 1 and store.load_cursor(node.state) == 3)
        body = node.host.injected[0]
        assert body["text"] == "Bonjour" and body["transport"]["conversation_id"] == OWNER
        assert body["client_message_id"] == "b2:m3"
        assert not any("inconnu" in m or "Bonjour" in m for _, m in api.logs)  # no content in the logs
        await stop(api, task)

    asyncio.run(run())


def test_a_message_refused_for_now_is_sent_again(node):
    async def run():
        node.host.status[:] = [503, 202]
        store.save_cursor(node.state, 0)
        node.append(message(1, OWNER, "encore"))
        api, task = start(node)
        await until(lambda: len(node.host.injected) == 1)
        await until(lambda: store.load_cursor(node.state) == 1)
        await stop(api, task)

    asyncio.run(run())


def test_answers_go_back_to_the_owner_in_pieces(node):
    async def run():
        api, task = start(node)
        handler = api.subscribers["chat.outbound"]
        route = {"kind": "b2", "conversation_id": OWNER}
        await handler({"text": "x" * 2500, "transport": route})
        await handler({"text": "progression", "is_progress": True, "transport": route})
        await handler({"text": "fenêtre", "transport": {}})
        assert node.sent() == [{"to": OWNER, "text": "x" * 2000}, {"to": OWNER, "text": "x" * 500}]
        await stop(api, task)

    asyncio.run(run())


def test_a_photo_of_the_owner_goes_in_as_an_image(node):
    async def run():
        store.save_cursor(node.state, 0)
        node.append(
            {
                "event": "file",
                "seq": 1,
                "id": "f1",
                "conversation": {"type": "private", "id": OWNER},
                "from_nick": "william",
                "name": "p.png",
                "mime": "image/png",
            }
        )
        api, task = start(node)
        await until(lambda: len(node.host.injected) == 1)
        assert node.host.injected[0]["image_mime"] == "image/png" and node.host.injected[0]["image_base64"]
        await stop(api, task)

    asyncio.run(run())


def test_settings_refuse_a_wrong_fingerprint(tmp_path):
    with pytest.raises(store.SettingsError):
        store.save_settings(tmp_path, {"owners": "william"})
    saved = store.save_settings(tmp_path, {"owners": "", "command": ""})
    assert not saved.ready and saved.command == "b2"


def test_a_message_always_refused_is_left_aside(node, monkeypatch):
    monkeypatch.setattr(plugin, "HOST_TRIES", 3)

    async def run():
        node.host.status[:] = [500]
        store.save_cursor(node.state, 0)
        node.append(message(1, OWNER, "jamais pris"))
        api, task = start(node)
        await until(lambda: store.load_cursor(node.state) == 1)
        assert node.host.injected == [] and any(level == "error" for level, _ in api.logs)
        await stop(api, task)

    asyncio.run(run())


def test_the_invitations_hello_gets_a_welcome(node):
    async def run():
        store.save_cursor(node.state, 0)
        node.append(message(1, OWNER, 'b2-dialog/1 {"kind":"hello","code":"ABC"}'))
        api, task = start(node)
        await until(lambda: len(node.sent()) == 1)
        assert node.sent()[0]["text"] == 'b2-dialog/1 {"kind":"welcome","service":"Ouroboros"}'
        assert node.host.injected == []
        await stop(api, task)

    asyncio.run(run())
