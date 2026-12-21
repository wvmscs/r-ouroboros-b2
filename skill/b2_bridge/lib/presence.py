# SPDX-FileCopyrightText: 2026 William VITAL, FR (wvmscs)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Groups and correspondents: b2 events as Ouroboros "Presence" events of the b2 place.

The owner's own private messages never go this way (they enter the owner's chat, see
`bridge`). Everything here is pure: the plugin does the input and output."""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from .bridge import is_events_lost, normalise_fingerprint  # noqa: F401  (re-exported for the plugin)

PROVIDER = "b2"
# A b2 identity key, a server channel and a plain channel, as b2 mcp writes them.
_KEY = re.compile(r"^[0-9a-f]{64}$")
# The node's own fingerprint in `b2_status` is the short form b2 shows to people: 32 hex
# digits in groups of four ("ABCD EF01 ..."). The full 64-digit form is taken too.
_NODE_ID = re.compile(r"^[0-9a-f]{32}(?:[0-9a-f]{32})?$")


def node_id(value: Any) -> str:
    """The node's fingerprint in lower case, without spaces or colons; "" when it is not one."""
    text = re.sub(r"[\s:]+", "", str(value or "")).lower()
    return text if _NODE_ID.match(text) else ""


@dataclass(frozen=True)
class Node:
    """The b2 node the bridge speaks for (from `b2_status`)."""

    fingerprint: str
    identity_key: str
    nickname: str


def node_of(status: Any) -> Node | None:
    if not isinstance(status, dict):
        return None
    fingerprint = node_id(status.get("fingerprint"))
    if not fingerprint:
        return None
    return Node(
        fingerprint=fingerprint,
        identity_key=str(status.get("identity_key") or "").lower(),
        nickname=str(status.get("nickname") or ""),
    )


@dataclass(frozen=True)
class Admission:
    """Who may reach Ouroboros through the place, besides the owners: the correspondents
    bound by invitation and the groups the owners brought the node into. A group is a
    conversation id (`srv:<server>/<channel>`, `#name`, `geo:<hash>`) or a whole server
    (`srv:<server>`). Inside, the owner still sets each conversation in Circles."""

    correspondents: frozenset[str] = frozenset()
    groups: frozenset[str] = frozenset()

    def admits(self, conversation_type: str, conversation_id: str) -> bool:
        if conversation_type == "private":
            return conversation_id in self.correspondents
        if conversation_id in self.groups:
            return True
        server = conversation_id.split("/", 1)[0] if conversation_id.startswith("srv:") else ""
        return bool(server) and server in self.groups


def _iso(timestamp_ms: Any) -> str | None:
    if not isinstance(timestamp_ms, int) or isinstance(timestamp_ms, bool) or timestamp_ms <= 0:
        return None
    return datetime.fromtimestamp(timestamp_ms / 1000, tz=timezone.utc).isoformat()


def conversation_of(event: dict[str, Any]) -> tuple[str, str]:
    """(`private` or `channel`, the conversation's id); ("", "") when the event has none."""
    conversation = event.get("conversation")
    if not isinstance(conversation, dict):
        return "", ""
    kind = str(conversation.get("type") or "")
    raw = str(conversation.get("id") or "")
    if kind == "private":
        return kind, normalise_fingerprint(raw)
    if kind == "channel" and raw:
        return kind, raw.lower() if raw.startswith("#") else raw
    return "", ""


def _author(event: dict[str, Any], kind: str, conversation_id: str) -> str:
    """The author's stable id: the fingerprint in private; in a group the B2 contact's
    fingerprint when the node verified it, else the permanent identity key, else the PeerId."""
    if kind == "private":
        return conversation_id
    for field in ("from_contact", "from_key"):
        value = str(event.get(field) or "").lower()
        if _KEY.match(value):
            return value
    return str(event.get("from_peer") or "")


# The end of a name in a b2 mention, `@name#5f6d`: `#` and hexadecimal digits, which tell
# apart two people with one nickname. Source: NodusRetis 0.33 (2026-12-21), `bitchat_name`
# and `has_suffix` in crates/b2-app-node/src/view.rs, inserted after "@" by `insert` in
# apps/b2-app/src/mention.rs. b2 writes four digits; any number is taken off here.
# No test can see b2 change this form: read the source again at each new version of b2.
_NAME_SUFFIX = r"#[0-9a-f]+"
# A leading `/word`, after any leading one-word @mentions: a command, never for a correspondent or a group.
_COMMAND = re.compile(r"^(?:@\S+\s+)*/[^\s/]")


def is_command(text: str, nickname: str = "") -> bool:
    """True for words that start with a `/` command (mentions before it ignored). As in
    ouroboros-rs, only an owner gives commands, in private: from anyone else they are dropped.
    `nickname` is the node's own, read from `b2_status`: b2 lets it hold spaces, so its
    mention is taken off whole when it comes first. After any other name with spaces (or the
    node's, further on), the words are not a command here."""
    words = str(text or "").strip()
    if nickname:
        words = re.sub(rf"^@{re.escape(nickname)}(?:{_NAME_SUFFIX})?\s+", "", words, count=1, flags=re.IGNORECASE)
    return bool(_COMMAND.match(words))


def place_event(event: dict[str, Any], node: Node, owners: Collection[str], admission: Admission) -> dict[str, Any] | None:
    """The Presence event for a b2 `message` event, or None when it does not go to the place:
    not a message, sent by this node, the owner's private message (owner chat), empty,
    a `/` command, retracted, folded by the flood protection, or not admitted."""
    if event.get("event") != "message" or event.get("outgoing") is True:
        return None
    if event.get("retracted") is True or event.get("hidden") is True or event.get("folded"):
        return None
    kind, conversation_id = conversation_of(event)
    if not kind or not conversation_id:
        return None
    if kind == "private" and conversation_id in owners:
        return None  # the owner's chat, never a place
    if not admission.admits(kind, conversation_id):
        return None
    text = str(event.get("text") or "").strip()
    if not text or text.startswith("b2-dialog/1") or is_command(text, node.nickname):
        return None
    author = _author(event, kind, conversation_id)
    nickname = str(event.get("from_nick") or "")
    msg_id = str(event.get("msg_id") or "")
    mentions = [str(m).lower() for m in event.get("mentions") or [] if isinstance(m, str)]
    facts = ["any_message"]
    if kind == "private":
        facts.append("direct_message")
    elif (node.identity_key and node.identity_key in mentions) or (
        node.nickname and re.search(rf"@{re.escape(node.nickname)}\b", text, re.IGNORECASE)
    ):
        facts.append("mention")
    message: dict[str, Any] = {"message_id": msg_id}
    sent_at = _iso(event.get("timestamp_ms"))
    if sent_at:
        message["sent_at"] = sent_at
    if mentions:
        message["mentions"] = [{"id": m, "name": None, "is_self": m == node.identity_key} for m in mentions]
    if event.get("reply_to"):
        message["reply_to_message_id"] = str(event["reply_to"])
    source = msg_id or f"seq{event.get('seq')}"
    return {
        "source_event_id": f"b2:{conversation_id}:{source}",
        "provider": PROVIDER,
        "account_id": node.fingerprint,
        "conversation_id": conversation_id,
        "thread_id": "",
        "conversation_key": f"{PROVIDER}:{node.fingerprint}:{conversation_id}",
        "actor": {
            "platform": PROVIDER,
            "platform_actor_id": author,
            "display_name": nickname,
            "is_bot": False,
            # Only a verified author is named for sure; a nickname is chosen by its writer.
            "authenticated": bool(kind == "private" or event.get("verified") is True or event.get("from_contact")),
        },
        "conversation": {"platform": PROVIDER, "type": "direct" if kind == "private" else "group"},
        "message": message,
        "text": text,
        "facts": facts,
    }


def send_arguments(conversation_id: str, text: str) -> tuple[str, dict[str, Any]]:
    """The b2 tool and its arguments to write `text` in a conversation of the place."""
    target = str(conversation_id or "").strip()
    fingerprint = normalise_fingerprint(target)
    if fingerprint:
        return "b2_private", {"to": fingerprint, "text": text}
    if target.startswith(("srv:", "#", "geo:")):
        return "b2_send", {"channel": target, "text": text}
    raise ValueError("conversation_id must be a b2 fingerprint, srv:<server>/<channel>, #name or geo:<hash>")
