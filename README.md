# r-ouroboros-b2

A bridge between [Ouroboros](https://github.com/razzant/ouroboros) and **b2**, the core of
the decentralised messenger NodusRetis. The owner talks with Ouroboros in private messages
of b2, from a phone or any b2 node. French version: [`README.fr.md`](README.fr.md).

The bridge is an Ouroboros **extension skill** (`skill/b2_bridge/`). It does not change
Ouroboros. It works like the Telegram bridge that comes with Ouroboros.

## What it does (version 0.1)

- Your private messages to the Ouroboros b2 node go into the Ouroboros chat, as if you
  typed them in the window. Your photos go in as images.
- Ouroboros's answers to those messages come back to you in b2.
- Owner commands work as in the window (`/status`, `/panic`…). The first slash command
  binds your b2 conversation as the owner's chat; send it a second time to run it.
- Only you are heard: the bridge reads the private messages of your b2 fingerprints only
  (one per device: phone, computer). It counts the private messages of others and does not read them. It does not read
  groups or channels.
- It keeps no message: not on disk, not in the logs.

Next version: groups and correspondents, through the "Places" of Ouroboros.

## What you need

- Ouroboros 7.13 or later (PluginAPI 2.4 or later), on macOS or Linux.
- A b2 node on the same computer, under the same user account (`b2 run`), with its own
  identity. The bridge starts `b2 mcp --allow-send` beside it, and nothing more: never
  `--allow-admin` nor `--allow-panic`.
- Your fingerprints: the bridge hears only them. Your app gets in touch with the Ouroboros
  node by opening its invitation (step 6).

## Install

1. Copy the skill into the Ouroboros data folder:

   ```sh
   cp -R skill/b2_bridge ~/Ouroboros/data/skills/external/
   ```

   (Use your own data folder if you set `OUROBOROS_DATA_DIR`.)
2. In Ouroboros, open **Skills**. Find **b2 (NodusRetis)**.
3. Review the skill, or choose **Skip review** if you trust these files.
4. Turn the skill on. Accept the two permissions it asks for: send your messages into the
   chat (`inject_chat`) and read the chat's answers (`chat.outbound`).
5. Open the skill's settings (**Settings → Skill settings → b2 (NodusRetis)**). Enter the
   fingerprint of **each of your own** b2 devices: 64 hexadecimal characters each,
   separated by spaces or lines. Choose **Save**.
6. On the Ouroboros computer, make the node's invitation (an admin order of b2, yours):

   ```sh
   b2 service invite --name Ouroboros --kind agent
   ```

   Open its link on your phone (or scan its QR code). The app shows **Ouroboros** as a
   private conversation; the bridge answers its `hello` with `welcome`.
7. Write to **Ouroboros** in that conversation.

## Settings

| Setting | Default | Meaning |
| --- | --- | --- |
| Owner's b2 fingerprints | none (required) | The fingerprints of your own b2 devices, one per device. |
| b2 program | `b2` | The b2 program, found in the PATH. |
| b2 data folder | b2's default | The node's data folder (`B2_HOME`). |
| Name in b2 | `Ouroboros` | The name given to the node's invitation (`b2 service invite --name`). |

A server started by a service unit can set them in the environment instead:

```sh
# B2_BRIDGE_OWNERS="<fp1> <fp2>"      # no default: required
# B2_BRIDGE_COMMAND=b2                  # default: b2
# B2_BRIDGE_HOME=                       # default: b2's own folder
# B2_BRIDGE_NAME=Ouroboros             # default: Ouroboros
```

A value saved in the settings wins over the environment.

## How it works

- A supervised task starts `b2 mcp --allow-send` and reads the node's events with a long
  wait (`b2_events`, `wait_ms`). It keeps the number of the last event it handled
  (`cursor.json` in the skill's state folder). After a restart it loses nothing and
  repeats nothing. At the very first start it skips the history the node kept.
- A message of the owner goes to the host's `POST /chat/inject`, with the transport
  `{"kind": "b2", "conversation_id": <fingerprint>}` and the b2 message id. If the host
  does not take it now, the same message is sent again later; the host joins a repeated
  delivery to the first one.
- A subscriber of `chat.outbound` sends the answers of that conversation back with
  `b2_private`, in pieces of 2,000 characters at most. Progress notes and helper cards
  stay in the window.

## Develop

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q          # tests, with a stand-in b2 node (tests/fake_b2.py)
reuse lint                              # licence headers
```

The tests need no b2 node, no Ouroboros and no network.

## Licence

GPL-3.0-or-later. See [`LICENSE`](LICENSE). Ouroboros itself is under the MIT licence;
this skill is a separate work that uses its plugin interface.
