# FQI-002-04C — Porte de gel PRE-FNCPT-002 (documentaire, aucun gel effectué)

Statut : préparation de la porte. Aucune collecte réelle, aucune lecture
de validation, aucun gel tant que les cases ci-dessous ne sont pas
approuvées par le décideur.

## G0 — Base

- [x] HEAD de référence vérifié (`f99aa8e` sur `main` au départ du lot).
- [x] Arbre de `main` propre après archivage des restes (manifeste SHA-256).
- [x] Collecteur prouvé sur fixtures (04A, 18/18) et bootstrap synchronisé
  prouvé sur portefeuilles synthétiques (04B, 16/16).
- [x] Run CI `build-cpp.yml` rattaché par SHA : 49486223441 vert sur `f99aa8e`.
- [ ] Jeton MCP exposé régénéré dans l'app (action décideur, en attente).
- [x] Protection de branche `main` active et vérifiée (Windows x64 requis, strict, admins contraints).

## G1 — Recherche (gel de PRE-FNCPT-002)

- [x] Dates UTC calibration/embargo 24 h/validation inscrites dans
  `PRE-FNCPT-002_FROZEN.md` (calibration 2025-06-12 → 2025-12-12).
- [x] Univers figé : catalogue hashé, éligibilité et exclusions écrites.
- [x] Nombres gelés : alpha/test 0,008333 (N=6 définitif), trades min
  effectif (formule gelée, calcul en fin de calibration), percentile 99,
  blocs 7 jours, graine 20261215, géométrie commune.
- [x] Candidat confirmatoire : règle de sélection calibration écrite,
  verrouillage par hash avant validation.
- [x] Approbation écrite datée du décideur + gel daté le 2026-12-15
  (« Termine G1 et G2 »), document dans le worktree de mission.

## G2 — Collecte (après gel uniquement)

1. [x] Adaptateur MT5 read-only à plage fixe écrit et testé sur fixtures
   (`mt5_collector_adapter.py`, 8/8 ; aucun `order_*` appelé).
   Preuve de conformité réelle (terminal ouvert) : **en attente** —
   un test fixture ne vaut pas preuve MT5 réel.
2. [ ] Collecte forward uniquement (aucune tranche déjà lue), manifeste
   SHA-256, specs rédigées sans identifiants de compte — **non démarrée,
   autorisation distincte requise**.
3. [ ] Calibration seule pour comparer H1/H2/H3 ; validation scellée
   (jeton lié à usage unique) jusqu'à la lecture autorisée.

## Bloqueurs résiduels avant G1

- Preuves de conformité du collecteur réel (terminal déverrouillé,
  élévations alignées) — fixtures ne valent pas preuve MT5.
- Calcul de puissance chiffré pour le minimum effectif de trades.
- Politique de priorité des entrées simultanées au-delà de la capacité.
- Rendu NO_EDGE vérifié sur une vraie qualification Monitor.
- Tests live agents (20 runs) : résultats persistants d’abord.

## Commande future (non exécutée ici)

Collecte autorisée seulement après gel, via le collecteur audité avec
plage UTC explicite et manifeste — aucune commande de collecte n’est
déclenchée par ce document.
