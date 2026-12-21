#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 William VITAL, FR (wvmscs)
# SPDX-License-Identifier: GPL-3.0-or-later
"""A stand-in for `b2 mcp --allow-send`, for the tests: the same protocol on standard
input and output, with a node made of two files.

- `FAKE_B2_EVENTS`: a JSON-lines file of events (the node's journal). The test appends to it.
- `FAKE_B2_SENT`: a JSON-lines file where each call that acts is written (`b2_private`,
  `b2_send`, `b2_join`, `b2_server_join`).
"""

import json
import os
import sys
import threading
import time

if sys.argv[1:] != ["mcp", "--allow-send"]:
    sys.stderr.write(f"fake b2: unexpected arguments {sys.argv[1:]}\n")
    sys.exit(2)

EVENTS = os.environ["FAKE_B2_EVENTS"]
SENT = os.environ["FAKE_B2_SENT"]
PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
delivered = 0  # events given without `after`, as b2 mcp keeps them from initialize on


# The one permanent server the fake node is in (made-up id).
SERVER = "5e7f00aa11bb22cc"


def journal():
    try:
        with open(EVENTS, encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]
    except FileNotFoundError:
        return []


def ok(result):
    return {"content": [{"type": "text", "text": json.dumps(result)}], "structuredContent": {"result": result}, "isError": False}


def events(args):
    global delivered
    deadline = time.monotonic() + min(int(args.get("wait_ms") or 0), 60000) / 1000
    while True:
        all_events = journal()
        if "after" in args:
            found = [e for e in all_events if e.get("seq", 0) > int(args["after"])]
        else:
            found = all_events[delivered:]
        found = found[: int(args.get("max") or 100)]
        if found or time.monotonic() >= deadline:
            if "after" not in args:
                delivered += len(found)
            return ok(found)
        time.sleep(0.1)


# As b2 writes it: the short form, 32 hex digits in groups of four.
NODE = {"fingerprint": " ".join(["1212"] * 8), "identity_key": "34" * 32, "nickname": "Ouroboros"}


def record(line):
    with open(SENT, "a", encoding="utf-8") as f:
        f.write(json.dumps(line) + "\n")


def call(name, args):
    if name == "b2_events":
        return events(args)
    if name == "b2_status":
        return ok(NODE)
    if name == "b2_private":
        record({"to": args.get("to"), "text": args.get("text")})
        return ok({"msg_id": "sent"})
    if name == "b2_send":
        record({"channel": args.get("channel"), "text": args.get("text")})
        return ok({"msg_id": "sent"})
    if name == "b2_join":
        record({"join": args.get("channel")})
        return ok({"channel": args.get("channel")})
    if name == "b2_refuse":
        record({"refuse": args.get("peer"), "code": args.get("code")})
        if os.environ.get("FAKE_B2_REFUSE_FAILS"):
            return {"content": [{"type": "text", "text": f"no session with {args.get('peer')}"}], "isError": True}
        return ok({"refused": True})
    if name == "b2_leave":
        record({"leave": args.get("channel")})
        return ok({"left": True})
    if name == "b2_server_leave":
        record({"server_leave": args.get("server")})
        return ok({"left": True})
    if name == "b2_server_join":
        record({"server_join": args.get("link")})
        return ok({"joined": True})
    if name == "b2_servers":
        channels = [
            {"conversation": f"srv:{SERVER}/c1", "name": "general"},
            {"conversation": f"srv:{SERVER}/c2", "name": "annonces"},
        ]
        return ok({"servers": [{"id": SERVER, "name": "Famille", "channels": channels}]})
    if name == "b2_file":
        return {
            "content": [{"type": "text", "text": "photo"}, {"type": "image", "data": PNG, "mimeType": "image/png"}],
            "isError": False,
        }
    return {"content": [{"type": "text", "text": f"unknown tool {name}"}], "isError": True}


LOCK = threading.Lock()


def answer(message):
    method = message.get("method")
    if method == "initialize":
        result = {
            "protocolVersion": "2025-06-18",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "fake-b2", "version": "0"},
        }
    elif method == "tools/call":
        params = message.get("params") or {}
        result = call(params.get("name"), params.get("arguments") or {})
    else:
        result = {}
    with LOCK:
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}) + "\n")
        sys.stdout.flush()


# Several requests at the same time, as b2 mcp does.
for line in sys.stdin:
    message = json.loads(line)
    if "id" in message:
        threading.Thread(target=answer, args=(message,), daemon=True).start()
