# SPDX-FileCopyrightText: 2026 William VITAL, FR (wvmscs)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Who may talk with Ouroboros through b2, as in ouroboros-rs (docs/B2.md, sections 3, 6, 7):
owners and correspondents bound by invitation, and the groups the owners brought the node
into. Kept in the skill's state folder (`people.json`, `manifests.json`); an invitation code
is kept only as its SHA-256. Nothing of a message is kept here."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import pathlib
import secrets
from typing import Any

PEOPLE_FILE = "people.json"
MANIFESTS_FILE = "manifests.json"
OWNER, CORRESPONDENT = "owner", "correspondent"
OWNER_INVITE_SECS = 24 * 3600
CORRESPONDENT_INVITE_SECS = 7 * 24 * 3600
# nodus-retis `b2-app-core::invitation`: the invitation as text, and as a link.
INVITE_PREFIX = "b2-invite:1:"
LINK_PREFIX = "nodusretis://invite/1/"
_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


# --- codes and invitations --------------------------------------------------------------


def new_code() -> str:
    """A one-time code: 20 characters of Crockford base32 (100 bits)."""
    return "".join(_ALPHABET[b & 31] for b in secrets.token_bytes(20))


def code_hash(code: str) -> str:
    """What is kept of a code: the SHA-256 of its letters and digits in capitals."""
    normal = "".join(c for c in str(code) if c.isascii() and c.isalnum()).upper()
    return hashlib.sha256(normal.encode()).hexdigest()


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def signed_manifest(invitation: str) -> dict[str, Any]:
    """The manifest and signature of an invitation (text or link), as `b2 service invite`
    signed them. Raises ValueError when it is not one."""
    text = str(invitation or "").strip()
    body = next((text[len(p) :] for p in (INVITE_PREFIX, LINK_PREFIX) if text[: len(p)].lower() == p.lower()), None)
    if body is None:
        raise ValueError("not a b2 invitation")
    body = body.strip().rstrip("=")
    try:
        value = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except ValueError as exc:
        raise ValueError("unreadable invitation") from exc
    if not isinstance(value, dict) or not isinstance(value.get("manifest"), dict) or not isinstance(value.get("sig"), str):
        raise ValueError("invitation without manifest or signature")
    return {"manifest": value["manifest"], "sig": value["sig"]}


def invitation_text(signed: dict[str, Any], code: str) -> str:
    """A new invitation from a kept manifest, with `code` (no new admin order of b2)."""
    payload = {"manifest": signed["manifest"], "sig": signed["sig"], "code": code}
    raw = base64.urlsafe_b64encode(_canonical(payload).encode()).decode().rstrip("=")
    return INVITE_PREFIX + raw


def invitation_link(text: str) -> str:
    return LINK_PREFIX + text[len(INVITE_PREFIX) :] if text.startswith(INVITE_PREFIX) else text


# --- the files ------------------------------------------------------------------------


def _read(path: pathlib.Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _write(path: pathlib.Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def load_manifests(state_dir: pathlib.Path) -> dict[str, Any]:
    """`{"owner": {manifest, sig}, "correspondent": {manifest, sig}}`, as the admin kept them."""
    return _read(pathlib.Path(state_dir) / MANIFESTS_FILE)


def save_manifests(state_dir: pathlib.Path, manifests: dict[str, Any]) -> None:
    _write(pathlib.Path(state_dir) / MANIFESTS_FILE, manifests)


class People:
    """The content of `people.json`. Every change is saved at once by its caller (`save`)."""

    def __init__(self, data: dict[str, Any] | None = None) -> None:
        data = data or {}
        self.owners: list[dict[str, Any]] = [o for o in data.get("owners", []) if isinstance(o, dict)]
        self.correspondents: list[dict[str, Any]] = [c for c in data.get("correspondents", []) if isinstance(c, dict)]
        self.invitations: list[dict[str, Any]] = [i for i in data.get("invitations", []) if isinstance(i, dict)]
        self.groups: list[dict[str, Any]] = [g for g in data.get("groups", []) if isinstance(g, dict)]

    @classmethod
    def load(cls, state_dir: pathlib.Path) -> People:
        return cls(_read(pathlib.Path(state_dir) / PEOPLE_FILE))

    def save(self, state_dir: pathlib.Path) -> None:
        _write(
            pathlib.Path(state_dir) / PEOPLE_FILE,
            {
                "owners": self.owners,
                "correspondents": self.correspondents,
                "invitations": self.invitations,
                "groups": self.groups,
            },
        )

    # --- who ---------------------------------------------------------------------------

    def owner_set(self) -> frozenset[str]:
        return frozenset(str(o.get("fp")) for o in self.owners)

    def correspondent_set(self) -> frozenset[str]:
        return frozenset(str(c.get("fp")) for c in self.correspondents)

    def group_set(self) -> frozenset[str]:
        return frozenset(str(g.get("id")) for g in self.groups)

    # --- invitations -------------------------------------------------------------------

    def invite(self, kind: str, note: str, now: int) -> tuple[int, str]:
        """A new invitation of `kind`: its number and its code (the code is not kept)."""
        code = new_code()
        number = max((int(i.get("n") or 0) for i in self.invitations), default=0) + 1
        ttl = OWNER_INVITE_SECS if kind == OWNER else CORRESPONDENT_INVITE_SECS
        self.invitations.append(
            {"n": number, "kind": kind, "note": note[:120], "hash": code_hash(code), "created": now, "expires": now + ttl}
        )
        return number, code

    def revoke(self, number: int) -> bool:
        for item in self.invitations:
            if item.get("n") == number and not item.get("used_by") and not item.get("revoked"):
                item["revoked"] = True
                return True
        return False

    def accept(self, fingerprint: str, code: str, now: int) -> str:
        """Binds `fingerprint` when `code` is an open invitation: returns its kind, else ""."""
        wanted = code_hash(code)
        for item in self.invitations:
            if item.get("hash") != wanted or item.get("used_by") or item.get("revoked"):
                continue
            if int(item.get("expires") or 0) < now:
                return ""
            item.update(used_by=fingerprint, used_at=now)
            if item.get("kind") == OWNER:
                if fingerprint not in self.owner_set():
                    self.owners.append({"fp": fingerprint, "since": now, "invitation": item["n"]})
                return OWNER
            if fingerprint not in self.correspondent_set():
                self.correspondents.append(
                    {"fp": fingerprint, "note": item.get("note", ""), "since": now, "invitation": item["n"]}
                )
            return CORRESPONDENT
        return ""

    def remove(self, fingerprint: str, keep_one_owner: bool) -> str:
        """Unbinds an owner or a correspondent: "owner", "correspondent", "last-owner" or ""."""
        if fingerprint in self.owner_set():
            if keep_one_owner and len(self.owners) <= 1:
                return "last-owner"
            self.owners = [o for o in self.owners if o.get("fp") != fingerprint]
            return OWNER
        if fingerprint in self.correspondent_set():
            self.correspondents = [c for c in self.correspondents if c.get("fp") != fingerprint]
            return CORRESPONDENT
        return ""

    # --- groups ------------------------------------------------------------------------

    def add_group(self, group_id: str, name: str, now: int) -> bool:
        for group in self.groups:
            if group.get("id") == group_id:
                if name and group.get("name") != name:
                    group["name"] = name
                return False
        self.groups.append({"id": group_id, "name": name or group_id, "since": now})
        return True

    def find_group(self, word: str) -> dict[str, Any] | None:
        """A group by its id, its name (case ignored) or, for a server, `srv:<id>`."""
        text = str(word or "").strip()
        lowered = text.lower()
        for group in self.groups:
            if text == group.get("id") or lowered == str(group.get("name") or "").lower():
                return group
        return None

    def remove_group(self, group_id: str) -> None:
        self.groups = [g for g in self.groups if g.get("id") != group_id]
