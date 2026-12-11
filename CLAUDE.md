# CLAUDE.md

Les consignes communes à tous les agents sont dans `AGENTS.md`, importé ici :

@AGENTS.md

## Propre à Claude Code

- Réponds au propriétaire en français.
- Descriptions de PR en français, style STE, pour un humain.
- Dépôt public : vérifie avant chaque push qu'aucune empreinte b2, aucun nom d'hôte ni
  aucune clé n'apparaît dans le diff.
- Avant un push qui change du code, lance l'agent `code-quality`
  (`.claude/agents/code-quality.md`) et corrige ce qu'il trouve.
