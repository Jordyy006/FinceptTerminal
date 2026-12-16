# FQI-002-07 — Spécification formelle du benchmark de tendance

Même univers, mêmes fenêtres, mêmes coûts que la stratégie candidate.
Paramètres fixes, jamais ajustés.

## Conventions temporelles

- Bougies H1 closes uniquement ; signal calculé à la clôture de la
  bougie de cassure `t`, entrée à la clôture de `t` (pas de prix
  intrabougie inconnu).
- SMA20 H4 : moyenne des 20 dernières clôtures H4 **closes avant `t`** ;
  pente = SMA20(H4_t) − SMA20(H4_{t−1 bougie H4}) ; alignement : la
  dernière bougie H4 close au plus tard à `t`.
- Cassure long : clôture H1 > plus-haut des 20 bougies H1 closes
  précédentes (hors bougie courante) **et** pente SMA20 H4 > 0.
  Cassure court symétrique (plus-bas, pente < 0). Égalité stricte exclue.

## Sorties et coûts

- Stop : entrée ∓ 1,0 × ATR14(H1 à `t`) (sens opposé).
- Cible : 2R. Horizon maximal : 20 bougies M15 (5 h) comme la candidate,
  ou la fenêtre gelée de la candidate — une seule valeur au gel.
- Gap : si l’ouverture franchit stop/cible, remplissage à l’ouverture ;
  intrabougie : gap > stop > cible (même convention que la candidate).
- Coûts identiques : spread médian calibration × point, glissement par
  côté, commission_R, swap au rollover réel du broker.

## Signaux simultanés et portefeuille

Même replay événementiel que la candidate : ordre
`(entry_utc, entry_price, symbol)`, capacité 4 positions / 1 % simultané /
1 par instrument, refus journalisés. Le benchmark est comparé sur les
mêmes trades-sources (mêmes fenêtres poolées), pas sur un univers propre.

## Test composite (si supériorité exigée)

Statistique : différence des espérances nettes (candidate − benchmark)
en validation, IC bootstrap synchronisé 7 jours ; supériorité si la
borne inférieure > 0 au alpha/essai du périmètre. Le décideur tranche
au gel si cette condition est requise ou descriptive.
