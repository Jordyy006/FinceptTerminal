# PRE-FNCPT-001 — Addendum n°2 du 2026-12-13 (hors gel, ne modifie aucun fichier gelé)

## Lecture autorisée défectueuse (unités de spread)

La lecture unique autorisée du 2026-12-13 (`read_utc`
2026-12-13T14:04:32Z, exit 0, jeton réel du décideur) a produit :

- synthetic : NO_EDGE, 4526 trades, mean_r -131,70, borne inf. -181,81,
  p95 bruit -131,66, drawdown -596 071 R ;
- real : NO_EDGE, 2215 trades, mean_r -30 379,44, borne inf. -35 890,41,
  p95 bruit -30 379,42, drawdown -67 290 406 R ;
- overall_status NO_EDGE.

Ces ordres de grandeur sont impossibles en R par trade. Cause établie sur
les métadonnées : les médianes de spread sont en **points** (protocole §5 :
« 1 à 1 224 points », point par instrument dans les specs ; EURUSD médiane
2,0 pt, point 1e-05 ; Volatility 75 médiane 1224 pts, point 0,01), et le
runner a déduit `(spread + 2 × slippage) / risk` avec le spread en points
comme s'il était en unités de prix (conversion points × point omise dans
`collect`). Le swap, lui, était correctement converti. Les tests
synthétiques du harnais utilisaient des coûts en unités de prix, donc le
défaut n'y était pas exercé. Le rapport `validation_read_20261213.json` et
`validation_read_stdout_20261213.txt` sont conservés intacts comme preuves
de cette exécution défectueuse.

Observation consignée sans valeur de verdict : les écarts au p95 du bruit
(-0,039 R synthétique, -0,029 R réel) sont quasi nuls parce que le coût,
identique par trade entre règle et référence aléatoire, s'annule dans la
différence. Aucun verdict contrefactuel n'en est déduit.

## Décision du décideur (2026-12-13)

Lecture déclarée **nulle** : la mesure définie au §5 n'a jamais été
effectuée. Relance corrigée autorisée aux conditions ci-dessous.

## Conditions de la relance corrigée

1. Correctif : spread prix = médiane (points) × point de l'instrument,
   appliqué identiquement aux trades de règle et à la référence aléatoire ;
   test unitaire d'unités ajouté au self-test du runner.
2. Re-revue indépendante du runner corrigé PASSED.
3. Pin mis à jour (nouveau `harness_commit`, hashes, `reviewed_by`).
4. Une seule commande de relance, jeton daté distinct (suffixe `_R2`),
   sorties sous noms distincts (`validation_read_corrected_20261213.json`,
   `validation_read_corrected_stdout_20261213.txt`) sans écraser les
   preuves du run défectueux.
5. Le journal §13 consigne les deux exécutions et les deux addenda.
