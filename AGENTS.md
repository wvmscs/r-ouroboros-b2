# Guidelines for agents (and contributors)

r-ouroboros-b2: the b2 (NodusRetis) bridge skill for
[razzant/ouroboros](https://github.com/razzant/ouroboros). **Public repository.**

## Rules

1. **SPDX header on every new file**
   <!-- REUSE-IgnoreStart -->
   (`SPDX-FileCopyrightText: 2026 William VITAL, FR
   (wvmscs)`, `SPDX-License-Identifier: GPL-3.0-or-later`);
   <!-- REUSE-IgnoreEnd -->
   a file that cannot hold one goes into `REUSE.toml`. `reuse lint` must pass.
2. **Public repository**: no secret, key, b2 fingerprint, nickname, host name or address
   of a real machine, in code, tests, docs or commit messages. Tests use made-up values.
3. **The bridge keeps nothing of a message**: no file, no log line with its text or its
   sender. Logs say what happened, never what was said.
4. `b2 mcp --allow-send` at most: never `--allow-admin` nor `--allow-panic`.
5. **Only the owner is heard.** A change that lets someone else in (groups,
   correspondents) needs the owner's decision first.
6. b2 itself is changed by the NodusRetis project, not here.
7. Owner-facing texts of the skill stay in its manifest and settings, not in the logic.
8. Repository language: English (UK); a French version sits next to it (`name.fr.md`).
9. Tests run without b2, Ouroboros or network (`tests/fake_b2.py`). Tests with a real
   node are marked and enabled by an environment variable.
10. **No GitHub-hosted runner.** CI runs only on the owner's self-hosted runner, and
    never for a fork's pull request.
11. **No hard-coded assumption about what the project does not control** (what a model reads
    or accepts, provider behaviour, file types, limits and formats of other programs): it is
    a setting with a stated default, or the code reads it at run time, or the code states
    its source and a check fails when it changes; Claude Code runs its agent `code-quality`
    before each push of code.

## Commands

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
.venv/bin/reuse lint
```

## Git

One branch per topic, pull request to `main`, opened as a draft. The owner merges.
