# FQI-002-07 — Protocole statistique finalisé (à approuver, non gelé)

## 1. Multiplicité : N = 6 retenu

Décision du relecteur intégrée : tout essai susceptible d’être réalisé
et utilisé compte. Hypothèses confirmatoires 002 :

| Essai | Périmètre |
|---|---|
| 001-a / 001-b (historiques) | synthétique / réel (001) |
| 002-S | synthétiques (candidat verrouillé) |
| 002-F | Forex réel (candidat verrouillé) |
| 002-X | XAUUSD — **descriptif** (voir §5), compté par prudence tant qu’il est susceptible d’être rapporté |
| 002-H1 | variante H1/H4 si elle devient candidate confirmatoire dans un périmètre |

Convention conservatrice : alpha familial 0,05 ; alpha/essai =
0,05/6 = **0,008333**. Ce n’est pas un contrôle cumulatif exact des
protocoles 001+002 (001 conclu à 0,025) ; c’est la borne conservatrice
documentée. Si 002-X reste purement descriptif sans aucune promotion
possible, le décideur peut figer N=5 — à trancher par écrit au gel.

## 2. Dépendance : pas de double comptage

Les facteurs ×1,5 (temporel AR(1) ρ=0,2) et ×1,6 (inter-instruments
K=7, ρ=0,1) ne se multiplient pas aveuglément : ils comparent deux
sources de corrélation des **résidus**. Règle de planification retenue :

- Inflation = max(facteur_temporel, facteur_interinstruments) quand les
  deux décrivent la même dépendance résiduelle, produit seulement si
  les sources sont démontrées distinctes en calibration.
- Synthétiques : générateurs indépendants → inflation inter-instruments
  ≈ 1 par construction (à confirmer sur la calibration autorisée).
- Le bootstrap synchronisé 7 jours reste la méthode d’inférence ; les
  facteurs ne servent qu’au dimensionnement.

## 3. Puissance par périmètre (delta retenu par le relecteur)

| Périmètre | Delta | N base (α=0,00833) | Cadence repère | Durée indicative |
|---|---|---|---|---|
| Synthétiques | +0,10 R | ≈2 094 | ~750/mois (001 poolé) | ~3 mois (6 mois largement suffisants) |
| Forex | +0,15 R | ≈930* | ~234/mois (7 paires M15, repère 001) | 6-9 mois avec dépendance ; validation 9-12 mois proposée |
| XAUUSD | — | — | ~33/mois | descriptif (effet requis ≈0,30 R) |

\* interpolation entre les lignes calculées (0,15 R, α=0,01 → 893 ;
à α=0,00833 ≈ 930). Correction intégrée : le « 8-9 mois » du dossier 06
omettait l’inflation — à Δ=0,10 R et cadence 234/mois, la validation
Forex demande 14-20 mois ; d’où le choix Δ=0,15 R pour le Forex.

## 4. Garde coût/stop (éligibilité)

`cost_R = (spread_médian_calibration × point + commission_R) / distance_stop`.
Seuil candidat gelé **avant** validation : setups avec `cost_R > 0,15`
exclus (évalué en calibration, jamais ajusté après validation).
Eligibilité par instrument/timeframe figée avant validation.

## 5. Décision XAUUSD

Descriptif uniquement dans 002 : rapporté sans statut `VALIDATED`
possible, sans promotion. À reconsidérer seulement avec un effet
minimal assumé ≈0,30 R dans un protocole ultérieur.

## 6. PROMISING / VALIDATED (définitions calculables)

- **PROMISING** : en calibration, borne inférieure bootstrap > 0 au
  alpha corrigé **et** candidat verrouillé ; ou validation positive sans
  robustesse complète. Confirmation = tranche vierge nouvelle +
  protocole gelé + multiplicité recomptée.
- **VALIDATED** : validation — borne inférieure > 0 (α/essai),
  percentile 99 du hasard dépassé, drawdown portefeuille ≤ seuil gelé,
  trades ≥ N effectif du périmètre, stabilité 2 sous-périodes même signe,
  sensibilité paramètres sans inversion, coûts dégradés encore > 0,
  audit de fuite clos (synthétiques). Correspondance harnais :
  `EDGE` est nécessaire mais non suffisant ; `NO_EDGE` → `REJECTED` ;
  `REJECT_POWER` → `INSUFFICIENT_DATA`.
