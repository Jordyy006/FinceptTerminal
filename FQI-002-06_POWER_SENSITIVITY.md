# FQI-002-06 — Sensibilité de puissance (calcul fermé, sans données)

Base : géométrie stop 1R / cible 2R, sigma dérivé de p (power_calc.py),
N = ((z_alpha + z_puissance) * sigma / delta)^2, arrondi au supérieur.
Inflations de planification : temporelle (1+rho)/(1-rho), inter-instruments
1+(K-1)*rho_x. Ce ne sont pas des seuils gelés.

## Table (extraits, puissance 80 %)

| delta | alpha | p | sigma | N base | rho_t=0,2 | K=7, rho_x=0,1 |
|---|---|---|---|---|---|---|
| 0,10 R | 0,01 | 0,333 | 1,414 | 2 008 | 3 012 | 3 213 |
| 0,10 R | 0,025 | 0,333 | 1,414 | 1 570 | 2 355 | 2 512 |
| 0,15 R | 0,01 | 0,333 | 1,414 | 893 | 1 340 | 1 429 |
| 0,20 R | 0,01 | 0,333 | 1,414 | 502 | 753 | 804 |
| 0,05 R | 0,01 | 0,333 | 1,414 | 8 029 | 12 044 | 12 847 |

Lecture par périmètre (repères 001, conception uniquement) :
- Synthétiques : 4 526 trades/181 j sur 14 instruments → N=2 008
  atteignable en ~3 mois si la fréquence se maintient ; avec dépendance,
  ~5 mois. Période 6 mois plausible.
- Forex réel : ~2 215/181 j sur 11 instruments (≈200/instrument) →
  N=2 008 ≈ 5,5 mois poolé avant dépendance ; ~8-9 mois avec
  inflations. Validation 12 mois recommandée par la revue.
- XAUUSD seul : ≈200/6 mois → N=2 008 inatteignable ; effet requis
  ≈0,30 R. Test descriptif recommandé (décision §2 du rapport 06).

H1 comptée comme essai (N=6, alpha=0,00833) : N≈2 094 (+4 %) à delta 0,10.
Puissance 90 % : multiplier par ~1,3.
