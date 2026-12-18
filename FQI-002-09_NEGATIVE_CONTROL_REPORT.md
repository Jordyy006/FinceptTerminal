# FQI-002-09 - Rapport contrôle négatif (Lot A)

Générateur propre : `fincept-qt/scripts/custom/tools/negative_control.py`
(dans ce dépôt, branche locale `fix/h3-lookahead`).
Marches aléatoires exactes au pas de 1 minute, agrégées M15/H1/H4, écrites au
format collecteur, puis le harnais choisi est exécuté inchangé dessus :
- arithmétique : p_t = p_{t−1} + σ·z (martingale, vol absolue constante) ;
- géométrique : p_t = p_{t−1}·exp(σ_g·z) (vol en % constante).
Sur une marche aléatoire, aucun détecteur causal ne peut battre les coûts :
toute borne inférieure > 0 est une fuite, pas un edge.

## Conception exécutée

| Paramètre | Valeur | Écart à la référence déclaré |
|---|---|---|
| Symboles par cas | 3 | identique |
| Barres M15 par symbole | 3 000 | réduit (réf. 14 688) pour tenir 70 cas dans le budget |
| Graines | 1..10 | étendu (réf. 2-3) |
| Marches | arith + géom (corrigé), arith (pré-correctif) | étendu |
| Spreads (% de l'ATR M15) | 0 %, 2 %, 10 % | étendu (réf. 2 %) |
| Tirages bootstrap | 2 000 | réduit (réf. 10 000) |
| Harnais pré-correctif | copie du fichier avant correction | - |

## Reproduction de la fuite (harnais pré-correctif, 10 graines × arith × 2 %)

| Détecteur | Moyenne R nette | Erreur-type | Min | Max | Cellules lb>0 (`PROMISING`) |
|---|---|---|---|---|---|
| H1 | +0,034 | 0,037 | −0,164 | +0,240 | 1/10 |
| H2 | −0,080 | 0,018 | −0,176 | −0,011 | 0/10 |
| **H3** | **+0,138** | **0,030** | −0,037 | **+0,296** | **4/10** |

La fuite est reproduite : H3 gagne ~4,5 erreurs-types au-dessus de zéro sur des
marches aléatoires pures, avec 4 cellules `PROMISING`. Cas isolé graine 2 :
+0,296 R, lb > 0 (référence : +0,24 R). H1/H2 restent compatibles avec −coûts.

## Après correction (60 cas : 10 graines × 2 marches × 3 spreads)

| Détecteur | Moyenne R nette | Erreur-type | Min | Max | Cellules lb>0 (`PROMISING`) |
|---|---|---|---|---|---|
| H1 | +0,019 | 0,015 | −0,232 | +0,254 | 6/60 |
| H2 | −0,093 | 0,008 | −0,243 | +0,009 | 0/60 |
| **H3** | **−0,074** | **0,013** | −0,308 | +0,125 | **0/60** |

- H3 : moyenne négative ≈ −coûts, aucune borne positive sur 60 cas - la fuite
  est éliminée.
- H2 : négatif partout.
- H1 : moyenne non significativement positive (+0,019 ± 0,015) mais 6 cellules
  à borne positive. Les cellules partagent graines et séries : c'est ~1-2
  graines chanceuses répétées sur les spreads/marches, pas 6 événements
  indépendants. Attendu sous le seuil déclaré : ~0,5 cellule. H1 n'est
  ni verrouillé ni promu ; si H1 devenait candidat, ce comportement devra
  être re-testé avec la version longue (10 000 tirages, 14 688 barres).

## Benchmarks (contexte)

Sur les mêmes cas corrigés : tendance Donchian+SMA et entrées aléatoires restent
compatibles avec −coûts dans le test rapide de CI (`test_negative_control_fast`,
2 graines poolées, tolérance 2,5 SE, jamais `PROMISING` sur cellule n ≥ 100).

## Limites

- Ordres de grandeur : erreur-type par cellule ≈ 0,1-0,2 R avec 3 000 barres.
- Le cas « référence » complet (3×14 688 barres, 10 000 tirages) n'a pas été
  rejoué intégralement : la version longue reste `negative_control.py` avec
  `--bars 14688 --draws 10000`.
- Générateur à vol constante uniquement : le clustering de volatilité des
  vrais marchés et les générateurs Deriv à états ne sont pas couverts ici.
