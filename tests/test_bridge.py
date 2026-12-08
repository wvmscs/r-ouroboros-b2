# SPDX-FileCopyrightText: 2026 William VITAL, FR (wvmscs)
# SPDX-License-Identifier: GPL-3.0-or-later
from b2_bridge.lib import bridge

OWNER = "ab" * 32
OTHER = "cd" * 32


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
    message = bridge.owner_message(private(OWNER.upper()), OWNER)
    assert message is not None and message.text == "bonjour" and message.nickname == "william"
    assert bridge.owner_message(private(OTHER), OWNER) is None
    assert bridge.owner_message(private(OWNER, outgoing=True), OWNER) is None
    assert bridge.owner_message(private(OWNER, text="  "), OWNER) is None
    assert bridge.owner_message(private(OWNER), "") is None
    channel = {**private(OWNER), "conversation": {"type": "channel", "id": "#general"}}
    assert bridge.owner_message(channel, OWNER) is None
    assert bridge.is_private_from_other(private(OTHER), OWNER)
    assert not bridge.is_private_from_other(private(OWNER), OWNER)
    assert not bridge.is_private_from_other(channel, OWNER)


def test_the_inject_payload_names_the_message_and_the_transport():
    payload = bridge.inject_payload(bridge.owner_message(private(OWNER), OWNER))
    assert payload["text"] == "bonjour"
    assert payload["chat_id"] == payload["user_id"] == bridge.conversation_number(OWNER) > 10**15
    assert payload["transport"] == {"kind": "b2", "conversation_id": OWNER, "sender_label": "b2 (william)"}
    assert payload["client_message_id"] == "b2:m1"
    panic = bridge.inject_payload(bridge.owner_message(private(OWNER, text="/panic"), OWNER))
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
    file = bridge.owner_file(event, OWNER)
    assert file is not None and file.file_id == "f1"
    payload = bridge.inject_image_payload(file, "image/jpeg", "AAAA")
    assert payload["image_base64"] == "AAAA" and payload["client_message_id"] == "b2:file:f1"
    assert bridge.owner_file({**event, "conversation": {"type": "private", "id": OTHER}}, OWNER) is None


def answer(**fields):
    return {"text": "réponse", "transport": {"kind": "b2", "conversation_id": OWNER}, **fields}


def test_only_answers_of_the_owners_b2_conversation_go_out():
    assert bridge.outbound_target(answer(), OWNER) == OWNER
    assert bridge.outbound_target(answer(transport={"kind": "telegram", "conversation_id": "1"}), OWNER) == ""
    assert bridge.outbound_target(answer(transport={"kind": "b2", "conversation_id": OTHER}), OWNER) == ""
    assert bridge.outbound_target({"text": "web"}, OWNER) == ""
    assert bridge.outbound_target(answer(is_progress=True), OWNER) == ""
    assert bridge.outbound_target(answer(subagent_event="running"), OWNER) == ""
    assert bridge.outbound_target(answer(card_row=True), OWNER) == ""
    assert bridge.outbound_target(answer(annotation_type="routing_ack"), OWNER) == ""
    assert bridge.outbound_target(answer(delegation_role="subagent"), OWNER) == ""
    assert bridge.outbound_target(answer(delegation_role="subagent", system_type="proactive_message"), OWNER) == OWNER
    assert bridge.outbound_target(answer(), "") == ""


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
