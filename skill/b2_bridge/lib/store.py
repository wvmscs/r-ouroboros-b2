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

from .bridge import normalise_fingerprint

SETTINGS_FILE = "settings.json"
CURSOR_FILE = "cursor.json"
DEFAULT_COMMAND = "b2"
DEFAULT_NAME = "Ouroboros"


@dataclass(frozen=True)
class Settings:
    # The owner's b2 fingerprint (64 hexadecimal characters). Empty: the bridge waits.
    owner: str = ""
    # The b2 program. Default: `b2`, found in the PATH.
    command: str = DEFAULT_COMMAND
    # The b2 node's data folder (B2_HOME). Empty: b2's default folder.
    home: str = ""
    # The service's name, as in its b2 invitation. Default: Ouroboros.
    name: str = DEFAULT_NAME

    @property
    def ready(self) -> bool:
        return bool(self.owner)

    def form(self) -> dict[str, str]:
        """The values the settings form shows."""
        return {"owner": self.owner, "command": self.command, "home": self.home, "name": self.name}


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
    owner = normalise_fingerprint(raw.get("owner") or os.environ.get("B2_BRIDGE_OWNER", ""))
    command = str(raw.get("command") or os.environ.get("B2_BRIDGE_COMMAND", "") or DEFAULT_COMMAND).strip()
    home = str(raw.get("home") or os.environ.get("B2_BRIDGE_HOME", "") or "").strip()
    name = str(raw.get("name") or os.environ.get("B2_BRIDGE_NAME", "") or DEFAULT_NAME).strip()
    return Settings(owner=owner, command=command, home=home, name=name)


class SettingsError(ValueError):
    pass


def save_settings(state_dir: pathlib.Path, form: dict[str, Any]) -> Settings:
    """Saves the form. An owner that is not a fingerprint is refused, never saved half."""
    owner_text = str(form.get("owner") or "").strip()
    owner = normalise_fingerprint(owner_text)
    if owner_text and not owner:
        raise SettingsError("The owner's fingerprint must have 64 hexadecimal characters.")
    settings = Settings(
        owner=owner,
        command=str(form.get("command") or "").strip() or DEFAULT_COMMAND,
        home=str(form.get("home") or "").strip(),
        name=str(form.get("name") or "").strip() or DEFAULT_NAME,
    )
    _write_json(state_dir / SETTINGS_FILE, settings.form())
    return settings


def load_cursor(state_dir: pathlib.Path) -> int | None:
    seq = _read_json(state_dir / CURSOR_FILE).get("after")
    return seq if isinstance(seq, int) and not isinstance(seq, bool) and seq >= 0 else None


def save_cursor(state_dir: pathlib.Path, after: int) -> None:
    _write_json(state_dir / CURSOR_FILE, {"after": int(after)})
