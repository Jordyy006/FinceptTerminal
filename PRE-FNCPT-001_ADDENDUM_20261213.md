# PRE-FNCPT-001 — Addendum 2026-12-13 (hors gel, ne modifie aucun fichier gelé)

## Incident

Pendant la vérification du correctif « médiane des spreads » du runner
(`run_validation.py`, commit code `21ba04f` + patch non encore commité),
un test de refus d'écriture gelée a été lancé avec un jeton factice
temporaire (créé puis supprimé par l'agent dans le dossier TEMP) et une
destination `FinceptTerminal-harness\docs\protocol\evil.json`.

La garde `path_guard.refuse_frozen` protège le dossier absolu du worktree
principal (`FinceptTerminal\docs\protocol`, `path_guard.py:13`) ; le chemin
du harnais n'était donc pas refusé. Le runner a exécuté `collect` et
`decide` des deux familles en mémoire, puis l'écriture du rapport a échoué
(`FileNotFoundError` : dossier parent inexistant dans le harnais), donc
`{"status": "ERROR"}`, exit 3.

Faits établis par les preuves de session :
- aucun rapport écrit (`evil.json` absent, aucun `validation_read*.json`) ;
- aucun verdict imprimé sur stdout (seule la ligne ERROR a été émise) ;
- aucun résultat vu, enregistré ou exploité par qui que ce soit ; les
  valeurs calculées en mémoire ont été perdues à la sortie du processus ;
- le commit du correctif a été sauté par le stop-flag (patch resté en
  working tree, self-test 12/12 vert avant l'incident) ;
- au moment des faits, la re-revue du runner avait rendu NOT PASSED
  (bloqueur médiane R3 en cours de correction, provenances R7/R8) et le
  pin n'était pas mis à jour : la lecture n'était pas autorisée.

## Décision du décideur (2026-12-13)

Exécution accidentelle déclarée **nulle** : aucun résultat n'ayant été
émis, vu ou enregistré, la lecture unique autorisée reste à exécuter,
aux conditions ci-dessous. Cette décision est consignée au journal §13.

## Conditions de la relance autorisée

1. Correctif médiane commité et re-revue indépendante du runner final
   PASSED (grille R1–R10).
2. `HARNESS_PIN.json` mis à jour : `harness_commit` = commit du runner,
   hash SHA-256 de `run_validation.py`, conventions du runner déclarées
   (5 000 simulations §7, sens unique, swap signé par changement de date,
   overall = EDGE seulement si les deux familles sont EDGE), `reviewed_by`
   renseigné après la re-revue.
3. Méthode de test du refus gelé corrigée : vérification unitaire sur le
   chemin absolu protégé, aucun jeton factice sur `main()` avant
   autorisation.
4. Une seule commande de lecture, jeton daté réel, stdout verbatim +
   rapport JSON publiés même si le verdict est négatif. Tout nouvel ERROR
   d'exécution (sans sortie) arrête le processus et est référé au décideur
   sans relance.
