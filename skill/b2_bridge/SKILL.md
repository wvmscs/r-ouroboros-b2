---
name: b2_bridge
title: b2 (NodusRetis)
description: Bridge between Ouroboros and a local b2 (NodusRetis) node — owners in private, invited correspondents and joined groups as a place.
version: 0.4.0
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
contributes:
  - id: place
    provides: place
    label: b2
    title: b2 (NodusRetis) correspondents and groups
    destination: vendor:b2
    scope: account
    wakes: [direct_message, mention]
    settings: b2
when_to_use: The owner wants to talk with Ouroboros through b2 (NodusRetis), or let invited b2 correspondents and groups talk with it.
model_experience:
  what_model_sees: The owner's b2 private messages and photos arrive as ordinary owner chat messages, labelled "b2 (nickname)"; answers there go back to the owner in b2. Invited correspondents and joined groups arrive as events of the b2 place; the final answer of a turn is posted in its conversation, and the tool b2_reply writes in a listed conversation on Ouroboros's own initiative.
  token_effect: One small tool schema (b2_reply); nothing while idle.
timeout_sec: 60
---

<!--
SPDX-FileCopyrightText: 2026 William VITAL, FR (wvmscs)
SPDX-License-Identifier: GPL-3.0-or-later
-->

# b2 (NodusRetis)

The owners talk with Ouroboros in private messages of b2, the decentralised messenger
NodusRetis. As in ouroboros-rs, owners invite correspondents and bring the node into
groups by commands written in private; correspondents and groups talk with Ouroboros
through the **b2 place** (Places), without giving orders. The b2 node (`b2 run`) runs on
the same computer as Ouroboros, under the same user account.

## What it does

- It starts `b2 mcp --allow-send` and nothing more: never `--allow-admin` nor
  `--allow-panic`.
- It reads the node's events with a long wait (`b2_events`, `wait_ms`), never at a fixed
  interval. It keeps the number of the last event it handled, so a restart loses nothing
  and repeats nothing.
- **Owners** are bound by invitation (`tools/invite.py`, then `/proprietaire`) or set by
  hand in the settings. Only owners give orders. A private message of an owner goes into
  the chat like a message typed in the window; a photo goes in as an image. Ouroboros's
  answers go back as b2 private messages, in pieces of 2,000 characters at most.
- **Owners' commands**, written in private and run by the bridge (never by the model):
  `/inviter "note"`, `/proprietaire`, `/invitations`, `/revoquer N`, `/proprietaires`,
  `/correspondants`, `/retirer <fingerprint>`, `/joindre <link | #name [password] |
  geo:<hash>>` (a server link alone is enough), `/groupes`, `/quitter <group>`,
  `/groupe <group>[#channel] <order>`, `/aide`. English aliases: `/invite`, `/owner`,
  `/revoke`, `/owners`, `/correspondents`, `/remove`, `/join`, `/groups`, `/leave`,
  `/group`.
- **An owner's group order** (`/groupe`) goes to Ouroboros as the owner's message, with
  where its answer goes. The answer comes back to the owner in private; only an answer
  that starts with `[public]` is posted in the channel, by the bridge, and the owner gets
  the b2 message id and the text, or the node's error. An owner's other slash commands go to Ouroboros.
- **Invitations** are made from the manifests the administrator signed once, with a fresh
  one-time code (only its SHA-256 is kept): 24 hours for an owner, 7 days for a
  correspondent. The app opens the invitation and says `hello` with the code; the bridge
  binds the sender and answers `welcome`. A `hello` with an unknown or used code gets no
  answer.
- **Correspondents** and the **groups** the node joined go to the b2 place as Presence
  events (`POST /presence/turn`). The final answer of each turn is posted in its
  conversation; the tool `b2_reply` writes there on Ouroboros's own initiative.
  What is said in a group is never an order. A server invitation sent from an owner's app
  is followed too.
- **Anyone else** gets b2's refusal (`b2_refuse`, code 1: takes no new correspondents).
  The model is not called.
- Dialogue lines (`b2-dialog/1`) never reach the chat.
- A `/` command from a correspondent or a group does not reach the place. Mentions
  before the command are ignored when they are names of one word, or when the node's own
  name comes first. After any other name with spaces, the text goes to the place as an
  ordinary message, never as an order.

## What it keeps

In its state folder: `settings.json`, `cursor.json` (number of the last b2 event
handled), `manifests.json` (the two signed manifests), `people.json` (owners and
correspondents bound by invitation, invitations with the SHA-256 of their code, groups).
Nothing of a message, in files or in the logs.

## Settings

| Setting | Default | Meaning |
| --- | --- | --- |
| Owners set by hand | none | b2 fingerprints of owners, besides those bound by invitation. |
| b2 program | `b2` | The b2 program, found in the PATH. |
| b2 data folder | b2's default | The node's folder (`B2_HOME`). |
| Name in b2 | `Ouroboros` | The name in the invitations and the welcome. |
| Owner mark | `👑` | After the name in an owner's invitation and welcome; empty for none. |
| Language | `fr` | The language of the bridge's own answers: `fr` or `en` (`texts/`). |
| Image types the model reads | empty: every image type | The image types given to the host's model, separated by spaces (`image/png image/jpeg`). What a model reads depends on the model: list only its types when it refuses one (for example SVG). Another file stays in the node. |

The environment variables `B2_BRIDGE_OWNERS`, `B2_BRIDGE_COMMAND`, `B2_BRIDGE_HOME`,
`B2_BRIDGE_NAME`, `B2_BRIDGE_OWNER_MARK`, `B2_BRIDGE_LANGUAGE` and `B2_BRIDGE_IMAGE_TYPES` fill a setting left
empty (for a server started by a service unit).
