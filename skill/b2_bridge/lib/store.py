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

SETTINGS_FILE = "settings.json"
CURSOR_FILE = "cursor.json"
DEFAULT_COMMAND = "b2"
DEFAULT_NAME = "Ouroboros"
DEFAULT_LANGUAGE = "fr"
LANGUAGES = ("fr", "en")
DEFAULT_OWNER_MARK = "👑"


@dataclass(frozen=True)
class Settings:
    # Owners set by hand (b2 fingerprints), besides those bound by invitation. Default: none.
    owners: frozenset[str] = frozenset()
    # The b2 program. Default: `b2`, found in the PATH.
    command: str = DEFAULT_COMMAND
    # The b2 node's data folder (B2_HOME). Empty: b2's default folder.
    home: str = ""
    # The service's name, as in its b2 invitation. Default: Ouroboros.
    name: str = DEFAULT_NAME
    # The language of the bridge's own answers (commands): fr or en. Default: fr.
    language: str = DEFAULT_LANGUAGE
    # After the name in the welcome of an owner. Default: 👑 ("" for none).
    owner_mark: str = DEFAULT_OWNER_MARK
    # The image types the host's model reads (image/png…). Empty: every image type.
    image_types: frozenset[str] = frozenset()

    def takes_image(self, mime: str) -> bool:
        """True when an image of this type goes to the host's model. A file without a type
        is never an image."""
        mime = mime.strip().lower()
        # The top-level media type "image" (RFC 2046, registered at IANA).
        if not mime.startswith("image/"):
            return False
        return not self.image_types or mime in self.image_types

    def form(self) -> dict[str, str]:
        """The values the settings form shows."""
        return {
            "owners": " ".join(sorted(self.owners)),
            "command": self.command,
            "home": self.home,
            "name": self.name,
            "language": self.language,
            "owner_mark": self.owner_mark,
            "image_types": " ".join(sorted(self.image_types)),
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


def _image_types(value: Any) -> frozenset[str]:
    """Image types written by hand: separated by spaces, commas or lines, in any case."""
    words = str(value or "").replace(",", " ").split()
    return frozenset(w.lower() for w in words)


def _language(value: Any) -> str:
    text = str(value or "").strip().lower()
    return text if text in LANGUAGES else DEFAULT_LANGUAGE


def load_settings(state_dir: pathlib.Path) -> Settings:
    raw = _read_json(state_dir / SETTINGS_FILE)
    # The environment fills what the form left empty (a server started by a service unit).
    try:
        owners = parse_owners(raw.get("owners") or os.environ.get("B2_BRIDGE_OWNERS", ""))
    except ValueError:
        owners = frozenset()  # a wrong list names nobody
    command = str(raw.get("command") or os.environ.get("B2_BRIDGE_COMMAND", "") or DEFAULT_COMMAND).strip()
    home = str(raw.get("home") or os.environ.get("B2_BRIDGE_HOME", "") or "").strip()
    name = str(raw.get("name") or os.environ.get("B2_BRIDGE_NAME", "") or DEFAULT_NAME).strip()
    language = _language(raw.get("language") or os.environ.get("B2_BRIDGE_LANGUAGE", ""))
    mark = raw.get("owner_mark") if "owner_mark" in raw else os.environ.get("B2_BRIDGE_OWNER_MARK", DEFAULT_OWNER_MARK)
    image_types = _image_types(raw.get("image_types") or os.environ.get("B2_BRIDGE_IMAGE_TYPES", ""))
    return Settings(
        owners=owners,
        command=command,
        home=home,
        name=name,
        language=language,
        owner_mark=str(mark).strip(),
        image_types=image_types,
    )


class SettingsError(ValueError):
    pass


def save_settings(state_dir: pathlib.Path, form: dict[str, Any]) -> Settings:
    """Saves the form. A list with a word that is not a fingerprint is refused, never saved half."""
    try:
        owners = parse_owners(str(form.get("owners") or ""))
    except ValueError as exc:
        raise SettingsError(f"Not a fingerprint (64 hexadecimal characters): {exc}") from exc
    settings = Settings(
        owners=owners,
        command=str(form.get("command") or "").strip() or DEFAULT_COMMAND,
        home=str(form.get("home") or "").strip(),
        name=str(form.get("name") or "").strip() or DEFAULT_NAME,
        language=_language(form.get("language")),
        owner_mark=str(form.get("owner_mark") if form.get("owner_mark") is not None else DEFAULT_OWNER_MARK).strip(),
        image_types=_image_types(form.get("image_types")),
    )
    _write_json(state_dir / SETTINGS_FILE, settings.form())
    return settings


def load_cursor(state_dir: pathlib.Path) -> int | None:
    seq = _read_json(state_dir / CURSOR_FILE).get("after")
    return seq if isinstance(seq, int) and not isinstance(seq, bool) and seq >= 0 else None


def save_cursor(state_dir: pathlib.Path, after: int) -> None:
    _write_json(state_dir / CURSOR_FILE, {"after": int(after)})
