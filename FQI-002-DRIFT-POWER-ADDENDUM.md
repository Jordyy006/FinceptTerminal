# FQI-002 - Addendum de puissance Drift Switch (daté 2026-12-19, AVANT accumulation)

Statut : **addendum au protocole gelé** (`FQI-002-DRIFT-SWITCH-PROTOCOL.md`,
gelé le 2026-12-18). Daté avant que la tranche vierge ne s'accumule
significativement ; aucun cumul de R n'est lu pour la fixer.

## Formule figée (inchangée)

N_min = ceil( ((z_{1-α} + z_{power}) · σ / Δ)² ), α = 0,00625 (N=8),
z_α = 2,498, z_power(80 %) = 0,842 ; σ = `power_calc.sigma_r(p)` issu de la
géométrie gelée (cible 2R, stop 1R).

## Valeur de planification déclarée

p_win = **0,40** (valeur de planification, pas une mesure : les win rates
observés en calibration/backfill sont contaminés et ne sont pas utilisés).
σ(0,40) = 1,470.

| p_win | σ | N_min (Δ=0,10 R) | N_min (Δ=0,15 R) |
|---|---|---|---|
| 0,35 | 1,431 | 2 284 | 1 015 |
| **0,40 (retenu)** | **1,470** | **2 409** | **1 071** |
| 0,45 | 1,492 | 2 484 | 1 104 |
| 0,50 | 1,500 | 2 509 | 1 116 |

Δ retenu pour l'essai 002-DRIFT : **0,10 R** (périmètre synthétiques du
protocole gelé). **N_min = 2 409 trades acceptés.**

## Cadence projetée (comptages seuls, aucun R lu)

Journal paper Drift (backfill ~8,5 jours de barres M15 traitées) :
160 entrées sur un span de signaux de 8,54 jours ≈ **18,7 trades/jour**
en M15 pendant le backfill. En M5, la cadence forward est inconnue
(facteur 0,5–1,0 appliqué à titre de planification) :
projection 180 jours ≈ **1 700–3 400 trades**, soit un MDE
(effet minimal détectable à puissance 80 %) de
(2,498+0,842)·1,470/√n = **0,119 R (n=1700) à 0,100 R (n=2409)**.

Conséquence affichée avant accumulation : si la cadence forward
acceptée est < ~13,4 trades/jour, la lecture de juin 2027 sera
`INSUFFICIENT_DATA` sur la seule puissance — verdict légitime du
protocole, pas un échec d'exécution.

## Règle de publication jusqu'à la lecture

Pour les suivis forward en cours (paper H3 corrigé, paper Drift) :
**comptages seuls** (nombre de trades, positions ouvertes) jusqu'aux
dates de lecture respectives (2027-06-15 / 2027-06-19). Aucun cumul de R
intermédiaire ne sera publié.
