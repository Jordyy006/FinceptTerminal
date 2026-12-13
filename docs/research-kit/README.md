# Kit de recherche réutilisable (issu de PRE-FNCPT-001)

Composantes éprouvées par la lecture unique du 2026-12-13 (verdict NO_EDGE,
addenda des 2026-12-13 inclus). Emplacements dans ce dépôt
(branche `research-harness`) :

| Composante | Fichier |
|---|---|
| Couche statistique (IC bootstrap par blocs, Bonferroni appliqué, statuts `REJECT_POWER`/`NO_EDGE`/`EDGE`) | `fincept-qt/scripts/custom/tools/research_stats.py` |
| Pipeline de trades de la règle gelée + coûts + référence d'entrées aléatoires scalaire | `fincept-qt/scripts/custom/tools/trade_pipeline.py` |
| Runner de lecture unique (jeton, garde d'écriture, 5 000 simulations `default_rng`, coûts points × point) | `fincept-qt/scripts/custom/tools/run_validation.py` |
| Garde d'écriture (refus sous le répertoire gelé) | `fincept-qt/scripts/custom/tools/path_guard.py` |
| Journal §13 généré par la machine depuis le pin | `fincept-qt/scripts/custom/tools/write_journal.py` |
| Fréquence de calibration + reproductibilité du golden (ensemble, pas total) | `fincept-qt/scripts/custom/tools/calibration_frequency.py` |
| Gel de protocole (hashes) | `fincept-qt/scripts/custom/tools/freeze_protocol.py` |
| Pin (commit code, SHA-256 des fichiers, conventions, revues) | `HARNESS_PIN.json` |
| Gabarit de protocole suivant | `docs/research-kit/PRE-FNCPT-002_TEMPLATE.md` |

## Checklist avant toute lecture de validation

1. Mécanisme écrit avant le test ; données de validation **jamais lues**.
2. Règle de mesure figée (code commité), golden reproduit par **égalité
   d'ensemble** (hash canonique + ligne littérale au log).
3. Coûts réels dès le départ, unités vérifiées par test unitaire
   (spreads en points × point de l'instrument = prix ; swaps signés).
4. Multiplicité déclarée avant coup (nombre de tests primaires ; décider
   explicitement si l'essai précédent compte).
5. Revue indépendante PASSED **sur le commit final épinglé** ; `reviewed_by`
   renseigné seulement après coup.
6. Journal §13 généré par la machine, commité ; jeton d'ouverture daté,
   émis par le décideur ; une seule commande, stdout verbatim + JSON.

## Limites connues (à paramétrer avant réemploi hors de cette machine)

- Le runner référence le snapshot par chemin absolu
  (`SMC-LONG-HISTORY`) et le garde-fou protège le répertoire gelé absolu du
  worktree principal : rendre ces chemins paramétrables (argument CLI /
  variable d'environnement) fait partie du prochain usage.
- Les incidents du 2026-12-13 (addenda 1 et 2) font partie de la méthode :
  toute exécution défectueuse est conservée, déclarée nulle ou consommée
  par décision datée du décideur, jamais relancée en silence.
