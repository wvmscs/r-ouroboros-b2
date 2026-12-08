# r-ouroboros-b2

A bridge between [Ouroboros](https://github.com/razzant/ouroboros) and **b2**, the core of
the decentralised messenger NodusRetis. The owner talks with Ouroboros in private messages
of b2, from a phone or any b2 node. People and groups the owner lists talk with Ouroboros
too, without giving it orders. French version: [`README.fr.md`](README.fr.md).

The bridge is an Ouroboros **extension skill** (`skill/b2_bridge/`). It does not change
Ouroboros. It works like the Telegram bridge that comes with Ouroboros.

## What it does (version 0.2)

- Your private messages to the Ouroboros b2 node go into the Ouroboros chat, as if you
  typed them in the window. Your photos go in as images.
- Ouroboros's answers to those messages come back to you in b2.
- Owner commands work as in the window (`/status`, `/panic`…). The first slash command
  binds your b2 conversation as the owner's chat; send it a second time to run it.
- Only you give orders: your b2 fingerprints (one per device: phone, computer).
- **Correspondents and groups, listed by you.** The people (fingerprints) and groups you
  list in the settings reach Ouroboros through the **b2 place** (the "Places" of
  Ouroboros). Ouroboros answers them with its tool `b2_reply`, only in a listed
  conversation. What they say is never an order. In **Places** you choose the place's
  state (Silent by default), what wakes Ouroboros (default: a private message, a
  mention) and its circle.
- Everyone else is ignored before Ouroboros: the bridge counts their private messages
  and does not read them; it does not read groups that are not listed.
- Send the Ouroboros node a server link in private: the node joins the server and adds
  it to the listed groups.
- It keeps no message: not on disk, not in the logs.

## What you need

- Ouroboros 7.13.3 or later (PluginAPI 2.7 or later), on macOS or Linux.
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
4. Turn the skill on. Accept the permissions it asks for: send your messages into the
   chat (`inject_chat`), read the chat's answers (`chat.outbound`) and bring
   correspondents and groups to the b2 place (`presence`).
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

To let correspondents and groups in:

1. In the skill's settings, list them: **Correspondents heard** (fingerprints) and
   **Groups heard** (`srv:<server>`, `srv:<server>/<channel>`, `#name`, `geo:<hash>`).
   Choose **Save**. A plain channel (`#name`, `geo:`) is joined at the next start of the
   bridge; a server is joined when you send the node its link in private.
2. Open **Places**. Add **b2**, whole account. The place starts **Silent**: Ouroboros reads
   and answers nothing there. Set it to **Active** when you are ready.
3. Ouroboros wakes for these messages only when its consciousness is on (`/bg start`).

After an update of the skill, restart Ouroboros: the worker that runs tools keeps the
old code until then.

## Settings

| Setting | Default | Meaning |
| --- | --- | --- |
| Owner's b2 fingerprints | none (required) | The fingerprints of your own b2 devices, one per device. |
| Correspondents heard | none | Fingerprints of people Ouroboros may talk with in private. |
| Groups heard | none | `srv:<server>` (whole server), `srv:<server>/<channel>`, `#name` or `geo:<hash>`. |
| b2 program | `b2` | The b2 program, found in the PATH. |
| b2 data folder | b2's default | The node's data folder (`B2_HOME`). |
| Name in b2 | `Ouroboros` | The name given to the node's invitation (`b2 service invite --name`). |

A server started by a service unit can set them in the environment instead:

```sh
# B2_BRIDGE_OWNERS="<fp1> <fp2>"      # no default: required
# B2_BRIDGE_CORRESPONDENTS=            # default: none
# B2_BRIDGE_GROUPS=                    # default: none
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
- A message of a listed correspondent or group goes to the host's `POST /presence/turn`
  as an event of the b2 place (account: the node's fingerprint; conversation: the
  fingerprint, or the channel id). In a group the author is the B2 contact or the
  identity key that b2 verified, else the peer id (then marked not authenticated).
- The tool `b2_reply` writes with `b2_private` or `b2_send`. It checks the conversation
  is listed and never writes to the owner. Where the host runs tools in another process,
  the tool opens its own short `b2 mcp --allow-send` for the send.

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
