# FQI-002 — Rapport de capacité historique (métadonnées uniquement)

Généré le 2026-12-14 dans le worktree temporaire `Fincept-FQI-002-04`
(base `f99aa8e`). Aucune bougie, aucun prix, aucun indicateur lu.

## Exécutions

1. Self-test fixture de la sonde (`capacity_probe.py --selftest-fixture`) :
   5/5 PASS — catalogue compté, préférés d’abord, profondeur
   `NOT_VERIFIABLE_WITH_METADATA_ONLY`, aucun login émis, digest stable.
2. Sonde directe `MetaTrader5` (sans `--allow-timestamp-probe`) :
   exit 0 mais catalogue vide (initialize silencieuse) — voir bloqueur.
3. Voie MCP officielle : terminal **verrouillé (PIN)** —
   `ui_overview` répond « LOCKED … Nothing can be operated until the
   user unlocks it ». Aucune sonde live n’a donc été exécutée.

## Manifeste produit

`fincept-qt/scripts/custom/tools/capacity_output/capacity_manifest.json`
(SHA-256 b574185c5768eb81190fdad9f594686f06d10d5b85c215e19ad07c2d2662cb02)
— artefact de l’échec d’accès (0 symbole), conservé comme preuve, pas
comme mesure.

## Par instrument

Aucune ligne mesurée ce jour : `NOT_VERIFIABLE_WITH_METADATA_ONLY` pour
tous les couples symbole/timeframe visés (EURUSD, GBPUSD, USDJPY, XAUUSD,
Volatility 75/100, Crash 500, Boom 500, Step, Jump 50, puis catalogue).
Aucune date de première bougie ni aucun nombre de bougies n’est inventé.

## Bloqueurs (décideur)

- Déverrouiller Fincept (PIN) puis, au choix : (a) relancer cette sonde
  via l’IPC au même niveau d’élévation, ou (b) autoriser la sonde
  d’horodatage (`--allow-timestamp-probe`, autorisation distincte) pour
  mesurer la profondeur par horodatages seuls, prix jetés.
- Régénérer le jeton MCP exposé le 2026-12-14.
- Lancer le workflow manuel sur le HEAD voulu et fournir l’ID du run.

## Ce que la sonde prouve déjà

Le chemin métadonnées-seules fonctionne en fixture ; la période
consommée 2025-12-12 → 2026-12-12 est exclue par construction de toute
collecte future ; aucune écriture MT5 n’existe dans le code de la sonde.
