# SPDX-FileCopyrightText: 2026 William VITAL, FR (wvmscs)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The bridge's rules, without input or output: which b2 event goes to Ouroboros, which
Ouroboros row goes back to b2, and in which form. Everything here is pure and tested
without a node or a host."""

from __future__ import annotations

import json
import re
from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

# The kind of transport this bridge stamps on what it injects. The host binds a chat's
# replies to it, so the answer comes back here with the same kind.
TRANSPORT_KIND = "b2"
# Longest private message sent in one piece (b2 accepts more; long pieces read badly on a phone).
MAX_PIECE = 2000
# A fingerprint of a b2 node: 64 hexadecimal characters.
_FINGERPRINT = re.compile(r"^[0-9a-f]{64}$")
# Start of a dialogue line between b2 apps and services (`b2-dialog/1 {json}`): an
# invitation's hello, a ping. Never given to Ouroboros as words of the owner.
DIALOG_PREFIX = "b2-dialog/1"
# Host rows that only make sense inside the web interface.
_ROUTING_ACK = "routing_ack"


def normalise_fingerprint(value: Any) -> str:
    """The fingerprint in lower case without spaces, or "" when it is not one."""
    text = re.sub(r"\s+", "", str(value or "")).lower()
    return text if _FINGERPRINT.match(text) else ""


def conversation_number(fingerprint: str) -> int:
    """The chat id and user id the host gets for a b2 correspondent: a positive integer,
    always the same for the same fingerprint, far above the small ids the host gives itself
    (1 for the window, 1000 and up for projects)."""
    return 10**15 + int(fingerprint[:12], 16)


@dataclass(frozen=True)
class OwnerMessage:
    """A private message of the owner, read from a b2 `message` event."""

    fingerprint: str
    nickname: str
    text: str
    msg_id: str
    seq: int
    written_ms: int | None = None


@dataclass(frozen=True)
class OwnerFile:
    """A file the owner sent in private, read from a b2 `file` event."""

    fingerprint: str
    nickname: str
    file_id: str
    name: str
    mime: str
    seq: int


def event_seq(event: dict[str, Any]) -> int | None:
    seq = event.get("seq")
    return seq if isinstance(seq, int) and not isinstance(seq, bool) else None


def is_events_lost(event: dict[str, Any]) -> bool:
    return event.get("event") == "events_lost"


def _private_peer(event: dict[str, Any]) -> str:
    conversation = event.get("conversation")
    if not isinstance(conversation, dict) or conversation.get("type") != "private":
        return ""
    return normalise_fingerprint(conversation.get("id"))


def parse_owners(text: str) -> frozenset[str]:
    """The fingerprints of a list written by hand (spaces, commas or lines between them).
    Raises ValueError naming the first word that is not a fingerprint."""
    owners = set()
    for word in re.split(r"[\s,;]+", str(text or "").strip()):
        if not word:
            continue
        fingerprint = normalise_fingerprint(word)
        if not fingerprint:
            raise ValueError(word[:16])
        owners.add(fingerprint)
    return frozenset(owners)


def owner_message(event: dict[str, Any], owners: Collection[str]) -> OwnerMessage | None:
    """The event as a private message from one of the `owners`; None for any other event."""
    if event.get("event") != "message" or event.get("outgoing") is True:
        return None
    owner = _private_peer(event)
    if not owner or owner not in owners:
        return None
    text = str(event.get("text") or "").strip()
    if not text or event.get("retracted") is True:
        return None
    return OwnerMessage(
        fingerprint=owner,
        nickname=str(event.get("from_nick") or ""),
        text=text,
        msg_id=str(event.get("msg_id") or ""),
        seq=event_seq(event) or 0,
        written_ms=event.get("timestamp_ms") if isinstance(event.get("timestamp_ms"), int) else None,
    )


def owner_file(event: dict[str, Any], owners: Collection[str]) -> OwnerFile | None:
    """The event as a file from one of the `owners` in private; None for any other event."""
    if event.get("event") != "file" or event.get("outgoing") is True:
        return None
    owner = _private_peer(event)
    if not owner or owner not in owners:
        return None
    file_id = str(event.get("id") or "")
    if not file_id:
        return None
    return OwnerFile(
        fingerprint=owner,
        nickname=str(event.get("from_nick") or ""),
        file_id=file_id,
        name=str(event.get("name") or ""),
        mime=str(event.get("mime") or event.get("type") or ""),
        seq=event_seq(event) or 0,
    )


def owner_server_invitation(event: dict[str, Any], owners: Collection[str]) -> tuple[str, str] | None:
    """(server, link) of a server invitation one of the `owners` sent the node; None otherwise.
    b2 proves the sender (`from`); an invitation from anyone else is never followed."""
    if event.get("event") != "server_invitation":
        return None
    if normalise_fingerprint(event.get("from")) not in owners:
        return None
    server, link = str(event.get("server") or "").strip(), str(event.get("link") or "").strip()
    if not server or not link or any(c.isspace() for c in server + link):
        return None
    return server, link


def dialog(text: str) -> dict | None:
    """The JSON of a dialogue line, or None when `text` is not one."""
    body = text.strip()
    if not body.startswith(DIALOG_PREFIX):
        return None
    try:
        value = json.loads(body[len(DIALOG_PREFIX) :].strip())
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def dialog_answer(value: dict, service: str, now_ms: int, written_ms: int | None) -> str:
    """The answer to a dialogue line of the owner's app: `welcome` to a `hello` (the
    invitation was opened; the owner is the fingerprint of the settings, so the code is not
    needed), `pong` to a `ping`; "" for anything else."""
    kind = value.get("kind")
    if kind == "hello":
        body = {"kind": "welcome", "service": service}
    elif kind == "ping":
        body = {
            "kind": "pong",
            "run": value.get("run"),
            "seq": value.get("seq"),
            "sent_ms": value.get("sent_ms"),
            "written_ms": written_ms,
            "read_ms": now_ms,
            "replied_ms": now_ms,
        }
    else:
        return ""
    return f"{DIALOG_PREFIX} {json.dumps(body, ensure_ascii=False, separators=(',', ':'))}"


def is_private_from_other(event: dict[str, Any], owners: Collection[str]) -> bool:
    """A private message or file from someone else than the owner: counted, never read."""
    if event.get("event") not in ("message", "file") or event.get("outgoing") is True:
        return False
    conversation = event.get("conversation")
    if not isinstance(conversation, dict) or conversation.get("type") != "private":
        return False
    return _private_peer(event) not in owners


def sender_label(nickname: str) -> str:
    return f"b2 ({nickname})" if nickname else "b2"


def transport(fingerprint: str, nickname: str) -> dict[str, Any]:
    return {"kind": TRANSPORT_KIND, "conversation_id": fingerprint, "sender_label": sender_label(nickname)}


def inject_payload(message: OwnerMessage) -> dict[str, Any]:
    """The body of `POST /chat/inject` for one owner message. The message id makes a
    second delivery of the same message join the first one in the host."""
    number = conversation_number(message.fingerprint)
    payload: dict[str, Any] = {
        "text": message.text,
        "chat_id": number,
        "user_id": number,
        "source": TRANSPORT_KIND,
        "sender_label": sender_label(message.nickname),
        "transport": transport(message.fingerprint, message.nickname),
    }
    if message.msg_id and not message.text.lower().startswith("/panic"):
        payload["client_message_id"] = f"b2:{message.msg_id}"[:128]
    return payload


def inject_image_payload(file: OwnerFile, mime: str, data_base64: str) -> dict[str, Any]:
    """The body of `POST /chat/inject` for a photo of the owner."""
    number = conversation_number(file.fingerprint)
    return {
        "text": "",
        "chat_id": number,
        "user_id": number,
        "source": TRANSPORT_KIND,
        "sender_label": sender_label(file.nickname),
        "transport": transport(file.fingerprint, file.nickname),
        "image_base64": data_base64,
        "image_mime": mime,
        "image_caption": file.name,
        "client_message_id": f"b2:file:{file.file_id}"[:128],
    }


def _child_final_report(event: dict[str, Any]) -> bool:
    """A helper's own final report to its parent: the parent's answer speaks for it."""
    if str(event.get("delegation_role") or "").strip().lower() != "subagent":
        return False
    return not (event.get("is_progress") or event.get("card_row") or event.get("subagent_event") or event.get("system_type"))


def outbound_target(event: dict[str, Any], owners: Collection[str]) -> str:
    """The fingerprint a host row goes to, or "" when it stays in the host.

    Only rows of a conversation this bridge opened, with the owner, leave. Progress notes,
    helper cards and web-only receipts stay in the host, as with the Telegram bridge."""
    route = event.get("transport")
    if not isinstance(route, dict) or route.get("kind") != TRANSPORT_KIND:
        return ""
    owner = normalise_fingerprint(route.get("conversation_id"))
    if not owner or owner not in owners:
        return ""
    if event.get("is_progress") or event.get("subagent_event"):
        return ""
    if event.get("card_row") and event.get("delegation_role") != "subagent":
        return ""
    if event.get("annotation_type") == _ROUTING_ACK or event.get("routing_notice_carrier") == _ROUTING_ACK:
        return ""
    if _child_final_report(event):
        return ""
    return owner


def outbound_text(event: dict[str, Any]) -> str:
    """The words of a host row: its notice line when the host assembled one, else its text."""
    notice = event.get("notice")
    line = notice.get("line") if isinstance(notice, dict) else None
    text = line if isinstance(line, str) and line.strip() else str(event.get("text") or "")
    return text.strip()


def pieces(text: str, limit: int = MAX_PIECE) -> list[str]:
    """`text` cut in pieces of at most `limit` characters, at a line break when one is near."""
    out: list[str] = []
    rest = text
    while len(rest) > limit:
        cut = rest.rfind("\n", limit // 2, limit)
        cut = cut + 1 if cut > 0 else limit
        out.append(rest[:cut].rstrip())
        rest = rest[cut:]
    if rest or not out:
        out.append(rest)
    return [piece for piece in out if piece] or [""]
