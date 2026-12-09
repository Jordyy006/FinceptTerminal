# AUDIT_PHASE4.md

## P4.0 - Autonomous Market Monitoring : audit d'architecture et conception

> Statut : **conception uniquement**. Aucun code fonctionnel, aucun test supprimé,
> aucun run CI lancé pour ce document. Les moteurs SMC, MTF et Validator ne sont
> pas modifiés. Aucun ordre de trading n'est possible depuis la surveillance.
>
> Prémisse acceptée par le porteur du projet : la Phase 3 est close au titre du
> critère de recette déjà accepté (recherche multi-agents complète, budget
> observable, validation et persistance testées avec un modèle OpenRouter
> alternatif). La recette DeepSeek V4.1 Flash n'est pas exigée pour P4.0.

---

## 1. Audit de l'architecture actuelle

### 1.1 HEAD et CI

| Élément | Valeur constatée |
|---|---|
| Branche | `main` |
| HEAD | `3b2297c` - `fix(research): skip inapplicable agents, surface unverified levels, keep request_id` |
| Arbre de travail | propre |
| CI du HEAD | run `48250890841`, dispatché, en cours au moment de l'audit |
| Dernier run vert connu | `48123109953` sur `e7a5731` (Windows x64) |

Le dépôt local est `C:\Users\Jordy\Documents\Production_Claude\FinceptTerminal`.
Toutes les affirmations ci-dessous viennent du code lu dans ce dépôt, pas des
notes de projet.

### 1.2 Découpage C++ réel (`fincept-qt/src`)

| Zone | Fichiers | Rôle constaté |
|---|---:|---|
| `app` | 32 | `main.cpp`, `WindowFrame*`, `DockScreenRouter*`, `TerminalShell`, enregistrement des écrans |
| `core` | 153 | socle (process, logging, result, threads, settings, privacy) |
| `datahub` | 8 | pub/sub interne, `DataHub`, `Producer`, `TopicPolicy`, `Mt5Producer` |
| `python` | 8 | `PythonRunner`, `PythonSetupManager`, `PythonWorker` |
| `services` | 685 | services applicatifs (LLM, agents, marchés, notifications, ...) |
| `screens` | 1264 | écrans Qt, dont `ai_research/AiResearchScreen` et `smc/SmcLabScreen` |
| `storage` | 175 | SQLite, `BaseRepository`, une trentaine de repositories, migrations `v001`..`v066` |
| `trading` | 214 | couche trading (Risk Manager, ordres, paper) - **jamais utilisée par les agents** |
| `algo_engine` | 48 | scan/alertes, backtest, `ScanMonitor`, `RealtimeScanRunner` |
| `mcp` | 88 | serveur/outils MCP |
| `ui` | 288 | thème, widgets, graphs, notifications de bureau |
| `network`, `auth` | 7 + 21 | HTTP, authentification |

### 1.3 Découpage Python (`fincept-qt/scripts`)

| Répertoire | Rôle constaté |
|---|---|
| `custom/` | nos moteurs : `trading_engines/smc`, `ai_agents`, `backtest`, `data_providers`, `integrations`, `tests` |
| `agents/finagent_core` | runtime agents historique, utilisé par `AgentService` |
| `fincept_mcp` | outils MCP Python |
| `Analytics`, `strategies`, `exchange`, ... | analytics du terminal |

`custom/` est le point d'ancrage de Fincept Quant Intelligence. Les scripts sont
exécutés en sous-processus par `PythonRunner`, avec `FINCEPT_DATA_DIR` pointé sur
le dossier d'installation (`PythonRunner.cpp:719`).

### 1.4 DataHub

API réellement lue dans `src/datahub/DataHub.h` :

- singleton `DataHub::instance()`, vivant sur le thread principal ;
- `publish()` thread-safe, `publish_error()` avec backoff exponentiel ;
- `subscribe(owner, topic, slot)` et `subscribe_pattern(owner, pattern, slot)` ;
- `subscribe_errors` / `subscribe_pattern_errors` ;
- `request(topic(s), force)` avec coalescing (100 ms par défaut), rate-limit par
  producteur et `min_interval_ms` de la politique de topic ;
- `peek()` (TTL) / `peek_raw()` (dernière valeur connue) ;
- `stats()`, `age_ms()`, `last_error()`, `retire_topic()` ;
- producteurs enregistrés via `register_producer(Producer*)`.

Le DataHub est donc le bon bus pour la surveillance : elle peut s'abonner aux
topics MT5 existants sans créer un second bus.

### 1.5 PythonRunner

Contrat réel (`src/python/PythonRunner.h`) :

- exécution asynchrone de scripts en sous-processus, callback sur l'event loop ;
- **maximum 3 processus concurrents** (`DEFAULT_MAX_CONCURRENT = 3`), file d'attente ;
- `RunOptions` : `expect_json`, `timeout_ms`, `stdin_data`, `cancel_token`,
  `credential_allowlist`, `max_output_bytes`, `stream_stdout` ;
- `shutdown()` à la fermeture de l'application.

Conséquence majeure pour P4 : chaque `mt5_provider.py` est un processus. Un cycle
de surveillance multipliant les processus peut saturer les 3 slots et retarder
une recherche IA. La conception doit borner le fan-out (voir §11).

### 1.6 MT5 en lecture seule

- `scripts/custom/data_providers/mt5/mt5_provider.py` : `fetch_candles`,
  `fetch_mtf`, `symbols`, `account_info`, `history` ; options `--symbol`,
  `--timeframe`, `--count`, `--analyze`, `--mtf`, `--as-of`, `--account`,
  `--symbols/--group/--visible-only`, `--history`.
- Aucun `order_send` dans ce fichier ni dans les agents (audit précédent).
- `Mt5Producer` expose :
  - `smc:candle:<SYMBOL>:<TF>`
  - `smc:analysis:<SYMBOL>:<TF>`
  - `smc:provisional:<SYMBOL>:<TF>`
  - `smc:mtf:<SYMBOL>`
  - `smc:account:<ACCOUNT_ID>`
  - `mt5:symbols` et `mt5:symbols:manual` (cache 60 s)
- `Mt5Producer` est enregistré une seule fois dans `app/main.cpp:852`.
- Le catalogue d'instruments vient du serveur MT5 réellement connecté, via
  `mt5.symbols_get()`, sans `symbol_select()` de masse.

### 1.7 Moteurs SMC, MTF et Validator

`trading_engines/smc/smc.py` :

- `Candle`, `SwingPoint`, `Zone`, `StructureEvent` ;
- `swing_points`, `market_structure`, `fair_value_gaps`, `order_blocks`,
  `liquidity`, `premium_discount`, `displacement`, `session_of` ;
- `analyze(candles)` retourne `swings`, `structure`, `order_blocks`, `fvgs`,
  `liquidity`, `premium_discount`, `displacement`, `session`.

`trading_engines/smc/mtf.py` :

- `align_timeframes`, `per_timeframe_report`, `confluence`, `analyze_mtf` ;
- hiérarchie H4 contexte, H1 intermédiaire, M15 setup, M5 confirmation, M1 trigger ;
- sortie de confluence : `bias`, `alignment`, `verdict`, `context/intermediate/setup/execution`,
  `divergences`, `corrections`, `contradictions`, `invalidations`,
  `structure_events {level_breach, structure_contradiction, htf_invalidation}`,
  `protected_level`, `broke_protected`, `missing`, `price`, `reasons`, `blockers` ;
- bougies non clôturées exclues, `as_of` UTC unique, données périmées marquées.

`trading_engines/smc/validator.py` : `validate` et `validate_roles`
(`context=H4`, `intermediate=H1`, `setup=M15`, `confirmation=M5`, `trigger=M1`).
Le Validator produit un statut déterministe et des raisons ; il ne prédit pas la
rentabilité.

### 1.8 Market Context

`ai_agents/market_context.py` :

- `instrument_category`, `resolve_category`, `build_market_context`,
  `context_hash`, `render_context_for_agent`, `atr` ;
- `build_market_context` exécute `validate_roles` (`market_context.py:190`) et
  expose `validator` dans le contexte (`:282`).

C'est le point naturel pour la qualification d'un événement : un seul appel
Python peut produire MTF + Validator + qualité de données, et le contexte est
hachable pour la réutilisation.

### 1.9 Agent Engine et Research Workspace

- `ai_agents/agent_engine.py` : `ROLES` (10), `AGENT_SPECS`, `OUTPUT_SCHEMA`,
  `agent_prompt`, `validate_report`, `deterministic_red_team`, `cross_examine`,
  `synthesize`, `_agent_trace`, `_group_conditions`.
- `ai_agents/research_team.py` : `ResearchConfig`, `team_config`,
  `plan_research(context, agents, max_chars, prior)`, `parse_agent_json`,
  `run_research(context, llm_fn, config, cancel)`.
- `ai_agents/research_workspace.py` : SQLite `research_sessions`
  (`start`, `save`, `cancel`, `get`, `list`, `rerun`, `execute_session`),
  base par défaut `%LOCALAPPDATA%\com.fincept.terminal.community\research.db`
  ou `FINCEPT_DATA_DIR/research.db`.
- **Constat structurel** : l'orchestration réelle du workflow (stages,
  re-planification avec rapports antérieurs, réparation Quant, persistance,
  annulation) vit dans `screens/ai_research/AiResearchScreen.cpp` (~48 KB).
  Il n'existe aucun runner headless C++ réutilisable. C'est le principal
  obstacle à une surveillance qui déclenche une recherche sans écran ouvert.

### 1.10 Surveillance et notifications déjà présentes (à réutiliser, pas à doubler)

| Composant | Fichier | Ce qu'il fait réellement |
|---|---|---|
| `ScanMonitor` | `algo_engine/ScanMonitor.*` | singleton thread principal ; charge les `ScanWatch` actifs, `QTimer` par watch, edge + cooldown, dispatch toast + `NotificationService` + `ScanEventRepository` |
| `ScanWatchRepository` | `storage/repositories/ScanWatchRepository.*` | table `scan_watches` : conditions, symboles, universe, timeframe, cooldown, actions, actif, statut, last_eval/fired |
| `ScanEventRepository` | idem | historique des déclenchements |
| `RealtimeScanRunner` | `algo_engine/RealtimeScanRunner.*` | scan temps réel d'un univers sur un `QThread` dédié, avec état par symbole et cooldown |
| `WatchlistAlertService` | `services/markets/WatchlistAlertService.*` | abonnements `market:quote:<SYM>`, évaluation d'alertes, cooldown 5 min, Toast + NotificationService |
| `WatchlistRepository` | `storage/repositories/WatchlistRepository.*` | watchlists, symboles, alertes (v054) |
| `NotificationService` | `services/notifications/NotificationService.*` | 15 providers enregistrés, **dont `NtfyProvider`**, historique, triggers |
| `DesktopNotifier` / `ToastService` | `ui/notifications/*` | notification bureau / toast |

Aucun de ces composants ne connaît les événements SMC structurels. Mais leurs
patrons (singleton, `QTimer`, repository, cooldown, notification) sont les
conventions à réutiliser.

### 1.11 Persistance

- SQLite applicative `fincept.db` via `Database::instance()`, migrations
  numérotées `v001`..`v066`, `BaseRepository<T>`, `Result<T>`.
- Repositories existants (une trentaine) : watchlists, scan watches/events,
  alertes, sessions, configurations LLM, etc.
- La base des sessions de recherche (`research.db`) est **séparée**, côté
  Python (`ResearchWorkspace`).
- Les réglages non structurés passent par `SettingsRepository` (clé/valeur).

### 1.12 Écrans et self-tests

- Enregistrement des écrans dans `app/WindowFrame_Setup.cpp` :
  `dock_router_->register_factory("smc_lab", ...)`, `("ai_research", ...)`.
- Table unique des self-tests headless dans `app/main.cpp:1901` :
  `--selftest-tools`, `--selftest-llm-tools`, `--selftest-mcp-server`,
  `--selftest-ui-tools`, `--selftest-feeds`, `--selftest-dock-layout`,
  `--selftest-live-table`, `--selftest-chart-kit`, `--selftest-fno-algo`,
  `--selftest-universe-scan`, `--selftest-paper`, `--selftest-portfolio-monitor`,
  `--selftest-portfolio-replication`, `--selftest-arena`.
  `--selftest-list` énumère la table ; ajouter une suite suffit à ce que la CI
  la voie.
- Tests Python : `scripts/custom/tests/*` exécutés par le workflow
  `build-cpp.yml` (239 tests verts au dernier état local).
- `ScreenSmokeTest` construit tous les écrans enregistrés pour attraper les
  erreurs de runtime natifs.

### 1.13 Constats structurants

1. **La logique de recherche IA est captive de l'écran** : aucun service
   headless ne peut déclencher un run complet. P4 doit extraire un
   `ResearchSessionRunner` réutilisable (écran + moniteur), pas dupliquer la
   boucle.
2. **Pas de contrat d'événement SMC normalisé** : les données utiles existent
   (`structure_events`, zones, divergences), mais rien ne les transforme en
   événement dédupliqué et qualifié.
3. **La surveillance existante n'est pas SMC** : `ScanMonitor` et
   `WatchlistAlertService` travaillent sur des conditions/prix, pas sur les
   structures MTF.
4. **Aucune persistance de qualification ni de lien événement → session IA**.
5. **Fan-out de processus** : chaque instrument/timeframe MT5 est un processus
   Python ; la limite de 3 impose une cadence et une priorité.
6. **Deux bases** : `fincept.db` (C++) et `research.db` (Python). Le lien
   événement → session doit tolérer une base Python absente ou verrouillée.
7. **Pas de service de surveillance SMC** : il faut un coordinateur possédé par
   l'application (comme `ScanMonitor`), démarré dans `main.cpp` et arrêté sur
   `aboutToQuit`.

---

## 2. Inventaire des composants réutilisables

| Besoin P4 | Composant existant | Réutilisation | Nouveau code |
|---|---|---|---|
| Bus de données | `DataHub` | tel quel | - |
| Données MT5 | `Mt5Producer`, `mt5_provider.py` | tel quel | - |
| Catalogue instruments | topic `mt5:symbols` | tel quel | - |
| Contexte marché | `build_market_context` | tel quel | - |
| MTF | `confluence`, `analyze_mtf` | tel quel | - |
| Validator | `validate_roles` | via Market Context | - |
| Sessions de recherche | `ResearchWorkspace` | tel quel | - |
| Boucle de recherche | `ResearchSessionRunner` | **à extraire de l'écran** | `src/services/agents/ResearchSessionRunner.*` |
| Notifications | `NotificationService` + `NtfyProvider` | tel quel | éventuel `NotifTrigger::MarketMonitor` |
| Patron de surveillance | `ScanMonitor`, `ScanWatchRepository` | patron, pas la table | repos `monitor_*` |
| Watchlist | `WatchlistRepository` | optionnel (source d'instruments) | config de surveillance dédiée |
| Réglages | `SettingsRepository` | tel quel | clés `monitor.*` |
| Écran | convention `register_factory` | patron | `screens/monitor/MonitorScreen.*` |
| Tests C++ | table `kSelftestSuites` | patron | `--selftest-monitor` |
| Tests Python | `scripts/custom/tests` | patron | `test_monitor_engine.py` |

---

## 3. Tableau des responsabilités

Principe : C++ = interface, orchestration, persistance, threads, dispatch ;
Python = logique métier déterministe (SMC, MTF, Validator, contexte, politique
d'événements), conformément aux conventions du dépôt.

| Responsabilité | C++ | Python | Justification |
|---|---|---|---|
| Monitoring Coordinator | **Oui** (`MonitorCoordinator`) | - | service Qt, timers, DataHub, cycle de vie |
| Instrument Registry | oui (consommation `mt5:symbols`) | source MT5 (existant) | le catalogue est déjà produit par `Mt5Producer` |
| Watchlist Manager | **Oui** (repo SQLite + UI) | - | persistance et UI Qt |
| Market Data Scheduler | **Oui** | - | timers, `DataHub::request`, backoff |
| SMC Event Adapter | collecte | **Oui** (normalisation dans `monitor_engine.py`) | la sémantique SMC est métier |
| Event Detector | - | **Oui** | règles, confirmation, hiérarchie |
| Qualification Engine | persistance des transitions | **Oui** (machine à états, politique) | logique métier configurable |
| Validator gate | - | **Oui** (existant, via contexte) | déjà autoritaire |
| AI Research Dispatcher | **Oui** (`ResearchSessionRunner`, `LlmService`) | contrats/prompts existants | l'accès LLM est C++ |
| Dedup / Cooldown | persistance + gate | calcul des clés | état durable C++, sémantique Python |
| State Repository | **Oui** | - | SQLite applicative via repositories |
| Notification Dispatcher | **Oui** | - | `NotificationService` |
| Dashboard | **Oui** (`MonitorScreen`) | - | Qt |
| Tests de simulation | selftest C++ | tests Python | conventions existantes |

---

## 4. Architecture proposée

### 4.1 Vue d'ensemble

```
MT5 (lecture seule)
  └─ mt5_provider.py ──► Mt5Producer ──► DataHub (smc:*, mt5:symbols)
                                            │
                                  MonitorCoordinator (C++, thread principal)
                                    ├─ MonitorCatalog (instruments, fraîcheur)
                                    ├─ MonitorScheduler (timers, priorités, backoff)
                                    ├─ MonitorGate (dedup + cooldown)
                                    ├─ MonitorRepository (état, événements, métriques)
                                    ├─ analyst.py monitor-detect / monitor-qualify (Python, max 3 slots)
                                    │     └─ SMC/MTF/Validator/Market Context existants
                                    ├─ ResearchSessionRunner ──► LlmService ──► Agent Engine
                                    │                                └─ ResearchWorkspace (research.db)
                                    ├─ NotificationService (ntfy, ...)
                                    └─ MonitorScreen (dashboard Qt)
```

Aucun second DataHub, aucun second `Mt5Producer`, aucun second Agent Engine.

### 4.2 Composants et fichiers

| # | Composant | Fichiers existants concernés | Nouveaux fichiers |
|---|---|---|---|
| 1 | Monitoring Coordinator | `app/main.cpp` (démarrage comme `ScanMonitor`), `algo_engine/ScanMonitor.*` (patron), `datahub/DataHub.h` | `src/monitor/MonitorCoordinator.h/.cpp` |
| 2 | Instrument Registry | `datahub/Mt5Producer.*`, `mt5_provider.py` (`symbols`) | `src/monitor/MonitorCatalog.h/.cpp` |
| 3 | Watchlist Manager | `WatchlistRepository.*` (option), `SettingsRepository.*` | `src/monitor/MonitorWatchlist.h/.cpp`, `src/storage/repositories/MonitorWatchRepository.h/.cpp` |
| 4 | Market Data Scheduler | `DataHub` (`request`, `age_ms`, `last_error`), `Mt5Producer` | `src/monitor/MonitorScheduler.h/.cpp` |
| 5 | SMC Event Adapter | `mtf.py` (`structure_events`, divergences), `smc.py` (`analyze`) | `scripts/custom/ai_agents/monitor_engine.py` (normalisation), `src/monitor/SmcEventAdapter.h/.cpp` (collecte) |
| 6 | Event Detector | `mtf.py`, `validator.py` | `monitor_engine.py::detect_events` |
| 7 | Qualification Engine | `market_context.py` (`build_market_context` → `validate_roles`) | `monitor_engine.py::qualify`, `src/monitor/MonitorQualification.h/.cpp` (état) |
| 8 | AI Research Dispatcher | `AiResearchScreen.cpp` (logique à extraire), `LlmService`, `research_team.py`, `agent_engine.py` | `src/services/agents/ResearchSessionRunner.h/.cpp`, `src/monitor/MonitorResearchDispatcher.h/.cpp` |
| 9 | Cooldown / Dedup | `ScanMonitor.cpp` (patron edge+cooldown), `ScanWatchRepository` | `src/monitor/MonitorGate.h/.cpp`, `monitor_engine.py::dedup_key` |
| 10 | State Repository | `BaseRepository.h`, `storage/sqlite/migrations/v066_notes_board.cpp` (dernier), `ScanWatchRepository` (patron) | `src/storage/repositories/MonitorEventRepository.h/.cpp`, `MonitorWatchRepository`, `MonitorLinkRepository`, migration `v067_market_monitoring.cpp` |
| 11 | Notification Dispatcher | `services/notifications/NotificationService.*`, `providers/NtfyProvider.*` | extension éventuelle de `NotifTrigger` |
| 12 | Monitor Dashboard | `app/WindowFrame_Setup.cpp` (`register_factory`), `screens/smc/SmcLabScreen.*` (patron d'écran DataHub) | `src/screens/monitor/MonitorScreen.h/.cpp` |
| 13 | Tests | `app/main.cpp` (`kSelftestSuites`), `scripts/custom/tests` | `src/monitor/MonitorSelftest.h/.cpp`, `scripts/custom/tests/test_monitor_engine.py` |

---

## 5. Flux de données

### 5.1 Cycle de surveillance

```mermaid
flowchart TD
    A[MT5 connecté] -->|symbols_get| B[mt5_provider --symbols]
    B --> C[DataHub mt5:symbols]
    C --> D[MonitorCatalog]
    D --> E[MonitorScheduler]
    E -->|request smc:mtf + smc:analysis| F[Mt5Producer]
    F -->|PythonRunner max 3| G[mt5_provider --mtf]
    G --> H[DataHub smc:mtf:SYMBOL]
    H --> I[MonitorCoordinator]
    I -->|batch JSON| J[analyst.py monitor-detect]
    J -->|événements normalisés| K[MonitorGate dedup + cooldown]
    K -->|nouveaux seulement| L[analyst.py monitor-qualify]
    L --> M[Motifs SMC/MTF/Validator existants]
    M -->|VALIDATED / CAUTION / REJECT| N[MonitorRepository]
    N -->|VALIDATED + politique de coût| O[ResearchSessionRunner]
    O --> P[Agent Engine 10 agents]
    P --> Q[ResearchWorkspace research.db]
    O --> R[NotificationService ntfy]
    N --> S[MonitorScreen]
```

### 5.2 Séquence d'un déclenchement

```mermaid
sequenceDiagram
    participant MT5
    participant Hub as DataHub
    participant Mon as MonitorCoordinator
    participant Py as analyst.py
    participant Repo as MonitorRepository
    participant Res as ResearchSessionRunner
    participant LLM as LlmService
    MT5->>Hub: smc:mtf / smc:analysis (publie)
    Hub->>Mon: abonnement livre le snapshot
    Mon->>Py: monitor-detect (batch borné, via PythonRunner)
    Py-->>Mon: événements + dedup_key + priorité
    Mon->>Repo: upsert événement (DETECTED)
    Mon->>Py: monitor-qualify (contexte partagé as_of)
    Py-->>Mon: statut Validator + verdict MTF + raisons
    Mon->>Repo: transition (VALIDATED / BLOCKED / EXPIRED)
    alt VALIDATED et budget disponible
        Mon->>Res: start_research(agent_subset, context_hash)
        Res->>LLM: chat_streaming par agent
        LLM-->>Res: rapports
        Res->>Repo: lien session + statut
        Mon->>Repo: COMPLETED
    else bloqué
        Mon->>Repo: BLOCKED avec raison
    end
```

---

## 6. Machine à états

```mermaid
stateDiagram-v2
    [*] --> DETECTED
    DETECTED --> QUALIFYING
    DETECTED --> IGNORED: type désactivé / doublon
    QUALIFYING --> AWAITING_CONFIRMATION: non confirmé / data stale
    QUALIFYING --> VALIDATED: Validator VALID et fraîcheur OK
    QUALIFYING --> BLOCKED: cooldown / budget / données périmées
    QUALIFYING --> INVALIDATED: contradiction HTF
    QUALIFYING --> ERROR: échec Python / MT5
    AWAITING_CONFIRMATION --> VALIDATED: confirmation reçue
    AWAITING_CONFIRMATION --> EXPIRED: TTL dépassé
    AWAITING_CONFIRMATION --> INVALIDATED: invalidation
    AWAITING_CONFIRMATION --> ERROR: erreur répétée
    VALIDATED --> AI_RESEARCH_PENDING: budget OK
    VALIDATED --> IGNORED: recherche auto désactivée
    AI_RESEARCH_PENDING --> AI_RESEARCH_RUNNING
    AI_RESEARCH_RUNNING --> COMPLETED
    AI_RESEARCH_RUNNING --> ERROR: provider / parsing
    BLOCKED --> QUALIFYING: cooldown expiré / données revenues
    ERROR --> QUALIFYING: retry borné
    COMPLETED --> [*]
    EXPIRED --> [*]
    INVALIDATED --> [*]
    IGNORED --> [*]
```

La politique par type d'événement définit : étapes obligatoires, TTL,
nécessité d'une confirmation M5/M1, budget de recherche, agents autorisés.

---

## 7. Contrat des événements

```json
{
  "event_id": "sha1:...",
  "dedup_key": "V75|M15|CHOCH|bullish|above:69884.22|2026-12-09T10:15:00Z",
  "instrument": "Volatility 75 Index",
  "category": "synthetic",
  "timeframe": "M15",
  "event_type": "CHOCH",
  "direction": "bullish",
  "level": 69884.22,
  "zone": {"kind": "order_block", "low": 69800.0, "high": 69884.22},
  "event_time": "2026-12-09T10:15:00Z",
  "detected_at": "2026-12-09T10:15:04Z",
  "as_of": "2026-12-09T10:16:00Z",
  "confirmation": "confirmed",
  "data_quality": {"stale": false, "missing": [], "complete": true},
  "priority": 70,
  "source": "datahub:smc:mtf:Volatility 75 Index",
  "provenance": "mtf.py:structure_events",
  "context_hash": "2b55...",
  "state": "DETECTED",
  "payload": {}
}
```

Règles :

- `confirmation` vaut `confirmed` ou `provisional`. Un événement provisoire
  (`smc:provisional:*`) ne peut jamais atteindre `VALIDATED`.
- `event_time` est le temps de clôture de bougie du moteur, `detected_at` celui
  de l'adaptateur, `as_of` le temps UTC partagé du contexte.
- `LEVEL_BREACH`, `STRUCTURE_CONTRADICTION` et `HTF_INVALIDATION` sont trois
  `event_type` distincts, jamais fusionnés.
- Une cassure de niveau seule ne produit pas `HTF_INVALIDATION`.
- `priority` est déterministe : HTF_INVALIDATION > STRUCTURE_CONTRADICTION >
  CHoCH confirmé H4 > BOS H4 > CHoCH M15 > zone rejection > FVG/OB >
  LEVEL_BREACH > displacement > sweep > provisional.

Types pris en charge : `BOS`, `CHOCH`, `FVG`, `ORDER_BLOCK`, `ZONE_INTERACTION`,
`ZONE_REJECTION`, `DISPLACEMENT`, `LIQUIDITY_SWEEP`, `LEVEL_BREACH`,
`STRUCTURE_CONTRADICTION`, `HTF_INVALIDATION`.

---

## 8. Stratégie de déduplication

Trois niveaux :

1. **Identité d'événement** (`dedup_key`) : `instrument | timeframe | event_type |
   direction | niveau canonique | ancre structurelle`. L'ancre est l'index ou
   l'horodatage du dernier swing/événement confirmé, pas l'instant de détection :
   le même événement republié à chaque tick garde la même clé.
2. **Fenêtre d'événement** : une clé identique dans la fenêtre de
   re-publication (par défaut 1 h, configurable) est ignorée et incrémente
   `duplicates_ignored`.
3. **Cooldown de déclenchement** : même après un nouvel événement distinct,
   pas de recherche IA si `(instrument, event_type|catégorie)` est sous cooldown
   ou si le quota de période est atteint. Le cooldown est persisté pour survivre
   au redémarrage.

Clés stockées en `UNIQUE` dans `monitor_event.dedup_key` : la reprise après
redémarrage ne peut pas réinsérer ni relancer le même déclenchement.

---

## 9. Politique de coûts

| Paramètre | Proposé | Source |
|---|---|---|
| Recherches max / instrument / heure | 2 (défaut) | `SettingsRepository` `monitor.max_research_per_hour` |
| Recherches simultanées | 1 (défaut), max 2 | `monitor.max_concurrent_research` |
| Budget de tokens / recherche | plafond utilisateur `max_tokens` par appel, politique par rôle existante (`FINCEPT_AI_RESEARCH_TOKEN_POLICY`) | `LlmService` + `AiResearchScreen` |
| Budget par rôle | Red Team/Synthesizer = plafond utilisateur ; agents courts plafonnés plus bas si configuré | politique par rôle |
| Cooldown instrument | 15 min (défaut) | `monitor.cooldown_minutes` |
| Cooldown type d'événement | 5 min pour M1/M5, 30 min pour H4/H1 | configurable |
| Déduplication | §8 | - |
| Réutilisation de contexte | si `context_hash` identique et `as_of` < 15 min | `monitor.context_reuse_minutes` |
| Désactivation globale | `monitor.enabled = false` (défaut **off**) | réglages |
| Sélection d'agents | par type d'événement (voir §12, P4.3) | `research_team.plan_research(agents=...)` |
| Historique de consommation | `monitor_metric` + `monitor_research_link` (tokens in/out, provider, modèle) | nouvelle table |

Sélection d'agents proposée (jamais 10 par défaut) :

| Événement | Agents | Justification |
|---|---|---|
| `LEVEL_BREACH` simple | `smc_analyst`, `risk_analyst` | pas de débat tant que la structure n'est pas en cause |
| `BOS`/`CHOCH` H4/H1 confirmé | `market_context`, `smc_analyst`, `risk_analyst`, `red_team`, `synthesizer` | contexte + contradiction |
| Setup M15 + rejet M5 | + `bull_researcher`, `bear_researcher`, `quant_analyst` | débat complet si validation |
| `HTF_INVALIDATION` | `market_context`, `smc_analyst`, `risk_analyst`, `red_team`, `synthesizer` | invalidation, pas de thèse d'entrée |
| `STRUCTURE_CONTRADICTION` | `smc_analyst`, `red_team`, `synthesizer` | arbitrage |

---

## 10. Persistance proposée

Migration `v067_market_monitoring.cpp` (convention `v0XX_nom.cpp` + enregistrement
`MigrationRunner`). Tables :

```sql
CREATE TABLE monitor_watch (
  id TEXT PRIMARY KEY,
  symbol TEXT NOT NULL,
  category TEXT,
  timeframes TEXT NOT NULL DEFAULT '["H4","H1","M15","M5","M1"]',
  event_types TEXT,
  enabled INTEGER NOT NULL DEFAULT 1,
  config_json TEXT,
  created_at TEXT, updated_at TEXT,
  UNIQUE(symbol)
);

CREATE TABLE monitor_event (
  id TEXT PRIMARY KEY,
  dedup_key TEXT NOT NULL UNIQUE,
  watch_id TEXT,
  symbol TEXT NOT NULL,
  category TEXT,
  timeframe TEXT,
  event_type TEXT NOT NULL,
  direction TEXT,
  level REAL,
  zone_low REAL, zone_high REAL,
  event_time TEXT, detected_at TEXT, as_of TEXT,
  confirmation TEXT,
  data_quality_json TEXT,
  priority INTEGER NOT NULL DEFAULT 0,
  state TEXT NOT NULL,
  context_hash TEXT,
  payload_json TEXT,
  created_at TEXT, updated_at TEXT
);
CREATE INDEX idx_monitor_event_state ON monitor_event(state);
CREATE INDEX idx_monitor_event_symbol ON monitor_event(symbol, event_time);

CREATE TABLE monitor_qualification (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  event_id TEXT NOT NULL,
  from_state TEXT, to_state TEXT NOT NULL,
  detail TEXT, at TEXT NOT NULL
);

CREATE TABLE monitor_research_link (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  event_id TEXT NOT NULL,
  research_session_id TEXT,
  status TEXT NOT NULL,
  agents_json TEXT,
  provider TEXT, model TEXT,
  prompt_tokens INTEGER, completion_tokens INTEGER,
  started_at TEXT, completed_at TEXT,
  error TEXT
);

CREATE TABLE monitor_cooldown (
  scope_key TEXT PRIMARY KEY,
  last_fired_at TEXT NOT NULL,
  expires_at TEXT NOT NULL
);

CREATE TABLE monitor_notification (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  event_id TEXT, provider TEXT, ok INTEGER, error TEXT, sent_at TEXT
);

CREATE TABLE monitor_metric (
  day TEXT NOT NULL, symbol TEXT,
  events_detected INTEGER DEFAULT 0,
  duplicates_ignored INTEGER DEFAULT 0,
  researches_started INTEGER DEFAULT 0,
  researches_completed INTEGER DEFAULT 0,
  tokens_in INTEGER DEFAULT 0, tokens_out INTEGER DEFAULT 0,
  errors INTEGER DEFAULT 0,
  PRIMARY KEY(day, symbol)
);
```

Repositories C++ correspondants dans `src/storage/repositories/` :
`MonitorWatchRepository`, `MonitorEventRepository`, `MonitorLinkRepository`.
Configuration globale : `SettingsRepository` (`monitor.enabled`, quotas,
cooldowns). Les sessions de recherche restent dans `research.db` et sont liées
par `research_session_id`.

---

## 11. Concurrence et reprise

| Risque | Mesure |
|---|---|
| Saturation des 3 slots `PythonRunner` | un seul cycle de détection à la fois ; qualification séquentielle priorisée ; timeout par appel ; jamais de recherche IA lancée pendant qu'une qualification critique tourne |
| Fan-out MT5 (1 processus par symbole MTF, 1 par TF snapshot) | watchlist bornée (défaut 10 instruments), cadence H4/H1 lente, M15/M5/M1 alignés, `min_interval_ms` du DataHub respecté, pas de `force=true` en boucle |
| Blocage UI | aucun calcul lourd sur le thread GUI : PythonRunner et LlmService sont asynchrones ; repository sur le thread principal comme les autres services |
| Déconnexion MT5 | `subscribe_pattern_errors("smc:*")` + `mt5:symbols` ; passage en `BLOCKED`/`ERROR`, backoff, pas de recherche sur données périmées |
| Données périmées | fraîcheur par timeframe (`stale_after_seconds`) + `data_quality` ; un événement stale ne peut pas être VALIDATED |
| Un instrument en erreur | état par watch, try/catch par cycle, les autres continuent |
| Démarrage/arrêt | service possédé par l'application, `start()` idempotent, arrêt sur `aboutToQuit` avant `PythonRunner::shutdown()` ; timers stoppés, abonnements libérés, token d'annulation des recherches |
| Redémarrage | rechargement des watches, événements `AI_RESEARCH_RUNNING` marqués `interrupted` puis réévalués (jamais relancés à l'aveugle), cooldowns restaurés, `dedup_key` UNIQUE |
| Sessions bloquées `pending` | le dispatcher marque `failed` avec résultat partiel (déjà implémenté côté écran, à réutiliser dans le runner) |
| Ordre trading | aucun appel à `src/trading` depuis le moniteur ; MT5 provider en lecture seule |

Priorités de file proposées : `HTF_INVALIDATION` > `STRUCTURE_CONTRADICTION` >
recherche IA déjà validée > qualification > rafraîchissement de routine.

---

## 12. Découpage P4.1 à P4.6

### P4.1 - Monitoring Service et Watchlist
- Migration `v067`, trois repositories, `MonitorCoordinator` squelette,
  `MonitorCatalog`, `MonitorScreen` minimal (liste, ajout/retrait, start/pause/stop).
- Démarrage dans `main.cpp` à côté de `ScanMonitor`, arrêt propre.
- Tests : repository CRUD, restauration après redémarrage, catalogue depuis
  `mt5:symbols`, self-test `--selftest-monitor`.
- Critère : ajouter un instrument, le désactiver, redémarrer, retrouver l'état.

### P4.2 - SMC Event Adapter et détection
- `monitor_engine.py::detect_events`, contrat §7, priorité, confirmation.
- `SmcEventAdapter` C++ qui lit `smc:mtf` / `smc:analysis` / `smc:provisional`.
- Fixtures réelles de MTF JSON dans `scripts/custom/tests/fixtures/`.
- Tests : BOS/CHoCH confirmés vs provisoires, LEVEL_BREACH vs
  HTF_INVALIDATION, timeframes, doublons.
- Critère : rejouer un snapshot réel produit les mêmes événements qu'une
  analyse manuelle.

### P4.3 - Qualification et déclenchement IA
- `monitor_engine.py::qualify` + machine à états §6.
- `ResearchSessionRunner` extrait de `AiResearchScreen` (refactor sans perte de
  comportement ; l'écran devient une vue).
- `MonitorResearchDispatcher`, politique de coût §9, sélection d'agents.
- Tests : transitions, VALIDATED seulement si Validator VALID, cooldowns,
  budget, dédup, échec provider isolé.

### P4.4 - Dashboard
- Vue globale, vue instrument, flux événementiel, contrôles start/pause/stop,
  activation par instrument, lien vers la session de recherche.
- Réutilisation des composants UI existants.
- Test : `ScreenSmokeTest` construit l'écran.

### P4.5 - Notifications et persistance
- Ntfy via `NotificationService`, anti-répétition (une notification par
  transition significative), historique `monitor_notification`.
- Reprise après redémarrage, liens sessions, métriques.
- Tests : doublons, cooldown, reprise.

### P4.6 - Tests simulés et validation réelle
- Simulations sans MT5 : multi-instruments, multi-TF, données périmées ou
  manquantes, déconnexion, doublons, contradictions, cooldowns, limites,
  redémarrage, déclenchement IA, échec LLM, arrêt propre.
- Self-test C++ `--selftest-monitor` enregistré dans `kSelftestSuites`.
- Test réel dans l'application avec MT5 connecté, sans aucun ordre.
- Critère final §15 du prompt projet.

---

## 13. Risques et décisions architecturales à valider

| # | Décision | Option recommandée | Alternatives | Pourquoi c'est structurant |
|---|---|---|---|---|
| 1 | Nouveau service ou extension de `ScanMonitor` ? | nouveau `MonitorCoordinator` réutilisant les patrons | étendre `ScanWatch` | `ScanMonitor` travaille sur conditions de prix via `CandleDataFetcher`, pas sur les structures SMC MT5 ; les mélanger brouille deux domaines |
| 2 | Où vit la boucle de recherche ? | extraire `ResearchSessionRunner` de l'écran | dupliquer la boucle dans le moniteur ; passer par `AgentService::run_team` | `AgentService::run_team` exécute le runtime `finagent_core`, pas les contrats des dix agents de `agent_engine.py` ; dupliquer créerait un second Agent Engine |
| 3 | Détection d'événements en C++ ou Python ? | Python (`monitor_engine.py`), C++ collecte et persiste | tout C++ | la sémantique SMC/confirmation est métier ; C++ garde le temps réel et l'état |
| 4 | Source de la watchlist | table `monitor_watch` dédiée, catalogue `mt5:symbols` | réutiliser `WatchlistRepository` | une watchlist manuelle n'a pas timeframes/event_types/enabled par instrument ; la réutilisation directe forcerait des colonnes étrangères |
| 5 | Qualification : Validator sur quel contexte ? | `analyst.py context` sur les bougies du cycle, avec cache par `context_hash` | valider sur le MTF déjà publié | `validate_roles` exige bougies + snapshots par TF ; le contexte est le seul chemin qui le fasse déjà correctement |
| 6 | Base de persistance du moniteur | `fincept.db` (repositories C++) | `research.db` Python | le coordinateur est C++ ; les sessions de recherche restent dans `research.db` et sont liées par id |
| 7 | Fréquence de collecte MT5 | bornée : H4/H1 lent, M15/M5/M1 alignés, max 10 instruments | scan large toutes les secondes | chaque TF = un processus Python, max 3 concurrents |
| 8 | Recherche automatique activée par défaut ? | **non** (`monitor.enabled=false`) | oui | évite toute dépense LLM avant validation utilisateur |
| 9 | Nombre d'agents par événement | sous-ensemble par type (§9) | toujours 10 | coût et latence |
| 10 | Seuil de fraîcheur par TF | `stale_after_seconds(tf)` existant, facteur 2 | seuils fixes | réutilise la règle MTF déjà testée |
| 11 | Notification : nouveau trigger ou réutiliser `PriceAlert` ? | ajouter `NotifTrigger::MarketMonitor` | réutiliser `PriceAlert` | filtre utilisateur clair sans détourner une catégorie existante |
| 12 | Test réel MT5 | après P4.6, avec accord utilisateur | avant | MT5 peut être déconnecté ; les tests simulés précèdent |

Décisions **bloquantes avant P4.1** : 1, 2, 4, 6, 8. Les autres peuvent être
tranchées pendant l'implémentation.

---

## 14. Fichiers inspectés pour cet audit

`README.md`, `AUDIT_PHASE2.md`, `AUDIT_PHASE3.md`,
`fincept-qt/src/datahub/DataHub.h`, `datahub/Mt5Producer.h/.cpp`,
`fincept-qt/src/python/PythonRunner.h`,
`fincept-qt/src/algo_engine/ScanMonitor.h/.cpp`, `RealtimeScanRunner.h`,
`AlgoScanner.h`, `fincept-qt/src/services/notifications/NotificationService.h/.cpp`,
`fincept-qt/src/services/markets/WatchlistAlertService.h`,
`fincept-qt/src/storage/repositories/WatchlistRepository.h`,
`ScanWatchRepository.h`, `ScanEventRepository.h`, `SettingsRepository.h`,
`fincept-qt/src/services/llm/LlmService.h/.cpp`, `LlmRequestBuilders.cpp`,
`LlmHttpHelpers.cpp`, `ModelCatalog.cpp`,
`fincept-qt/src/services/agents/AgentService.h`,
`fincept-qt/scripts/custom/analyst.py`,
`ai_agents/{agent_engine,research_team,research_workspace,market_context}.py`,
`trading_engines/smc/{smc,mtf,validator,scanner}.py`,
`data_providers/mt5/mt5_provider.py`,
`fincept-qt/src/app/main.cpp`, `WindowFrame_Setup.cpp`, `ScreenAliases.h`,
`ScreenSmokeTest.h`, `fincept-qt/.github` workflows (`build-cpp.yml`),
`fincept-qt/src/storage/sqlite/migrations/*`.

Limites de l'audit : MT5 réel et provider LLM non sollicités dans cet
environnement ; la CI du HEAD était encore en cours ; aucun test de charge du
fan-out de processus n'a encore été exécuté.

---

# P4.1 - Monitoring Service & Multi-Instrument Watchlist (implémentation)

## A. Objectif

Un service de surveillance multi-instruments, persistant, non bloquant,
restaurable après redémarrage, sans détection SMC avancée, sans qualification
événementielle et **sans aucun déclenchement de recherche IA** (P4.2/P4.3).

## B. Architecture réellement implémentée

| Fichier | Rôle |
|---|---|
| `src/monitor/MonitorTypes.h/.cpp` | états, `MonitorInstrument`, `InstrumentHealth`, fraîcheur par timeframe, `SingleFlightGate`, plan de batch, évaluation pure de la santé |
| `src/monitor/MonitorSchema.h` | DDL `monitor_watch` partagé migration / self-test |
| `src/monitor/MonitorWatchStore.h/.cpp` | SQL réel sur un `QSqlDatabase` injecté (CRUD, schéma) |
| `src/storage/repositories/MonitorWatchRepository.h/.cpp` | singleton applicatif au-dessus du store |
| `src/monitor/MonitorCatalog.h/.cpp` | catalogue `mt5:symbols` (nom, catégorie, `as_of`) |
| `src/monitor/MonitorCoordinator.h/.cpp` | service headless : cycle de vie, abonnements DataHub, fraîcheur, batch MT5, restauration |
| `src/monitor/MonitorSelftest.h/.cpp` | `--selftest-monitor` headless |
| `src/storage/sqlite/migrations/v067_market_monitoring.cpp` | migration v067 |
| `tests/test_mt5_batch.py` | preuve : une seule session MT5 pour N instruments |
| `tests/test_monitor_guard.py` | garde-fou source : aucun LLM, aucun chemin d'ordre, un seul abonnement par topic |

## C. MT5 / DataHub

- Catalogue : `mt5:symbols` via `Mt5Producer` (déjà existant), rafraîchi toutes
  les 5 minutes sans interrompre la surveillance.
- Snapshots : `smc:mtf:*` (déjà produit par `Mt5Producer`).
- Erreurs : `subscribe_pattern_errors("smc:*")` et `subscribe_errors("mt5:symbols")`.
- **Un seul processus Python par cycle** : `Mt5Producer::refresh_watchlist()`
  envoie la watchlist entière à `mt5_provider.py --mtf-batch -`, qui fait
  **un** `initialize()` puis itère les symboles. Le test `test_mt5_batch.py`
  vérifie : 1 initialize, 1 shutdown, 6 appels rates pour 3 symboles × 2 TF,
  et l'isolation d'un symbole en erreur.
- `refresh_watchlist` est single-flight : un appel pendant un batch remplace
  la liste en attente (jamais deux batches concurrents).
- Aucun `symbol_select()` sur tout le catalogue : seuls les instruments
  demandés sont sélectionnés par MT5 au moment du fetch.

## D. Persistance

Migration **v067_market_monitoring** : table `monitor_watch`
(`id, symbol UNIQUE, category, timeframes, enabled, sort_order, created_at,
updated_at`) + index `enabled`. Configuration globale dans
`SettingsRepository` (`monitor.service_state`). La watchlist est restaurée au
démarrage ; les sessions de recherche resteront dans `research.db` (P4.3).

## E. États

Service : `STOPPED, STARTING, RUNNING, PAUSED, DEGRADED, ERROR, STOPPING`.
Instrument : `DISABLED, CONNECTING, CONNECTED, DISCONNECTED, STALE, ERROR`.
La machine à états événementielle de P4.3 n'est pas implémentée ; ses signaux
et ses points d'entrée sont réservés.

## F. Cycle de vie et concurrence

- `MonitorCoordinator` est un singleton possédé par l'application, démarré
  dans `main.cpp` après `ScanMonitor`, arrêté proprement avant
  `PythonRunner::shutdown()`.
- `shutdown()` ne réécrit pas le choix utilisateur : un run `RUNNING` est
  restauré au démarrage suivant. `stop()` (action utilisateur) mémorise
  `STOPPED`, `pause()` mémorise `PAUSED`, `resume()` mémorise `RUNNING`.
- Tout vit sur le thread principal ; les appels Python et LLM sont
  asynchrones (`PythonRunner`, `LlmService`). Aucune attente bloquante.
- Le refresh MT5 est borné par le `SingleFlightGate` + un watchdog de 120 s.
- Une erreur d'un instrument est isolée : état `ERROR`/`STALE` pour lui,
  les autres continuent.
- Aucune déconnexion MT5 ne déclenche de recherche : la recherche IA est
  `research_enabled() == false` en P4.1.

## G. Contrats d'interface

Signaux Qt du coordinateur (prêts pour le dashboard P4.4) :
`state_changed(ServiceState)`,
`instrument_health_changed(symbol, InstrumentHealth)`,
`watchlist_changed()`, `catalog_changed(int)`, `error_occurred(QString)`.
API : `start/pause/resume/stop/shutdown`, `watchlist`, `add_instrument`,
`remove_instrument`, `set_instrument_enabled`, `set_timeframes`, `health`,
`health_all`, `catalogAvailable/Count/AsOf`.

## H. Tests

- `--selftest-monitor` : helpers purs (états, fraîcheur), gate single-flight,
  plan de batch, règles de santé, catalogue, CRUD SQLite réel + fermeture /
  réouverture du fichier.
- `test_mt5_batch.py` : une session pour N instruments, isolation d'échec.
- `test_monitor_guard.py` : aucun `LlmService`/`order_send`/`OrderRiskGate`,
  pas de second DataHub/Mt5Producer, un seul abonnement par topic.
- Suite Python complète : **245 tests verts**.
- C++ : compilation et `--selftest-monitor` exécutés par la CI Windows
  (résultat du run dans le compte rendu).

## I. Limites restantes

- Pas encore de Dashboard complet (P4.4) : seuls les signaux sont exposés.
- Pas de détection d'événements SMC ni de qualification (P4.2/P4.3).
- La fraîcheur par timeframe dépend des indicateurs `stale` du payload MTF et
  de l'âge du topic ; une TF absente est marquée `missing`, jamais supposée
  fraîche.
- Aucune session de recherche n'est créée en P4.1.

---

# P4.2 - SMC Event Detection Engine (implémentation)

## A. Audit initial

- HEAD `59ca95e` (P4.1), `main`, arbre propre, `AUDIT_PHASE4.md` présent.
- CI P4.1 : run `48261673093` **vert**, `unit-tests` C++ inclus. Le run
  `48250875643` avait échoué sur `tst_edition_source_guard` (nom temporaire
  `fincept_research_*.json`) ; corrigé via `AppPaths::temp_file()`.
- Migrations utilisées : v067 (watchlist). v068 est la prochaine disponible.
- `PythonRunner` : toujours **3 processus concurrents** maximum.
- Contrats réellement publiés, vérifiés dans le code :
  - `smc:mtf:<SYMBOL>` : `timeframes.<TF>` avec `last_event
    {kind,direction,index,level,close,time,close_time}`, `zones.active_order_blocks`
    / `active_fvgs` (`{kind,direction,low,high,created_index}`),
    `events.displacements` (`index,timestamp,close_time,open,close,direction,body`),
    `liquidity.swept_high/low`, `zone_interaction.<order_block|fvg>`
    (`interaction,rejection,last_touch_index,distance,zone{low,high,direction}`),
    `last_index`, `last_closed`, `stale`, `age_seconds`, `dropped_unclosed` ;
  - `structure_events.level_breach` (`protected_level,direction,events[]` où
    chaque entrée a `timeframe,close_price,close_time,kind
    LEVEL_BREACH|STRUCTURE_CONTRADICTION,confirmed_structure`),
    `structure_contradiction` (divergences `{timeframe,bias,kind,event_close,...}`),
    `htf_invalidation` (`{timeframe,kind,reason}`) ;
  - `smc:provisional:<SYMBOL>:<TF>` : items overlay `{kind,direction,index/start_index,
    price/low/high,confirmed_index,provisional,layer}` ;
  - `smc:analysis` et `smc:candle` existent mais ne portent pas l'ancre
    `last_index`/`last_closed` nécessaire pour dater un événement sans le
    deviner.

## B. Choix C++ / Python (justifié)

La **normalisation** est en Python (`ai_agents/monitor_events.py`) : elle
manipule la sémantique SMC (confirmation, hiérarchie, provenance) et la
convention du dépôt y place la logique métier. Elle est appelée **une seule
fois par rafale** pour tous les instruments (`monitor-events --data -`), donc
zéro processus par instrument, timeframe ou événement. Le **C++** garde le
scheduling, DataHub, la persistance SQLite, les signaux Qt et l'UI
(`MonitorCoordinator`, `MonitorEventStore`, `MonitorEventRepository`).

## C. Contrat d'événement (`payload_version` 1)

`event_id` (SHA-1 de la clé), `dedup_key`, `instrument`, `category`,
`timeframe`, `event_type`, `direction`, `level` (nullable), `zone` (nullable),
`event_time_utc`, `detected_at_utc`, `as_of_utc`, `source_topic`,
`source_component`, `source_reference` (pointeur vers le payload d'origine),
`confirmation_status` (`confirmed|provisional|unconfirmed|invalidated`),
`candle_closed`, `data_quality`, `priority`, `payload_version`.

`event_time_utc` ne contient qu'une date **réellement fournie par la source**
(`last_event.time`, timestamp d'une displacement, `close_time` d'un breach) :
aucune reconstruction depuis un index de bougie, qui saute les fermetures de
marché (voir P4.2.1 F6). L'heure de réception n'est jamais substituée. Une
information inconnue reste nulle ; `detected_at_utc` est toujours présent.

## D. Règles de confirmation

- Bougie non clôturée → jamais confirmée.
- Absence de marqueur de clôture → `unconfirmed` (l'absence n'est pas une preuve).
- Donnée `stale` → `unconfirmed`, quel que soit le type.
- `smc:provisional` → `provisional`, `candle_closed=false`.
- Les événements MTF viennent de bougies clôturées (`drop_unclosed` du moteur),
  d'où `candle_closed=true` avec provenance `mtf.py`.
- Une promotion ultérieure ne crée pas un second événement (voir E).

## E. Déduplication à trois niveaux

1. **Message** : hash SHA-1 du payload par topic ; un republish identique est ignoré.
2. **Événement** : `dedup_key = instrument|timeframe|type|direction|lieu|event_time`.
   Le statut de confirmation est volontairement exclu : une détection
   provisoire confirmée plus tard garde la même clé et est **promue**.
3. **Persistant** : `monitor_event.dedup_key UNIQUE` + historique des statuts.
   Une nouvelle occurrence à une autre bougie a une autre `event_time`, donc
   une nouvelle clé.

Un événement `invalidated` n'est jamais écrasé par un statut inférieur.
La promotion ne réécrit ni la provenance, ni les horodatages, ni le payload
d'origine.

## F. Extraction

- Structure : `BOS`, `CHOCH` depuis `last_event` (MTF, confirmés).
- Zones : `ORDER_BLOCK_FORMED`, `FVG_FORMED` depuis les zones actives,
  ancrées sur `created_index`.
- Dynamique : `DISPLACEMENT` (ligne réelle avec timestamp),
  `LIQUIDITY_SWEEP` (swept_high → bearish, swept_low → bullish).
- Interaction zone : `ZONE_INTERACTION`, `ZONE_REJECTION` ancrés sur
  `last_touch_index`.
- Contrôle structurel : `LEVEL_BREACH`, `STRUCTURE_CONTRADICTION`,
  `HTF_INVALIDATION` restent **trois types distincts**, avec des preuves et
  des clés distinctes. Une cassure de niveau ne devient jamais une
  invalidation HTF par fusion.

## G. Priorité déterministe

Base par type (HTF 100, contradiction 90, breach 70, CHoCH 65, BOS 60,
rejet 50, interaction 40, OB/FVG 35, displacement 30, sweep 25) + bonus de
timeframe (H4 +20 … M1 0) − 15 si provisoire − 20 si stale, borné 0..100.
La priorité ne modifie jamais `confirmation_status`.

## H. Persistance (migration v068)

`monitor_event` (une ligne par événement, `dedup_key UNIQUE`, provenance,
payload source, statut) et `monitor_event_history` (chaque transition de
statut). Aucune migration existante modifiée. Le statut initial vaut
`detected` dans l'historique.

## I. Intégration MonitorCoordinator

Abonnements : `smc:mtf:*`, `smc:provisional:*`, `mt5:symbols*`, erreurs
`smc:*` et `mt5:symbols`. Les messages sont mis en cache par topic ; un
payload identique est ignoré. Une rafale déclenche **un** appel Python batché
(debounce 1,5 s) pour tous les instruments sales. Les erreurs d'un instrument
sont isolées. Signaux exposés : `event_detected`, `event_confirmed`,
`event_provisional`, `event_invalidated`, `event_duplicate_ignored`,
`event_data_insufficient`, `event_error`. Aucun appel LLM, aucune recherche.

## J. Tests

Python :
- `test_monitor_events.py` (9 tests) : payload MTF **réel** des fixtures,
  ancre temporelle, événements de contrôle distincts, variantes du contrat réel
  (FVG, displacement, rejet, sweep), stale non confirmé, provisoire jamais
  confirmé, promotion au lieu de duplication, priorité, isolation d'erreur en batch.
- `test_monitor_guard.py` (5 tests) : pas de LLM/ordre, pas de second bus,
  un seul abonnement par topic, un seul appel `monitor-events` batché.
- `test_mt5_batch.py` (2 tests) : une seule session MT5 pour N symboles.

C++ (ajouté à `--selftest-monitor`) : round-trip JSON du contrat, insertion,
doublon, promotion provisoire → confirmée, provenance conservée, historique,
invalidation, restauration après réouverture du fichier SQLite.

Résultat exact : **255 tests Python verts**. Le selftest C++ n'a **pas été
exécuté** dans cette session (aucun build local, et aucun run CI lancé sur
ordre explicite).

## K. Limites

- Non compilé/non exécuté localement : le C++ de P4.2 attend le prochain build.
- Aucun test avec MT5 réel ; aucun appel LLM (par construction).
- `smc:analysis` et `smc:candle` ne sont pas consommés : le MTF agrège déjà ces
  données et porte l'ancre temporelle. Les consommer exigerait une seconde
  corrélation d'ordre sans gain de sémantique.
- Les zones actives exposées par le MTF sont limitées aux trois plus récentes
  par timeframe (contrat existant) : un événement de zone plus ancien n'est
  pas redétecté.
- Un sweep persistant n'est plus ré-émis à chaque bougie (P4.2.1 F7) ; l'état
  d'edge est persisté.

---

## P4.2.1 - Event Engine Reliability Hardening

### Findings, causes, corrections

| # | Finding | Cause | Correction |
|---|---|---|---|
| F1 | Une rafale arrivée pendant un appel `monitor-events` n'était pas ré-armée | `schedule_event_flush()` refusait pendant `events_in_flight_`, le callback ne ré-armait pas | `decide_flush()` pur (launch/rearm) ; le callback ré-arme si `dirty_symbols_` n'est pas vide. Pas de double lancement. |
| F2 | `PAUSED` continuait à normaliser et persister des événements | `flush_events()` ne consultait pas `state_` | `detection_allowed()` : RUNNING/DEGRADED seulement. Pause : timer stoppé, files vidées, hash MTF conservé pour la santé ; reprise = nouvel état, pas de replay. |
| F3 | `record()` pouvait écrire l'événement sans son historique | Deux statements sans transaction | Transaction autour de (événement + historique), rollback sur échec, commit vérifié. Une collision UNIQUE concurrente est relue et renvoyée comme `Duplicate`, jamais comme erreur DB. |
| F4 | `data_quality.complete` était vrai sans rapport TF | `not stale and not missing` sur un rapport vide | `available` (rapport présent + `last_closed` valide), `stale`, `missing_timeframes`, `complete = available and fresh and not missing`. |
| F5 | Un MTF ancien pouvait dater un provisoire récent | Debounce seul, pas de preuve d'ordre | Numéro de séquence MTF par symbole ; un provisoire n'est consommé que par un MTF **plus récent** ; sinon attente bornée (90 s) puis expiration, statut inchangé. |
| F6 | `event_time_utc` dérivait des indices, faux autour des fermetures | `last_closed − Δindex × TF` suppose un marché continu | Seules les dates réelles de la source sont utilisées ; sinon `event_time_utc = null` avec `detected_at_utc` conservé et la limitation documentée. |
| F7 | Un sweep persistant créait un événement par bougie | Booléen source sans identifiant, clé horodatée | `sweep_transitions()` émet uniquement sur l'edge faux→vrai ; l'état par instrument/TF/direction est retourné au C++ et persisté (`monitor_flag_state`), donc pas de réémission après redémarrage tant que la source n'a pas repassé à faux. |
| F8 | Un callback tardif d'un ancien run pouvait être appliqué | `shutting_down_` seul, remis à faux par `start()` | `RunToken` : chaque démarrage a un jeton ; un résultat d'un ancien jeton ne touche à rien. |
| F9 | Deux `record()` concurrents pouvaient échouer sur UNIQUE | Aucune gestion de course | Déjà traité par F3 : rollback puis relecture → `Duplicate`. |
| F10 | Empreintes conservées après retrait d'un instrument | Aucune purge | `remove_instrument()` purge hash de message, MTF, séquences, provisoires et flags (mémoire + table). |
| F11 | Watchlist non bornée | Aucun plafond | `kMaxWatchedInstruments = 50` (erreur explicite au-delà). |
| F12 | `duplicates_merged` ambigu | Comptait les fusions internes du batch | Renommé `duplicates_merged_in_batch`. |
| F13 | DDL v068 non transactionnel | Boucle de `CREATE` | Chaque instruction est `IF NOT EXISTS` et la version n'est enregistrée qu'après succès : reprise sûre. Pas de changement. |
| F14 | Payload brut non persisté | Seul l'événement normalisé était stocké | Documenté : le payload normalisé est persisté, le brut reste accessible via `source_reference` dans le topic d'origine. |

### Fichiers modifiés

```
fincept-qt/scripts/custom/ai_agents/monitor_events.py
fincept-qt/scripts/custom/tests/test_monitor_events.py
fincept-qt/scripts/custom/tests/test_monitor_guard.py
fincept-qt/src/monitor/MonitorTypes.h / .cpp
fincept-qt/src/monitor/MonitorCoordinator.cpp
fincept-qt/src/monitor/MonitorEventStore.cpp
fincept-qt/src/storage/repositories/MonitorEventRepository.h / .cpp
fincept-qt/src/monitor/MonitorSchema.h
fincept-qt/src/monitor/MonitorSelftest.cpp
AUDIT_PHASE4.md
```

`monitor_flag_state` est ajouté au schéma v068 **avant sa première release** (le
commit P4.2 est local et n'a jamais été exécuté sur la base de l'utilisateur,
restée en v067) : aucune migration publiée n'est modifiée.

### Tests

- `test_monitor_events.py` : 11 tests (qualité available/stale/missing,
  transitions de sweep avec reset, dates réelles uniquement, etc.).
- `test_monitor_guard.py` : 6 tests (dont le câblage F1/F2/F5/F8).
- `--selftest-monitor` étendu : table de vérité `decide_flush`, états autorisés,
  jeton de run, ancre provisoire, rollback F3, flags F7 et leur restauration.
- Suite Python complète : **258 tests verts** (19 suites).
- C++ : **non compilé, non exécuté** (consigne explicite). Les self-tests sont
  prêts mais attendent P4.6/CI.

### Commandes exécutées

```
python -m compileall -q scripts/custom
python tests/<chaque suite>   (19 suites)
git diff --check             (avant P4.2.1)
```

### Limites restantes

- Le C++ de P4.2.1 n'est pas validé par compilation : F1/F2/F3/F5/F7/F8 côté
  C++ reposent sur revue + self-tests non exécutés.
- Aucun test MT5 réel, aucun appel LLM (par construction).
- `finish_reason`/`request_id` dépendent du provider.
- L'état de sweep est persisté par `scope_key` ; il n'est pas encore exposé dans
  un écran (P4.4).

### État du commit local

P4.2.1 est commité localement sur `main`, **non poussé** (aucune CI déclenchée).
La revue précédente de `fed043b` est donc suivie d'un commit local
supplémentaire, à pousser uniquement après autorisation.

---

# P4.3 - Autonomous AI Research Trigger (implémentation)

## A. Audit initial

- HEAD `a19923f` (P4.2.1), `main`, arbre propre, deux commits locaux non
  poussés (`fed043b`, `a19923f`).
- Migration courante : **v068** → v069 disponible.
- `ResearchSessionRunner` : inexistant ; la boucle vivait dans
  `AiResearchScreen.cpp`.
- Sélection d'agents : `plan_research(context, agents=...)` et
  `research-plan --agents` la supportent déjà ; `team_config` décrit les rounds.
- `research_sessions` : `ResearchWorkspace` dans `research.db` (hors
  `fincept.db`).
- Profil LLM 4096 vs global 9999 : déjà corrigé en P3.13.4 (plafond explicite
  par appel pour AI Research).
- Agent Engine : dix rôles dans `agent_engine.ROLES` ; `COMPLETE_DEBATE_AGENTS`
  = Bull, Bear, Red Team.

## B. Décisions techniques

1. **Sémantique en Python, orchestration en C++** : `monitor_qualification.py`
   corrèle les événements, conduit la machine à états, choisit le profil et
   applique la politique de coûts. Le C++ persiste, planifie et déclenche.
2. **Aucun second Agent Engine** : `ResearchSessionRunner` exécute la même
   boucle (context, plan, LlmService par agent, evaluate, workspace) sans
   widget. `AiResearchScreen` est désormais une vue au-dessus d'une instance.
3. **Un seul processus Python par cycle** : la qualification de tous les
   instruments part dans un unique `analyst.py monitor-qualify`.
4. **Pas de fan-out MT5** : le batch `--mtf-batch` publie aussi les bougies déjà
   lues, ce qui permet de construire le Market Context (SMC/MTF/Validator)
   dans le même processus de qualification, sans second aller-retour MT5.
5. **Rapports antérieurs** : `plan_research(..., prior=...)` reste la source ;
   un profil partiel n'est jamais présenté comme un débat complet
   (`complete_debate = false` sauf si Bull, Bear et Red Team sont présents).

## C. Fichiers

**Créés**
```
fincept-qt/scripts/custom/ai_agents/monitor_qualification.py
fincept-qt/scripts/custom/tests/test_monitor_qualification.py
fincept-qt/src/services/agents/ResearchSessionRunner.h/.cpp
fincept-qt/src/monitor/MonitorQualificationStore.h/.cpp
fincept-qt/src/monitor/MonitorQualificationService.h/.cpp
fincept-qt/src/storage/repositories/MonitorQualificationRepository.h/.cpp
fincept-qt/src/storage/sqlite/migrations/v069_monitor_qualifications.cpp
```
**Modifiés**
```
scripts/custom/analyst.py                      (monitor-qualify)
scripts/custom/ai_agents/monitor_events.py     (candles, sweep transitions, métrique renommée)
scripts/custom/data_providers/mt5/mt5_provider.py (--mtf-batch + bougies)
tests/test_mt5_batch.py, test_monitor_events.py, test_monitor_guard.py
src/screens/ai_research/AiResearchScreen.h/.cpp  (vue mince)
src/monitor/MonitorCoordinator.h/.cpp            (F1-F8, P4.2.1)
src/monitor/MonitorEventStore.cpp, MonitorSchema.h, MonitorSelftest.cpp
src/monitor/MonitorTypes.h/.cpp
src/datahub/Mt5Producer.cpp
src/storage/repositories/MonitorEventRepository.h/.cpp
src/storage/sqlite/migrations/MigrationRunner.h
src/app/main.cpp, LegacyRootAdoption.cpp
CMakeLists.txt, .github/workflows/build-cpp.yml
```

## D. Qualifications et machine à états

États : `DETECTED → QUALIFYING → AWAITING_CONFIRMATION → VALIDATED →
AI_RESEARCH_PENDING → AI_RESEARCH_RUNNING → COMPLETED`, plus `IGNORED`,
`EXPIRED`, `INVALIDATED`, `BLOCKED`, `ERROR`.
Transitions centralisées (`TRANSITIONS`) : `COMPLETED` est terminal, une
transition incohérente lève une erreur. Chaque transition porte `from`, `to`,
`reason`, `at` UTC et est persistée dans `monitor_qualification_history`.

Corrélation : tous les événements d'un instrument forment **une** situation.
La direction est un vote pondéré par priorité sur les événements analytiques
(les événements de contrôle ne votent pas pour la direction qu'ils
invalident). Un désaccord directionnel, une chronologie M5 < M15, des données
stale ou un verdict MTF `REJECT` bloquent. `CAUTION` n'est jamais promu.

Verdicts : `validator` est lu au bon endroit (`smc.validator`), `NOT_RUN` n'est
jamais présenté comme VALID ; si le Validator n'a pas tourné (pas de spec), le
verdict MTF hiérarchique sert de garde déterministe, et `CAUTION` reste
non validant.

## E. Profils de recherche

`structural_analysis`, `setup_analysis`, `execution_analysis`,
`contradiction_analysis`, `invalidation_analysis`, `full_market_debate`.
Les agents proviennent de `agent_engine.ROLES` (testé). `complete_debate` est
vrai seulement si Bull, Bear et Red Team sont dans le profil.

## F. Politique de coûts

Valeurs proposées par défaut (non définitives, documentées dans
`DEFAULT_POLICY`) : 2 recherches/instrument/heure, 6/jour, 1 session
simultanée, cooldown 900 s par instrument et 300 s par profil, 60 000 tokens
par recherche, 200 000/jour. **Recherche automatique désactivée par défaut**
(`global_automatic_research_enabled = false`, persisté dans
`monitor.automatic_research_enabled`). Les seuils numériques sont surchargeables
par les réglages `monitor.*`. Le budget de tokens par appel reste celui de
`LlmService` + `FINCEPT_AI_RESEARCH_TOKEN_POLICY`.

Déduplication : `trigger_key = sha1(instrument | qualification_id | profil |
fingerprint matériel)` où le fingerprint contient les événements sources, le
`context_hash`, le verdict Validator et la direction. Une nouvelle bougie sans
nouvel événement ne change pas la clé ; `monitor_research_job.trigger_key` est
`UNIQUE`, donc un redémarrage ne peut pas créer un second job.

## G. Persistance (v069)

`monitor_qualification` (état, preuves, checks, blockers, profil, agents),
`monitor_qualification_history` (transitions), `monitor_research_job`
(idempotent par `trigger_key`, session research.db, tokens, erreur),
`monitor_budget_ledger` (tokens réellement rapportés). Les politiques restent
dans `SettingsRepository` (`monitor.*`) : aucune table redondante.

## H. Dispatcher et reprise

`MonitorQualificationService` (singleton, thread principal, timer 60 s) :
un cycle batché → upsert des qualifications → pour chaque décision autorisée,
réservation d'un job idempotent → `ResearchSessionRunner` headless, **une
recherche à la fois**. Au démarrage, les jobs `running` deviennent
`interrupted` (jamais rejoués automatiquement) ; un job `pending` ne repart
qu'après une nouvelle qualification encore VALIDATED. Les tokens rapportés
alimentent le ledger ; une lecture d'usage en erreur invalide la décision
(elle ne vaut jamais zéro). `automaticResearchEnabled()` est faux par défaut.

## I. Tests et résultats

Python : `test_monitor_qualification.py` **29 tests** (corrélation, direction,
chronologie, stale, provisoire, marqueur absent, Validator REJECT/CAUTION,
LEVEL_BREACH vs HTF, contradiction, invalidation, context réel depuis bougies,
isolation d'erreur, quotas, cooldowns, dédup, profils, terminalité).
`test_monitor_events.py` 11, `test_monitor_guard.py` 6, `test_mt5_batch.py` 2.
**Suite complète : 287 tests verts (20 suites).**

C++ : `--selftest-monitor` étendu (store de qualification, historique,
idempotence des jobs, usage, ledger, reprise) mais **non compilé et non
exécuté** : consigne explicite, aucun outil de build local. CI **non lancée**.

## J. Limites restantes

- Le C++ de P4.3 n'est pas validé par compilation ; les self-tests attendent
  P4.6/CI.
- La recette DeepSeek V4.1 Flash reste à faire.
- Un cycle de qualification avec Market Context par instrument peut être long
  si beaucoup d'instruments ont des événements ; la cadence de 60 s et la
  limite de watchlist (50) bornent, mais un timeout `PythonRunner` reste
  possible sur une très grande liste.
- `provider`/`model` des jobs ne sont pas encore renseignés dans le ledger ;
  seuls les tokens rapportés le sont.
- Le dashboard P4.4 n'existe pas : les signaux sont exposés, pas affichés.

## K. État du commit local

P4.3 est commité localement sur `main`, **non poussé** : aucun workflow
distant n'est déclenché par ce commit. Il s'ajoute aux deux commits locaux
antérieurs.

---

# P4.4 - Autonomous Monitoring Dashboard (implémentation)

## A. Audit initial

- HEAD `a7a4961`, `main`, arbre propre, trois commits locaux non poussés.
- `AUDIT_PHASE4.md` présent.
- Contrats UI réellement disponibles : signaux de `MonitorCoordinator`
  (`state_changed`, `instrument_health_changed`, `watchlist_changed`,
  `catalog_changed`, `error_occurred`, `event_*`) et de
  `MonitorQualificationService` (`qualification_updated`,
  `research_job_changed`, `cycle_finished`, `error_occurred`).
- Repositories : `MonitorWatchRepository`, `MonitorEventRepository`,
  `MonitorQualificationRepository` (qualifications, jobs, usage, budget).
- `InstrumentHealth` ne portait pas le symbole : ajouté pour permettre la
  jointure health ↔ watchlist sans heuristique.
- Navigation entre écrans : `EventBus::publish("nav.switch_screen", ...)`,
  détail géré par `WindowFrame`, avec deep link générique
  `ISectionLinked::open_section(section, focus)`.
- Composants UI réutilisables : `ScreenCommandBar`, `ScreenStatusBar`,
  `KpiStrip`/`StatTile`, `StatusBadge`, conventions de tableaux de `SmcLabScreen`.

## B. Architecture de l'écran

`MonitorScreen` est une **vue** : elle n'exécute aucune boucle de détection,
de qualification ou de recherche. Elle observe les services et les
repositories, et leur envoie des commandes (`start/pause/resume/stop`,
watchlist, politique). La fermer n'arrête rien : `MonitorCoordinator` et
`MonitorQualificationService` appartiennent à l'application.

```
MonitorCoordinator ──signaux──┐
MonitorQualificationService ──┤──► MonitorScreen (4 zones) ──► commandes
repositories SQLite ──────────┘
```

## C. Zones livrées

1. **Vue globale** : `ScreenCommandBar` (START / PAUSE / RESUME / STOP /
   POLICY) + `KpiStrip` (état du service, instruments, connectés, stale,
   événements récents, qualifications validées, recherches, tokens du jour).
2. **Watchlist** : table multi-instruments (catégorie, monitoring, connexion,
   fraîcheur, biais H4/H1/M15/M5/M1, dernier événement, qualification,
   recherche, décision). Recherche, filtres catégorie/état, ajout depuis
   `mt5:symbols`, retrait, activation/désactivation. Une information absente
   affiche `MISSING` - jamais `neutral`.
3. **Flux et qualification** : onglet Events (heure, détection, instrument,
   TF, type, direction, niveau/zone, priorité, confirmation, qualité,
   qualification) avec filtres type/confirmation ; onglet Qualifications
   (table + détail JSON et nombre de transitions).
4. **Détail / recherche / budget / réglages** : panneau de détail instrument
   (contexte MTF, santé, qualification), jobs de recherche (profil, agents,
   statut, dates, durée, session, tokens), ledger agrégé par instrument et
   par job, et politique persistée dans `SettingsRepository`.

Double-clic sur un job : `nav.switch_screen {screen_id: ai_research,
section: session, focus: <session_id>}` ; `AiResearchScreen` implémente
désormais `ISectionLinked` pour ouvrir la session exacte dans l'historique
existant (pas de seconde interface de rapports).

## D. Trois niveaux distingués

- **Marché surveillé** : colonnes connexion/fraîcheur et biais par timeframe,
  lus du snapshot MTF en cache.
- **Situation qualifiée** : état de qualification, verdict MTF/Validator,
  blockers et prochaine condition.
- **Recherche IA terminée** : état réel du job et session associée ; une
  qualification VALIDATED n'est jamais présentée comme une décision de
  trading.

## E. Fichiers

**Créés**
```
fincept-qt/src/screens/monitor/MonitorScreen.h/.cpp
fincept-qt/src/screens/monitor/MonitorViewData.h/.cpp
```
**Modifiés**
```
src/monitor/MonitorTypes.h/.cpp          (symbole dans InstrumentHealth)
src/monitor/MonitorCoordinator.h/.cpp    (marketSnapshot, catalogSymbols)
src/monitor/MonitorQualificationStore.h/.cpp + repository (budget_summary)
src/services/agents/ResearchSessionRunner.h/.cpp (usage_reported)
src/screens/ai_research/AiResearchScreen.h/.cpp  (ISectionLinked)
src/app/WindowFrame_Setup.cpp            (register_factory "monitor")
src/app/main.cpp                        (--selftest-monitor-view)
fincept-qt/CMakeLists.txt                (sources + unity exclusions)
scripts/custom/tests/test_monitor_guard.py (garde-fou du Dashboard)
AUDIT_PHASE4.md
```

## F. Tests

- Python : `test_monitor_guard.py` étendu (Dashboard sans LLM/ordre/`research.db`,
  enregistrement unique de l'écran). **289 tests verts** sur 20 suites.
- C++ : `MonitorViewData::run_monitor_view_selftest()` couvre résumé, libellés
  explicites (`MISSING`, `NOT_RUN`, `UNKNOWN`), `NOT REPORTED` pour les valeurs
  négatives et durée inconnue. Il est enregistré comme
  `--selftest-monitor-view` mais **non compilé et non exécuté** dans cette
  session (consigne : pas de build, pas de CI).

## G. Performances

- Aucun abonnement DataHub dans l'écran : pas de processus Python pour
  afficher un instrument.
- Rafraîchissement par timer de 10 s et par signaux des services ; chaque
  table possède une signature de contenu et n'est reconstruite que si elle
  change.
- Tables bornées (200 événements, 100 qualifications, 100 jobs) et requêtes
  SQL agrégées pour le budget, pas de boucle par instrument.

## H. Limites restantes

- C++ non compilé : la confirmation viendra en P4.6/CI.
- Aucun MT5 réel, aucun LLM réel, aucun run CI.
- Les tokens de raisonnement/visibles, le provider et le modèle des jobs sont
  `NOT REPORTED` par le ledger : l'écran l'affiche explicitement au lieu de
  fabriquer une valeur.
- La qualification fusionne tous les événements d'un instrument par situation ;
  la surveillance de deux setups opposés simultanés reste à améliorer (notée
  pour P4.3/P4.4).
- Le Dashboard ne dessine pas encore de graphiques de marché : les données
  affichées sont celles des snapshots/qualifications réels.

## I. Commit local

`feat(p4.4): autonomous monitoring dashboard` sur `main`, **non poussé**.
Aucun run CI déclenché, aucune compilation lancée.

---

# P4.5 - Notifications fiables, historique persistant et traçabilité

## A. État initial

- HEAD `77b73d3` (P4.4), `main`, arbre propre, quatre commits locaux non poussés.
- Migrations : v069 → v070 disponible.
- Aucun run CI lancé, aucun build local possible.

## B. Diagnostic

`NotificationService` (C++) :
- 15 providers enregistrés, **dont `NtfyProvider`** ; credentials dans `SettingsRepository` (`notif_<provider>`).
- historique **en mémoire** seulement (`QVector<NotificationRecord>`), pas de SQLite ;
- `send()` filtre par trigger et diffuse à tous les providers actifs ;
- `send_to(provider, req, cb)` permet une livraison par canal avec résultat ;
- aucun retry, aucune trace de livraison persistée.

`WatchlistAlertService` et `ScanMonitor` réutilisent déjà `NotificationService` avec des cooldowns en mémoire. Rien de persistant.

Lacunes P4.5 : décision de notification déterministe, déduplication persistante, historique local, tentatives par canal, reprise après redémarrage, consultation dans le Dashboard.

## C. Architecture réalisée

```
services (événements, santé, qualification, jobs)
        │ signaux Qt
        ▼
MonitorNotification.cpp   décision pure (catégorie, priorité, clé sémantique, message)
        ▼
MonitorNotificationService  déduplication SQLite, cooldown, claim atomique, retries bornés
        ▼
NotificationService::send_to(existing providers)   livraison asynchrone
        ▼
monitor_notification / monitor_notification_delivery
        ▼
MonitorScreen > Notifications (historique, filtres, détail par canal)
```

Décisions :
- **Aucune activation implicite** : `monitor.notify.external_enabled` vaut faux par défaut ; l’historique local fonctionne même sans canal externe.
- **Une ligne locale n’est pas une livraison** : statuts séparés (`recorded`, `pending`, `delivered`, `failed`).
- Clé sémantique : `market|instrument|dedup_key|confirmation`,
  `health|instrument|état`, `qualification|id|état`,
  `research|job|état`, `operational|sha1(message)`.
- Le statut de confirmation n’est jamais promu par la notification ; une promotion
  provisoire → confirmée a une clé distincte et reste libellée avec son statut réel.
- Cooldown par instrument, **jamais** appliqué aux transitions critiques
  (perte MT5, récupération, invalidation).
- Claim atomique : `UPDATE ... WHERE status='pending'` ; un seul gagnant.
- Au démarrage, les livraisons restées `sending` repassent `pending` et sont retentées.
- Retries bornés (`max_attempts`, backoff linéaire), état terminal `failed`.

## D. Fichiers

**Créés**
```
src/monitor/MonitorNotification.h/.cpp
src/monitor/MonitorNotificationStore.h/.cpp
src/monitor/MonitorNotificationService.h/.cpp
src/storage/sqlite/migrations/v070_monitor_notifications.cpp
```
**Modifiés**
```
src/monitor/MonitorSchema.h, MonitorSelftest.cpp
src/app/main.cpp, LegacyRootAdoption.cpp
src/storage/sqlite/migrations/MigrationRunner.h
src/screens/monitor/MonitorScreen.h/.cpp
scripts/custom/tests/test_monitor_guard.py
CMakeLists.txt, AUDIT_PHASE4.md
```

## E. Base de données (v070)

- `monitor_notification` : id, `dedup_key UNIQUE`, symbol, category, event_type,
  priority, title, message, reference_type/id, status, created_at.
- `monitor_notification_delivery` : notification_id, channel, status, attempts,
  last_attempt_at, next_attempt_at, delivered_at, last_error,
  `UNIQUE(notification_id, channel)`.
- Index sur symbole/date, statut de notification et échéances de livraison.
- Migration idempotente (`IF NOT EXISTS`), enregistrée dans `main.cpp`,
  `MigrationRunner.h` et `LegacyRootAdoption` (`kKnownHighestMigration = 70`).
- Les politiques restent dans `SettingsRepository` (`monitor.notify.*`).

## F. Tests

- Python : `test_monitor_guard.py` étendu (chaîne de notification réutilisant
  `NotificationService`, sans `NtfyProvider` dupliqué, sans `research.db`,
  sans `order_send` ni `LlmService`). **290 tests verts** sur 20 suites.
- C++ ajouté à `--selftest-monitor` mais **non exécuté** : politique de
  notification (provisoire libellé, promotion à clé distincte, santé critique,
  cooldown), store (insertion, déduplication, livraison unique, claim unique,
  reprise `sending` → `pending`, filtres, persistance).
- Aucun test de livraison réseau réelle : ni ntfy ni autre provider sollicité.

## G. Limites connues

- **C++ non compilé et non exécuté** ; CI non lancée.
- La livraison externe n’est pas testée (pas de réseau, pas de provider réel).
- Idempotence fournisseur non garantie : un crash entre acceptation ntfy et
  acquittement local peut produire une livraison externe répétée. Les clés
  stables et le claim réduisent le risque ; ils ne le suppriment pas.
- L’agrégation de tous les événements d’un instrument en une qualification
  reste une limite P4.3 : les notifications reprennent les verdicts réels
  (`MTF`/`Validator`) sans prétendre à un setup unique.
- Aucun coût monétaire n’est affiché ou inventé : le ledger ne contient que les
  tokens réellement rapportés.
- L’activation des canaux externes reste manuelle et explicite.

## H. Commit local

`feat(p4.5): persistent monitoring notifications and delivery trace` sur
`main`, **non poussé**. Aucun run CI, aucune compilation.

## I. État de la phase

`P4_5_IMPLEMENTED_PENDING_P4_6_VALIDATION`
