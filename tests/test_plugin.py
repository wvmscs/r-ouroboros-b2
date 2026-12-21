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
from b2_bridge.lib import people, store

OWNER = "ab" * 32
OTHER = "cd" * 32
FAKE = pathlib.Path(__file__).with_name("fake_b2.py")


class Host:
    """Records each /chat/inject (answers `status`, 202 by default) and each /presence/turn
    (answers `turn_status`, 202 by default); GET /identity offers continuation version 2."""

    def __init__(self):
        self.injected, self.status, self.turns, self.turn_status = [], [202], [], [202]
        # What a taken turn answers (one per turn, the last kept), and each work's polls.
        self.turn_answers: list[dict] = [{}]
        self.works: dict[str, list[tuple[int, dict]]] = {}
        self.polled: list[str] = []
        host = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                assert self.headers["X-Skill-Token"] == "token"
                if self.path.startswith("/presence/work/"):
                    ref = self.path.rsplit("/", 1)[1]
                    host.polled.append(ref)
                    polls = host.works.get(ref) or [(404, {"code": "unknown"})]
                    code, answer = polls.pop(0) if len(polls) > 1 else polls[0]
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps(answer).encode())
                    return
                self.send_response(200 if self.path == "/identity" else 404)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"presence_continuation_versions": [1, 2]}).encode())

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                assert self.headers["X-Skill-Token"] == "token"
                if self.path == "/presence/turn":
                    queue = host.turn_status
                    code = queue.pop(0) if len(queue) > 1 else queue[0]
                    if code < 300:
                        host.turns.append(body)
                    answers = host.turn_answers
                    taken = answers.pop(0) if len(answers) > 1 else answers[0]
                    answer = {"disposition": "retry", "retry_after": 0.1} if code == 429 else (taken if code < 300 else {})
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps(answer).encode())
                    return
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

    def register_tool(self, name, handler, **kwargs):
        self.tools = getattr(self, "tools", {})
        self.tools[name] = handler


def message(seq, peer, text, msg_id=None, kind="private", **extra):
    return {
        "event": "message",
        "seq": seq,
        "msg_id": msg_id or f"m{seq}",
        "conversation": {"type": kind, "id": peer},
        "from_peer": "0011",
        "from_nick": "william",
        "text": text,
        "outgoing": False,
        **extra,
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
    monkeypatch.setattr(plugin, "FOLLOW_SEC", 0.1)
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
        lines = [json.loads(line) for line in sent.read_text().splitlines()] if sent.exists() else []
        return [line for line in lines if "to" in line or "channel" in line]

    def joins():
        lines = [json.loads(line) for line in sent.read_text().splitlines()] if sent.exists() else []
        return [line for line in lines if "join" in line or "server_join" in line or "leave" in line or "server_leave" in line]

    def refused():
        lines = [json.loads(line) for line in sent.read_text().splitlines()] if sent.exists() else []
        return [line["refuse"] for line in lines if "refuse" in line]

    yield type(
        "Node",
        (),
        {
            "state": state,
            "host": host,
            "append": staticmethod(append),
            "sent": staticmethod(sent_lines),
            "joins": staticmethod(joins),
            "refused": staticmethod(refused),
        },
    )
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


def test_an_image_type_the_model_does_not_read_stays_in_the_node(node):
    async def run():
        settings = store.load_settings(node.state)
        form = settings.form() | {"image_types": "image/jpeg"}
        store.save_settings(node.state, form)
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
            },
            message(2, OWNER, "hello"),
        )
        api, task = start(node)
        await until(lambda: len(node.host.injected) == 1 and store.load_cursor(node.state) == 2)
        assert "image_base64" not in node.host.injected[0]
        await stop(api, task)

    asyncio.run(run())


def test_settings_refuse_a_wrong_fingerprint(tmp_path):
    with pytest.raises(store.SettingsError):
        store.save_settings(tmp_path, {"owners": "william"})
    saved = store.save_settings(tmp_path, {"owners": "", "command": ""})
    assert saved.command == "b2" and saved.language == "fr" and saved.owner_mark == "👑"


def test_the_owner_chooses_the_image_types_the_model_reads(tmp_path, monkeypatch):
    monkeypatch.delenv("B2_BRIDGE_IMAGE_TYPES", raising=False)
    every = store.load_settings(tmp_path)
    assert every.takes_image("image/svg+xml") and every.takes_image("IMAGE/HEIC")
    assert not every.takes_image("application/pdf") and not every.takes_image("")
    some = store.save_settings(tmp_path, {"image_types": "image/png, IMAGE/JPEG"})
    assert some.image_types == {"image/png", "image/jpeg"}
    assert some.takes_image("image/jpeg") and not some.takes_image("image/svg+xml")
    assert store.load_settings(tmp_path).image_types == some.image_types
    monkeypatch.setenv("B2_BRIDGE_IMAGE_TYPES", "image/webp")
    (tmp_path / store.SETTINGS_FILE).unlink()
    assert store.load_settings(tmp_path).image_types == {"image/webp"}


def test_an_image_block_without_a_type_is_no_image():
    from b2_bridge.lib.mcp_client import image_of

    typed = {"content": [{"type": "image", "data": "/9j/", "mimeType": "image/jpeg"}]}
    assert image_of(typed) == {"mime": "image/jpeg", "data": "/9j/"}
    assert image_of({"content": [{"type": "image", "data": "/9j/"}]}) is None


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
        assert node.sent()[0]["text"] == 'b2-dialog/1 {"kind":"welcome","service":"Ouroboros 👑"}'
        assert node.host.injected == []
        await stop(api, task)

    asyncio.run(run())


FRIEND = "fe" * 32
SERVER_CHANNEL = "srv:s1/c1"


def bind(state, correspondents=(), groups=()):
    """Correspondents and groups as invitations and /joindre would have left them."""
    known = people.People.load(state)
    for fp in correspondents:
        known.correspondents.append({"fp": fp, "note": "test", "since": 0})
    for group in groups:
        known.add_group(group, "", 0)
    known.save(state)


def test_listed_correspondents_and_groups_reach_the_place_others_do_not(node):
    async def run():
        bind(node.state, [FRIEND], ["#club", "srv:s1"])
        store.save_cursor(node.state, 0)
        node.append(
            message(1, FRIEND, "salut"),
            message(2, OTHER, "inconnu"),
            message(3, SERVER_CHANNEL, "@Ouroboros bonjour", kind="channel", from_key="56" * 32, verified=True),
            message(4, "#autre", "ailleurs", kind="channel"),
            message(5, "#club", "dans le club", kind="channel", from_peer="0099"),
        )
        api, task = start(node)
        await until(lambda: store.load_cursor(node.state) == 5)
        turns = [t["event"] for t in node.host.turns]
        assert [t["conversation_id"] for t in turns] == [FRIEND, SERVER_CHANNEL, "#club"]
        assert all(t["continuation_version"] == 2 for t in node.host.turns)
        assert turns[0]["facts"] == ["any_message", "direct_message"]
        assert turns[1]["facts"] == ["any_message", "mention"] and turns[1]["actor"]["authenticated"]
        assert turns[2]["actor"]["platform_actor_id"] == "0099" and not turns[2]["actor"]["authenticated"]
        assert node.host.injected == []
        assert node.refused() == [OTHER]
        assert sum("refused someone not invited" in m for _, m in api.logs) == 1
        assert not any("salut" in m or "inconnu" in m for _, m in api.logs)
        await stop(api, task)

    asyncio.run(run())


def test_the_tool_answers_only_listed_conversations(node):
    async def run():
        bind(node.state, groups=["srv:s1"])
        api, task = start(node)
        reply = api.tools["b2_reply"]
        for _ in range(100):  # the bridge starts b2 mcp first
            sent = await asyncio.to_thread(reply, None, conversation_id=SERVER_CHANNEL, text="y" * 2100)
            if "not running" not in sent:
                break
            await asyncio.sleep(0.05)
        assert json.loads(sent)["ok"] and json.loads(sent)["observed_effect"]
        refused = json.loads(await asyncio.to_thread(reply, None, conversation_id=OWNER, text="non"))
        assert not refused["ok"]
        stranger = json.loads(await asyncio.to_thread(reply, None, conversation_id="#autre", text="non"))
        assert not stranger["ok"]
        wrong_node = json.loads(
            await asyncio.to_thread(reply, None, conversation_id=SERVER_CHANNEL, text="non", account_id=OTHER)
        )
        assert not wrong_node["ok"]
        texts = [line["text"] for line in node.sent() if line.get("channel") == SERVER_CHANNEL]
        assert texts[-2:] == ["y" * 2000, "y" * 100]
        assert not any("non" == line["text"] for line in node.sent())
        await stop(api, task)

    asyncio.run(run())


def test_a_server_the_owner_sends_is_joined_and_listed(node):
    async def run():
        store.save_cursor(node.state, 0)
        invitation = {"event": "server_invitation", "seq": 1, "from": OWNER, "server": "s9", "link": "b2://x"}
        stranger = {"event": "server_invitation", "seq": 2, "from": OTHER, "server": "s8", "link": "b2://y"}
        node.append(invitation, stranger)
        api, task = start(node)
        await until(lambda: store.load_cursor(node.state) == 2)
        assert node.joins() == [{"server_join": "b2://x"}]
        assert people.People.load(node.state).group_set() == frozenset({"srv:s9"})
        assert "s9" in node.sent()[-1]["text"] and node.sent()[-1]["to"] == OWNER
        await stop(api, task)

    asyncio.run(run())


def test_a_place_event_the_host_cannot_take_now_is_sent_again(node):
    async def run():
        bind(node.state, [FRIEND])
        node.host.turn_status[:] = [429, 202]
        store.save_cursor(node.state, 0)
        node.append(message(1, FRIEND, "encore"))
        api, task = start(node)
        await until(lambda: len(node.host.turns) == 1 and store.load_cursor(node.state) == 1)
        await stop(api, task)

    asyncio.run(run())


def test_the_tool_sends_alone_where_the_poller_does_not_run(node):
    """The host runs tools in a worker process: there the tool starts its own b2 mcp."""
    bind(node.state, [FRIEND])
    api = Api(node.state)
    plugin.register(api)  # no poller started in this "process"
    answer = json.loads(api.tools["b2_reply"](None, conversation_id=FRIEND.upper(), text="salut", account_id="12" * 16))
    assert answer["ok"] and node.sent() == [{"to": FRIEND, "text": "salut"}]
    wrong = json.loads(api.tools["b2_reply"](None, conversation_id=FRIEND, text="non", account_id=OTHER))
    assert not wrong["ok"]
    marked = json.loads(api.tools["b2_reply"](None, conversation_id=FRIEND, text="**[public] Bonjour !**"))
    assert marked["ok"] and node.sent()[-1] == {"to": FRIEND, "text": "**Bonjour !**"}


SIGNED = {"manifest": {"name": "Ouroboros", "relays": ["wss://relay.example"]}, "sig": "ab"}


def code_of(answer):
    """The code inside the invitation an answer carries."""
    text = next(word for word in answer.split() if word.startswith(people.INVITE_PREFIX))
    body = text[len(people.INVITE_PREFIX) :]
    import base64

    value = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    assert value["manifest"] == SIGNED["manifest"] and value["sig"] == SIGNED["sig"]
    return value["code"]


def hello(seq, peer, code):
    return message(seq, peer, "b2-dialog/1 " + json.dumps({"kind": "hello", "code": code}))


def test_an_invited_correspondent_talks_and_can_be_removed(node):
    async def run():
        people.save_manifests(node.state, {"owner": SIGNED, "correspondent": SIGNED})
        store.save_cursor(node.state, 0)
        node.append(message(1, OWNER, '/inviter "Alice"'))
        api, task = start(node)
        await until(lambda: len(node.sent()) == 1)
        answer = node.sent()[0]
        assert answer["to"] == OWNER and "Alice" in answer["text"] and "nodusretis://invite/1/" in answer["text"]
        code = code_of(answer["text"])
        node.append(hello(2, FRIEND, "wrong"), hello(3, FRIEND, code))
        await until(lambda: len(node.sent()) == 2)
        assert node.sent()[1] == {"to": FRIEND, "text": 'b2-dialog/1 {"kind":"welcome","service":"Ouroboros"}'}
        node.append(message(4, FRIEND, "bonjour"), message(5, OWNER, "/correspondants"))
        await until(lambda: len(node.host.turns) == 1 and len(node.sent()) == 3)
        assert FRIEND in node.sent()[2]["text"] and "Alice" in node.sent()[2]["text"]
        node.append(hello(6, OTHER, code))  # a used code: no answer
        node.append(message(7, OWNER, f"/retirer {FRIEND}"), message(8, FRIEND, "encore"))
        await until(lambda: store.load_cursor(node.state) == 8)
        assert "n'est plus correspondant" in node.sent()[-1]["text"]
        assert node.refused() == [FRIEND] and len(node.host.turns) == 1
        assert node.host.injected == []  # commands never reach Ouroboros
        await stop(api, task)

    asyncio.run(run())


def test_an_owner_invitation_binds_an_owner(node):
    async def run():
        known = people.People.load(node.state)
        number, code = known.invite(people.OWNER, "", int(__import__("time").time()))
        known.save(node.state)
        store.save_cursor(node.state, 0)
        node.append(hello(1, OTHER, code), message(2, OTHER, "Bonjour, je suis propriétaire"))
        api, task = start(node)
        await until(lambda: len(node.host.injected) == 1)
        assert node.sent()[0] == {"to": OTHER, "text": 'b2-dialog/1 {"kind":"welcome","service":"Ouroboros 👑"}'}
        assert OTHER in people.People.load(node.state).owner_set()
        node.append(message(3, OWNER, "/proprietaires"), message(4, OWNER, "/invitations"))
        await until(lambda: len(node.sent()) == 3)
        assert OTHER in node.sent()[1]["text"] and f"n°{number}" in node.sent()[2]["text"]
        await stop(api, task)

    asyncio.run(run())


def test_without_a_manifest_the_owner_is_told_what_to_do(node):
    async def run():
        store.save_cursor(node.state, 0)
        node.append(message(1, OWNER, "/inviter Bob"), message(2, OWNER, "/aide"), message(3, OWNER, "/status"))
        api, task = start(node)
        await until(lambda: len(node.sent()) == 2 and len(node.host.injected) == 1)
        assert "tools/invite.py" in node.sent()[0]["text"] and "/joindre" in node.sent()[1]["text"]
        assert node.host.injected[0]["text"] == "/status"  # Ouroboros's own commands go on
        await stop(api, task)

    asyncio.run(run())


def test_the_owner_joins_lists_and_leaves_channels(node):
    async def run():
        store.save_cursor(node.state, 0)
        node.append(message(1, OWNER, "/joindre #Club secret"), message(2, OWNER, "/groupes"))
        api, task = start(node)
        await until(lambda: len(node.sent()) == 2)
        assert node.joins()[0] == {"join": "#club"}
        assert people.People.load(node.state).group_set() == frozenset({"#club"})
        assert "#club" in node.sent()[1]["text"]
        node.append(message(3, OWNER, "/quitter #club"))
        await until(lambda: len(node.sent()) == 3)
        assert node.joins()[-1] == {"leave": "#club"} and not people.People.load(node.state).groups
        await stop(api, task)

    asyncio.run(run())


def test_an_owner_group_order_answers_in_private_and_posts_only_when_marked(node):
    async def run():
        bind(node.state, groups=["srv:5e7f00aa11bb22cc"])
        store.save_cursor(node.state, 0)
        node.append(
            message(1, OWNER, "/groupe Famille Résume la semaine."),
            message(2, OWNER, "/groupe Famille#annonces Présente-toi."),
        )
        api, task = start(node)
        # Two channels and none named: the owner is asked which one; nothing reaches Ouroboros.
        await until(lambda: len(node.sent()) == 1 and len(node.host.injected) == 1)
        assert "#general" in node.sent()[0]["text"] and "#annonces" in node.sent()[0]["text"]
        order = node.host.injected[0]
        assert order["chat_id"] and "Présente-toi." in order["text"] and "srv:5e7f00aa11bb22cc/c2" in order["text"]
        handler = api.subscribers["chat.outbound"]
        route = {"kind": "b2", "conversation_id": OWNER}
        # An answer without the mark stays private.
        await handler({"text": "Je vais me présenter.", "transport": route})
        assert node.sent()[-1] == {"to": OWNER, "text": "Je vais me présenter."}
        # The marked answer is posted, and the owner gets the message id and the text.
        await handler({"text": "[public] Bonjour, je suis r_ouroboros.", "transport": route})
        await until(lambda: len(node.sent()) == 4)
        assert node.sent()[2] == {"channel": "srv:5e7f00aa11bb22cc/c2", "text": "Bonjour, je suis r_ouroboros."}
        assert node.sent()[3]["to"] == OWNER and "sent" in node.sent()[3]["text"] and "Famille#annonces" in node.sent()[3]["text"]
        # The order is answered: a later mark posts nothing.
        await handler({"text": "[public] encore", "transport": route})
        assert node.sent()[-1] == {"to": OWNER, "text": "encore"}
        await stop(api, task)

    asyncio.run(run())


def test_an_order_for_a_public_channel_joins_it_first(node):
    async def run():
        store.save_cursor(node.state, 0)
        node.append(message(1, OWNER, "/groupe #Club Dis bonjour."), message(2, OWNER, "/groupe Inconnu fais ceci"))
        api, task = start(node)
        await until(lambda: len(node.host.injected) == 1 and any("Inconnu" in s.get("text", "") for s in node.sent()))
        assert node.joins()[0] == {"join": "#club"}
        assert "#club" in node.host.injected[0]["text"] and "Dis bonjour." in node.host.injected[0]["text"]
        # A new message of the owner: the order no longer waits, the mark is only dropped.
        node.append(message(3, OWNER, "autre chose"))
        await until(lambda: len(node.host.injected) == 2)
        await api.subscribers["chat.outbound"]({"text": "[public] salut", "transport": {"kind": "b2", "conversation_id": OWNER}})
        assert node.sent()[-1] == {"to": OWNER, "text": "salut"}
        assert not [s for s in node.sent() if s.get("channel")]
        await stop(api, task)

    asyncio.run(run())


def test_an_order_for_a_mistyped_group_suggests_the_known_one(node):
    async def run():
        bind(node.state, groups=["geo:u0", "#club", "srv:5e7f00aa11bb22cc"])
        store.save_cursor(node.state, 0)
        node.append(
            message(1, OWNER, "/groupe #geo:uo Reste silencieux."),
            message(2, OWNER, "/groupe #clbu Dis bonjour."),
            message(3, OWNER, "/groupe Famile#annonces Présente-toi."),
            message(4, OWNER, "/quitter geo:uo"),
        )
        api, task = start(node)
        await until(lambda: len(node.sent()) == 4)
        texts = [s["text"] for s in node.sent()]
        assert texts[0].endswith("/groupe geo:u0 Reste silencieux.")
        assert "/groupe #club Dis bonjour." in texts[1] and "/joindre #clbu" in texts[1]
        assert texts[2].endswith("/groupe Famille#annonces Présente-toi.")
        assert texts[3].endswith("/quitter geo:u0")
        # Nothing reached Ouroboros and nothing was joined.
        assert not node.host.injected and not node.joins()
        await stop(api, task)

    asyncio.run(run())


def test_owners_are_told_once_when_the_place_is_not_open(node):
    async def run():
        bind(node.state, [FRIEND])
        node.host.turn_status[:] = [409, 409]
        store.save_cursor(node.state, 0)
        node.append(message(1, FRIEND, "bonjour"), message(2, FRIEND, "encore"))
        api, task = start(node)
        await until(lambda: store.load_cursor(node.state) == 2)
        told = [s for s in node.sent() if s.get("to") == OWNER]
        assert len(told) == 1 and "Places" in told[0]["text"]
        await stop(api, task)

    asyncio.run(run())


def test_groups_are_named_as_the_owner_writes_them(node):
    async def run():
        bind(node.state, groups=["srv:5e7f00aa11bb22cc", "#club"])
        store.save_cursor(node.state, 0)
        node.append(message(1, OWNER, "/groupes"))
        api, task = start(node)
        await until(lambda: len(node.sent()) == 1)
        text = node.sent()[0]["text"]
        assert text.splitlines()[1:] == ["Famille#general", "Famille#annonces", "#club"]
        await stop(api, task)

    asyncio.run(run())


@pytest.mark.parametrize("refusal_fails", [False, True])
def test_the_logs_never_name_the_sender_of_a_refused_message(node, monkeypatch, refusal_fails):
    if refusal_fails:
        monkeypatch.setenv("FAKE_B2_REFUSE_FAILS", "1")

    async def run():
        store.save_cursor(node.state, 0)
        node.append(message(1, OTHER, "inconnu"))
        api, task = start(node)
        await until(lambda: store.load_cursor(node.state) == 1)
        assert node.refused() == [OTHER]
        expected = "did not refuse someone not invited" if refusal_fails else "refused someone not invited"
        assert sum(expected in m for _, m in api.logs) == 1
        # No part of the fingerprint, even short, nor the nickname, nor the text.
        assert not any(OTHER[:4] in m or "william" in m or "inconnu" in m for _, m in api.logs)
        await stop(api, task)

    asyncio.run(run())


def test_a_private_message_from_a_location_channel_is_ignored_not_refused(node):
    """b2_refuse works only on a b2 private session: a geo:<hash>/<key> author is left unanswered."""

    async def run():
        store.save_cursor(node.state, 0)
        node.append(message(1, "geo:u0abc/" + "ab" * 32, "coucou"))
        api, task = start(node)
        await until(lambda: store.load_cursor(node.state) == 1)
        assert node.refused() == [] and node.host.turns == [] and node.host.injected == []
        assert sum("location channel" in m for _, m in api.logs) == 1
        assert not any("refused someone" in m or "coucou" in m for _, m in api.logs)
        await stop(api, task)

    asyncio.run(run())


def test_the_final_answer_of_a_turn_is_posted_in_its_conversation(node):
    """No door is declared: the turn's selected output is the place's speech, posted once."""

    async def run():
        bind(node.state, [FRIEND], ["#club"])
        store.save_cursor(node.state, 0)
        node.host.turn_answers = [
            {"ok": True, "status": "completed", "outcome": "message", "text": "Bonjour !", "output_ref": "o1", "turn_ref": "t1"},
            {"ok": True, "status": "completed", "outcome": "silent", "text": "", "turn_ref": "t2"},
        ]
        node.append(message(1, "#club", "@Ouroboros salut", kind="channel"), message(2, FRIEND, "rien"))
        api, task = start(node)
        await until(lambda: store.load_cursor(node.state) == 2)
        await until(lambda: node.sent() == [{"channel": "#club", "text": "Bonjour !"}])
        await asyncio.sleep(0.3)
        assert node.sent() == [{"channel": "#club", "text": "Bonjour !"}]
        assert not any("Bonjour" in m or "salut" in m for _, m in api.logs)
        await stop(api, task)

    asyncio.run(run())


def test_a_running_turn_is_followed_and_each_output_posted_once(node):
    async def run():
        bind(node.state, [FRIEND])
        store.save_cursor(node.state, 0)
        node.host.turn_answers = [
            {
                "ok": True,
                "status": "continuing",
                "outcome": "deferred",
                "text": "",
                "output_ref": "",
                "turn_ref": "t1",
                "continuation_ref": "t1",
                "continuation_version": 2,
            }
        ]
        first = {"output_ref": "o1", "outcome": "message", "text": "Je regarde."}
        node.host.works["t1"] = [
            (202, {"status": "pending", "outputs": []}),
            (202, {"status": "pending", "outputs": [first]}),
            (
                200,
                {
                    "status": "completed",
                    "outcome": "message",
                    "text": "**[public] Voilà.**",
                    "output_ref": "o2",
                    "outputs": [first],
                    "child_work_ref": "",
                },
            ),
        ]
        node.append(message(1, FRIEND, "une question"))
        api, task = start(node)
        await until(lambda: len(node.sent()) == 2)
        assert node.sent() == [{"to": FRIEND, "text": "Je regarde."}, {"to": FRIEND, "text": "**Voilà.**"}]
        polls = len(node.host.polled)
        await asyncio.sleep(0.4)
        assert len(node.host.polled) == polls and len(node.sent()) == 2  # a terminal is not polled again
        await stop(api, task)

    asyncio.run(run())


def test_a_child_work_is_followed_too(node):
    async def run():
        bind(node.state, [FRIEND])
        store.save_cursor(node.state, 0)
        node.host.turn_answers = [
            {"ok": True, "status": "completed", "outcome": "deferred", "text": "", "turn_ref": "t1", "work_ref": "w1"}
        ]
        node.host.works["w1"] = [(200, {"status": "completed", "outcome": "message", "text": "Fini.", "output_ref": "o9"})]
        node.append(message(1, FRIEND, "longue tâche"))
        api, task = start(node)
        await until(lambda: node.sent() == [{"to": FRIEND, "text": "Fini."}])
        await stop(api, task)

    asyncio.run(run())
