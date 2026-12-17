# FQI-002 - Amendement proposé : périmètre synthétiques poolé H3 (BROUILLON)

Statut : **proposition, non approuvée, non gelée.** Le candidat verrouillé
002-S (H3 sur Volatility 75 (1s), `candidate_lock_v1.json`) reste le seul
essai confirmatoire synthétiques. Rien ici ne le remplace.

## Pourquoi

Screening exploratoire 2026-12-16 (17 synthétiques, fenêtre de calibration
gelée, manifest `cbf89e75…`) : H3 positif sur 16/17 symboles, 6 robustes
aux coûts ×2 (Jump 25/50/75, Ladder Down, Vol 50 (1s), Vol 100 (1s)).
Limite du candidat actuel : cadence H3 mono-symbole ≈ 547 trades/6 mois
contre N_min ≈ 2304 (Δ=0,10, puissance 80 %) — une validation 6 mois
mono-symbole serait structurellement sous-puissante (`INSUFFICIENT_DATA`
prévisible). Le poolage résout la cadence sans changer le détecteur.

## Design proposé (à figer avant toute collecte de validation)

- **Univers** : les 15 synthétiques à profondeur complète de la fenêtre
  (Jump 10/25/50/75/100 ; Volatility 10/25/50/75/100 plain + (1s)).
  Ladder exclus (profondeur ≈ moitié de fenêtre, prouvée insuffisante).
  Liste figée par nom au gel ; aucun ajout après lecture.
- **Détecteur** : H3 inchangé (code hashé `smc_experimental.py`), mêmes
  géométrie/coûts/capacité gelés, portefeuille poolé (capacité replay
  4 positions / 1 % / 1 par instrument à travers l’univers).
- **Multiplicité** : nouvel essai 002-S2. Budget conservateur N=7
  (001-a, 001-b, 002-S, 002-F, 002-X, 002-H1 si retenu, 002-S2) ⇒
  α/essai = 0,05/7 ≈ 0,007143 pour les lectures sous cet amendement.
- **Calibration** : statistiques poolées recalculées sur les exports
  existants AVANT le gel de l’amendement (données d’entraînement, déjà
  collectées) ; sélection = verrouillage du poolé tel quel (pas de
  sous-sélection de symboles après coup).
- **Validation** : tranche vierge forward de 6 mois à partir du gel
  (+ embargo 24 h avant lecture), une seule lecture autorisée,
  critères VALIDATED du protocole gelé inchangés (borne inf. > 0 au
  α/essai de l’amendement, hasard dépassé, drawdown, N effectif,
  stabilité 2 sous-périodes, coûts dégradés, audit de fuite).

## Risques assumés (à approuver en connaissance)

- Sélection d’univers post-hoc sur la calibration : la tranche vierge
  est la seule protection ; elle est maintenue.
- Corrélation inter-symboles (mêmes familles de générateurs Deriv) :
  le bootstrap synchronisé 7 jours est l’inférence, les facteurs de
  dépendance ne servent qu’au dimensionnement.
- Effet spécifique aux générateurs synthétiques (la littérature FX
  réel dit l’inverse pour FVG) : aucune extrapolation au réel.

## Décision demandée

Approuver / amender / rejeter ce design. Si approuvé : gel par hash
(doc + code + exports) puis démarrage de la collecte forward de
validation poolée (pilote : `validation_collect.py`, symboles
paramétrables — ne pas l’utiliser pour ce périmètre avant gel).
