# r-ouroboros-b2

Un pont entre [Ouroboros](https://github.com/razzant/ouroboros) et **b2**, le cœur de la
messagerie décentralisée NodusRetis. Le propriétaire parle avec Ouroboros en messages
privés b2, depuis un téléphone ou tout nœud b2. Les personnes que le propriétaire invite,
et les groupes où il fait entrer le nœud, parlent aussi avec Ouroboros, sans lui donner
d'ordres. Version anglaise : [`README.md`](README.md).

Le pont est un **skill d'extension** d'Ouroboros (`skill/b2_bridge/`). Il ne modifie pas
Ouroboros. Il fonctionne comme le pont Telegram livré avec Ouroboros.

## Ce qu'il fait (version 0.3)

Il suit le modèle d'invitation d'ouroboros-rs.

- **Les propriétaires** parlent avec Ouroboros en privé. Vos messages entrent dans le fil
  d'Ouroboros, comme si vous les tapiez dans la fenêtre ; vos photos entrent comme images.
  Les réponses vous reviennent dans b2. Seuls les propriétaires donnent des ordres. Les
  commandes d'Ouroboros marchent comme dans la fenêtre (`/status`, `/panic`…) : la
  première lie votre conversation b2 comme fil du propriétaire ; envoyez-la une seconde
  fois pour l'exécuter.
- **Les correspondants** sont invités par un propriétaire (`/inviter "note"`). Ils parlent
  avec Ouroboros en privé, sans lui donner d'ordres.
- **Les groupes** : un propriétaire fait entrer le nœud dans un serveur ou un canal
  (`/joindre`, ou un lien de serveur collé seul). Ouroboros les lit et y répond ; ce qui
  s'y dit n'est jamais un ordre.
- Une commande « / » d'un correspondant ou d'un groupe n'est pas transmise : Ouroboros n'y
  répond pas. Les mentions placées avant la commande sont ignorées si ce sont des noms d'un
  seul mot, ou si le nom du nœud est en premier. Après tout autre nom avec des espaces
  (`@Autre Robot /aide`), le texte est transmis comme un message ordinaire. Ce n'est
  jamais un ordre.
- **Tous les autres** reçoivent le refus de b2. Le modèle n'est pas appelé.
- Il ne garde aucun message : ni sur disque, ni dans les journaux.

Les correspondants et les groupes passent par le **lieu b2** (les « Places »
d'Ouroboros) : c'est ainsi qu'Ouroboros entend des personnes qui ne sont pas son
propriétaire.

### Commandes, en privé, propriétaires seulement

Le pont les exécute lui-même, jamais le modèle. Ses réponses sont dans
`skill/b2_bridge/texts/`.

| Commande | Effet |
| --- | --- |
| `/inviter "note"` (`/invite`) | Une invitation de correspondant, valable une fois pendant 7 jours ; la note dit pour qui |
| `/proprietaire` (`/owner`) | Une invitation pour un propriétaire de plus, valable une fois pendant 24 h |
| `/invitations` | Les invitations : numéro, note, dates, utilisée (par qui) ou non |
| `/revoquer N` (`/revoke`) | Annule l'invitation N si elle n'a pas servi |
| `/proprietaires` (`/owners`) | Les propriétaires |
| `/correspondants` (`/correspondents`) | Les correspondants |
| `/retirer <empreinte>` (`/remove`) | Délie un propriétaire ou un correspondant ; le dernier propriétaire reste |
| `/joindre <lien>` (`/join`) | Entre dans un serveur (un lien de serveur seul suffit) ou un canal privé |
| `/joindre #nom [mot de passe]` | Entre dans un canal simple, public ou à mot de passe |
| `/joindre geo:<geohash>` | Entre dans un canal de lieu |
| `/groupes` (`/groups`) | Les groupes |
| `/quitter <groupe>` (`/leave`) | Quitte un groupe |
| `/groupe <groupe>[#canal] <ordre>` (`/group`) | Un ordre à exécuter dans ce groupe |
| `/aide` | La liste |

Pour `/groupe`, un serveur se désigne par son nom (casse libre) ou le début de son
identifiant (4 caractères au moins) ; un nom avec des espaces va entre guillemets. Le canal
peut être omis quand le serveur n'en a qu'un. Un canal simple se désigne par `#nom` : un
canal public où le nœud n'est pas encore est d'abord rejoint, comme avec `/joindre #nom`.
Un nom proche d'un groupe connu (une lettre de différence, deux lettres inversées, `o` pour
`0`, ou un lieu avec une lettre qu'aucun geohash n'a) n'est ni rejoint ni commandé : le pont
donne le nom connu et la commande à renvoyer. `/quitter` fait de même.
L'ordre va à Ouroboros comme un message du propriétaire. Sa réponse revient au
propriétaire en privé. Elle n'est publiée dans le canal que si l'ordre demande d'y dire,
d'y répondre ou de s'y présenter : Ouroboros la commence alors par `[public]`, et le pont
publie le texte qui suit. Le propriétaire reçoit en privé l'identifiant du message b2 et le
texte publié, ou l'erreur du nœud. Une marque oubliée ne publie jamais rien.

Un propriétaire peut aussi inviter le nœud à un serveur depuis l'app : le serveur envoie
son invitation au nœud, et le pont la suit quand elle vient d'un propriétaire.

## Ce qu'il faut

- Ouroboros 7.13.3 ou plus récent (PluginAPI 2.7 ou plus), sur macOS ou Linux.
- Un nœud b2 sur le même ordinateur, sous le même compte (`b2 run`), avec sa propre
  identité. Le pont lance `b2 mcp --allow-send` à côté, et rien de plus : jamais
  `--allow-admin` ni `--allow-panic`. Laissez le réglage « nouveaux correspondants
  privés » du nœud sur « accepter » : le nœud ne connaît pas les codes d'invitation du
  pont.

## Installer

1. Copiez le skill dans le dossier de données d'Ouroboros :

   ```sh
   cp -R skill/b2_bridge ~/Ouroboros/data/skills/external/
   ```

   (Prenez votre dossier si vous avez réglé `OUROBOROS_DATA_DIR`.)
2. Dans Ouroboros, ouvrez **Skills**. Trouvez **b2 (NodusRetis)**.
3. Faites relire le skill, ou choisissez **Skip review** si vous faites confiance à ces
   fichiers.
4. Activez le skill. Acceptez les permissions demandées : envoyer les messages des
   propriétaires dans le fil (`inject_chat`), lire les réponses du fil (`chat.outbound`)
   et amener correspondants et groupes au lieu b2 (`presence`).
5. Sur l'ordinateur d'Ouroboros, sous le compte du nœud, signez une fois les invitations
   (un ordre d'administration de b2, celui de l'administrateur) :

   ```sh
   python3 tools/invite.py
   ```

   La commande garde les deux manifestes signés dans le dossier d'état du skill et
   affiche une invitation de propriétaire. Relancez-la quand les relais du nœud changent.
   Options : `--state <dossier>`, `--b2 <programme>`, `--home <B2_HOME>`.
6. Ouvrez l'invitation de propriétaire sur votre téléphone (toucher le lien ou le
   scanner). L'app montre le service avec 👑. Écrivez-lui.
7. Dans Ouroboros, ouvrez **Places**. Ajoutez **b2**, compte entier, une fois. Le lieu
   démarre **Silencieux** ; passez-le en **Actif**. Ouroboros ne se réveille pour les
   correspondants et les groupes que si sa conscience est allumée (`/bg start`).

Après une mise à jour du skill, redémarrez Ouroboros : le processus qui exécute les
outils garde l'ancien code jusque-là.

## Réglages

| Réglage | Défaut | Sens |
| --- | --- | --- |
| Propriétaires à la main | aucun | Empreintes b2 de propriétaires, en plus de ceux liés par invitation. |
| Programme b2 | `b2` | Le programme b2, trouvé dans le PATH. |
| Dossier de données b2 | celui de b2 | Le dossier du nœud (`B2_HOME`). |
| Nom dans b2 | `Ouroboros` | Le nom dans les invitations et le welcome. |
| Marque du propriétaire | `👑` | Après le nom pour les propriétaires ; vide pour aucune. |
| Langue | `fr` | La langue des réponses du pont : `fr` ou `en`. |
| Types d'image lus par le modèle | vide | Les types d'image donnés au modèle, séparés par des espaces. Vide : tous les types d'image. Ce qu'un modèle lit dépend du modèle : s'il refuse un type (par exemple SVG), listez seulement ceux qu'il lit. |

Un serveur lancé par un service peut les donner par l'environnement :

```sh
# B2_BRIDGE_OWNERS="<fp1> <fp2>"      # défaut : aucun
# B2_BRIDGE_COMMAND=b2                 # défaut : b2
# B2_BRIDGE_HOME=                      # défaut : le dossier de b2
# B2_BRIDGE_NAME=Ouroboros             # défaut : Ouroboros
# B2_BRIDGE_OWNER_MARK=👑              # défaut : 👑
# B2_BRIDGE_LANGUAGE=fr                # défaut : fr
# B2_BRIDGE_IMAGE_TYPES=               # défaut : vide, tous les types d'image vont au modèle ;
#                                      # ex. "image/png image/jpeg" quand le modèle refuse les autres
```

Une valeur enregistrée dans les réglages l'emporte sur l'environnement.

## Fonctionnement

- Une tâche supervisée lance `b2 mcp --allow-send` et lit les événements du nœud avec une
  longue attente (`b2_events`, `wait_ms`). Elle garde le numéro du dernier événement traité
  (`cursor.json` dans le dossier d'état du skill). Après un redémarrage, elle ne perd rien
  et ne répète rien. Au tout premier démarrage, elle saute l'historique gardé par le nœud.
- Un message d'un propriétaire part vers `POST /chat/inject` de l'hôte, avec le transport
  `{"kind": "b2", "conversation_id": <empreinte>}` et l'identifiant du message b2. Si
  l'hôte ne le prend pas tout de suite, le même message repart plus tard ; l'hôte joint une
  livraison répétée à la première.
- Un abonné à `chat.outbound` renvoie les réponses de cette conversation avec
  `b2_private`, en morceaux de 2 000 caractères au plus. Les notes de progression et les
  cartes d'aides restent dans la fenêtre.
- Un message d'un correspondant ou d'un groupe rejoint part vers `POST /presence/turn` de
  l'hôte, comme événement du lieu b2 (compte : l'empreinte du nœud ; conversation :
  l'empreinte, ou l'identifiant du canal). En groupe, l'auteur est le contact B2 ou la clé
  d'identité vérifiée par b2, sinon l'identifiant de pair (marqué alors non authentifié).
- La réponse d'un tour est la parole du lieu : `b2_reply` n'est pas déclaré comme la
  porte de parole du lieu, donc l'hôte donne au pont la réponse finale du tour. Le pont
  publie chaque sortie choisie (résultat `message`) une seule fois, selon son
  `output_ref`, et interroge le travail encore en cours (`GET /presence/work/{ref}`,
  toutes les 3 s, une heure au plus). Seules les références des sorties sont gardées, en
  mémoire : un redémarrage arrête le suivi du travail en cours.
- Invitations : `tools/invite.py` garde les manifestes (`manifests.json`) ; chaque
  invitation est un manifeste avec un code neuf, et `people.json` ne garde que le SHA-256
  du code, avec les propriétaires, les correspondants et les groupes.
- L'outil `b2_reply` (pour parler de sa propre initiative) écrit avec `b2_private` ou `b2_send`. Il vérifie que la conversation
  est celle d'un correspondant ou d'un groupe rejoint, et n'écrit jamais à un
  propriétaire. Quand l'hôte exécute les outils dans un
  autre processus, l'outil ouvre son propre `b2 mcp --allow-send`, le temps de l'envoi.

## Développer

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q          # tests, avec un faux nœud b2 (tests/fake_b2.py)
reuse lint                              # en-têtes de licence
```

Les tests n'ont besoin ni de nœud b2, ni d'Ouroboros, ni de réseau.

## Licence

GPL-3.0-or-later. Voir [`LICENSE`](LICENSE). Ouroboros est sous licence MIT ; ce skill est
une œuvre séparée qui utilise son interface de plugins.
