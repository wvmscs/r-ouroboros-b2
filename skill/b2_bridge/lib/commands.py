# SPDX-FileCopyrightText: 2026 William VITAL, FR (wvmscs)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The owners' commands to the bridge, as in ouroboros-rs (docs/B2.md, sections 6 and 7).
They are written in private to the node and run by the bridge, never by the model. Their
answers are in `texts/<language>.json`, read at each answer: change a word there, nothing
else. This module is pure: the plugin does the b2 calls."""

from __future__ import annotations

import json
import pathlib
import re
import shlex
import time
from typing import Any

from .bridge import normalise_fingerprint
from .people import CORRESPONDENT, OWNER, People

TEXTS_DIR = pathlib.Path(__file__).resolve().parent.parent / "texts"
# French names first, as in ouroboros-rs, with their English aliases. Other "/" commands
# (/status, /panic…) go to Ouroboros.
COMMANDS = {
    "proprietaire": "owner",
    "owner": "owner",
    "inviter": "invite",
    "invite": "invite",
    "invitations": "invitations",
    "revoquer": "revoke",
    "revoke": "revoke",
    "proprietaires": "owners",
    "owners": "owners",
    "correspondants": "correspondents",
    "correspondents": "correspondents",
    "retirer": "remove",
    "remove": "remove",
    "aide": "help",
    "joindre": "join",
    "join": "join",
    "groupes": "groups",
    "groups": "groups",
    "quitter": "leave",
    "leave": "leave",
    "groupe": "order",
    "group": "order",
}
# What the model starts its answer to an owner's group order with to post it in the channel
# (as ouroboros-rs): without it, the answer goes to the owner only, in private.
PUBLIC_MARK = "[public]"
SERVER_LINK = "nodusretis://server"
CHANNEL_LINK = "nodusretis://channel"


def reply_tool_description() -> str:
    """What the model reads about `b2_reply`: `texts/b2_reply.md`, read when the skill loads."""
    return (TEXTS_DIR / "b2_reply.md").read_text(encoding="utf-8").strip()


def texts(language: str) -> dict[str, str]:
    """The answers in `language` (fr or en), English for a missing key."""

    def read(name: str) -> dict[str, str]:
        try:
            value = json.loads((TEXTS_DIR / f"{name}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return value if isinstance(value, dict) else {}

    return {**read("en"), **read(language)}


def say(words: dict[str, str], key: str, **values: Any) -> str:
    try:
        return words.get(key, key).format(**values)
    except (KeyError, IndexError, ValueError):
        return words.get(key, key)


def parse(text: str) -> tuple[str, str] | None:
    """(command, the rest) when `text` is a command of the bridge; a server link alone is
    `/joindre <link>`. None for anything else (it goes to Ouroboros)."""
    body = str(text or "").strip()
    if body.lower().startswith(SERVER_LINK) and len(body.split()) == 1:
        return "join", body
    if not body.startswith("/"):
        return None
    word, _, rest = body[1:].partition(" ")
    command = COMMANDS.get(word.strip().lower())
    return (command, rest.strip()) if command else None


def words_of(rest: str) -> list[str]:
    try:
        return shlex.split(rest)
    except ValueError:
        return rest.split()


def day(seconds: Any) -> str:
    try:
        return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(int(seconds)))
    except (TypeError, ValueError, OverflowError):
        return "?"


def invitations(people: People, words: dict[str, str], now: int) -> str:
    if not people.invitations:
        return say(words, "invitations_empty")
    lines = []
    for item in people.invitations[-30:]:
        if item.get("used_by"):
            state = say(words, "state_used", by=item["used_by"], at=day(item.get("used_at")))
        elif item.get("revoked"):
            state = say(words, "state_revoked")
        elif int(item.get("expires") or 0) < now:
            state = say(words, "state_expired")
        else:
            state = say(words, "state_open", expires=day(item.get("expires")))
        kind = say(words, "kind_owner" if item.get("kind") == OWNER else "kind_correspondent")
        lines.append(
            say(
                words,
                "invitation_line",
                n=item.get("n"),
                kind=kind,
                note=item.get("note") or "-",
                created=day(item.get("created")),
                state=state,
            )
        )
    return "\n".join(lines)


def owners(people: People, settings_owners: frozenset[str], words: dict[str, str]) -> str:
    lines = [say(words, "owners_header")]
    lines += [say(words, "owner_line", fp=fp, how=say(words, "how_settings")) for fp in sorted(settings_owners)]
    lines += [
        say(words, "owner_line", fp=o["fp"], how=say(words, "how_invitation", n=o.get("invitation", "?")))
        for o in people.owners
        if o.get("fp") not in settings_owners
    ]
    return "\n".join(lines)


def correspondents(people: People, words: dict[str, str]) -> str:
    if not people.correspondents:
        return say(words, "correspondents_empty")
    return "\n".join(
        [say(words, "correspondents_header")]
        + [
            say(words, "correspondent_line", fp=c["fp"], note=c.get("note") or "-", since=day(c.get("since")))
            for c in people.correspondents
        ]
    )


def remove(people: People, settings_owners: frozenset[str], rest: str, words: dict[str, str]) -> tuple[str, bool]:
    """The answer, and whether `people` changed."""
    fingerprint = normalise_fingerprint(rest)
    if not fingerprint:
        return say(words, "usage_remove"), False
    if fingerprint in settings_owners:
        return say(words, "settings_owner", fp=fingerprint), False
    # The last owner stays: settings owners count too.
    result = people.remove(fingerprint, keep_one_owner=not settings_owners)
    if result == OWNER:
        return say(words, "removed_owner", fp=fingerprint), True
    if result == CORRESPONDENT:
        return say(words, "removed_correspondent", fp=fingerprint), True
    if result == "last-owner":
        return say(words, "last_owner", fp=fingerprint), False
    return say(words, "not_found"), False


def groups(people: People, words: dict[str, str], servers: Any = None) -> str:
    """One line per channel, named as the owner writes it in /groupe: `#name` or
    `geo:<hash>` for a plain channel, `SERVER#channel` for a channel of a server (names as
    b2 gives them now; `servers` is the answer of `b2_servers`, when it could be read)."""
    if not people.groups:
        return say(words, "groups_empty")
    names = dict(server_names(servers))
    lines = [say(words, "groups_header")]
    for group in people.groups:
        group_id = str(group.get("id"))
        if not group_id.startswith("srv:"):
            lines.append(group_id)
            continue
        server_id = group_id[4:]
        name = names.get(server_id) or str(group.get("name") or "")
        if not name or name in (group_id, server_id):
            name = server_id[:8]
        channels = server_channels(servers, server_id)
        if not channels:
            lines.append(name)
        lines += [f"{name}#{label.lstrip('#')}" for _, label in channels]
    return "\n".join(lines)


def channel_of(word: str) -> str:
    """The channel id b2 uses: `#name` in lower case, `geo:<hash>` (also written `#geo:`)."""
    text = word.strip()
    lowered = text.lower()
    if lowered.startswith("#geo:"):
        return lowered[1:]
    if lowered.startswith(("#", "geo:")):
        return lowered
    return text


def public(answer: str) -> str | None:
    """The text to post when `answer` starts with the public mark, else None. The mark may
    sit in Markdown (`**[public] Hello!**`, `> [public] …`): the emphasis it opened stays."""
    text = str(answer or "").strip()
    match = _PUBLIC.match(text)
    if match is None:
        return None
    rest = text[match.end() :].strip()
    opened = match.group(1).strip(" >#")
    # `**[public] Hello!**`: the bold opened before the mark goes on the text after it.
    if opened and rest and opened in rest.split("\n", 1)[0]:
        rest = opened + rest
    return rest


_PUBLIC = re.compile(r"^([\s>#*_`~]*)\[public\][\s:*_`~]*", re.IGNORECASE)


def order_target(rest: str) -> tuple[str, str, str] | None:
    """`<group>[#channel] <order>` read as (group, channel, order); a plain channel is the
    group itself (`#club`, `geo:u0`) with no channel. None without a group or an order."""
    parts = words_of(rest)
    if len(parts) < 2:
        return None
    first = parts[0]
    # The order keeps its own spelling: the rest of the line after the first word.
    head = rest.strip()
    if head.startswith(("'", '"')):
        end = head.find(head[0], 1)
        order = head[end + 1 :].strip() if end > 0 else " ".join(parts[1:])
    else:
        order = head[len(first) :].strip() if head.startswith(first) else " ".join(parts[1:])
    if not order:
        return None
    lowered = first.lower()
    if lowered.startswith(("#", "geo:")):
        return channel_of(first), "", order
    group, _, channel = first.rpartition("#") if "#" in first else (first, "", "")
    return group, channel, order


def server_names(servers: Any) -> list[tuple[str, str]]:
    """(id, name) of each server in `b2_servers`."""
    rows = servers.get("servers") if isinstance(servers, dict) else servers
    return [
        (str(r.get("id")), str(r.get("name") or ""))
        for r in (rows if isinstance(rows, list) else [])
        if isinstance(r, dict) and r.get("id")
    ]


def server_name(servers: Any, server_id: str) -> str:
    return next((name for sid, name in server_names(servers) if sid == server_id and name != sid), "")


def server_channels(servers: Any, server_id: str) -> list[tuple[str, str]]:
    """(conversation, name) of each channel of the server `server_id` in `b2_servers`."""
    rows = servers.get("servers") if isinstance(servers, dict) else servers
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict) and str(row.get("id")) == server_id:
            return [
                (str(c.get("conversation")), str(c.get("name") or ""))
                for c in row.get("channels") or []
                if isinstance(c, dict) and c.get("conversation")
            ]
    return []


def pick_channel(channels: list[tuple[str, str]], name: str) -> tuple[str, str] | None:
    """The channel named `name` (case and `#` ignored); the only channel when `name` is empty."""
    if not name:
        return channels[0] if len(channels) == 1 else None
    wanted = name.lstrip("#").lower()
    for conversation, label in channels:
        if label.lstrip("#").lower() == wanted or conversation.rpartition("/")[2].lower() == wanted:
            return conversation, label
    return None
