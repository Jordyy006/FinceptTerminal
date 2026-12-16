# PRE-FNCPT-002 — Protocole gelé (G1)

Statut : **GELÉ le 2026-12-15** sur autorisation du décideur
(« Termine G1 et G2 »). Ce document fige les règles ; aucune collecte
n’est autorisée par le seul gel (voir §8).

## 1. Périmètres et tests (N = 6)

Alpha familial 0,05 ; alpha/essai = 0,05/6 = 0,008333.
Essais : 001-a, 001-b (historiques, consommés), 002-S synthétiques
(Δ=+0,10 R), 002-F Forex (Δ=+0,15 R), 002-X XAUUSD (descriptif compté,
jamais promu), 002-H1 variante H1/H4 (confirmatoire seulement si
retenue en calibration). Aucun slot redistribué ; tout essai
supplémentaire exige un amendement avant lecture.

## 2. Fenêtres UTC (dates arrêtées)

| Segment | Fenêtre UTC |
|---|---|
| Calibration historique | 2025-06-12T00:00:00Z → 2025-12-12T00:00:00Z |
| Période interdite | 2025-12-12 → 2026-12-12 (consommée 001, jamais relue) |
| Collecte validation | à partir du gel, forward uniquement |
| Embargo | 24 h avant chaque lecture de validation |
| Validation synthétiques | 6 mois forward après embargo |
| Validation Forex | 12 mois forward après embargo |
| XAUUSD | descriptif en parallèle |

La discontinuité calibration/validation est assumée et documentée.

## 3. Puissance et N effectif

Formule gelée (registre §2) : N_min calculé à la fin de la calibration
avec sigma_cal et facteur de dépendance estimé selon le critère de
distinction écrit au registre §3. À défaut de N atteint :
`INSUFFICIENT_DATA`, jamais rejet ni promotion.

## 4. Géométrie et coûts

M15 déclenchement ; H1/H4 confirmation ; ATR14 ; buffer stop 0,25×ATR ;
cible 2R ; fenêtre 20 bougies ; horizon 20 bougies M15 ; risque simulé
0,25 %/opération ; 4 positions max ; 1 % simultané max ; drawdown 10 %.
Coûts : spread médian calibration × point, glissement par côté,
commission réelle, swap au rollover réel du broker (jour triple inclus).
Garde coût/stop : `cost_R ≤ 0,15` en calibration ; < 3 instruments
éligibles ⇒ périmètre descriptif.

## 5. Hypothèses et sélection

H1/H2/H3 candidates en calibration par périmètre ; un seul candidat
final verrouillé par hash (code + paramètres) avant validation.
Benchmarks : entrées aléatoires (percentile 99) et tendance fixe
(breakout H1 20 + pente SMA20 H4, cf. FQI-002-07_BENCHMARK_SPEC).

## 6. Statistique

Bootstrap synchronisé blocs 7 jours UTC (lundi 00:00), 10 000
rééchantillonnages, graine 20261215, NumPy PCG64. Statuts :
`REJECTED` / `INSUFFICIENT_DATA` / `PROMISING` (calibration seulement,
confirmation = tranche vierge + protocole gelé + multiplicité
recomptée) / `VALIDATED` (borne inf. > 0 au alpha corrigé, hasard
dépassé, drawdown, N effectif, stabilité, robustesse, audit de fuite
clos sur synthétiques). `EDGE` seul ne vaut jamais `VALIDATED`.

## 7. Données et provenance

Catalogue gelé hashé ; exports par plage fixe avec champs bruts
complets ; manifeste SHA-256 ; specs sans identifiants de compte.
Profondeurs mesurées le 2026-12-15 (horodatages seuls) :
EURUSD M15 dès 2024-12-10, GBPUSD dès 2024-12-09, XAUUSD dès
2024-10-31, Volatility 75 dès 2025-07-12 — la fenêtre de calibration
ci-dessus est couverte sur ces instruments (autres instruments à
prouver à la collecte).

## 8. Autorisations restantes (séparées, non accordées par ce gel)

Développement de l’adaptateur réel au-delà des fixtures, collecte des
périodes ci-dessus, lecture de validation : chacun exige son
autorisation distincte. D-6 intégrale : aucun ordre, aucune exécution.
