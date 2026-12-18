# FQI-002-09 Lot E - Propriétés des générateurs synthétiques (descriptif)

Statut : **descriptif, aucune stratégie**. Données : exports de calibration
déjà collectés uniquement (jamais la tranche de validation forward).
Script : `fincept-qt/scripts/custom/tools/generator_properties.py` ;
sortie : `SMC-LONG-HISTORY/PRE-FNCPT-002-synth-explore/generator_properties_v1.json`.
Famille de tests : **210** (ACF rendements lags 1/2/5/10, ratios de variance
q=2/5/10, ACF |rendements| lags 1/5/10 × 20 séries), correction Holm sur la
famille entière, tailles d'effet rapportées.

## Résultat principal

**9 tests significatifs après Holm, tous des ACF de |rendements| sur les
instruments réels** (EURUSD 0,217/0,123/0,093 ; GBPUSD 0,203/0,124/0,076 ;
XAUUSD 0,273/0,172/0,134 aux lags 1/5/10). C'est le regroupement de
volatilité authentique des marchés réels.

**Aucun test significatif sur les 17 synthétiques** : autocorrélation des
rendements ≈ 0 (|ρ| ≤ 0,02), ratios de variance ≈ 1 (0,95–1,02), ACF de
|rendements| ≈ 0 (|ρ| ≤ 0,011). Aucune mémoire détectable à cette
granularité sur cette fenêtre.

## Tableau

| Symbole | Barres | ACF r1 | ACF r5 | VR(5) | ACF \|r\|1 | Épisodes vol (médiane, barres) | Sauts (médiane, barres) |
|---|---|---|---|---|---|---|---|
| EURUSD | 12 572 | −0,010 | −0,009 | 1,068 | 0,217 | 13 | - |
| GBPUSD | 12 572 | −0,028 | −0,010 | 0,998 | 0,203 | 13 | - |
| XAUUSD | 11 968 | −0,020 | −0,017 | 0,970 | 0,273 | 12 | - |
| Jump 10 | 17 567 | 0,002 | −0,002 | 1,014 | −0,002 | 3 | 1 030 |
| Jump 25 | 17 567 | 0,012 | 0,011 | 1,024 | −0,005 | 3 | 865 |
| Jump 50 | 17 567 | −0,009 | 0,001 | 0,986 | −0,010 | 4 | 3 596 |
| Jump 75 | 17 567 | 0,002 | −0,004 | 1,009 | −0,006 | 4 | 3 468 |
| Jump 100 | 17 567 | 0,000 | 0,002 | 0,987 | −0,000 | 3 | 1 641 |
| Ladder Down | 8 689 | −0,006 | −0,021 | 0,973 | 0,005 | 3 | - |
| Ladder Up | 8 688 | −0,003 | −0,006 | 1,020 | −0,000 | 4 | - |
| Volatility 10 | 17 567 | 0,005 | 0,006 | 1,004 | −0,001 | 3 | - |
| Volatility 10 (1s) | 17 567 | −0,013 | −0,008 | 0,950 | −0,006 | 3 | - |
| Volatility 25 | 17 567 | −0,006 | 0,000 | 1,007 | 0,003 | 3 | - |
| Volatility 25 (1s) | 17 567 | −0,005 | 0,001 | 0,973 | −0,006 | 3 | - |
| Volatility 50 | 17 567 | −0,014 | −0,015 | 0,965 | −0,005 | 3 | - |
| Volatility 50 (1s) | 17 567 | 0,006 | −0,007 | 1,017 | 0,008 | 3 | - |
| Volatility 75 | 17 567 | 0,002 | −0,012 | 0,985 | −0,003 | 4 | - |
| Volatility 75 (1s) | 17 567 | −0,002 | 0,000 | 1,003 | 0,001 | 3 | - |
| Volatility 100 | 17 567 | 0,009 | −0,006 | 1,005 | −0,006 | 4 | - |
| Volatility 100 (1s) | 17 567 | 0,007 | −0,000 | 0,996 | 0,011 | 4 | - |

(Crash/Boom, Step, Range Break, Drift Switch, Daily Reset, Skew Step ne sont
pas dans les exports collectés : non mesurés ici. Les épisodes de volatilité
des synthétiques sont brefs (3-4 barres) parce que leur ATR est quasi
constant - un seuil au 75e percentile découpe alors du bruit, ce qui est
cohérent avec l'absence de clustering.)

## Interprétation bornée

- Les générateurs Volatility/Jump/Ladder, tels qu'observables en M15 sur
  cette fenêtre, se comportent comme des marches sans mémoire mesurable :
  aucune structure estimable depuis les prix ne laisse d'avantage
  statistique exploitable par un détecteur causal.
- Cela renforce (sans le prouver) le verdict du contrôle négatif : tout
  « edge » H3 sur ces instruments était artefactuel.
- Les familles à états décrits par Deriv (Drift Switching, Volatility
  Switch, Daily Reset, Range Break, Skew Step) ne sont pas dans nos
  exports ; un futur protocole pourrait les collecter sur une tranche
  vierge si le décideur le souhaite.
- Toute structure hypothétique devra être testée sur des données de
  validation vierges, pas sur cette fenêtre déjà contaminée.
