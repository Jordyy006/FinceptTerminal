# FQI-002 - Protocole Drift Switch (GELÉ le 2026-12-18)

Statut : **GELÉ le 2026-12-18 par décision du décideur** (« le 5 fais le
aussi » : timeframe candidat M5 approuvé, gel du protocole ordonné).
Aucune collecte de validation sous ce protocole avant le début de fenêtre
ci-dessous (§4) ; aucune modification des paramètres ensuite sans
nouvel amendement hashé. Le détecteur existe déjà (`detect_drift`,
paramètres convertis par `timeframe_params`).

Hashes au gel (code, branche de consolidation FQI-002-10) :
- `smc_experimental.py` : `eec40397dbf3334814be71775ef11cee5d9acde0af42ee604b27d034cb5260b1`
- `timeframe_params.py` : `8c7e04ba2d375648ca12172aae5409f7db8106557675c011cff276cff006f304`
- `calibration_eval.py` : `de89854918cd8c1182042b821c9eba6f6694f1e324ec803d5aa609b80ce18438`

## 1. Timeframe candidat unique : M5

Justification mécanique (durée de régime / taille de barre), pas de
performance :

| Indice | Durée de régime (catalogue) | Répétitions en M1 | en M5 | en M15 |
|---|---|---|---|---|
| Drift Switch 10 | ~10 min | 10 barres | 2 barres | < 1 barre |
| Drift Switch 20 | ~20 min | 20 barres | 4 barres | ~1,3 barre |
| Drift Switch 30 | ~30 min | 30 barres | 6 barres | 2 barres |

- **M15 rejeté** : pour DS10 un régime tient en moins d'une barre — la
  persistance inter-barres, qui est le signal mesuré (ACF lag-1 M15
  +0,11/+0,16/+0,13), y est déjà diluée.
- **M1 rejeté** : le spread relatif à l'ATR y est maximal (garde coût/stop
  éliminerait l'essentiel des setups), l'historique M1 du courtier est
  court, et 10-30 barres/régime multiplient le bruit de micro-structure.
- **M5 retenu** : plus grossier timeframe où DS10 tient encore ≥ 2 barres,
  coûts relatifs moindres qu'en M1, fenêtre de drift de 120 min = 24 barres
  comparables aux durées de régime les plus longues (30 min × 4 = 120 min
  de mémoire maximale testée).

## 2. Détecteur (définition mathématique, gelable)

Soit les barres **closes** M5 `c[0..t]`, ATR14(M5) au sens du moteur
(SMA des true ranges, période en barres = 14, constante documentée).

- Score de dérive : `S_t = close[t] − close[t−24]`
  (fenêtre 120 min convertie par `timeframe_params`).
- Condition : `|S_t| > 1,0 × ATR14[t]`.
- Sens : `sign(S_t)`. Entrée à l'ouverture de la barre `t+1`.
- Cooldown : aucun nouveau signal pendant 60 barres M5 (300 min)
  après un signal (horizon de sortie).
- Stop : extrême inverse des 24 dernières barres
  (`min low` en long / `max high` en short) ∓ 0,25 × ATR14[t].
- Cible : 2R. Horizon maximal : 60 barres M5 (300 min).
  Intrabar : gap > stop > cible (conventions du harnais gelé).
- Garde coût/stop : `cost_R ≤ 0,15` (spread médian de la tranche × point
  + commission_R déclarée du harnais) ; stop < 0,5×ATR rejeté.
- Univers : Drift Switch Index 10, 20, 30 uniquement. Aucun autre symbole
  sans amendement.

## 3. Essai et multiplicité

- Cet essai compterait comme **002-DRIFT** dans le budget : N porté à
  **8** (001-a, 001-b, 002-S, 002-F, 002-X, 002-H1 si retenu, 002-S2,
  002-DRIFT), α/essai = 0,05/8 = **0,00625** pour sa lecture — sauf
  décision contraire écrite du décideur au gel.
- Transports de stats : bootstrap synchronisé 7 jours, 10 000 tirages,
  graine 20261215 (inchangés).

## 4. Tranche et lecture unique

- Collecte forward vierge ≥ 6 mois à partir du gel (embargo 24 h avant
  lecture), M5 (+ H1/H4 non requis par le détecteur v1).
- Lecture **unique, à date fixe** : planifiée au gel (date inscrite ici
  lors du gel), exécutée par l'outil gardé équivalent (hashes du code
  verrouillé vérifiés, marqueur d'usage unique) — aucune lecture
  intermédiaire, aucun cumul publié avant la date de lecture.
- Puissance : `N_min` calculé par la formule figée avec σ mesuré sur la
  calibration **avant le gel**, inscrit dans l'enregistrement de gel ;
  cadence observée en paper (M15) ≈ 100+ trades/mois poolés sur 3
  symboles — à recalculer en M5 au gel, sans ajuster le seuil.

## 5. Critères (rappel gelé, inchangés)

`VALIDATED` exige cumulativement : borne inférieure > 0 au α/essai de
l'amendement, percentile 99 du hasard dépassé, drawdown ≤ seuil gelé,
N effectif atteint, stabilité des 2 sous-périodes, coûts dégradés > 0,
audit de fuite clos. `EDGE` seul ne vaut jamais `VALIDATED`.

## 6. Décision enregistrée

Timeframe candidat **M5 approuvé** et gel ordonné par le décideur le
2026-12-18 (« le 5 fais le aussi »). Lecture unique planifiée au plus tôt
**2027-06-19** (fenêtre forward de 6 mois à partir du gel du 2026-12-18,
embargo 24 h inclus). Aucune lecture intermédiaire.
