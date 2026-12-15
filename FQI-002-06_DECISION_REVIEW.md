# FQI-002-06 — Revue décisionnelle (consolidation des décisions du décideur)

Relecture intégrale de `FQI-002-05_PROPOSALS.md` faite avant rédaction.
Aucun accès MT5/MCP, aucune sonde, aucun gel dans ce lot.

## Décisions consolidées

| Sujet | Décision retenue |
|---|---|
| Multiplicité H1 | Compter chaque essai réellement effectué ; NP total à figer (5 ou 6) |
| Coût/stop | 0,15 R = seuil candidat à tester en calibration, jamais ajusté après validation |
| Entrées simultanées | Groupe atomique, ordre déterministe indépendant du symbole (heure, prix, symbole), refus journalisés |
| Benchmark | Formule fixe : breakout H1 20 barres, sens SMA20 H4, stop ATR14 H1, cible 2R, coûts identiques |
| Audit synthétiques | Obligatoire si positif, avant tout `VALIDATED` |
| `PROMISING` | Calibration positive sans validation complète ; confirmation = tranche vierge + protocole gelé + multiplicité recomptée |
| H2/H3 | Module expérimental séparé et versionné, moteur SMC inchangé |
| XAUUSD | Descriptif recommandé (N inatteignable à effet raisonnable) |
| Validation Forex | 12 mois envisagés (puissance), à figer après sonde |

## Stratégie historique + forward (périodes interdites)

- Interdite définitivement : 2025-12-12 → 2026-12-12 (consommée, 001).
- Calibration candidate : historique antérieur au 2025-12-12, seulement
  après autorisation de lecture et preuves de disponibilité.
- Validation : données futures post-gel, jamais consultées avant
  l’échéance autorisée. La discontinuité historique/forward est
  documentée (régimes non nécessairement continus).

## Critères PROMISING / VALIDATED

- `PROMISING` : borne inférieure calibration > 0, validation non lue ou
  robustesse incomplète ; n’ouvre ni paper trading ni exécution.
- `VALIDATED` : borne inférieure validation > 0 au alpha corrigé,
  percentile 99 du hasard dépassé, drawdown ≤ seuil gelé, trades ≥ N
  effectif, stabilité + sensibilité + coûts dégradés verts, audit de
  fuite clos (synthétiques). Aucun agent ne promeut.

## Modifications nécessaires à PRE-FNCPT-002 (pour le gel)

Voir `FQI-002-06_GATE_MATRIX.md` : valeurs chiffrées restantes
(dates UTC, N par périmètre après dépendance, seuil coût/stop final,
comptage H1), preuves collecteur réel, puis approbation écrite datée.
