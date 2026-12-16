# FQI-002-07 — Revue finale des portes avant gel (documentaire)

Calendrier provisoire (dates UTC à figer après preuves collecteur,
avant toute collecte) :

| Segment | Durée | Règle |
|---|---|---|
| Calibration historique | 6 mois, avant 2025-12-12 | seulement si disponibilité prouvée (sonde horodatage autorisée) |
| Période interdite | 2025-12-12 → 2026-12-12 | consommée (001), jamais relue |
| Embargo | 24 h après gel/collecte | anti-chevauchement |
| Validation synthétiques | 6 mois forward | N≈2 094 atteignable (~3 mois de cadence 001) |
| Validation Forex | 9-12 mois forward | Δ=+0,15 R, N≈930-1 400 avec dépendance |
| XAUUSD | parallèle | descriptif uniquement |

Dépendances : sonde horodatage → capacité historique → dates gelées →
collecte calibration → sélection candidat → gel du candidat → collecte
validation → lecture unique autorisée.

| Porte | État | Manque avant gel |
|---|---|---|
| G0 base | partielle | run CI rattaché au SHA ; jeton MCP régénéré ; protection `main` |
| G1 protocole | spécification complète (07) | dates UTC, N figés par périmètre, approbation écrite datée |
| G2 collecte | non démarrée | adaptateur réel audité + autorisation distincte |
| G3 validation | non démarrée | candidat verrouillé + instruction datée |

Aucun gel n’est effectué par ce document. D-6 intégrale.
