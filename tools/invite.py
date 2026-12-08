#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 William VITAL, FR (wvmscs)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The administrator's command, as `ouroboros b2 invite` in ouroboros-rs: run it once on the
Ouroboros computer, under the account of the b2 node.

1. It runs `b2 service invite --kind agent --json` twice (an admin order of b2: the
   administrator runs it, never the bridge). One manifest names the service with the owner
   mark (for owners), the other without it (for correspondents). The bridge keeps both
   (`manifests.json` in its state folder) and makes each later invitation from them, with a
   fresh code, without a new admin order.
2. It makes an owner invitation (valid once, 24 h) and prints it. Open it in the b2 app.

Run it again when the node's relays change. Only the SHA-256 of a code is kept.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import subprocess
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "skill"))

from b2_bridge.lib.people import (  # noqa: E402
    OWNER,
    People,
    invitation_link,
    invitation_text,
    save_manifests,
    signed_manifest,
)
from b2_bridge.lib.store import load_settings  # noqa: E402

DEFAULT_STATE = pathlib.Path.home() / "Ouroboros" / "data" / "state" / "skills" / "b2_bridge"


def sign(command: str, home: str, name: str) -> dict:
    """The manifest and signature of a fresh service invitation named `name`."""
    env = dict(os.environ)
    if home:
        env["B2_HOME"] = home
    run = subprocess.run(
        [command, "service", "invite", "--name", name, "--kind", "agent", "--json"],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
        check=False,
    )
    if run.returncode != 0:
        raise SystemExit(f"b2 service invite failed ({run.returncode}): {run.stderr.strip()[-400:]}")
    out = run.stdout
    value = json.loads(out[out.index("{") : out.rindex("}") + 1])
    invitation = value.get("invitation") or value.get("text") or value.get("link") or ""
    return signed_manifest(invitation)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--state", type=pathlib.Path, default=DEFAULT_STATE, help="the bridge's state folder")
    parser.add_argument("--b2", default="", help="the b2 program (default: the skill's setting, else b2)")
    parser.add_argument("--home", default="", help="B2_HOME of the node (default: the skill's setting)")
    parser.add_argument("--manifests-only", action="store_true", help="sign again, without an owner invitation")
    args = parser.parse_args()
    settings = load_settings(args.state)
    command = args.b2 or settings.command
    home = args.home or settings.home
    owner_name = f"{settings.name} {settings.owner_mark}".strip()
    manifests = {OWNER: sign(command, home, owner_name), "correspondent": sign(command, home, settings.name)}
    save_manifests(args.state, manifests)
    print(f"Manifests signed and kept in {args.state}.")
    if args.manifests_only:
        return
    people = People.load(args.state)
    number, code = people.invite(OWNER, "", int(time.time()))
    people.save(args.state)
    text = invitation_text(manifests[OWNER], code)
    print(f"Owner invitation #{number}, valid once for 24 h. Open it in the b2 app:")
    print(invitation_link(text))
    print()
    print("Text to paste if the link does not open:")
    print(text)


if __name__ == "__main__":
    main()
