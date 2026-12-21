# r-ouroboros-b2

A bridge between [Ouroboros](https://github.com/razzant/ouroboros) and **b2**, the core of
the decentralised messenger NodusRetis. The owner talks with Ouroboros in private messages
of b2, from a phone or any b2 node. People the owner invites, and groups the owner brings
it into, talk with Ouroboros too, without giving it orders. French version: [`README.fr.md`](README.fr.md).

The bridge is an Ouroboros **extension skill** (`skill/b2_bridge/`). It does not change
Ouroboros. It works like the Telegram bridge that comes with Ouroboros.

## What it does (version 0.3)

It follows the invitation model of ouroboros-rs.

- **Owners** talk with Ouroboros in private. Your messages go into the Ouroboros chat, as
  if you typed them in the window; your photos go in as images. The answers come back to
  you in b2. Only owners give orders. Owner commands of Ouroboros work as in the window
  (`/status`, `/panic`…): the first one binds your b2 conversation as the owner's chat;
  send it a second time to run it.
- **Correspondents** are invited by an owner (`/inviter "note"`). They talk with
  Ouroboros in private, without giving orders.
- **Groups**: an owner brings the node into a server or a channel (`/joindre`, or a server
  link pasted alone). Ouroboros reads them and answers there; what is said there is never
  an order.
- A `/` command from a correspondent or a group is not passed on: Ouroboros does not
  answer it. Mentions before the command are ignored when they are names of one word, or
  when the node's own name comes first. After any other name with spaces
  (`@Other Robot /help`), the text is passed on as an ordinary message. It is never an
  order.
- **Anyone else** gets b2's refusal. The model is not called.
- It keeps no message: not on disk, not in the logs.

Correspondents and groups reach Ouroboros through the **b2 place** (the "Places" of
Ouroboros): this is how Ouroboros hears people who are not its owner.

### Commands, in private, owners only

The bridge runs them itself, never the model. Its answers are in `skill/b2_bridge/texts/`.

| Command | Effect |
| --- | --- |
| `/inviter "note"` (`/invite`) | An invitation for a correspondent, valid once for 7 days; the note says for whom |
| `/proprietaire` (`/owner`) | An invitation for one more owner, valid once for 24 h |
| `/invitations` | The invitations: number, note, dates, used (by whom) or not |
| `/revoquer N` (`/revoke`) | Cancels invitation N if it is not used |
| `/proprietaires` (`/owners`) | The owners |
| `/correspondants` (`/correspondents`) | The correspondents |
| `/retirer <fingerprint>` (`/remove`) | Unbinds an owner or a correspondent; the last owner stays |
| `/joindre <link>` (`/join`) | Enters a server (a server link alone is enough) or a private channel |
| `/joindre #name [password]` | Enters a plain channel, public or with a password |
| `/joindre geo:<geohash>` | Enters a location channel |
| `/groupes` (`/groups`) | The groups |
| `/quitter <group>` (`/leave`) | Leaves a group |
| `/groupe <group>[#channel] <order>` (`/group`) | An order to carry out in that group |
| `/aide` | The list |

For `/groupe`, a server is named by its name (any case) or the start of its id (4
characters at least); a name with spaces goes between quotes. The channel may be left out
when the server has only one. A plain channel is named `#name`: a public channel the node is
not in yet is joined first, as with `/joindre #name`. A name close to a known group (one
letter off, two letters swapped, `o` for `0`, or a location with a letter no geohash has)
is neither joined nor ordered: the bridge gives the known name and the command to send
again. `/quitter` does the same. The order goes to Ouroboros as a
message of the owner. Its answer comes back to the owner in private. It is posted in the
channel only when the order asks to say, answer or introduce something there: Ouroboros then
starts it with `[public]`, and the bridge posts the text after it. The owner gets, in
private, the id of the b2 message and the posted text, or the node's error. A forgotten
mark never posts anything.

An owner can also invite the node to a server from the app: the server sends its
invitation to the node, and the bridge follows it when it comes from an owner.

## What you need

- Ouroboros 7.13.3 or later (PluginAPI 2.7 or later), on macOS or Linux.
- A b2 node on the same computer, under the same user account (`b2 run`), with its own
  identity. The bridge starts `b2 mcp --allow-send` beside it, and nothing more: never
  `--allow-admin` nor `--allow-panic`. Leave the node's "new private correspondents" on
  "accept": the node does not know the bridge's invitation codes.

## Install

1. Copy the skill into the Ouroboros data folder:

   ```sh
   cp -R skill/b2_bridge ~/Ouroboros/data/skills/external/
   ```

   (Use your own data folder if you set `OUROBOROS_DATA_DIR`.)
2. In Ouroboros, open **Skills**. Find **b2 (NodusRetis)**.
3. Review the skill, or choose **Skip review** if you trust these files.
4. Turn the skill on. Accept the permissions it asks for: send owner messages into the
   chat (`inject_chat`), read the chat's answers (`chat.outbound`) and bring
   correspondents and groups to the b2 place (`presence`).
5. On the Ouroboros computer, under the node's account, sign the invitations once (an
   admin order of b2, the administrator's):

   ```sh
   python3 tools/invite.py
   ```

   It keeps the two signed manifests in the skill's state folder and prints an owner
   invitation. Run it again when the node's relays change. Options: `--state <folder>`,
   `--b2 <program>`, `--home <B2_HOME>`.
6. Open the owner invitation on your phone (tap the link, or scan it). The app shows the
   service with 👑. Write to it.
7. In Ouroboros, open **Places**. Add **b2**, whole account, once. The place starts
   **Silent**; set it to **Active**. Ouroboros wakes for correspondents and groups only
   when its consciousness is on (`/bg start`).

After an update of the skill, restart Ouroboros: the worker that runs tools keeps the
old code until then.

## Settings

| Setting | Default | Meaning |
| --- | --- | --- |
| Owners set by hand | none | b2 fingerprints of owners, besides those bound by invitation. |
| b2 program | `b2` | The b2 program, found in the PATH. |
| b2 data folder | b2's default | The node's data folder (`B2_HOME`). |
| Name in b2 | `Ouroboros` | The name in the invitations and the welcome. |
| Owner mark | `👑` | After the name for owners; empty for none. |
| Language | `fr` | The language of the bridge's answers: `fr` or `en`. |
| Image types the model reads | empty | The image types given to the model, separated by spaces. Empty: every image type. What a model reads depends on the model: when it refuses a type (for example SVG), list only the types it reads. |

A server started by a service unit can set them in the environment instead:

```sh
# B2_BRIDGE_OWNERS="<fp1> <fp2>"      # default: none
# B2_BRIDGE_COMMAND=b2                 # default: b2
# B2_BRIDGE_HOME=                      # default: b2's own folder
# B2_BRIDGE_NAME=Ouroboros             # default: Ouroboros
# B2_BRIDGE_OWNER_MARK=👑              # default: 👑
# B2_BRIDGE_LANGUAGE=fr                # default: fr
# B2_BRIDGE_IMAGE_TYPES=               # default: empty, every image type goes to the model;
#                                      # e.g. "image/png image/jpeg" when the model refuses others
```

A value saved in the settings wins over the environment.

## How it works

- A supervised task starts `b2 mcp --allow-send` and reads the node's events with a long
  wait (`b2_events`, `wait_ms`). It keeps the number of the last event it handled
  (`cursor.json` in the skill's state folder). After a restart it loses nothing and
  repeats nothing. At the very first start it skips the history the node kept.
- A message of an owner goes to the host's `POST /chat/inject`, with the transport
  `{"kind": "b2", "conversation_id": <fingerprint>}` and the b2 message id. If the host
  does not take it now, the same message is sent again later; the host joins a repeated
  delivery to the first one.
- A subscriber of `chat.outbound` sends the answers of that conversation back with
  `b2_private`, in pieces of 2,000 characters at most. Progress notes and helper cards
  stay in the window.
- A message of a correspondent or of a joined group goes to the host's `POST /presence/turn`
  as an event of the b2 place (account: the node's fingerprint; conversation: the
  fingerprint, or the channel id). In a group the author is the B2 contact or the
  identity key that b2 verified, else the peer id (then marked not authenticated).
- The answer of a turn is the place's speech: `b2_reply` is not declared as the place's
  message door, so the host offers the turn's final answer to the bridge. The bridge
  posts each selected output (outcome `message`) once, by its `output_ref`, and polls
  work still running (`GET /presence/work/{ref}`, every 3 s, one hour at most). Only the
  output references are kept, in memory: a restart stops following work in progress.
- Invitations: `tools/invite.py` keeps the manifests (`manifests.json`); each invitation
  is a manifest with a fresh code, and `people.json` keeps only the code's SHA-256, with
  the owners, correspondents and groups.
- The tool `b2_reply` (for speaking on Ouroboros's own initiative) writes with `b2_private` or `b2_send`. It checks the conversation
  is a correspondent's or a joined group's, and never writes to an owner. Where the host runs tools in another process,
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
