# FQI-002-05 — Rapport consolidé (historique + forward, métadonnées seules)

## 1. HEAD et état Git

- Départ et fin : `f99aa8e06006b34620079ad4723766c4bdb48adb` (détaché),
  worktree `Fincept-FQI-002-04`, aucun commit/push/merge.
- `main` local inchangé pendant le lot.

## 2. Fichiers créés dans ce lot

- `fincept-qt/scripts/custom/tools/capacity_probe.py`
- `fincept-qt/scripts/custom/tools/power_calc.py`
- `fincept-qt/scripts/custom/tools/capacity_output/capacity_manifest.json`
- `FQI-002-HISTORICAL_CAPACITY_REPORT.md`
- `FQI-002-05_PROPOSALS.md`
- `FQI-002-05_REPORT.md` (ce rapport)

## 3. Tests réellement exécutés

- Sonde fixture : 5/5 PASS.
- Calculateur de puissance : self-test PASS (sigma dérivé de la
  géométrie ; N(0,10 R, α=0,01, 80 %, p=1/3) ≈ 1 000).
- Rejeu 04A/04B au départ du lot : 18/18 et 16/16 verts
  (voir `FQI-002-04AB_REPORT.md`).

## 4. Résultats chiffrés

- Sonde live directe : catalogue vide (IPC silencieuse) ; manifeste
  conservé comme preuve d’échec d’accès, SHA b574185c….
- MCP officiel : terminal verrouillé (PIN) — aucune sonde live exécutée.
- Puissance (formule fermée, σ dérivé) : à effet +0,10 R et p≈1/3,
  N ≈ 2 008 trades/test à α=0,01/80 % — l’ordre de grandeur 001
  (≈200/instrument réel sur 6 mois, 2 215 réel poolé) montre que le
  seuil fixe de 200 est arbitraire ; le calcul par périmètre reste à
  figer au gel avec la dépendance (voir propositions).

## 5. Points non vérifiables

- Profondeur historique par instrument/timeframe
  (`NOT_VERIFIABLE_WITH_METADATA_ONLY` sans autorisation horodatage).
- Disponibilité d’un historique pré-2025-12-12 continu de 6 mois.
- Rendu NO_EDGE sur qualification réelle ; runs d’agents (20) ;
  run CI rattaché à un SHA précis.

## 6. Décisions prises vs propositions

- **Décidé (existant)** : historique + forward, métadonnées seules,
  période consommée exclue, D-6 active, aucun gel/collecte dans ce lot.
- **Proposé (à approuver)** : comptage H1 dans la multiplicité, seuil
  coût/stop 0,15 R, ordre atomique des entrées simultanées, formule du
  benchmark, audit de fuite synthétique, définition de `PROMISING`,
  module expérimental H2/H3 séparé.

## 7. Bloqueurs avant gel (FQI-002-04C)

1. Déverrouillage Fincept + sonde live (métadonnées, puis horodatage
   seulement si autorisé séparément).
2. Adaptateur collecteur réel audité (après gel).
3. Calcul de puissance par périmètre avec dépendance.
4. Dates UTC des fenêtres ; catalogue hashé.
5. Approbation écrite du décideur sur les propositions ci-dessus.
