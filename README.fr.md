# r-ouroboros-b2

Un pont entre [Ouroboros](https://github.com/razzant/ouroboros) et **b2**, le cœur de la
messagerie décentralisée NodusRetis. Le propriétaire parle avec Ouroboros en messages
privés b2, depuis un téléphone ou tout nœud b2. Version anglaise : [`README.md`](README.md).

Le pont est un **skill d'extension** d'Ouroboros (`skill/b2_bridge/`). Il ne modifie pas
Ouroboros. Il fonctionne comme le pont Telegram livré avec Ouroboros.

## Ce qu'il fait (version 0.1)

- Vos messages privés au nœud b2 d'Ouroboros entrent dans le fil d'Ouroboros, comme si
  vous les tapiez dans la fenêtre. Vos photos entrent comme images.
- Les réponses d'Ouroboros à ces messages vous reviennent dans b2.
- Les commandes du propriétaire marchent comme dans la fenêtre (`/status`, `/panic`…). La
  première commande « / » lie votre conversation b2 comme fil du propriétaire ;
  envoyez-la une seconde fois pour l'exécuter.
- Vous seul êtes entendu : le pont lit seulement les messages privés de vos empreintes b2
  (une par appareil : téléphone, ordinateur). Il compte les messages privés des autres et ne les lit pas. Il ne lit ni les
  groupes ni les canaux.
- Il ne garde aucun message : ni sur disque, ni dans les journaux.

Version suivante : groupes et correspondants, avec les « Places » d'Ouroboros.

## Ce qu'il faut

- Ouroboros 7.13 ou plus récent (PluginAPI 2.4 ou plus), sur macOS ou Linux.
- Un nœud b2 sur le même ordinateur, sous le même compte (`b2 run`), avec sa propre
  identité. Le pont lance `b2 mcp --allow-send` à côté, et rien de plus : jamais
  `--allow-admin` ni `--allow-panic`.
- Vos empreintes : le pont n'écoute qu'elles. Votre appli entre en contact avec le nœud
  d'Ouroboros en ouvrant son invitation (étape 6).

## Installer

1. Copiez le skill dans le dossier de données d'Ouroboros :

   ```sh
   cp -R skill/b2_bridge ~/Ouroboros/data/skills/external/
   ```

   (Prenez votre dossier si vous avez réglé `OUROBOROS_DATA_DIR`.)
2. Dans Ouroboros, ouvrez **Skills**. Trouvez **b2 (NodusRetis)**.
3. Faites relire le skill, ou choisissez **Skip review** si vous faites confiance à ces
   fichiers.
4. Activez le skill. Acceptez les deux permissions demandées : envoyer vos messages dans
   le fil (`inject_chat`) et lire les réponses du fil (`chat.outbound`).
5. Ouvrez les réglages du skill (**Settings → Skill settings → b2 (NodusRetis)**). Entrez
   l'empreinte de **chacun de vos** appareils b2 : 64 caractères hexadécimaux chacune,
   séparées par des espaces ou des lignes. Choisissez **Save**.
6. Sur l'ordinateur d'Ouroboros, créez l'invitation du nœud (un ordre d'administration de
   b2, le vôtre) :

   ```sh
   b2 service invite --name Ouroboros --kind agent
   ```

   Ouvrez son lien sur votre téléphone (ou scannez son QR code). L'appli montre
   **Ouroboros** comme conversation privée ; le pont répond `welcome` à son `hello`.
7. Écrivez à **Ouroboros** dans cette conversation.

## Réglages

| Réglage | Défaut | Sens |
| --- | --- | --- |
| Empreintes b2 du propriétaire | aucun (obligatoire) | Les empreintes de vos appareils b2, une par appareil. |
| Programme b2 | `b2` | Le programme b2, trouvé dans le PATH. |
| Dossier de données b2 | celui de b2 | Le dossier du nœud (`B2_HOME`). |
| Nom dans b2 | `Ouroboros` | Le nom donné à l'invitation du nœud (`b2 service invite --name`). |

Un serveur lancé par un service peut les donner par l'environnement :

```sh
# B2_BRIDGE_OWNERS="<fp1> <fp2>"      # pas de défaut : obligatoire
# B2_BRIDGE_COMMAND=b2                  # défaut : b2
# B2_BRIDGE_HOME=                       # défaut : le dossier de b2
# B2_BRIDGE_NAME=Ouroboros             # défaut : Ouroboros
```

Une valeur enregistrée dans les réglages l'emporte sur l'environnement.

## Fonctionnement

- Une tâche supervisée lance `b2 mcp --allow-send` et lit les événements du nœud avec une
  longue attente (`b2_events`, `wait_ms`). Elle garde le numéro du dernier événement traité
  (`cursor.json` dans le dossier d'état du skill). Après un redémarrage, elle ne perd rien
  et ne répète rien. Au tout premier démarrage, elle saute l'historique gardé par le nœud.
- Un message du propriétaire part vers `POST /chat/inject` de l'hôte, avec le transport
  `{"kind": "b2", "conversation_id": <empreinte>}` et l'identifiant du message b2. Si
  l'hôte ne le prend pas tout de suite, le même message repart plus tard ; l'hôte joint une
  livraison répétée à la première.
- Un abonné à `chat.outbound` renvoie les réponses de cette conversation avec
  `b2_private`, en morceaux de 2 000 caractères au plus. Les notes de progression et les
  cartes d'aides restent dans la fenêtre.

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
