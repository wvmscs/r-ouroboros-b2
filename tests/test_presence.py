# SPDX-FileCopyrightText: 2026 William VITAL, FR (wvmscs)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Which b2 events become events of the b2 place, and in which form."""

import pytest
from b2_bridge.lib import bridge, presence

OWNER = "ab" * 32
FRIEND = "fe" * 32
NODE = presence.Node(fingerprint="12" * 32, identity_key="34" * 32, nickname="Ouroboros")
ADMISSION = presence.Admission(correspondents=frozenset({FRIEND}), groups=frozenset({"#club", "srv:s1"}))


def event(conversation_id, text="bonjour", kind="channel", **extra):
    return {
        "event": "message",
        "seq": 7,
        "msg_id": "m7",
        "conversation": {"type": kind, "id": conversation_id},
        "from_peer": "0099",
        "from_nick": "alice",
        "text": text,
        "timestamp_ms": 1_700_000_000_000,
        **extra,
    }


def place(item):
    return presence.place_event(item, NODE, {OWNER}, ADMISSION)


def test_only_listed_conversations_are_admitted():
    assert place(event(FRIEND, kind="private"))["conversation"]["type"] == "direct"
    assert place(event("ef" * 32, kind="private")) is None
    assert place(event(OWNER, kind="private")) is None  # the owner's chat, never the place
    assert place(event("#CLUB"))["conversation_id"] == "#club"
    assert place(event("srv:s1/any"))["conversation_id"] == "srv:s1/any"  # a whole server
    assert place(event("srv:s2/any")) is None
    assert place(event("#autre")) is None


@pytest.mark.parametrize(
    "extra",
    [{"outgoing": True}, {"retracted": True}, {"hidden": True}, {"folded": 3}, {"text": " "}, {"text": "b2-dialog/1 {}"}],
)
def test_own_hidden_and_empty_messages_are_skipped(extra):
    assert place(event("#club", **extra)) is None


def test_the_event_names_the_author_and_the_facts():
    verified = place(event("srv:s1/c", text="hello", from_key="56" * 32, verified=True, mentions=["34" * 32]))
    assert verified["actor"]["platform_actor_id"] == "56" * 32 and verified["actor"]["authenticated"]
    assert verified["facts"] == ["any_message", "mention"]
    assert verified["message"]["mentions"][0]["is_self"]
    assert verified["source_event_id"] == "b2:srv:s1/c:m7"
    assert verified["conversation_key"] == f"b2:{NODE.fingerprint}:srv:s1/c"
    by_name = place(event("#club", text="@ouroboros tu es là ?"))
    assert by_name["facts"] == ["any_message", "mention"] and not by_name["actor"]["authenticated"]
    contact = place(event("#club", from_contact="78" * 32, from_key="56" * 32))
    assert contact["actor"]["platform_actor_id"] == "78" * 32


def test_send_arguments_choose_private_or_channel():
    assert presence.send_arguments(FRIEND, "x") == ("b2_private", {"to": FRIEND, "text": "x"})
    assert presence.send_arguments("srv:s1/c", "x") == ("b2_send", {"channel": "srv:s1/c", "text": "x"})
    with pytest.raises(ValueError):
        presence.send_arguments("nowhere", "x")


def test_only_the_owners_server_invitations_are_followed():
    item = {"event": "server_invitation", "from": OWNER.upper(), "server": "s9", "link": "b2://x"}
    assert bridge.owner_server_invitation(item, {OWNER}) == ("s9", "b2://x")
    assert bridge.owner_server_invitation({**item, "from": FRIEND}, {OWNER}) is None
    assert bridge.owner_server_invitation({**item, "link": ""}, {OWNER}) is None


def test_node_of_takes_the_short_fingerprint_b2_status_gives():
    # b2_status writes the node's fingerprint as 32 hex digits in groups of four.
    node = presence.node_of({"fingerprint": "ABCD EF01 2345 6789 ABCD EF01 2345 6789", "nickname": "Ouroboros"})
    assert node is not None and node.fingerprint == "abcdef0123456789" * 2
    assert presence.node_of({"fingerprint": "12" * 32}).fingerprint == "12" * 32
    assert presence.node_of({"fingerprint": "not one"}) is None


def test_a_command_from_a_correspondent_or_a_group_never_reaches_the_place():
    for text in ("/aide", "  /joindre #club", "@Ouroboros /groupes", "@a @b /inviter x"):
        assert presence.is_command(text), text
    for text in ("salut /aide", "a/b", "// commentaire", "@Ouroboros bonjour", "https://x/y"):
        assert not presence.is_command(text), text
    assert place(event("#CLUB", text="@Ouroboros /aide")) is None
    assert place(event(FRIEND, text="/joindre #club", kind="private")) is None
    assert place(event("#CLUB", text="@Ouroboros bonjour")) is not None


def test_a_command_after_the_node_s_nickname_with_spaces_is_dropped():
    assert presence.is_command("@Mon Robot /aide", "Mon Robot")
    assert presence.is_command("@mon robot#5f6d /aide", "Mon Robot")
    assert not presence.is_command("@Mon Robot bonjour", "Mon Robot")


def test_the_name_of_a_mention_ends_as_b2_writes_it():
    # NodusRetis writes `nickname#abcd`: "#" and four hexadecimal digits (source: presence._NAME_SUFFIX).
    assert presence.is_command("@Mon Robot#0a9f /aide", "Mon Robot")
    # Any number of digits is taken off.
    assert presence.is_command("@Mon Robot#0a9f1 /aide", "Mon Robot")
    assert not presence.is_command("@Mon Robot#wxyz /aide", "Mon Robot")


def test_a_command_after_another_name_with_spaces_is_passed_on():
    # As the README says: only names of one word, or the node's own name in first place, are ignored.
    assert presence.is_command("@Mon Robot @ana#0a9f /aide", "Mon Robot")
    assert not presence.is_command("@ana @Mon Robot /aide", "Mon Robot")
    assert not presence.is_command("@Autre Robot /aide", "Mon Robot")
    assert not presence.is_command("@Autre Robot#0a9f /aide", "Mon Robot")
    assert place(event("#CLUB", text="@Autre Robot /aide")) is not None
