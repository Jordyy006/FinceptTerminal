# FQI-002-04C — Porte de gel PRE-FNCPT-002 (documentaire, aucun gel effectué)

Statut : préparation de la porte. Aucune collecte réelle, aucune lecture
de validation, aucun gel tant que les cases ci-dessous ne sont pas
approuvées par le décideur.

## G0 — Base

- [x] HEAD de référence vérifié (`f99aa8e` sur `main` au départ du lot).
- [x] Arbre de `main` propre après archivage des restes (manifeste SHA-256).
- [x] Collecteur prouvé sur fixtures (04A, 18/18) et bootstrap synchronisé
  prouvé sur portefeuilles synthétiques (04B, 16/16).
- [ ] Run CI `build-cpp.yml` rattaché par SHA au HEAD gelé (à confirmer).
- [ ] Jeton MCP exposé régénéré dans l’app (action décideur).
- [ ] Protection de branche `main` (décision séparée).

## G1 — Recherche (gel de PRE-FNCPT-002)

- [ ] Dates UTC calibration/embargo 24 h/validation inscrites (après
  preuves collecteur, avant première collecte).
- [ ] Univers figé : catalogue hashé, éligibilité et exclusions écrites.
- [ ] Nombres gelés : alpha/test 0,01 (N=5), trades min effectif
  (max(200, puissance 80 % pour +0,10 R)), percentile 99, blocs 7 jours,
  graine 20261215, géométrie commune (§4 de la spécification).
- [ ] Candidat confirmatoire : règle de sélection calibration écrite,
  verrouillage par hash avant validation.
- [ ] Approbation écrite datée du décideur + commit de gel daté.

## G2 — Collecte (après gel uniquement)

1. Adaptateur MT5 read-only à plage fixe (aucun `order_*`), audité.
2. Collecte forward uniquement (aucune tranche déjà lue), manifeste
   SHA-256, specs rédigées sans identifiants de compte.
3. Calibration seule pour comparer H1/H2/H3 ; validation scellée
   (jeton lié à usage unique) jusqu’à la lecture autorisée.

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
