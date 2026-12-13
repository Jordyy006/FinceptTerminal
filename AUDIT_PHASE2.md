# Phase 2 - Audit des composants existants

Date : 2026-12-05. Branche : `main` (`2d57f70`).
Objectif : construire une expérience SMC/replay/journal/scanner intégrée sans
réécrire l'architecture de la phase 1 ni dupliquer de logique.

## 1. Inventaire des briques existantes

### Graphiques (`fincept-qt/src/ui/charts/`)
| Composant | Rôle | Réutilisable pour |
|---|---|---|
| `CandleChart` | Chandelier natif QPainter : overlays de séries, bandes, lignes horizontales, marqueurs de trade, annotations, zoom/pan, crosshair, export PNG/CSV | Overlay SMC, replay, trades simulés |
| `ChartOverlayManager` + `OverlayLayer` | Cycle de vie de couches d'overlay (`compute/attach/detach/reposition`, visibilité) | Modèle de couche SMC (une couche par type de détection) |
| `ChartKit` | Rôles de couleur du thème, polices, formatage des nombres | Rendu homogène des overlays |
| `ChartIndicators` | Indicateurs techniques | Inchangé |
| `KLineChartWidget` | Chart WebEngine (TradingView-like) | Repli seulement ; le natif suffit |
| `ChartStyle` | Style/thème des charts | Inchangé |

Seul `CryptoChart` utilise `ChartOverlayManager` aujourd'hui. `CandleChart`
est déjà utilisé par `ScannerView`, `Backtesting` (`BtTradesView`,
`BacktestCharts`) et le dashboard : l'API est éprouvée.

### Données et IPC
| Composant | Rôle | Réutilisation |
|---|---|---|
| `DataHub` + `Producer` | Topics, cache, erreurs, backoff, pacing | Topics SMC existants |
| `Mt5Producer` | Producteur read-only : `smc:candle:*`, `smc:analysis:*`, `smc:mtf:*`, `smc:account:*` | Source unique des données MT5 pour le chart |
| `PythonRunner` | Sous-processus Python asynchrones, JSON, `stdin_data`, timeout, annulation | Replay et calculs SMC à la demande |
| `mt5_provider.py` | Bougies, MTF, compte, analyse SMC, CLI `__main__` | Source MT5, à étendre (historique de deals) |

### Moteurs (`fincept-qt/src/algo_engine/`)
| Composant | Rôle | Réutilisation |
|---|---|---|
| `CandleDataFetcher` | Bougies broker / Yahoo, multi-symboles | Scanner multi-marchés si source Yahoo |
| `CandleAggregator` | Agrégation de ticks en bougies | Live bars (inchangé) |
| `AlgoScanner` | Scanner à règles générique multi-symboles | Modèle de service/UI ; pas de logique SMC |
| `PerformanceMetrics` | Définitions de performance pour backtests et paper/live | Reste propriétaire des métriques de courbe de backtest |

### Écrans
| Écran | Rôle | Réutilisation |
|---|---|---|
| `screens/smc/SmcLabScreen` | Tables structure/zones, verdict MTF, topics SMC | Point d'intégration naturel des 5 priorités |
| `screens/algo_trading/ScannerView` + `ScannerPanel` | Workbench scanner (règles, symboles, résultats, chart détail) | Patrons d'UI (table, statut, source) |
| `screens/backtesting/*` (`BtPerformanceView`, `BtTradesView`, `BtWalkForwardView`, `BtMonteCarloView`) | Vues de performance de backtest | Patrons d'UI ; métriques backtest inchangées |
| `screens/crypto_trading/CryptoChart` | Seul consommateur de `ChartOverlayManager` | Exemple d'intégration overlay |

### Python de la phase 1 (`fincept-qt/scripts/custom/`)
- `trading_engines/smc/` : `smc.py`, `mtf.py`, `validator.py`, `test_smc.py`
- `trading_engines/backtesting/` : `replay.py` (masquage du futur par construction), `advanced.py`
- `trading_engines/journal/` : `journal.py` (`JournalEntry`, `r_multiple`, `stats`)
- `trading_engines/risk/`, `strategies/autopsy.py`
- `ai_agents/orchestrator.py`, `knowledge_base.py`, `mcp_bridge.py`
- `data_providers/mt5/mt5_provider.py`, `brvm/`, `gdelt/`
- `integrations/ntfy/notify.py`, `n8n.py`, `intel.py`
- `analyst.py` : point d'entrée `__main__` unique (9 sous-commandes)

## 2. Matrice de réutilisation par priorité

### P1 - SMC Chart Overlay
- **Réutiliser** : `CandleChart` (bandes = zones, `add_hline` = niveaux, marqueurs = BOS/CHoCH/displacement), `ChartOverlayManager`/`OverlayLayer` comme modèle de couches, `SmcLabScreen` et ses topics `smc:candle:*` / `smc:analysis:*`, `smc.analyze`.
- **À ajouter** : primitives d'overlay côté Python (`smc/overlay.py`) + adaptateur C++ `SmcOverlay` + cases à cocher par couche.
- **Ne pas dupliquer** : moteur SMC en C++, rendu du chart, thème.

### P2 - Visual Market Replay
- **Réutiliser** : `Replayer` existant (masquage du futur), `CandleChart`, `PythonRunner` (`stdin_data`), `SmcLabScreen`.
- **À ajouter** : `ReplaySession` (lecture/pause/vitesse/seek/trades simulés/équité) côté Python ; contrôles et timer côté C++.
- **Ne pas dupliquer** : un second widget de chart, un moteur SMC C++.

### P3 - Trading Performance Center
- **Réutiliser** : `journal.JournalEntry`, `journal.stats`, `risk.r_multiple`, l'historique MT5 (`history_deals_get`/`history_orders_get`), les patrons d'UI de `BtPerformanceView`/`LiveTableModel`.
- **À ajouter** : `journal/performance.py` (expectancy, profit factor, drawdown, win rate, R-multiple, par instrument/session/timeframe/setup), `journal/store.py` (SQLite durable), `journal/mt5_sync.py` (mapping deals/orders → entrées).
- **Frontière assumée** : les métriques de courbe de backtest restent dans `PerformanceMetrics` (C++) ; les métriques du journal sont en R et restent en Python. Une seule définition par usage.

### P4 - Multi-Market Scanner
- **Réutiliser** : `mtf.analyze_mtf`, `smc.analyze`, `mt5_provider` (fetch multi-TF), `notify.send` (ntfy), les patrons d'UI de `ScannerView`.
- **À ajouter** : `smc/scanner.py` (filtres + scoring déterministe), script `mt5_scanner.py` avec `__main__`, onglet Scanner.
- **Ne pas dupliquer** : `AlgoScanner` (langage de règles différent) ; le scanner SMC est un autre moteur.

### P5 - Validation et fiabilité
- **Réutiliser** : harnais `tests/smoke.py`, `test_smc.py` (12 tests), self-tests CI.
- **À ajouter** : tests de non-look-ahead (troncature), synchronisation MTF, specs d'instruments (point/digits/tick value), données manquantes, reconnexion MT5, et un harnais commun `tests/_harness.py`.

## 3. Contraintes d'architecture retenues
1. **Python possède** : SMC, MTF, validator, primitives d'overlay, état de replay, persistance/performance du journal, scoring du scanner, I/O MT5.
2. **C++ possède** : rendu (`CandleChart`), widgets, topics DataHub, appels `PythonRunner`.
3. Aucune règle SMC ou de risque n'est réécrite en C++.
4. MT5 reste **lecture seule** : aucun `order_send`, aucune activation d'exécution.
5. Aucune dépendance payante : stdlib Python, Qt/SQLite déjà présents.
6. Le futur n'est jamais fourni au moteur : replay et overlay n'exposent que `candles[:cursor+1]`.

## 4. Plan de développement (une fonctionnalité à la fois)

| Étape | Fichiers | Test |
|---|---|---|
| 1. Overlay | `smc/overlay.py`, `SmcOverlay.{h,cpp}`, `SmcLabScreen` | `tests/test_overlay.py` |
| 2. Replay | `backtesting/replay.py` (extension), `SmcLabScreen` | `tests/test_replay_session.py` |
| 3. Performance | `journal/performance.py`, `journal/store.py`, `journal/mt5_sync.py`, `mt5_provider --history` | `tests/test_performance.py`, `tests/test_mt5_sync.py` |
| 4. Scanner | `smc/scanner.py`, `mt5_scanner.py`, onglet Scanner | `tests/test_scanner.py` |
| 5. Fiabilité | `tests/test_reliability.py`, `test_smc.py` enrichi | CI + local |

Chaque étape est testée avant de passer à la suivante, et les fonctionnalités déjà
vertes (smoke 14/14, SMC 12/12, CI 5 jobs) restent la référence de non-régression.

## 5. Précisions de revue (2026-12-05) - à intégrer avant le code

Deux conclusions de l'audit initial sont corrigées, et le périmètre MTF est étendu.

### 5.1 G4 - les timestamps MT5 sont en UTC

La documentation officielle MetaTrader 5 indique que les horaires de bougies
renvoyés par l'API Python (`copy_rates_from_pos`) sont en UTC. La conversion
actuelle :

```python
datetime.fromtimestamp(ts, tz=timezone.utc)
```

est donc **correcte** et doit être conservée : ne pas ajouter de décalage
UTC+2/UTC+3 (l'heure serveur `TimeCurrent()` est une notion MQL5 distincte).

Le vrai défaut est ailleurs : `session_of()` compare des heures UTC fixes et
ignore l'heure d'été. Correction retenue :

- sessions calculées avec des fenêtres locales et une gestion DST explicite
  (Londres, New York, Tokyo ; `zoneinfo` si la base IANA est disponible, règles
  de DST en repli sinon) ;
- profil par catégorie d'instrument (`fx`, `index`, `synthetic`, `crypto`) ;
  les indices synthétiques sont traités comme un marché continu, pas comme du
  Forex.

### 5.2 G3 - les dernières bougies n'ont pas à être au même timestamp

À 10:27 UTC, il est normal que la dernière bougie clôturée soit H4 08:00,
H1 10:00, M15 10:15, M5 10:25 et M1 10:26.

Il ne faut donc **pas** aligner les timestamp des dernières bougies. Il faut :

- un instant de décision UTC commun `as_of` ;
- pour chaque TF, la dernière bougie **clôturée** à `as_of` (`open_time +
  durée <= as_of`), jamais une bougie qui se clôture après ;
- exposer l'âge de chaque information et signaler les données réellement
  périmées, le décalage naturel entre TF n'étant pas une erreur.

### 5.3 Bougies en formation

La bougie en cours ne doit jamais confirmer un BOS, CHoCH, FVG ou Order Block.
Le fournisseur doit :

- calculer `is_closed` réellement (durée de la TF comparée à `as_of`) ;
- transmettre les bougies clôturées au moteur d'analyse ;
- garder la bougie courante affichable sur le graphique, marquée non clôturée ;
- exposer séparément les détections **provisoires** (dépendant de la bougie en
  formation) des détections **confirmées**, avec `confirmed_index`.

### 5.4 Confluence structurelle et verdicts

Distinguer explicitement :

| Notion | Définition |
|---|---|
| Correction interne | Mouvement contraire sans cassure du niveau structurel protégé. |
| Contradiction structurelle | CHoCH confirmé sur un TF intermédiaire **et** clôture au-delà du niveau protégé. |
| Invalidation | H4 a retourné sa structure, ou condition explicite du scénario (`validator` REJECT). |

Rôles : H4 contexte, H1 intermédiaire, M15 setup, M5 confirmation, M1 déclencheur.
Un H4 baissier + M1 haussier sans cassure protégée donne **CAUTION**, pas REJECT.

Trois verdicts séparés sont exposés :

| Niveau | Question |
|---|---|
| Context | Le marché offre-t-il un biais exploitable ? |
| Setup | Une configuration SMC est-elle constituée ? |
| Execution | Le déclencheur M1 est-il confirmé ? |
| Overall | VALID / CAUTION / REJECT |

### 5.5 Tests obligatoires ajoutés

- timestamps MT5 UTC réels ;
- changements d'heure Londres / New York ;
- exclusion des bougies en formation ;
- synchronisation `as_of` et détection des données périmées ;
- H4 baissier + M1 haussier sans contradiction = CAUTION ;
- invalidation structurelle réelle = REJECT ;
- correction M1 sans invalidation H4 = pas de REJECT ;
- temporalité absente = CAUTION explicite ;
- anti-look-ahead sur toutes les temporalités ;
- suppression du doublon `test_mtf_worst_timeframe_wins` dans `test_smc.py`.

### 5.6 Rôles et niveaux d'invalidation (2e revue)

- **H1** obtient un verdict `intermediate` explicite : VALID s'il confirme H4,
  CAUTION s'il diverge en correction, REJECT seulement s'il contredit la
  structure au-delà du niveau protégé. Il influence le verdict global (VALID
  exige son accord) sans veto automatique.
- **Trois niveaux** distincts sont exposés dans `structure_events` :
  `level_breach` (prix au-delà du niveau), `structure_contradiction` (CHoCH
  confirmé H1/M15 au-delà) et `htf_invalidation` (H4 retourné + contradiction,
  ou validator H4 REJECT). Un simple franchissement M1 ne change pas la tendance.
- **Tests DST aux dates de transition** : quand Londres et New York ne changent
  pas d'heure le même jour (mars et octobre/novembre).

### 5.7 Statut des points G8-G11

| Réf. | Statut | Preuve |
|---|---|---|
| G8 | Fermé | `fetch_mtf()` ne renvoie plus les bougies par TF (payload allégé) |
| G9 | Fermé | `Mt5Producer` republie `smc:analysis:<symbol>:<tf>` et `smc:provisional:<symbol>:<tf>` |
| G10 | Fermé | `symbol_select(symbol, True)` avant `copy_rates` dans `_open()` |
| G11 | Fermé | `test_mtf_hierarchy.py`, test de bougie en formation, DST, provisoire, anti-look-ahead |

Le « doublon » de `test_smc.py` était un artefact d'affichage de l'audit : le
fichier contient 12 définitions uniques, aucune correction n'était nécessaire.

### 5.8 Deuxième passe MTF - G12 à G15 (2026-12-05)

| Réf. | Constat | Correction | Preuve |
|---|---|---|---|
| G12 | `level_breach` n'existait que si une divergence était créée ; un M1 au-delà du niveau avec le même biais restait VALID | `level_breach` est calculé indépendamment (`broke_protected` ou TF au-delà) et plafonne le verdict à CAUTION | `test_g12_level_breach_without_divergence_caps_at_caution` |
| G13 | `broke_protected` (prix du TF le plus bas) servait à qualifier les CHoCH H1/M15 | Chaque `last_event` porte le prix de clôture et l'heure de sa bougie de confirmation ; H1/M15 sont jugés sur leur propre clôture | `test_g13_m1_breach_does_not_make_an_h1_choch_a_contradiction`, `test_g13_h1_closing_beyond_with_choch_is_a_contradiction` |
| G14 | `trigger` = présence d'un ancien BOS ou d'un displacement historique | Déclencheur = événement clôturé, indexé, daté, frais (5 bougies M1), postérieur à M15 puis M5, de même direction | `test_g14_old_displacement...`, `test_g14_old_bos...`, `test_g14_trigger_before_the_setup...` |
| G15 | Setup VALID = simple égalité M15/H4 | Setup VALID exige en plus un événement structurel récent **et** une zone active dans le sens du contexte ; `checks` expose chaque condition | `test_g15_aligned_m15_without_a_zone_is_not_a_setup` |

La configuration complète et chronologiquement cohérente atteint VALID :
`test_g14_g15_complete_chronological_setup_reaches_valid`.

Total : **104 tests** (contre 96), dont **33** pour `test_mtf_hierarchy.py`.
Aucun test existant n'a été supprimé. Aucune modification C++ pour ces points.

Limites restantes :
- la validation MT5 réelle reste impossible depuis cet environnement
  (`IPC initialize failed`, terminal sandboxé) ; le compte Demo Deriv [redacted demo login]
  n'a pas pu être testé sans mot de passe ni IPC ;
- la validation sur les flux Weltrade et sur plusieurs symboles reste à faire
  depuis l'application lancée en administrateur ;
- aucun run CI n'a été lancé pour cette passe, à la demande.

### 5.9 Troisième passe MTF - G16 à G18 (2026-12-05)

| Réf. | Constat | Correction | Preuve |
|---|---|---|---|
| G16 | Seul le TF le plus bas était comparé au niveau protégé, et une TF de même biais que H4 n'était pas enregistrée | Chaque TF (H1, M15, M5, M1) est contrôlée indépendamment : `{timeframe, close_price, protected_level, close_time, kind, confirmed_structure}` dans `level_breach.events` | `test_g16_h1_breach_is_recorded_even_when_m1_is_back` |
| G17 | `after_m5` vérifiait seulement M1 >= M5 ; une confirmation M5 antérieure au setup passait | Chronologie stricte `t_M15 < t_M5 <= t_M1 <= as_of`, M5 confirmée, récente (5 bougies M5) et dans le sens du contexte | `test_g17_m5_before_the_setup...`, `test_g17_missing_m5...`, `test_g17_stale_m5...` |
| G18 | Le displacement héritait du biais structurel M1 | Chaque displacement expose index, timestamp, close_time, open, close, direction réelle (close vs open) et taille du corps ; le déclencheur utilise cette direction, et l'âge doit vérifier `0 <= as_of - t <= limite` | `test_g18_bearish_displacement...`, `test_g18_bullish_displacement...`, `test_g18_displacement_matching...`, `test_g18_future_trigger_timestamp...` |

La séquence complète M15 -> M5 -> M1 avec displacement dans le sens du contexte
atteint VALID : `test_g17_g18_complete_sequence_with_displacement_is_valid`.

Total : **113 tests** (contre 104), dont **42** pour `test_mtf_hierarchy.py`.
Aucun test supprimé, aucune modification C++, aucun run CI lancé, Phase 3 non
commencée.

### 5.10 Quatrième passe MTF - G19 et G20 (2026-12-05)

| Réf. | Constat | Correction | Preuve |
|---|---|---|---|
| G19 | `zone_active` vérifiait seulement l'existence d'un OB/FVG directionnel | Trois états distincts par zone : `zone_available` (zone active), `zone_interaction` (le prix l'a touchée / s'y trouve) et `zone_rejection` (bougie de confirmation refermée dans le sens de la zone) ; exposés dans `setup.checks` et `timeframes.M15.zone_interaction` | `test_g19_available_zone_without_interaction_is_caution`, `test_g19_interaction_without_rejection_is_caution`, `test_g19_zone_reaction_is_a_setup` |
| G20 | Toute présence d'un événement M5 comptait comme confirmation | `SETUP_EVENTS = {BOS, CHOCH}` et `CONFIRMATION_EVENTS = {CHOCH, BOS}` sont documentés et renvoyés dans `execution.setup_events` / `execution.confirmation_events` ; un autre type (`displacement`, `sweep`) donne `m5_kind_admissible=false` et Execution CAUTION | `test_g20_m5_kind_is_reported`, `test_g20_non_admissible_m5_event_is_caution`, `test_g20_sweep_is_not_a_confirmation` |

Total : **119 tests** (contre 113), dont **48** pour `test_mtf_hierarchy.py`.
Les 113 tests précédents sont conservés. Aucune modification C++, aucun ordre,
Phase 3 non commencée. `AUDIT_PHASE2.md` est inclus dans le même commit que le
moteur et les tests, pour la traçabilité.

## 6. SMC Historical Backtest Engine (2026-12-06)

Décision de conception : le backtest est un consommateur des moteurs existants
(`smc`, `mtf`, `risk`, `performance`, `advanced`), pas une réimplémentation.

### Composants (`scripts/custom/backtest/smc_backtest_engine.py`)

| Bloc | Rôle |
|---|---|
| Loader | Pagination MT5 par `pos` (≤ 50 000 barres/appel, `page_size` configurable), déduplication par timestamp, tri, exclusion des bougies non clôturées, détection des trous (dont week-ends), hash SHA-256 du dataset |
| Replay `as_of` | `AsOfSeries` : bisect sur les heures de clôture ; une TF ne voit jamais une bougie qui se clôture après l'instant de décision |
| Snapshots | Fenêtre glissante documentée par TF (`--window`), cache par index, confluence MTF recalculée uniquement quand la signature d'un snapshot change |
| State machine | `IDLE → CONTEXT_READY → SETUP_FORMING → CONFIRMED → ENTRY_EXECUTED → CLOSED / INVALIDATED` |
| Gate d'entrée | `analyze_mtf(...)["verdict"] == "VALID"` uniquement |
| Risque | 0,25 % par défaut via `risk.size_position` avec `tick_size` / `tick_value` réels ; volume arrondi au `volume_step`, plafonné à `volume_max`, rejeté sous `volume_min` |
| Stop / cible | Stop structurel M15 + buffer figé à l'entrée, TP = 2R |
| Sortie | SL avant TP si les deux sont touchés dans la même bougie (pas de ticks), gap au-delà du stop rempli à l'ouverture |
| Coûts | Brut et net séparés : spread et swap estimés, commission **non inventée** (`commission_verified=false` sauf `--fees-per-lot`) |
| Rapport | Performance, segments 60/20/20, walk-forward, Monte Carlo 5 000, notes de limites |
| Checkpoint | Reprise JSON (`--checkpoint`, `--resume`) vérifiée identique à un run ininterrompu |

### Tests (`tests/test_backtest_engine.py`, 15)

```
loader pagination/dédup/limite · bougie en formation exclue · trous détectés
hash indépendant de la taille de page · as_of sans futur · confluence sur closes only
spec d'instrument · volume plafonné et minimum rejeté · SL avant TP · TP/SL/gap
mapping d'états · gate VALID + dry-run sans entrée · reprise checkpoint identique
segments 60/20/20 · rapport avec Monte Carlo et walk-forward
```

### Résultats

- Suite complète locale : **134 tests**, tous verts (119 précédents + 15).
- CLI de bout en bout sur dataset sauvegardé (`--load-data`, sans MT5) :
  60 pas évalués, 60 CAUTION, 0 trade — attendu sur données synthétiques.

### Limites

- Le dry-run réel V75 **n'a pas été exécuté** dans cet environnement :
  `MT5 initialize: false (-10003, IPC initialize failed, Pipe server didn't answer)`.
- La profondeur d'historique (M1 50 000 depuis 2026-09-27, H4 17 378 barres,
  etc.) provient de la session kernel de l'utilisateur et n'est pas reproductible ici.
- Aucune statistique de rentabilité n'est annoncée : le moteur ne produit que
  des mesures, avec les coûts non vérifiés explicitement signalés.

### Corrections de la revue (5 points)

| Point relevé | Correction | Test |
|---|---|---|
| Cache MTF périmé : signature sans le dernier indice/prix | La signature inclut désormais l'indice de bougie et `close/high/low` par TF | `test_snapshot_signature_changes_with_a_new_candle` |
| Entrée au close de la bougie de signal | Entrée à l'**ouverture de la bougie suivante**, état `pending` sauvegardé dans le checkpoint | `test_entry_fills_at_the_next_bar_open` |
| Risque/P&L recalculés via `contract_size` alors que le sizing utilise `tick_size/tick_value` | Convention monétaire unique `_money()` alignée sur le sizing ; repli `contract_size` seulement si tick absent, et exposé | `test_volume_is_capped_and_minimum_is_enforced`, `test_money_convention_is_recorded` |
| Monte Carlo recevant des R comme rendements | Monte Carlo sur `pnl / equity_before` par trade, avec `monte_carlo_basis` explicite | `test_report_has_monte_carlo_and_walk_forward` |
| Découpage 60/20/20 par nombre de trades | Découpage **chronologique** sur la période du dataset, frontières exposées par segment | `test_split_60_20_20_is_temporal` |

La catégorie par défaut du CLI est maintenant `synthetic` (V75 et indices Deriv) ;
`--category fx` reste disponible pour le Forex.

Total : **137 tests** (contre 134), dont **18** pour `test_backtest_engine.py`.



