# PRE-FNCPT-001 - résultats F2b (2026-12-12)

> Données mesurées, aucune lecture de la validation, aucun résultat de stratégie.
> Source : `SMC-LONG-HISTORY/manifest.json` (100 CSV, 25 instruments × 4 TF,
> cutoff `2026-12-12T09:45Z`, 0 bougie après cutoff, SHA-256 par fichier).

## Séparation temporelle retenue (split 50/50 accepté)

```
début commun        2025-12-12T14:30:00Z   (limité par AAL.OQ)
cutoff              2026-12-12T09:45:00Z
fenêtre commune     364 jours  (>= 6 mois : OUI)
calibration         2025-12-12T14:30:00Z -> 2026-06-13T00:07:30Z
embargo             10 h  (40 bougies M15)
validation          2026-06-13T10:07:30Z -> 2026-12-12T09:45:00Z
longueur validation 181 jours
```

## Instruments

- 25 instruments visibles au 2026-12-12.
- **USDCHF exclu** : 1 jour d'historique M15 seulement (profondeur insuffisante).
- **24 instruments retenus** : AAL.OQ, AUDUSD, Boom 500, Crash 500, EURUSD, GBPUSD,
  Jump 10/25/50/75, NZDUSD, Step, USDCAD, USDCNH, USDJPY, USDSEK,
  Volatility 10/10(1s)/25/50/75/75(1s)/100, XAUUSD.
- 14 synthétiques, 10 réels (USDCHF retiré des réels).
- La liste peut évoluer tant que le protocole n'est pas gelé.

## Spread médian mesuré (M15, 12 mois, en points MT5)

| Instrument | Points | | Instrument | Points |
|---|---:|---|---|---:|
| AAL.OQ | 1 | | Volatility 10 (1s) | 31 |
| AUDUSD | 2 | | Crash 500 | 42 |
| EURUSD | 2 | | Boom 500 | 74 |
| Step | 2 | | Volatility 75 (1s) | 122 |
| GBPUSD | 3 | | USDSEK | 130 |
| USDCAD | 3 | | Volatility 10 | 162 |
| USDJPY | 3 | | Volatility 50 | 180 |
| NZDUSD | 6 | | Jump 75 | 188 |
| XAUUSD | 15 | | Jump 10 | 226 |
| USDCNH | 20 | | Volatility 25 | 235 |
| Volatility 100 | 24 | | Jump 50 | 609 |
| | | | Jump 25 | 716 |
| | | | Volatility 75 | 1224 |
| USDCHF (exclu) | 3 | | | |

Conversion en prix : `points × point` de l'instrument (point MT5 du catalogue).
Le glissement retenu est 1 × spread médian par côté.

## Coûts : ce qui est établi (2026-12-12)

- **Commission** : 0 sur les comptes MT5 Standard, Financial et Swap-Free (sources Deriv). Seul le compte Zero Spread facture 0,0045 % du volume (ex. EURUSD ≈ 9,64 $ aller-retour par lot). Le type du compte connecté reste à vérifier dans le terminal.
- **Swap** : par symbole, variable, créditeur ou débiteur, y compris sur indices synthétiques. Le provider MT5 n'expose pas `swap_long`/`swap_short` : les valeurs restent **[À DÉFINIR]** (à lire dans les spécifications du terminal). Règle retenue : swap appliqué **uniquement si le trade franchit le rollover** (horizon 5 h).
- **Point** : `trade_tick_size` du catalogue MT5 lu le 2026-12-12 (0,001 pour V10, 0,01 pour V75, 0,1 pour Step, 1e-05 pour les FX à 5 décimales, 0,01 pour XAUUSD).
- **Glissement** : 1 × spread médian par côté.

## Fréquence des signaux en calibration (seule lecture autorisée)

```
entrées calibration (182 j, 24 instruments) : 6 698
fichier : PRE-FNCPT-001_CALIBRATION_FREQUENCY.json
```
Aucune performance n'a été lue. Le critère de puissance (≥ 100 trades) est largement satisfait.

## Encore [À DÉFINIR] au gel

- swaps numériques par instrument (non exposés par le provider) ;
- type réel du compte Deriv connecté (commission ou non) ;
- hash du document et des listes au commit de gel ;
- signature des engagements (§14) par le décideur.

## Ce que ces données ne prouvent pas

Aucune espérance, aucun avantage. Ce sont des entrées de protocole. La validation
reste fermée jusqu'au gel.
