# FQI-002-04A/04B — Rapport consolidé (collecteur fixtures + bootstrap synchronisé)

## 1. HEAD et état Git

- Base : `f99aa8e06006b34620079ad4723766c4bdb48adb` (vérifié avant action).
- Worktree temporaire : `Fincept-FQI-002-04` (détaché sur la base).
- État final : HEAD inchangé, seuls des fichiers non suivis ajoutés
  (aucun commit, aucun push, aucune modification de fichier suivi).

## 2. Fichiers créés

- `fincept-qt/scripts/custom/tools/collector.py`
- `fincept-qt/scripts/custom/tests/test_collector.py`
- `fincept-qt/scripts/custom/tools/example_output/` (manifest.json,
  catalog.json, quality.json, EURUSD_M15.csv)
- `fincept-qt/scripts/custom/tools/sync_bootstrap.py`
- `fincept-qt/scripts/custom/tests/test_sync_bootstrap.py`
- `FQI-002-04AB_REPORT.md` (ce rapport)

Aucun fichier existant modifié.

## 3. Architecture retenue

04A — source injectée (`FixtureSource` en test, aucun adaptateur MT5) ;
contrats : plage UTC exacte `[start, end)`, bougies entièrement dans la
plage seulement, champs bruts conservés (`real_volume=None` jamais
remplacé), catalogue gelé hashé, qualité rapportée sans correction,
exports CSV déterministes + manifeste SHA-256.

04B — blocs calendaires UTC de 7 jours ancrés le lundi 00:00 UTC ;
tirages synchronisés partagés (PCG64) ; replay événementiel avec
contraintes 002 (0,25 %/trade, 4 positions, 1 % simultané, 1/instrument),
refus fail-closed comptés, trades jamais tronqués aux frontières ;
drawdown réalisé par défaut, mark-to-market seulement si marques fournies.

## 4. Commandes exactes exécutées

- `git worktree add --detach <mission> f99aa8e…`
- Scripts de patch temporaires (chemins, ancres) sous le dossier Temp.
- `<venv python> fincept-qt/scripts/custom/tests/test_collector.py`
- `<venv python> fincept-qt/scripts/custom/tests/test_sync_bootstrap.py`
- Génération d’exemple via `collector.collect(FixtureSource…)`
- `Get-FileHash` sur les livrables.

## 5. Tests

- `test_collector.py` : **18/18 PASS** (0 failure(s)), exit 0.
- `test_sync_bootstrap.py` : **16/16 PASS** (0 failure(s)), exit 0.

## 6. Résultats chiffrés

- Collecteur : plage exacte, doublons/hors-catalogue/invalides rapportés,
  aucune bougie ouverte dans la vue signal, `real_volume=0` préservé,
  artefacts déterministes (hashes identiques sur deux runs).
- Bootstrap : blocs lundi-ancrés, même graine = mêmes tirages, graine
  différente ≠ tirages, capacité 4/1 % respectée avec refus comptés,
  scénario espérance nulle restitué ~0 sans borne inférieure positive
  factice, scénario +0,2R retrouvé, MTM seulement avec marques.

## 7. Hashes SHA-256 des livrables

- collector.py : d4c7b6f32d570f47b516d61f32d5b76a8e3d735b2cdb0e282f15575549f14796
- test_collector.py : bffd0984492c4ed3bfcae2e3ab62ffb1f39764d0b1da633c24d74f1dbd48e99c
- sync_bootstrap.py : 98c579fe3eba2ac40ea5a8c2666452427c51d43e0bd8ea791e4bb8309ee8fb0e
- test_sync_bootstrap.py : 39075e7cc89c246646434b9d754d28ba5fb159342da40cd42e6e3228af7ed687
- example manifest/catalog/quality/CSV : voir §7 du run
  (84b52a52…, 18dd67a1…, 93193055…, 244bd58e…)

## 8. Limites et scénarios non couverts

- Aucun adaptateur MT5 (interdit dans ce lot) : la conformité réelle
  (plage fixe serveur, champs MT5 bruts) reste à prouver en 04C.
- Collecteur : trous détectés par pas de timeframe régulier seulement
  (calendriers de marché non modélisés) ; `spread` invalide en erreur
  mais ligne conservée.
- Bootstrap : entrées simultanées arbitrées par (heure, symbole) —
  politique de priorité à approuver ; MTM seulement si marques jointes ;
  pas de coûts de roulement multi-jours au-delà du net_r fourni.

## 9. Décisions méthodologiques en attente

- Politique de priorité des entrées simultanées au-delà de la capacité.
- Traitement des trous selon les calendriers d’instruments réels.
- Racine d’ancrage des blocs hebdomadaires (lundi UTC retenu ici).

## 10. Bloqueurs de FQI-002-04C (collecte réelle, après gel)

- Adaptateur MT5 read-only à plage fixe à écrire et auditer (aucun
  `order_*`), puis preuves de conformité sur le terminal réel.
- Gel PRE-FNCPT-002 (décisions restantes : dates UTC, seuils chiffrés
  finaux, puissance calculée) et autorisation de collecte distincte.
- Terminal déverrouillé et jeton MCP régénéré pour les sondes live.
- Un test réussi sur fixture ne vaut jamais preuve MT5 réel.

## 11. FQI-002-04C — Porte de gel (préparée, non executée)

`FQI-002-04C_GATE.md` (SHA-256
f9c787c4935dd0f1c23197063aa33574dad71608456b416e7ffba805990f59a9)
check-liste les portes G0/G1/G2 : base vérifiée, collecteur et bootstrap
prouvés sur fixtures, puis reste — preuves collecteur réel, dates UTC,
nombres gelés, calcul de puissance, approbation écrite datée — avant
tout gel, toute collecte et toute lecture de validation. Aucune de ces
actions n’a été executée dans ce lot.
