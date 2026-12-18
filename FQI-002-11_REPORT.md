# FQI-002-11 - Rapport de mission (consolidation/sécurisation exécution démo)

Date : 2026-12-18. Aucun nouvel ordre pendant cette mission ; tous les tests
d'ordre passent par un faux MT5. Aucune fusion, aucun ajout CI fusionné :
quatre PRs ouvertes, en attente d'approbation écrite.

## Lot 0 - Base vérifiée

- `origin/main` : `a72e263` au départ (PR #9 fusionnée), puis `56419a5`
  n/a - l'état de référence au démarrage était `a72e263` avec les PRs #10-13
  ouvertes ensuite sans fusion.
- Arbre propre sur chaque branche de travail ; `docs/protocol/` non modifié.
- `main` ne contient aucun chemin d'ordre : les 3 occurrences de
  `order_send` y sont des assertions de garde (`test_monitor_guard.py`,
  `test_collector.py`, `test_mt5_adapter.py` + liste `forbidden` de
  l'adaptateur collecteur). `test_monitor_guard.py` interdit toujours
  `order_send`/`order_check` dans le Monitor et les agents (vérifié).
- `validation_collect.py` relu : il écrit via `collector.collect`, ne lit
  jamais la tranche de validation. Aucun artefact de validation ouvert
  pendant cette mission (l'accès horodatage-seul divulgé en FQI-002-09
  reste le seul, antérieur).

## Inventaire (Lot 0.2)

| Fichier | Suivi Git | Contient login/chemin/ticket/prix | Localisation |
|---|---|---|---|
| `tools/demo_executor.py` | oui (branche PR #10) | chemin terminal : **retiré** (env obligatoire) | dépôt (branche) |
| `tools/risk_sizing.py`, `feasibility_table.py` | oui (PR #10) | non | dépôt (branche) |
| `tools/paper_trade_tracker.py` | oui (branche recherche locale, PR #12) | historique : chemin codé en dur **retiré** au profit de l'env | dépôt (branche) |
| `SMC-LONG-HISTORY/FINCEPT-DEMO/demo_orders.jsonl` | **non** (hors dépôt, gitignore) | tickets + prix (journal d'exploitation) | local uniquement |
| `SMC-LONG-HISTORY/PRE-FNCPT-002-paper/` | non | trades simulés | local uniquement |

Scan du diff local vs main (motifs `C:\Users\`, numéro de compte, tickets,
jetons) : **0 occurrence** de numéro de compte ou de ticket dans le diff ;
les seuls chemins personnels trouvés étaient les deux
`_default_path = "C:\Program Files\…"` (exécuteur + tracker), **retirés**
dans cette mission (variable d'environnement obligatoire, message clair).

## Lot A - D-6a (brouillon)

`D-6a_DEMO_AUTHORIZATION_DRAFT.md` : amendement borné (démo uniquement,
instruments listés, script manuel, un ordre à la fois, risque max/ordre,
validité jusqu'au 2027-03-31 proposée, révocation par kill-switch ou
décision datée). L'instruction du décideur autorisant le test déjà exécuté
y est reproduite mot pour mot avec sa date ; rien n'est inventé. Signature
et périmètre chiffrés restent dus (décisions n°1-3) ; la mise à jour de
`SMC_02B_DECISIONS.md` n'est prévue qu'après signature.

## Lot B - Durcissements (tests sur faux MT5, 26 contrôles verts)

Simulation par défaut (envoi réel = `--confirm-demo` **et**
`FINCEPT_DEMO_EXEC_CONFIRM=1` **et** `--intent-id`) ; whitelists login/
serveur/symboles par environnement (vide = refus) ; plafonds (1 position/
symbole, max simultanées, volume max, perte journalière sur capital
alloué) ; pré-envoi complet (SL/TP obligatoires et cohérents, stops+
freeze level, tick frais ≤ 60 s, spread ≤ plafond, arrondi au pas,
refus si le minimum dépasse le budget) ; idempotence par intent-id dans
le commentaire (vérification positions/ordres par magic avant envoi,
jamais de renvoi aveugle) ; table de comportement par retcode
(10004/10006/10010/10016/10017/10018/10019/10030 testés : un seul envoi,
journal, pas de retry) ; fermeture par ticket avec refus si magic
étranger ; kill-switch fichier ou variable ; journal hors dépôt par
`FINCEPT_DEMO_JOURNAL`, rotation à 1 Mo, sans login.

Écart observé en démo vs testé : le chemin réel a rencontré en plus un
mapping `filling_mode` inversé (10030) et un `stops_level` (10016), tous
deux corrigés et désormais couverts par les gardes (voir FQI-002-10).

## Lot C - Hygiène

- `.gitignore` : `FINCEPT-DEMO/`, `demo_orders.jsonl*`, `.env`,
  `*.local.json` ajoutés (vérifié par `git check-ignore`).
- Chemin terminal codé en dur retiré des deux scripts (env obligatoire).
- Racine non touchée : effet d'un déplacement analysé en FQI-002-09 Lot F
  (`HARNESS_PIN.json` et `pinned_engine/` sont référencés par
  `run_validation.py`/`write_journal.py` ; les déplacer sans régénérer le
  pin casserait la provenance). Aucun déplacement effectué.

## Lot D - Écart d'exécution

`FQI-002-11_EXECUTION_GAP.md` : chaîne cible complète, existant/manque par
maillon, ordre de construction, machine d'états de l'ordre, registre de
PnL sur capital alloué, portes G4–G7 et conditions de levée de D-6,
points de conformité Deriv restant à lire (sans conclure).

## Lot E - PRs ouvertes (aucune fusionnée)

| PR | Sujet | État |
|---|---|---|
| #10 `fix/demo-guards` | Hygiène + gardes (Lots B/C) + risque/faisabilité | ouverte, CI en cours à l'écriture |
| #11 `docs/d6a-gap` | D-6a (non signé) + document d'écart + le présent rapport | ouverte |
| #12 `research/fqi00210-consolidation` | Lots A/B/D de FQI-002-10 (timeframes, contrôle négatif étendu, drift) | ouverte |
| #13 `docs/drift-protocol` | Protocole Drift M5 (non gelé) | ouverte |

## SHA-256 (branches au 2026-12-18)

```
f5c3b48528513b03219401e1cf895c398035a17ef3afeeed8df2b03379b5fcf5  demo_executor.py (fix/demo-guards)
c2664caee6ee95853b535d8407e60d934b45e94b3c9b95bec75a4f350eea3cc4  risk_sizing.py
3207fdf6af77c438dc840f4829239d8e87837e3ba7f52fe79b54b39cb2ef9554  test_demo_executor_guards.py
8536599eb7a13e505a718c62cb4eab27fe9f227362a95f418fabe54f0e0d5ef9  feasibility_table.py
8c7e04ba2d375648ca12172aae5409f7db8106557675c011cff276cff006f304  timeframe_params.py (consolidation)
eec40397dbf3334814be71775ef11cee5d9acde0af42ee604b27d034cb5260b1  smc_experimental.py (consolidation)
332b6652837c70eddd47e4fe2d458ecf406a416f9f6d5580bc985af078d351be  D-6a_DEMO_AUTHORIZATION_DRAFT.md
a0cf2c536c5400d82fc4118e98f296ff8d98cc2cbb5e98f73abe94e483428e7e  FQI-002-11_EXECUTION_GAP.md
5f7047aed7d10787d58a85bd56927346b8bb750c60a4c5bbde8448f0ca0328f0  FQI-002-DRIFT-SWITCH-PROTOCOL.md
```

## Comptes de tests (locaux, hors CI en attente)

- `test_demo_executor_guards` : 26 contrôles verts.
- `test_risk_sizing` : 21 contrôles verts.
- `test_timeframe_params`, `test_smc_experimental`, `test_causal_prefix`,
  `test_negative_control_fast`, `test_negative_control_m1m5` : verts
  sur la branche de consolidation.

## Limites

- Aucun test ne rejoue le chemin réel d'envoi (par conception de la
  mission) : les retcodes testés sont simulés par le faux module.
- Le journal démo local n'est pas dans le dépôt : la réconciliation
  complète (serveur ↔ journal) reste manuelle tant que le maillon
  « réconciliation » du document d'écart n'est pas construit.
- Les valeurs par défaut proposées (capital alloué 1000, risque 0,25 %,
  perte journalière 2 %, validité D-6a au 2027-03-31) sont des
  propositions à décider, pas des paramètres gelés.

## Décisions en attente

| # | Décision |
|---|---|
| 1 | Signature, date et périmètre de D-6a (ou refus) |
| 2 | Capital alloué et % de risque démo |
| 3 | Liste blanche de symboles et plafonds (positions, perte journalière) |
| 4 | Approbation de la fusion des PRs #10 → #13, dans l'ordre |
| 5 | Timeframe candidat Drift (M5 proposé) et gel de son protocole, N final |
| 6 | Suite : construction de la chaîne d'exécution selon l'écart documenté |
