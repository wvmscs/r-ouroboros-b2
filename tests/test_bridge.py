# SPDX-FileCopyrightText: 2026 William VITAL, FR (wvmscs)
# SPDX-License-Identifier: GPL-3.0-or-later
from b2_bridge.lib import bridge

OWNER = "ab" * 32
OTHER = "cd" * 32
OWNERS = frozenset({OWNER, "ef" * 32})


def private(peer, text="bonjour", outgoing=False, seq=7):
    return {
        "event": "message",
        "seq": seq,
        "msg_id": "m1",
        "conversation": {"type": "private", "id": peer},
        "from_peer": "0011",
        "from_nick": "william",
        "text": text,
        "outgoing": outgoing,
    }


def test_fingerprints_are_normalised():
    assert bridge.normalise_fingerprint(" AB" * 32) == OWNER
    assert bridge.normalise_fingerprint("peer:0011") == ""
    assert bridge.normalise_fingerprint("ab" * 31) == ""


def test_only_the_owners_private_messages_go_in():
    message = bridge.owner_message(private(OWNER.upper()), OWNERS)
    assert message is not None and message.text == "bonjour" and message.nickname == "william"
    assert bridge.owner_message(private(OTHER), OWNERS) is None
    assert bridge.owner_message(private(OWNER, outgoing=True), OWNERS) is None
    assert bridge.owner_message(private(OWNER, text="  "), OWNERS) is None
    assert bridge.owner_message(private(OWNER), frozenset()) is None
    second = bridge.owner_message(private("ef" * 32), OWNERS)
    assert second is not None and second.fingerprint == "ef" * 32
    channel = {**private(OWNER), "conversation": {"type": "channel", "id": "#general"}}
    assert bridge.owner_message(channel, OWNERS) is None
    assert bridge.is_private_from_other(private(OTHER), OWNERS)
    assert not bridge.is_private_from_other(private(OWNER), OWNERS)
    assert not bridge.is_private_from_other(channel, OWNERS)


def test_the_inject_payload_names_the_message_and_the_transport():
    payload = bridge.inject_payload(bridge.owner_message(private(OWNER), OWNERS))
    assert payload["text"] == "bonjour"
    assert payload["chat_id"] == payload["user_id"] == bridge.conversation_number(OWNER) > 10**15
    assert payload["transport"] == {"kind": "b2", "conversation_id": OWNER, "sender_label": "b2 (william)"}
    assert payload["client_message_id"] == "b2:m1"
    panic = bridge.inject_payload(bridge.owner_message(private(OWNER, text="/panic"), OWNERS))
    assert "client_message_id" not in panic


def test_photos_of_the_owner_are_read():
    event = {
        "event": "file",
        "seq": 3,
        "id": "f1",
        "conversation": {"type": "private", "id": OWNER},
        "from_nick": "william",
        "name": "a.jpg",
        "mime": "image/jpeg",
    }
    file = bridge.owner_file(event, OWNERS)
    assert file is not None and file.file_id == "f1"
    payload = bridge.inject_image_payload(file, "image/jpeg", "AAAA")
    assert payload["image_base64"] == "AAAA" and payload["client_message_id"] == "b2:file:f1"
    assert bridge.owner_file({**event, "conversation": {"type": "private", "id": OTHER}}, OWNERS) is None


def answer(**fields):
    return {"text": "réponse", "transport": {"kind": "b2", "conversation_id": OWNER}, **fields}


def test_only_answers_of_the_owners_b2_conversation_go_out():
    assert bridge.outbound_target(answer(), OWNERS) == OWNER
    assert bridge.outbound_target(answer(transport={"kind": "telegram", "conversation_id": "1"}), OWNERS) == ""
    assert bridge.outbound_target(answer(transport={"kind": "b2", "conversation_id": OTHER}), OWNERS) == ""
    assert bridge.outbound_target({"text": "web"}, OWNERS) == ""
    assert bridge.outbound_target(answer(is_progress=True), OWNERS) == ""
    assert bridge.outbound_target(answer(subagent_event="running"), OWNERS) == ""
    assert bridge.outbound_target(answer(card_row=True), OWNERS) == ""
    assert bridge.outbound_target(answer(annotation_type="routing_ack"), OWNERS) == ""
    assert bridge.outbound_target(answer(delegation_role="subagent"), OWNERS) == ""
    assert bridge.outbound_target(answer(delegation_role="subagent", system_type="proactive_message"), OWNERS) == OWNER
    assert bridge.outbound_target(answer(), frozenset()) == ""


def test_the_notice_line_is_preferred():
    assert bridge.outbound_text(answer(notice={"line": "Arrêté."})) == "Arrêté."
    assert bridge.outbound_text(answer()) == "réponse"


def test_long_answers_are_cut_at_line_breaks():
    text = ("a" * 1500 + "\n") * 3
    parts = bridge.pieces(text)
    assert len(parts) == 3 and all(len(p) <= bridge.MAX_PIECE for p in parts)
    assert bridge.pieces("x" * 4500) == ["x" * 2000, "x" * 2000, "x" * 500]
    assert bridge.pieces("court") == ["court"]


def test_dialogue_lines_are_answered_never_injected():
    assert bridge.dialog("bonjour") is None
    hello = bridge.dialog('b2-dialog/1 {"kind":"hello","code":"X"}')
    assert hello == {"kind": "hello", "code": "X"}
    assert bridge.dialog_answer(hello, "r_ouroboros", 5, None) == 'b2-dialog/1 {"kind":"welcome","service":"r_ouroboros"}'
    ping = bridge.dialog('b2-dialog/1 {"kind":"ping","run":"r","seq":1,"sent_ms":2}')
    assert '"kind":"pong"' in bridge.dialog_answer(ping, "x", 9, 3)
    assert bridge.dialog_answer(bridge.dialog("b2-dialog/1 pas du json"), "x", 0, None) == ""


def test_owner_lists_are_read_and_checked():
    assert bridge.parse_owners(f"{OWNER.upper()},\n {OTHER}") == {OWNER, OTHER}
    assert bridge.parse_owners("  ") == frozenset()
    try:
        bridge.parse_owners(f"{OWNER} william")
    except ValueError as exc:
        assert str(exc) == "william"
    else:
        raise AssertionError("a word that is not a fingerprint must be refused")
