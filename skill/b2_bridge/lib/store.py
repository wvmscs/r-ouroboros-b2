# SPDX-FileCopyrightText: 2026 William VITAL, FR (wvmscs)
# SPDX-License-Identifier: GPL-3.0-or-later
"""What the bridge keeps, in the skill's private state folder: its settings and the number
of the last b2 event it handled. Nothing of a message is kept."""

from __future__ import annotations

import json
import os
import pathlib
from dataclasses import dataclass
from typing import Any

from .bridge import parse_owners
from .presence import Admission, parse_groups

SETTINGS_FILE = "settings.json"
CURSOR_FILE = "cursor.json"
DEFAULT_COMMAND = "b2"
DEFAULT_NAME = "Ouroboros"


@dataclass(frozen=True)
class Settings:
    # The owner's b2 fingerprints, one per device (64 hexadecimal characters). Empty: the bridge waits.
    owners: frozenset[str] = frozenset()
    # The b2 program. Default: `b2`, found in the PATH.
    command: str = DEFAULT_COMMAND
    # The b2 node's data folder (B2_HOME). Empty: b2's default folder.
    home: str = ""
    # The service's name, as in its b2 invitation. Default: Ouroboros.
    name: str = DEFAULT_NAME
    # Correspondents heard through the b2 place (fingerprints). Default: none.
    correspondents: frozenset[str] = frozenset()
    # Groups heard through the b2 place (srv:<server>[/<channel>], #name, geo:<hash>). Default: none.
    groups: frozenset[str] = frozenset()

    @property
    def admission(self) -> Admission:
        return Admission(correspondents=self.correspondents, groups=self.groups)

    @property
    def ready(self) -> bool:
        return bool(self.owners)

    def form(self) -> dict[str, str]:
        """The values the settings form shows."""
        return {
            "owners": " ".join(sorted(self.owners)),
            "command": self.command,
            "home": self.home,
            "name": self.name,
            "correspondents": " ".join(sorted(self.correspondents)),
            "groups": " ".join(sorted(self.groups)),
        }


def _read_json(path: pathlib.Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _write_json(path: pathlib.Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def load_settings(state_dir: pathlib.Path) -> Settings:
    raw = _read_json(state_dir / SETTINGS_FILE)
    # The environment fills what the form left empty (a server started by a service unit).
    try:
        owners = parse_owners(raw.get("owners") or os.environ.get("B2_BRIDGE_OWNERS", ""))
    except ValueError:
        owners = frozenset()  # a wrong list hears nobody
    command = str(raw.get("command") or os.environ.get("B2_BRIDGE_COMMAND", "") or DEFAULT_COMMAND).strip()
    home = str(raw.get("home") or os.environ.get("B2_BRIDGE_HOME", "") or "").strip()
    name = str(raw.get("name") or os.environ.get("B2_BRIDGE_NAME", "") or DEFAULT_NAME).strip()
    try:
        correspondents = parse_owners(raw.get("correspondents") or os.environ.get("B2_BRIDGE_CORRESPONDENTS", ""))
    except ValueError:
        correspondents = frozenset()  # a wrong list hears nobody
    try:
        groups = parse_groups(raw.get("groups") or os.environ.get("B2_BRIDGE_GROUPS", ""))
    except ValueError:
        groups = frozenset()
    return Settings(owners=owners, command=command, home=home, name=name, correspondents=correspondents, groups=groups)


class SettingsError(ValueError):
    pass


def save_settings(state_dir: pathlib.Path, form: dict[str, Any]) -> Settings:
    """Saves the form. A list with a word that is not a fingerprint is refused, never saved half."""
    try:
        owners = parse_owners(str(form.get("owners") or ""))
    except ValueError as exc:
        raise SettingsError(f"Not a fingerprint (64 hexadecimal characters): {exc}") from exc
    try:
        correspondents = parse_owners(str(form.get("correspondents") or ""))
    except ValueError as exc:
        raise SettingsError(f"Not a correspondent's fingerprint (64 hexadecimal characters): {exc}") from exc
    try:
        groups = parse_groups(str(form.get("groups") or ""))
    except ValueError as exc:
        raise SettingsError(f"Not a group (srv:<server>, srv:<server>/<channel>, #name or geo:<hash>): {exc}") from exc
    settings = Settings(
        owners=owners,
        command=str(form.get("command") or "").strip() or DEFAULT_COMMAND,
        home=str(form.get("home") or "").strip(),
        name=str(form.get("name") or "").strip() or DEFAULT_NAME,
        correspondents=correspondents,
        groups=groups,
    )
    _write_json(state_dir / SETTINGS_FILE, settings.form())
    return settings


def load_cursor(state_dir: pathlib.Path) -> int | None:
    seq = _read_json(state_dir / CURSOR_FILE).get("after")
    return seq if isinstance(seq, int) and not isinstance(seq, bool) and seq >= 0 else None


def save_cursor(state_dir: pathlib.Path, after: int) -> None:
    _write_json(state_dir / CURSOR_FILE, {"after": int(after)})


def add_group(state_dir: pathlib.Path, group: str) -> Settings:
    """Adds a group to the saved list (the owner sent the node a server's invitation)."""
    current = load_settings(state_dir)
    form = current.form()
    form["groups"] = " ".join(sorted(current.groups | {group}))
    return save_settings(state_dir, form)
