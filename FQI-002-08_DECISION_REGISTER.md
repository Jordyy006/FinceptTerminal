# FQI-002-08 — Registre de décisions pré-gel (documentaire, non gelé)

Sources : `FQI-002-07_STATISTICAL_PROTOCOL.md`,
`FQI-002-07_BENCHMARK_SPEC.md`, `FQI-002-07_FINAL_GATE_REVIEW.md`,
arbitrages du décideur/relecteur des 2026-12-14/15. Aucune donnée lue,
aucun gel dans ce document.

## 1. Les six tests — périmètre exact

| # | Test | Nature | Décisionnel ? |
|---|---|---|---|
| 1 | 001-a synthétique | historique, conclu à α=0,025 | déjà consommé, compté |
| 2 | 001-b réel | historique, conclu à α=0,025 | déjà consommé, compté |
| 3 | 002-S synthétiques | candidat verrouillé, Δ=+0,10 R | oui |
| 4 | 002-F Forex | candidat verrouillé, Δ=+0,15 R | oui |
| 5 | 002-X XAUUSD | **descriptif uniquement, compté dans N=6** (arbitrage définitif du décideur) | non décisionnel : aucune sélection ni promotion à partir de XAUUSD |
| 6 | 002-H1 variante H1/H4 | candidat seulement si retenu en calibration | oui s’il est susceptible d’être confirmé |

Règle anti-glissement : tout test supplémentaire utilisé pour
sélectionner ou promouvoir un candidat entre dans N avant sa lecture ;
le benchmark composite, s’il influence une promotion, devient un essai
— sinon il a un statut descriptif écrit au gel.

N retenu pour le dimensionnement : **6 définitif** (α/essai = 0,008333),
convention conservatrice documentée (pas un contrôle cumulatif exact).
Le dénominateur reste 6 même si la variante H1 n’est finalement pas
activée : l’emplacement inutilisé ne donne lieu à aucune redistribution
de l’alpha. Toute nouvelle hypothèse confirmatoire au-delà de six
exige un amendement préalable du protocole et un recalcul, avant toute
lecture de validation.

## 2. Formule de N figée (pas de seuil arbitraire)

Le minimum de trades n’est **pas** un nombre figé d’avance. La formule
est gelée ; son évaluation se fait **à la fin de la calibration**,
avant toute lecture de validation :

```
N_min(périmètre) = max(
    200,
    ceil( ((z_{1-α/6} + z_{0,80}) * sigma_cal / Δ_périmètre)^2
          * facteur_dépendance_cal )
)
```

- `sigma_cal` : écart-type des R nets observé en calibration du
  candidat verrouillé.
- `facteur_dépendance_cal` : estimé en calibration selon la règle du §3.
- Faute de N atteint en validation : `INSUFFICIENT_DATA`, jamais
  transformé en `REJECTED` ni en promotion.

## 3. Dépendance : définition de la distinction (anti-choix-post-hoc)

Les facteurs temporel (1+ρ_t)/(1−ρ_t) et inter-instruments
1+(K−1)ρ_x ne se multiplient que si la calibration démontre des sources
**distinctes**, selon ce critère fixé ici par avance :

- résidus désaisonnalisés par instrument : corrélation temporelle
  (lag-1 des outcomes par instrument) → ρ_t ;
- corrélation croisée des mêmes outcomes alignés par bloc → ρ_x ;
- sources distinctes si les deux estimations dépassent 0,05 en valeur
  absolue **et** si le bootstrap synchronisé reproduit les deux
  structures ; sinon inflation = max(des deux facteurs).
- Le bootstrap synchronisé 7 jours reste l’inférence ; les facteurs ne
  servent qu’au dimensionnement de N.

## 4. Seuil coût/stop

Candidat gelé : `cost_R ≤ 0,15` (calibration seule, jamais ajusté en
validation). Règle de secours préenregistrée : si l’application du
seuil laisse **moins de 3 instruments éligibles** dans un périmètre,
ce périmètre devient descriptif (pas de relâchement du seuil).

## 5. Benchmark composite

Descriptif par défaut. Il ne devient confirmatoire que si le gel
l’exige, auquel cas il entre dans N (§1) avec le test de différence
d’espérances du document 07. Aucun septième essai implicite.

## 6. Calendrier (dates UTC au gel, durées fixées ici)

- Calibration historique : 6 mois avant 2025-12-12, seulement si la
  sonde horodatage prouve la disponibilité (autorisation distincte).
- Embargo : 24 h.
- Validation synthétiques : 6 mois forward (Δ=+0,10 R).
- Validation Forex : 12 mois forward (Δ=+0,15 R ; marge de cadence).
- XAUUSD : descriptif en parallèle.
- Période 2025-12-12 → 2026-12-12 : interdite définitivement.

## 7. Conditions `INSUFFICIENT_DATA`

Déclenchée si trades validés < N_min calculé (§2), ou si le collecteur
ne livre pas la profondeur promise. Ce statut n’est ni un rejet de
l’hypothèse ni une promotion ; il ne peut pas être converti après coup.

## 8. Arbitrage définitif (décideur, 2026-12-15)

- **N = 6 est l’unique dénominateur autorisé pour le gel.**
- XAUUSD reste descriptif mais compté prudemment ; aucune promotion,
  aucune sélection de candidat, aucune modification des autres
  périmètres à partir de ses résultats descriptifs.
- Le benchmark composite reste descriptif tant qu’il n’influence ni
  sélection ni promotion ; s’il le fait, il compte comme essai.

## 9. Encore requis avant gel

Dates UTC exactes ; preuve de profondeur (sonde horodatage autorisée) ;
calcul de N_min **formule seulement** (valeurs après calibration) ;
approbation écrite datée. Aucune collecte ni lecture dans ce lot.
