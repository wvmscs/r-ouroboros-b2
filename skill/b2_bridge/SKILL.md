---
name: b2_bridge
title: b2 (NodusRetis)
description: Bridge between Ouroboros and a local b2 (NodusRetis) node — the owner in private, and listed correspondents and groups as a place.
version: 0.2.0
type: extension
entry: plugin.py
plugin_api: "2.7"
runtime: python3
os: [darwin, linux]
icon: ui/icon.svg
permissions: [subprocess, supervised_task, subscribe_event, inject_chat, presence, tool, route, widget]
subscribe_events: [chat.outbound]
tools:
  - name: b2_reply
    effect: message
    target: [account_id, conversation_id]
    conversation: conversation_id
contributes:
  - id: place
    provides: place
    label: b2
    title: b2 (NodusRetis) correspondents and groups
    destination: vendor:b2
    scope: account
    wakes: [direct_message, mention]
    settings: b2
when_to_use: The owner wants to talk with Ouroboros through b2 (NodusRetis), or let listed b2 correspondents and groups talk with it.
model_experience:
  what_model_sees: The owner's b2 private messages and photos arrive as ordinary owner chat messages, labelled "b2 (nickname)"; answers there go back to the owner in b2. Listed correspondents and groups arrive as events of the b2 place; words reach them only through the tool b2_reply.
  token_effect: One small tool schema (b2_reply); nothing while idle.
timeout_sec: 60
---

<!--
SPDX-FileCopyrightText: 2026 William VITAL, FR (wvmscs)
SPDX-License-Identifier: GPL-3.0-or-later
-->

# b2 (NodusRetis)

The owner talks with Ouroboros in private messages of b2, the decentralised messenger
NodusRetis. Correspondents and groups that the owner lists in the settings talk with
Ouroboros through the **b2 place** (Places). The b2 node (`b2 run`) runs on the same
computer as Ouroboros, under the same user account.

## What it does

- It starts `b2 mcp --allow-send` and nothing more: never `--allow-admin` nor
  `--allow-panic`.
- It reads the node's events with a long wait (`b2_events`, `wait_ms`), never at a fixed
  interval. It keeps the number of the last event it handled, so a restart loses nothing
  and repeats nothing.
- A private message of the owner goes into the chat like a message typed in the window.
  A photo of the owner goes in as an image. Other files stay in the node.
- Ouroboros's answers in those conversations go back to the owner as b2 private
  messages, cut in pieces of 2,000 characters at most. Progress notes and helper cards
  stay in the window.
- The owner is the b2 fingerprints set in the settings, one per device. Only the owner
  gives orders.
- Correspondents (fingerprints) and groups (`srv:<server>`, `srv:<server>/<channel>`,
  `#name`, `geo:<hash>`) listed in the settings go to the b2 place as Presence events
  (`POST /presence/turn`). Ouroboros answers there only with the tool `b2_reply`, and only
  in a listed conversation. What is said in a group is never an order.
- Anyone not listed is ignored before Ouroboros: a private message is counted and never
  read; a group message is not read.
- A server link the owner sends the node in private (`server_invitation` from an owner's
  fingerprint) is joined (`b2_server_join`) and added to the listed groups.
- The owner's app opens the node's invitation (`b2 service invite --kind agent`) and says
  `hello`: the bridge answers `welcome` to the owner only. Dialogue lines (`b2-dialog/1`)
  never reach the chat.
- Owner commands work as in the window. `/panic` and the other slash commands need the
  owner's chat to be bound first: send `/status` twice from b2 (the first one binds).

## What it keeps

In its state folder: `settings.json` (owner fingerprints, correspondents, groups, b2
program, b2 data folder, name) and `cursor.json` (number of the last b2 event handled).
Nothing of a message, in files or in the logs.

## Settings

| Setting | Default | Meaning |
| --- | --- | --- |
| Owner's b2 fingerprints | none (required) | The fingerprints of the owner's own b2 devices, 64 hexadecimal characters each, separated by spaces. |
| Correspondents heard | none | Fingerprints of people Ouroboros may talk with in private, through the b2 place. |
| Groups heard | none | `srv:<server>` (whole server), `srv:<server>/<channel>`, `#name` or `geo:<hash>`. |
| b2 program | `b2` | The b2 program, found in the PATH. |
| b2 data folder | b2's default | The node's folder (`B2_HOME`). |
| Name in b2 | `Ouroboros` | The name given to the node's invitation (`b2 service invite --name`). |

The environment variables `B2_BRIDGE_OWNERS`, `B2_BRIDGE_CORRESPONDENTS`,
`B2_BRIDGE_GROUPS`, `B2_BRIDGE_COMMAND`, `B2_BRIDGE_HOME` and `B2_BRIDGE_NAME` fill a
setting left empty (for a server started by a service unit).
