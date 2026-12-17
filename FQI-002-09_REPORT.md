# FQI-002-09 - Rapport de mission (H3 look-ahead, garde-fous, recalibration, générateurs)

Date : 2026-12-17. Branche locale : `fix/h3-lookahead` (non poussée).

## Lot 0 - Base et HEAD vérifiés

- `origin/main` au départ : `56419a5` (PR #8 fusionnée). Branche de travail
  créée depuis `origin/main` ; arbre propre ; `docs/protocol/` non modifié.
- `validation_collect.py` : relu - il n'ouvre jamais la tranche de validation
  (il écrit via `collector.collect` avec `copy_rates_range`). Aucun fichier
  de `PRE-FNCPT-002-validation-S` n'a été ouvert pendant cette mission.
- Divulgation honnête : lors d'un test antérieur des gardes de
  `validation_read.py` (avant cette mission), le dernier horodatage (pas de
  prix) de l'export de validation a été lu pour vérifier la fenêtre. Aucune
  analyse n'en a été faite ; rien n'a été relu depuis.

## Lot A - Reproduire, puis corriger

Constat vérifié par lecture : `calibration_eval.outcome_trade` annulait
l'entrée H3 sur la **clôture** de la barre d'entrée alors que l'entrée est à
son **ouverture** (information future). Règle présente dans le document de
définitions (règle 5 de H3) et compteur présent dans 3 scripts
d'exploration (+ `validation_read.py` sur une autre branche, sans logique).

Reproduction (générateur propre, `negative_control.py`) :
**H3 +0,138 R ± 0,030 sur 10 graines de marches aléatoires pures, 4/10
cellules `PROMISING`** avant correctif ; **−0,074 ± 0,013, 0/60** après
(60 cas : 10 graines × arith/géom × spreads 0/2/10 %).

Règle de remplacement retenue : **suppression** de l'annulation, justifiée
par construction, sans ajustement aux données : `detect_h3` n'émet déjà pas
de signal si la clôture de la barre de touche dépasse le bord éloigné - 
l'invalidation causale existe à la clôture du signal, avant l'entrée.

Audit des autres sources d'information future (conclusion par item) :
- spread médian de la fenêtre entière utilisé comme coût (ligne suivante de la liste du brief) : **approximation documentée** (convention gelée du protocole, pas une fuite de direction de prix) ;
- ATR : indexé à la clôture du signal / de la barre déclencheuse : **sans effet** ;
- biais HTF : seules les barres HTF closes avant l'instant sont utilisées : **sans effet** ;
- FVG/OB : FVG connu à created+1, scan H3 dès created+2 ; OB antérieur à l'événement : **sans effet** (un test de préfixe le prouve désormais) ;
- ordre stop/cible dans une barre : stop prioritaire = conservateur : **convention documentée** ;
- `LazyBias` (préfixe de 300 barres) : n'utilise que des barres passées : **sans effet**.

## Lot B - Garde-fous (écrits, NON branchés en CI)

- `tests/test_causal_prefix.py` : stabilité par préfixe pour H1, H2, H3 et
  le benchmark de tendance à t = 120/300/500/650 (16 contrôles, **tous verts**).
- `tests/test_negative_control_fast.py` : contrôle négatif rapide (2 graines
  poolées, tolérance 2,5 SE, jamais `PROMISING` sur cellule n ≥ 100),
  10 contrôles, **tous verts**.
- **Aucune modification de CI** : l'inscription dans `build-cpp.yml` attend
  l'approbation écrite du décideur (décision n°3).

## Lot C - Recalibration (sans sélection)

Exports inchangés (manifeste `dea14156…` identique v1/v2), harnais corrigé,
rapport `calibration_report_v2_h3fix.json` (SHA-256 `e606e37b…`).

| Per/Dét | v1 | v2 corrigé |
|---|---|---|
| S H3 | `PROMISING` +0,157 (n=547) | **`REJECTED` −0,041 (n=652)** |
| F H3 | `INSUFFICIENT_DATA` +0,039 (n=723) | `REJECTED` −0,102 (n=830) |
| X H3 | descriptif +0,129 (n=373) | descriptif −0,026 (n=431) |
| H1/H2 | - | identiques (non affectés) |

Aucun candidat verrouillé. Addendum d'invalidation :
`FQI-002-09_INVALIDATION_ADDENDUM_DRAFT.md`. Les stratégies non-H3 restent
exploratoires (harnais inchangé pour elles) mais sur la même fenêtre
contaminée.

## Lot D - Amendement

`FQI-002-AMENDMENT-H3-LOOKAHEAD-DRAFT.md` : option A recommandée (défaut
d'implémentation, N=6 inchangé) vs option B (nouvel essai, N=7) ;
002-S et l'amendement poolé sont invalidés/suspendus ; procédure de
re-verrouillage v2 avec preuve de passage des tests du Lot B.

## Lot E - Propriétés des générateurs

`FQI-002-09_GENERATOR_PROPERTIES.md` : 210 tests Holm sur 20 séries, 9
significatifs, tous le regroupement de volatilité des instruments réels ;
**aucune structure détectable sur les 17 synthétiques** (ACF rendements,
ratios de variance, ACF |rendements|). Descriptif uniquement.

Familles disponibles : mesurées par le catalogue MT5 du courtier - 5 Jump,
Volatility 10/25/50/75/100 plain + (1s), Ladder Up/Down (collectés) ;
Crash/Boom, Step, Range Break, Drift Switch, Daily Reset, Skew Step ne sont
pas dans nos exports (liste exacte à confirmer au catalogue live avant
tout protocole futur).

## Lot F - Hygiène (rapport seulement, rien supprimé)

- Branches distantes fusionnées, proposables à la suppression (vérifié
  `git branch -r --merged origin/main`) : `fqi-002-04`, `research-harness`,
  `smc-02b1`. Les branches de PR déjà fusionnées (`fix/*`, `integrate/*`,
  `research/calibration-harness`) sont candidates aussi mais leur reflet
  local n'apparaissait pas complet à l'instant du relevé : revérifier avec
  `git ls-remote` avant suppression.
- Déplacement des fichiers racine : `HARNESS_PIN.json` est référencé par
  `write_journal.py` (chemin racine) et par les conventions de
  `run_validation.py` ; `pinned_engine/` est ajouté au `sys.path` par
  `run_validation.py` (`_ROOT / "pinned_engine"`) et porte des bits
  `skip-worktree` (cause de disparitions au changement de branche observées
  ici) ; `golden_reference.json` et `validation_read_*.json` ne sont cités
  par aucun code (artefacts). **Conclusion** : tout déplacement exige de
  mettre à jour `run_validation.py`/`write_journal.py` et de re-générer le
  pin - à ne pas faire sans approbation. Aucun déplacement effectué.

## Tests

- Suite Python CI complète : 35 fichiers, 0 échec après rematérialisation de
  `pinned_engine/` (bits `skip-worktree` : premier passage à 1 échec
  d'environnement, corrigé sans changement de code).
- `test_smc_experimental` : 9 contrôles verts.
- Prefix-stability : 16/16 ; contrôle négatif rapide : 10/10.

## SHA-256 des livrables

```
de89854918cd8c1182042b821c9eba6f6694f1e324ec803d5aa609b80ce18438  calibration_eval.py
1acf99fd862f0d111cffae41b40804f852bf7f005b1b3cb6603542271fb9af99  negative_control.py
74b05a442db4a230a465550c8f2a9bbe7f764911c8a91c48e209d4257bdfbe37  generator_properties.py
0a72819420d4d52feb3f926ae62ed739fd308e1dae4da0d49069c1a760454734  test_causal_prefix.py
897de86e0f67e48475839adbfb87af9dcfe0df68c667e64e223e714db3073b62  test_negative_control_fast.py
b890bee4c75c4cb43ed3b8d49b28ef08df5e7fe879ea6a9b9398a1e0466418bd  FQI-002-09_NEGATIVE_CONTROL_REPORT.md
f0c84d0e2ff0116de0b72962552acb75e1b25944ccfab337659b98ae96eef95a  FQI-002-09_GENERATOR_PROPERTIES.md
3892157912d6c660c30de32fa5d6600ba0c35ef7d80ffc97e346e3419c0d09b6  FQI-002-09_INVALIDATION_ADDENDUM_DRAFT.md
248ea1324aa97609303f798c074f949663b0d27c83c1ee9e28fbcee6f46dbab9  FQI-002-AMENDMENT-H3-LOOKAHEAD-DRAFT.md
e606e37bc274c9758e1e11b86c763adf96f3e2d6ae5479fb533a9ce6007133fb  calibration_report_v2_h3fix.json
c2e95880fb2d34c85041ac005d5c0140d650b3319b8bfd59f64cff7e4d98c382  generator_properties_v1.json
```

## Limites

- Contrôle négatif en ordres de grandeur (3 000 barres, 2 000 tirages) ;
  la version longue (14 688 barres, 10 000 tirages) reste à rejouer.
- H1 : 6/60 cellules à borne positive après correctif (cellules corrélées
  par graine ; moyenne +0,019 ± 0,015) - à re-tester si H1 redevenait
  candidat.
- Lot E : générateurs à états (Drift Switch, Range Break…) non mesurés
  faute d'exports.
- Aucune structure détectée ≠ absence de structure : seulement absence de
  structure estimable à cette granularité.

## Décisions en attente

| # | Décision |
|---|---|
| 1 | Règle de remplacement du filtre H3 : suppression (recommandée) ou règle causale alternative |
| 2 | Nature de la correction : défaut d'implémentation (N=6, recommandé) ou nouvel essai (N=7) |
| 3 | Approbation de l'ajout des tests de causalité et de contrôle négatif à la CI |
| 4 | Sort de l'amendement poolé et du candidat 002-S (invalidés/suspendus proposés) |
| 5 | Poursuite éventuelle du Lot E vers un protocole futur (familles à états) |
