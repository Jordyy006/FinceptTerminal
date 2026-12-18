# FQI-002-09 Lot E (suite) - Familles à états : Drift Switch montre une structure

Statut : **descriptif uniquement** (même discipline que le Lot E v1).
Collecte : exports de calibration déjà collectés élargis le 2026-12-17 via
Finset (`PRE-FNCPT-002-synth-stateful`, manifeste à côté des CSVs ;
fenêtre gelée identique). Script : `generator_properties.py` (skip documenté
des séries vides). Sortie : `generator_properties_v1.json` dans ce dossier
(famille de tests régénérée pour ce lot : 320 tests, Holm sur la famille).

## Catalogue MT5 réel (vérifié par énumération le 2026-12-17)

| Famille | Symboles au catalogue | Avec données dans la fenêtre |
|---|---|---|
| Crash (100/150/200/300/500/600/900/1000, 50/99…) | 17 | 6 |
| Boom (idem) | 17 | 6 |
| Crash Boom Flip | 4 | 0 (séries vides dans la fenêtre) |
| Multi Step / Step Index | 15 | 9 |
| Drift Switch Index 10/20/30 | 3 | 3 |
| Range Break 100 / 200 | 2 | 1 (200 : `copy_rates_range` échoue, exclu) |
| Skew Step (4/5 × Up/Down) | 4 | 4 |
| Daily Reset | **0** | absent du catalogue de ce courtier |

43 symboles résolus, 28 avec M15 dans la fenêtre, 15 vides (lancements
postérieurs probables : Boom/Crash 50/99/100/200, Crash Boom Flip,
Step 1000/1500/2000).

## Résultat : Drift Switch a une mémoire estimable

| Symbole | ACF r lag1 | ACF r lag2 | VR(2) | VR(5) | VR(10) | ACF \|r\|1 |
|---|---|---|---|---|---|---|
| Drift Switch 10 | +0,114 (Holm≈0) | - | 1,115 (Holm≈0) | 1,199 (2e-05) | - | 0,065 (Holm≈0) |
| Drift Switch 20 | +0,161 (Holm≈0) | +0,056 (Holm≈0) | 1,163 (Holm≈0) | 1,355 (Holm≈0) | 1,413 (9e-05) | 0,088 (Holm≈0) |
| Drift Switch 30 | +0,127 (Holm≈0) | +0,072 (Holm≈0) | 1,114 (Holm≈0) | 1,327 (Holm≈0) | 1,395 (3e-04) | 0,036 (5e-04) |

Interprétation (mécanisme, pas une stratégie) : les Drift Switch alternent
des régimes de dérive (≈10/20/30 min selon l'indice, description catalogue).
À l'intérieur d'un régime, les rendements M15 successifs partagent le même
drift ⇒ autocorrélation positive au lag 1 (et 2 pour 20/30) et ratios de
variance > 1 qui croissent avec q. C'est exactement la signature mesurée.
Les autres familles testées (Crash, Boom, Step, Skew, Range Break 100)
ne montrent **aucune** structure significative après Holm dans ce lot
(hors le clustering de volatilité des réels, déjà rapporté au Lot E v1 :
EURUSD/GBPUSD/XAUUSD abs_acf significatifs).

## Hypothèse future (NON testée ici, fenêtre contaminée)

« Sur Drift Switch, un détecteur de régime (drift récent estimé sur
barres closes) suivi en continuation tant que le régime estimé persiste,
avec sortie sur bascule détectée, capture une partie de l'autocorrélation
lag1. » À pré-enregistrer dans un protocole futur (paramètres figés avant
lecture, tranche vierge, multiplicité recomptée) - **pas** à tester sur
cette fenêtre de calibration déjà regardée.
