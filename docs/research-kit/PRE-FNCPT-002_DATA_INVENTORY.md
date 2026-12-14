# PRE-FNCPT-002 — Inventaire des données et plan de collecte (à autoriser)

## Déjà lu / consommé (à ne jamais relire pour 002)

- Snapshot `SMC-LONG-HISTORY` (25 instruments visibles, cutoff
  2026-12-12, calibration + validation PRE-FNCPT-001 consommée).
- Toute tranche couverte par PRE-FNCPT-001 (2025-12-12 → 2026-12-12)
  est **consommée** pour ce protocole : aucun backtest confirmatoire,
  aucune réutilisation comme validation de 002.

## Sources disponibles

- **MT5 via Fincept (read-only)** : provider `mt5_provider.py`
  (`--symbols`, bougies par TF), mêmes élévations Fincept/MT5 requises.
- Catalogue visible au moment de la collecte (la liste fait foi, pas une
  liste figée a priori).

## Données nouvelles requises

Collecte **forward** postérieure au gel du protocole :

1. Cutoff de départ explicite ; exports M15 + TF de confirmation de
   chaque hypothèse, profondeur à fixer au gel (ex. 12 mois M15).
2. Manifeste par fichier : nom, TF, SHA-256, nombre de bougies, première/
   dernière horodatage, erreurs = 0 exigé ou exclusion déclarée.
3. Contrôles : bougies ouvertes signalées jamais utilisées en signal,
   trous datés, offset serveur mesuré par session (jamais supposé),
   spreads médians recalculés sur la nouvelle fenêtre.
4. Specs compte/instrument relues à la collecte (point, tick size/value,
   swaps) ; identifiants de compte **exclus** des artefacts publiés.

## Schéma d’export attendu

CSV aligné sur l’existant : `symbol,timeframe,timestamp_utc,open,high,
low,close,volume,spread_points,real_volume` + `manifest.json` (hashes) +
`account_and_instrument_specs.json` rédigé (sans login) +
`median_spreads.json`. Validation scellée par le verrou du harnais
(provenance + jeton à usage unique) jusqu’à la lecture unique autorisée.

## Bloqueur documenté

Tant que la collecte n’est pas autorisée (mission FQI-002-01, lot D) :
aucune donnée nouvelle n’est lue ; les périodes ci-dessus restent des
intentions, pas des faits.
