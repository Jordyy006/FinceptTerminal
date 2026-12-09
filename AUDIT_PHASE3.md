# Phase 3 - Audit et architecture (P3.1)

Date : 2026-12-06. Base : `ca30ce0`.
Périmètre : audit avant modification, conformément au cahier des charges.
Aucun composant P3.2-P3.7 n'est développé dans ce document.

## 1. Méthode

Examen du code réel : dépôt `fincept-qt` (C++), `scripts/agents/finagent_core`
(runtime agents existant), `scripts/custom/ai_agents` (équipe phase 1),
`integrations/intel.py`, les fournisseurs GDELT/BRVM, `AiChatScreen`,
`AgentService`, `LlmService`, `ModelRouter`, `ProviderCatalog`, `McpService`,
`PythonRunner` et le DataHub.

## 2. Ce qui existe déjà et doit être réutilisé

### 2.1 Fournisseurs LLM et clés (ne pas recréer)

| Composant | Ce qu'il fait déjà |
|---|---|
| `services/llm/LlmService` | Client multi-fournisseurs (OpenAI-compatible, Anthropic, Gemini, Fincept), streaming SSE, outils, tokens |
| `services/llm/ProviderCatalog` | Source unique des providers connus : ids, modèles de repli, base URLs, clé requise ou non |
| `services/llm/ModelRouter` | Résolution « quel modèle répond à quelle feature », profils, harness, fallback |
| `storage/repositories/LlmProfileRepository` + `SecureStorage` | Clés API stockées chiffrées, jamais dans le code |
| `screens/settings/LlmConfigSection*` | Configuration des providers et profils |

OpenRouter et Ollama sont déjà des providers de premier ordre. **Aucune seconde
gestion de clés ou de providers ne sera créée.**

### 2.2 Runtime agents existant

| Composant | Ce qu'il fait déjà |
|---|---|
| `services/agents/AgentService` | Construit le payload avec `active_llm` (provider, model_id, clé injectée), lance `finagent_core/main.py` via PythonRunner ou QProcess, streame les résultats, gère l'annulation |
| `scripts/agents/finagent_core/main.py` | Point d'entrée Python des runs agents |
| `finagent_core/core_agent.py`, `super_agent.py`, `agent_loader.py` | Boucle agent, chargement des définitions |
| `finagent_core/persona_registry.py`, `persona_runtime.py` | Profils d'agents déjà structurés |
| `finagent_core/modules/team_module.py` (`TeamModule`, `TeamBuilder`) | Exécution multi-agents |
| `finagent_core/modules/output_models.py` | Réponses structurées |
| `finagent_core/modules/reasoning_module.py`, `guardrails_module.py`, `evaluation_module.py` | Raisonnement, garde-fous, évaluation |
| `finagent_core/modules/knowledge_module.py`, `memory_module.py`, `compression_module.py` | Mémoire et connaissances |
| `finagent_core/agentic/budget.py` | Plafond de coût en dollars par run |
| `finagent_core/agentic/reflector.py` | Critique Reflexion (peut jouer le Red Team LLM) |
| `finagent_core/agentic/archival_memory.py`, `reflexion_store.py`, `skill_library.py` | Stockage durable **déjà en SQLite FTS5** |
| `finagent_core/agentic/scheduler.py` | Tâches planifiées |
| `services/agent_tasks/*` | Runs durables, plans, exécuteurs locaux/cloud, reprise |
| `screens/agent_config/*` (Agent Studio) | UI de création, inspection et exécution des agents |
| `screens/ai_chat/*` | Chat IA, outils MCP, sessions |
| `mcp/*` (`McpService`, `McpManager`, `TerminalMcpBridge`, `PythonScriptTool`) | Outils agents et pont terminal, avec politique de permissions |
| `python/PythonRunner` | Exécution des scripts avec stdin, timeout, annulation |

### 2.3 Données de marché et moteurs

| Composant | Réutilisation |
|---|---|
| DataHub + `Mt5Producer` | Topics `smc:candle/analysis/provisional/mtf/account` |
| `mt5_provider.py` | Bougies, MTF 5 temporalités, compte, historique de deals |
| `smc/` (`smc.py`, `mtf.py`, `validator.py`, `overlay.py`, `scanner.py`) | Structure, confluence, verdict déterministe, scanner |
| `journal/` (`journal.py`, `performance.py`, `store.py`, `mt5_sync.py`) | Journal durable et statistiques |
| `backtest/smc_backtest_engine.py` | Résultats de backtest vérifiables |
| `risk/risk.py` | Sizing et limites |

### 2.4 Intelligence globale existante

`integrations/intel.py` agrège déjà GDELT et BRVM ; les providers
`gdelt_provider.py` et `brvm_provider.py` gèrent l'I/O et les erreurs.

### 2.5 Équipe phase 1

`scripts/custom/ai_agents/orchestrator.py`, `knowledge_base.py`,
`mcp_bridge.py`, `team.json` : 7 agents qui transmettent le contexte,
`red_team` qui vérifie 4 champs, une base mémoire en RAM avec recherche
lexicale. C'est un squelette, pas encore une intelligence de recherche.

## 3. Écarts entre l'existant et la cible

| Chantier | Écart constaté |
|---|---|
| P3.1 Agent Engine | Les fonctions agents ne raisonnent pas : elles recopient le contexte. Pas de contrat JSON par agent, pas de sélection de modèle par agent dans notre équipe, pas d'outils autorisés par rôle |
| P3.2 Market Context | Aucun instantané normalisé commun. Chaque agent recevrait un contexte différent |
| P3.3 Global Intel | GDELT + BRVM seulement. Pas de FRED, BCEAO, World Bank, ECB, IMF, RSS. Pas de cache/déduplication/provenance normalisés |
| P3.4 Red Team | Vérifie la présence de champs, pas les contradictions entre arguments et données |
| P3.5 Knowledge Base | En mémoire, non persistante. Le pattern FTS5 existe déjà dans `finagent_core` mais n'est pas relié à nos recherches |
| P3.6 Workspace | `AiChatScreen` et Agent Studio existent, mais pas de vue recherche dédiée (agents, arguments, sources, scénarios) |
| Transversal | Aucun modèle d'évidence/provenance commun aux agents |

## 4. Architecture proposée (réutilisation maximale)

```
                    C++ (hôte, pas de logique métier)
  LlmService / ModelRouter / ProviderCatalog      AgentService / PythonRunner
  AiChatScreen / Agent Studio / DataHub / MCP
                    |
                    v  payload JSON (active_llm déjà résolu)
  Python finagent_core ................. boucle agent, budgets, garde-fous
  Python custom/ai_agents/
      market_context.py ..... instantané commun (provenance + timestamp)
      agent_engine.py ....... contrats d'agent, appels LLM, parsing JSON
      research_team.py ...... rôles, tours, confrontation Bull/Bear
      red_team.py ........... contradictions déterministes + critique LLM
      synthesizer.py ........ rapport final vérifiable
      knowledge_base.py ..... SQLite FTS5 (pattern existant)
      intel_hub.py .......... GDELT/BRVM/FRED/BCEAO/WorldBank/ECB/IMF/RSS
                    |
                    v
           datahub topics / SQLite / rapport JSON
```

Règles structurantes :

1. **Un seul système de providers et de clés** : `LlmService`/`ModelRouter`.
2. **Un seul runtime agent** : `AgentService` + `finagent_core`, pas un second.
3. **Un seul instantané de marché** par analyse, partagé par tous les agents.
4. **Le verdict SMC déterministe est immuable** : les agents reçoivent
   `VALID/CAUTION/REJECT` comme preuve, ne peuvent pas le modifier, et le
   rapport affiche séparément « verdict du moteur » et « conclusion de l'IA ».
5. **Outils en lecture seule** : scripts existants + politique MCP ; aucun
   `order_send`.
6. **Aucune probabilité inventée** : le Quant Analyst ne peut citer que des
   résultats produits par le backtest/journal, avec source et période.

## 5. Contrats JSON proposés

### MarketContext (P3.2)
```json
{
  "as_of": "2026-12-06T10:00:00Z",
  "instrument": {"symbol": "Volatility 75 Index", "category": "synthetic"},
  "frames": {"H4": {"last_closed": "...", "age_seconds": 120, "stale": false, "candles": []}},
  "smc": {"per_timeframe": {}, "mtf": {}, "verdict": "CAUTION"},
  "zones": {"active": []},
  "volatility": {"atr_per_timeframe": {}},
  "history_stats": {"source": "journal", "trades": 0},
  "macro_news": {"items": [], "not_applicable": true, "reason": "synthetic instrument"},
  "data_quality": {"missing": [], "stale": [], "sources": []}
}
```
Chaque entrée porte `source`, `timestamp` et, si pertinent, `url`.

### AgentReport (P3.3)
```json
{
  "agent": "smc_analyst",
  "role": "SMC Analyst",
  "model": "provider/model",
  "evidence": [{"claim": "...", "source": "datahub:smc:analysis:EURUSD:M15", "timestamp": "..."}],
  "findings": [],
  "scenarios": {"bullish": [], "bearish": []},
  "invalidations": [],
  "confidence": "low|medium|high",
  "insufficient_evidence": false
}
```

### DecisionReport (P3.4)
```json
{
  "engine_verdict": "CAUTION",
  "ai_conclusion": "WAIT" | "NO_SETUP" | "WATCH_OPPORTUNITY",
  "context_status": "VALID", "setup_status": "CAUTION", "execution_status": "CAUTION",
  "bull_case": {}, "bear_case": {},
  "red_team": {"contradictions": [], "unsupported_claims": [], "missing_data": []},
  "invalidations": [], "sources": [], "limitations": []
}
```
`ai_conclusion` ne peut pas contredire `engine_verdict` sur les règles SMC ; il
peut seulement expliquer ou nuancer.

## 6. Plan par étapes

| Étape | Livrable | Fichiers |
|---|---|---|
| P3.1 | Audit et architecture (ce document) | `AUDIT_PHASE3.md` |
| P3.2 | Market Context Engine + contrat | `ai_agents/market_context.py`, tests |
| P3.3 | Agents spécialisés + orchestration | `ai_agents/agent_engine.py`, `research_team.py`, prompts/personas |
| P3.4 | Red Team + synthétiseur | `ai_agents/red_team.py`, `synthesizer.py`, tests de contradiction |
| P3.5 | Knowledge Base FTS5 | extension de `knowledge_base.py` + schéma SQLite |
| P3.6 | Global Market Intelligence | `intel_hub.py`, connecteurs FRED/BCEAO/WorldBank/ECB/IMF/RSS, cache/provenance |
| P3.7 | Research Workspace | extension d'`AiChatScreen`/Agent Studio, onglet recherche, topics DataHub |

## 7. Décisions et limites connues

- Le modèle par agent sera passé via le bloc `model` du payload existant
  (`AgentService::build_payload` résout déjà `active_llm`). Pas de nouveau routeur.
- Le Red Team combinera des contrôles déterministes (contradictions entre
  rapports et données, affirmations sans source) et une critique LLM via le
  reflector existant.
- Pour les instruments synthétiques Deriv, le Macro Analyst doit répondre
  `NOT_APPLICABLE` : les événements macro ne décrivent pas leur mécanisme.
- Les embeddings restent optionnels ; FTS5 est déjà le pattern du projet.
- Aucune validation statistique ne sera annoncée avant la campagne de
  backtesting ; `VALID` SMC reste une cohérence de règles, pas une rentabilité.
- La validation MT5 réelle reste bloquée dans cet environnement
  (`IPC initialize failed`) et doit être faite depuis l'application avec le
  terminal connecté.

## 8. P3.2 - Market Context Engine (livré)

Fichiers :
- `scripts/custom/ai_agents/market_context.py`
- `scripts/custom/tests/test_market_context.py`
- sous-commande `context` dans `analyst.py` (donc accessible au bot via l'outil MCP `python`)

Contenu de l'instantané :
- `as_of` UTC et instrument/catégorie ;
- par timeframe : biais, rôle, dernier événement, structure, zones actives,
  interaction de zone, événements, premium/discount, dernière bougie clôturée,
  timestamp de clôture, âge, drapeau `stale`, bougies non clôturées exclues ;
- `smc.mtf` : verdict déterministe, contextes/roles, divergences, niveau protégé,
  invalidation HTF ;
- `validator` par rôle si un spec est fourni ;
- `zones.active` et `events` agrégés avec leur timeframe ;
- `volatility` : ATR(14) par timeframe (moyenne simple, documentée) ;
- `history_stats` : performance du journal si des entrées sont fournies ;
- `macro_news` : provenance conservée, `NOT_APPLICABLE` et `use_as_factor=false`
  pour les indices synthétiques ;
- `data_quality` : TF manquantes, périmées, avertissements, sources ;
- `provenance` et `context_hash` stable.

Réutilise `mtf.confluence`, `align_timeframes`, `validator.validate_roles` et
`performance.performance`.

Tests : 12 (forme, hash, bougies non clôturées, TF manquante, macro synthétique,
macro FX, journal, rôles validator, ATR, agrégation zones/événements, stabilité
sans futur, données périmées, rendu borné). Suite complète : **149 tests**.
Limites : les connecteurs macro/news réels (P3.6) ne sont pas encore branchés ;
les items sont passés en entrée. Aucun run CI lancé.

## 9. P3.3 - Agents spécialisés et orchestration (livré)

Fichiers :
- `scripts/custom/ai_agents/agent_engine.py`
- `scripts/custom/ai_agents/research_team.py`
- `scripts/custom/tests/test_research_team.py`
- sous-commandes `research-plan` et `research-validate` dans `analyst.py`

Décisions :
- **Aucun second système LLM** : `llm_fn(agent_id, messages)` est injecté par
  l'hôte. En production, c'est la route existante `AgentService`/`LlmService`
  (`ModelRouter` + `ProviderCatalog`) ; en test, une fonction scriptée.
- Dix rôles avec instructions, règles, données autorisées et contrat JSON.
- Chaque agent ne reçoit que les sections listées dans `allowed_data`.
- Le Quant Analyst ne peut citer une statistique absente de `history_stats`.
- Le Macro Analyst doit répondre `NOT_APPLICABLE` pour un indice synthétique.
- Le Red Team déterministe cherche les contradictions avec le snapshot, les
  affirmations non sourcées, les données manquantes citées et les facteurs macro
  appliqués aux synthétiques.
- Le synthétiseur copie le verdict du moteur SMC : il ne le recalcule ni ne le
  contredit. `VALID` ne signifie jamais rentabilité.
- Budgets de tokens/appels, annulation, isolation des erreurs par agent.
- `team_config()` fournit la définition d'équipe au runner `AgentService`
  existant, sans clé ni endpoint.

Tests : 20 (catalogue, portée des données, prompts, validation structurelle,
statistiques inventées, macro synthétique, Red Team, synthèse, run complet,
budgets, échec isolé, annulation, plan sans appel, absence de secret).
Suite complète : **169 tests**.
Limites : l'exécution LLM réelle dépend de l'hôte ; aucun appel modèle n'a été
fait ici. Les connecteurs de marché réels (P3.6) et le workspace (P3.7) restent à
développer. Aucun run CI lancé.

## 10. P3.4 - Red Team contradictoire (livré)

`agent_engine.cross_examine(context, reports)` dépasse la vérification de champs :

- le Bear doit réellement produire des objections face au Bull ;
- une divergence Bull/Bear sur une même temporalité sans arbitrage
  (correction, invalidation, rejet) est signalée ;
- confiance `high` avec au plus une preuve = surconfiance ;
- un scénario sans aucune invalidation est signalé ;
- une objection du Red Team qui ne nomme ni agent ni source est non attribuable.

Le résultat est fusionné dans `run_research().red_team` et exposé dans
`cross_examination`. Tests : 2 dans `test_research_team.py` (22 au total).

## 11. P3.5 - Knowledge Base persistante (livré)

`ai_agents/knowledge_base.py` réécrit sur SQLite + FTS5 (repli LIKE si le build
SQLite n'a pas FTS5) :

- entrées trades, setups, recherches, leçons, backtests ;
- provenance (`source`, `timestamp`, `metadata`, payload d'origine) ;
- déduplication par hash de contenu ;
- recherche classée `bm25` avec extrait ;
- imports `import_journal`, `add_research_report`, `add_lesson`, `add_backtest` ;
- API historique `add(dict)` / `query(text)` conservée.

CLI : `analyst kb-import`, `analyst kb-query`. Tests : 7 (`test_knowledge_base.py`).

## 12. P3.6 - Global Market Intelligence (livré, connecteurs testés hors ligne)

`ai_agents/intel_hub.py` :

| Source | Implémentation | Clé |
|---|---|---|
| GDELT | réutilise `gdelt_provider.search` | aucune |
| BRVM | réutilise `brvm_provider.equities` | aucune |
| FRED | API JSON officielle | `FRED_API_KEY` (gratuite, jamais codée) |
| World Bank | API JSON | aucune |
| ECB | SDMX CSV | aucune |
| IMF | SDMX CompactData JSON | aucune |
| BCEAO | RSS officiel | aucune |
| RSS | flux d'annonces génériques | aucune |

Cache JSON avec TTL, déduplication par hash, provenance complète, isolation
des erreurs par source, et pertinence par instrument. Pour un indice synthétique,
`relevance()` renvoie `applicable=false` et `market_context()` expose
`not_applicable=true`, `use_as_factor=false` : aucune causalité macro inventée.

CLI : `analyst intel --requests ...`. Tests : 9 (`test_intel_hub.py`) avec HTTP
injecté ; aucun appel réseau réel n'a été fait dans cette session, et FRED n'a
pas de clé ici.

## 13. P3.7 - AI Research Workspace (partiel)

Livré côté données :

- `ai_agents/research_workspace.py` : sessions SQLite (id, instrument,
  catégorie, timeframes, `as_of`, hash de contexte, statut, parent, résultat,
  erreur) avec `start`, `save`, `cancel`, `rerun`, `list`, `get` ;
- CLI `analyst workspace --action start|save|list|get|cancel|rerun` ;
- 5 tests (`test_workspace.py`).

Non livré : l'écran visuel dédié. Décision d'architecture : ne pas construire un
second chatbot. Les commandes `research-plan` / `research-validate` sont déjà
accessibles depuis l'AI Chat via l'outil MCP `python`, et les sessions sont
persistées. Un onglet recherche dédié dans l'UI existante reste la dernière
étape d'intégration.

## 14. État des tests

`192 tests` verts sur 15 suites. Aucun run CI lancé pour ces commits ; le dernier
run Windows vert connu est `47620782623` sur `3358031`.

Limites conservées : validation MT5 réelle toujours bloquée dans cet
environnement (`IPC initialize failed`), aucun appel LLM réel, aucun appel
réseau réel pour P3.6.

## 15. P3.8 - Dernières intégrations

### Chemins de persistance

Les commandes `kb-*` et `workspace` résolvent désormais `--db` absent vers
`default_path()` (AppData du terminal). Le mode `:memory:` reste le défaut des
constructeurs, donc les tests restent isolés, mais un processus de production ne
perd plus ses données à la fermeture.

### Annulation liée à l'exécution

`research_sessions` gagne `cancel_requested` (migration des bases existantes).
`cancel()` demande l'arrêt, `execute_session()` lance `run_research` avec
`cancel=lambda: cancel_requested(id)` et enregistre `cancelled` ou `completed`.
Testé : l'agent suivant ne s'exécute pas après annulation, et la session
persistée reflète `cancelled`.

### Connexions réseau réelles vérifiées (2026-12-06)

| Source | Résultat réel |
|---|---|
| World Bank | ✅ répond, indicateur GDP parsé |
| ECB | ✅ répond avec la clé SDMX complète (`D.USD.EUR.SP00.A`) |
| BRVM | ✅ 20 valeurs réelles |
| BCEAO RSS | ✅ 10 annonces réelles |
| GDELT | ⚠️ HTTP 429 depuis cette IP (erreur désormais remontée, pas masquée) |
| IMF | ❌ `dataservices.imf.org` ne résout plus ; base configurable via `IMF_SDMX_BASE` |
| FRED | ⏸️ clé gratuite `FRED_API_KEY` requise, absente ici |

### Branchement sur le vrai LlmService

Nouvel écran `AiResearchScreen` (`ai_research`) :
- bougies MT5 via DataHub ;
- `analyst context` puis `research-plan` (même instantané) ;
- un appel `LlmService::chat_streaming` par agent, `ToolPolicy::None`, session
  dédiée, réponses corrélées par `origin_session_id` ;
- `analyst research-evaluate` pour valider les réponses, le Red Team et la
  décision ;
- sauvegarde et historique dans le Research Workspace ;
- annulation reliée à `cancel_active_request` et à la session.

Aucune logique SMC, risque ou performance dans l'écran.

### Non réalisé

- **Premier run LLM réel de bout en bout** : aucun runtime LLM local (Ollama
  absent) et aucun provider configuré accessible depuis cet environnement. À
  faire dans le terminal avec un provider configuré.
- La compilation de l'écran C++ est vérifiée par la CI Windows, pas localement
  (ni Qt ni MSVC sur cette machine).

Suite complète : **194 tests** Python verts.

## 16. P3.8 - Clôture (2e passe)

### 16.1 Échec CI `47645785216` - diagnostic et correctif

- Premier test défaillant : `test_report_has_monte_carlo_and_walk_forward`
  (`test_backtest_engine.py`).
- Traceback : `ValueError: hour must be in 0..23`, levée par
  `datetime.fromisoformat` dans `split_60_20_20`.
- Cause : les dates de sortie étaient générées par
  `f"2026-01-01T{i:02d}:00:00Z"` ; le 25e trade produisait `T24:00:00Z`.
  Python 3.14 local tolère cette forme, le Python du runner Windows la rejette.
- Correctif minimal : `datetime(2026, 1, 1) + timedelta(hours=i)`.
  Aucun test supprimé, aucune couverture réduite.
- Run suivant : `47646064757` sur `54ba28b`.

### 16.1b Deuxième échec CI (compilation) et clôture

Le run `47648218909` (`a3530da`) a échoué à l'étape `Build` :

```
AiResearchScreen.cpp(33,23): error C2374: 'fincept::screens::anonymous-namespace::kAnalyst':
  redefinition; multiple initialization
AiResearchScreen.cpp(33,23): error C2086: redefinition
```

Cause : le build unity regroupe `AiResearchScreen.cpp` et `SmcLabScreen.cpp` dans
la même unité de compilation, et les deux définissent un `kAnalyst` en namespace
anonyme. Correctif : renommage en `kResearchAnalyst` **et** exclusion du nouvel
écran des batches unity (`SKIP_UNITY_BUILD_INCLUSION TRUE`), comme les autres
écrans à helpers locaux. Aucun test retiré.

Run final `47652508192` sur `7c19de4` : **Windows x64 success**.

Preuves extraites du log :
- `AiResearchScreen.cpp` compilé ;
- `build/Release/FinceptTerminal.exe 64 bit, release executable [QML]` ;
- `dist/FinceptTerminal.exe` produit ;
- 198 tests Python exécutés sur le runner, tous verts.

## 17. P3.8 - Catégorie résolue et chaîne de recherche vérifiée

### Bug corrigé

`AiResearchScreen` passait `--category auto` à `workspace --action start`, dont
le parser n'acceptait que les catégories réelles : argparse sortait en code 2
(`invalid choice: 'auto'`). Deux corrections :

1. `workspace` accepte désormais `auto` et le résout via
   `resolve_category(instrument, "auto")` avant stockage.
2. L'écran récupère `instrument.category` du MarketContext et transmet cette
   valeur résolue à `workspace start`, plus jamais la valeur brute du combo.

Une catégorie explicitement incohérente est maintenant refusée par le CLI
(`_context_from_args` lève `ValueError: category mismatch: ...`), en plus du
contrôle de l'écran.

### Chaîne de bout en bout vérifiée

`tests/test_research_workflow.py` exécute les vrais processus CLI dans l'ordre :

```
context (5 TF, as_of UTC)
 -> workspace start        (V75 auto => synthetic)
 -> research-plan          (10 agents)
 -> dix rapports           (seul maillon simulé : LlmService est C++)
 -> research-evaluate      (verdict moteur inchangé)
 -> workspace save         (statut completed)
 -> workspace get          (résultat relu depuis SQLite)
```

Cas couverts :
- V75 + auto -> synthetic, EURUSD + auto -> fx, XAUUSD + auto -> commodity ;
- EURUSD + synthetic explicitement -> refusé ;
- chaîne complète ci-dessus.

Total : **201 tests** Python verts (contre 198). Aucun test retiré.
Le chaînage C++ réel (appels `LlmService` compris) est compilé par la CI, mais
son exécution nécessite un provider LLM dans le terminal.

Limites restantes : premier run LLM réel, validation MT5/Weltrade réelle,
backtest V75 réel.

## 18. P3.9 - MT5 Discovery & AI Workflow Reliability

### 18.1 Catalogue d'instruments MT5

- `mt5_provider._symbol_row()` normalise chaque instrument : nom, description,
  chemin, visible, devises base/profit, digits, point, contract size, tick
  size/value, volume min/max/step, trade mode, et **catégorie** calculée par le
  même classifieur que le Market Context (`instrument_category`).
- `mt5_provider.symbols(group="*", visible_only=False)` lit le catalogue du
  serveur connecté. Il **n'appelle jamais `symbol_select()`** : Market Watch
  reste intact.
- CLI : `mt5_provider.py --symbols --group ... --visible-only`.
- `Mt5Producer` possède le topic `mt5:symbols` avec un cache de 60 s ;
  `mt5:symbols:manual` (bouton Refresh) contourne ce cache.
- `AiResearchScreen` n'a plus de liste codée en dur : chargement du catalogue,
  recherche par nom/description, filtres All / Visible / Synthetic / Forex /
  Index / Commodity / Crypto, restauration exacte du nom MT5, état de chargement
  et message d'erreur. `symbol_select()` est fait par le producteur uniquement
  quand l'instrument sélectionné est interrogé.

### 18.2 Fiabilité du workflow

- Chaque appel Python porte un stage :
  `market_context`, `workspace_start`, `research_plan`, `llm_agent`,
  `research_evaluate`, `workspace_save`, `workspace_cancel`.
- `call_python()` accepte un callback d'échec : le message affiche le stage exact
  et l'erreur, et `fail_stage()` réactive Run, désactive Cancel, nettoie la
  session en attente et marque la session `failed` quand elle existe (sauf pour
  l'échec de sauvegarde, qui évite la récursion).
- `LlmService::is_configured()` est vérifié avant le lancement ; le provider et
  le modèle actifs sont affichés.
- Le plan doit contenir exactement 10 agents, sinon la session est marquée en
  échec.
- Les retries par agent, la corrélation `origin_session_id` et l'isolation des
  erreurs d'un agent sont conservés.

### 18.3 Diagnostic intégré

Un bouton `Diagnostic` exécute la même chaîne et consigne :
MT5 symbol catalog, selected symbol, five timeframes available, LLM provider
configured, market context generated, category resolved, workspace session
created, research plan contains 10 agents, first agent request dispatched,
first LLM response received. Un échec de chaque famille (MT5, Python, session,
routage LLM, fournisseur LLM) apparaît à son stage.

### 18.4 Tests et limites

- Nouveau test `test_symbol_row_normalization` (`mt5_provider`), FX et synthetic.
- Suite complète : **202 tests** Python verts.
- Les 32 fichiers Python du build `ci-47620782623` ont été synchronisés depuis
  le dépôt, mais son `FinceptTerminal.exe` est figé : le C++ de P3.9 n'y est pas.
  Il faut un nouveau build Windows pour bénéficier de l'écran mis à jour.
- Aucun run CI lancé sur ce commit, à la demande.
- Le catalogue MT5 réel, le diagnostic et le premier run LLM n'ont pas pu être
  exécutés ici (`IPC initialize failed`, aucun provider LLM local).

## 19. P3.10 - Correctif racine « Python error at stage: workspace_start »

### 19.1 Symptôme

Après P3.9, `Run research` échouait systématiquement à l'écran avec une erreur
Python mentionnant `workspace`, alors qu'aucun `Script failed` n'apparaissait
dans `fincept.log`, que les sessions restaient `pending` dans `research.db` et
que la chaîne CLI complète passait en local.

### 19.2 Cause racine

Les lignes de session portent la colonne DB nullable `error` : `null` après
`start`, `""` après `save`. La CLI émettait donc `"error": null` dans les
réponses `workspace start/save/get/cancel/rerun`. Le `call_python()` introduit
en P3.9 testait la **présence** de la clé `error`
(`object.contains("error")`) pour décider d'un échec : chaque démarrage
réussi était pris pour un échec Python, le flux s'arrêtait avant
`research-plan`, et la session restait `pending`.

### 19.3 Correctifs

- Python (`analyst.py`) : `_session_payload()` retire une erreur `null`/vide
  des sessions renvoyées par la CLI ; un vrai message d'erreur (ex.
  `session not found`) est toujours émis. Ce correctif seul suffit pour les
  builds déjà installés, dont l'exe teste la présence de la clé.
- C++ (`AiResearchScreen::call_python`) : un échec n'est signalé que si
  `error` est une chaîne non vide.
- Test de régression `test_workspace_payload_has_no_null_error` (start/save
  sans clé `error`, `get` inconnu toujours signalé).

### 19.4 Preuves et limites

- Suite Python : 203 tests verts ; chaîne complète `context → workspace
  start → research-plan (10 agents) → research-evaluate → workspace save`
  vérifiée avec le Python de l'app (`venv-numpy2`) sur les scripts du build
  `ci-47620782623`.
- `ci-47676333313` (P3.9, `cc8862a`) confirmé vert en CI ; les scripts des
  builds `ci-47620782623` et `ci-47663281536` ont été resynchronisés.
- Le correctif C++ exige un rebuild pour entrer dans l'exe ; le correctif
  Python fonctionne avec l'exe actuel après redémarrage de l'application.
- Premier run LLM réel toujours non exécuté dans cet environnement.

## 20. P3.11 - Traçabilité des agents dans la synthèse

### 20.1 Constat

Un run réel affichait 7 agents dans `unsupported_agents` tout en citant
`macro_analyst` dans `red_team_findings` et en produisant `bull_case` /
`bear_case`. L'audit du code a confirmé trois défauts de construction de la
synthèse (le moteur SMC/MTF et le verdict déterministe n'étaient pas en cause) :

- `unsupported_agents` signifiait en réalité « agents en échec de
  validation », sans distinction avec non-exécution ou erreur LLM ;
- `synthesize()` consommait les `findings` de `bull_researcher` /
  `bear_researcher` et les `invalidations` de **tous** les rapports, y
  compris ceux rejetés par le validateur ;
- les findings des équipes Red Team / cross-examination étaient émis sur
  les payloads sans indiquer si le rapport visé avait passé la validation,
  et aucune trace provider/modele/horodatage/retries n'existait côté
  évaluation hôte.

### 20.2 Correctifs Python (déployables dans les builds existants)

- `synthesize()` ne nourrit `bull_case`, `bear_case` et `invalidations` que
  des rapports parsés **et** validés (`ok`).
- Les invalidations sont dédupliquées sur texte normalisé et regroupées
  dans `invalidations_grouped` : `{text, agents, scenarios}` — les
  scénarios sont ceux déclarés par l'agent auteur, jamais inventés.
  La liste plate `invalidations` (dédupliquée) est conservée.
- Chaque finding Red Team est annoté avec `agent_status`,
  `agent_validation_ok` et `agent_validation_errors` de l'agent visé : un
  finding sur un rapport rejeté reste visible mais traçable.
- Nouveau champ `agent_trace` (un enregistrement par rôle) :
  `agent_id, status (success|validation_failed|parse_error|llm_error|not_run),
  validation_ok/errors, has_payload, findings_count, evidence_refs,
  confidence, attempts, retry_count, provider, model, started_at,
  completed_at, response_chars, error`.
  Alias explicites ajoutés : `failed_validation_agents` (même liste que
  l'ancien `unsupported_agents`, conservé), `supported_agents`,
  `agents_not_run`.
- `cmd_research_evaluate` accepte l'enveloppe
  `{response, provider, model, started_at, completed_at, retry_count, error}`
  en plus des formes historiques (texte brut, `{payload}`, objet nu) ; la
  forme `{"error": ...}` seule devient un statut `llm_error` explicite au
  lieu d'un faux échec de validation structurelle. `agent_trace` est aussi
  exposé au niveau racine du résultat d'évaluation.

### 20.3 Correctif C++ (prochain build)

`AiResearchScreen` envoie désormais chaque réponse d'agent dans l'enveloppe
ci-dessus (provider/modèle actifs au dispatch, horodatages UTC, nombre de
retries réellement utilisés), au lieu du texte brut ou d'un objet
`{error}` nu. Le Python reste compatible avec les anciennes formes, donc
les builds déjà installés bénéficient de la trace sans provider/modèle
jusqu'au rebuild.

### 20.4 Tests

- `test_synthesizer_ignores_failed_validation_reports`
- `test_synthesizer_deduplicates_and_groups_invalidations`
- `test_synthesizer_annotates_red_team_findings_with_validation_state`
- `test_synthesizer_trace_marks_missing_agents_not_run`
- `test_evaluate_envelope_and_llm_error_trace`

Suite complète : **208 tests Python verts**. Aucune modification du moteur
SMC, du MTF ni du Validator ; `ai_conclusion` reste déterministe et ne peut
jamais contredire `engine_verdict`.

## 21. P3.12 - Contrat d'identité et diagnostic des rapports

### 21.1 Vérification du code réellement exécuté (P0)

Le résultat collé par l'utilisateur ne contenait ni `agent_trace`, ni
`invalidations_grouped`, ni `failed_validation_agents`, et alimentait encore
`bull_case` avec un rapport rejeté : c'est le comportement d'avant
`47a2ca0`. Vérification par hash MD5 : `agent_engine.py`, `research_team.py`
et `analyst.py` des dossiers `ci-47620782623` et `ci-47663281536` sont
**identiques** au repo et contiennent `_agent_trace` / `invalidations_grouped`.
Le JSON affiché provenait donc d'un run ou d'une session antérieurs à la
synchronisation, pas du code déployé. Pour rendre cette vérification
immédiate à l'avenir, `ENGINE_VERSION` est maintenant émis dans le plan
(`research-plan`) et dans la décision (`engine_version`), en plus de
`agent_trace` par rôle.

### 21.2 Contrat d'identité (P1)

- `agent_prompt()` inlinait le schéma générique (`"agent": "<one of the
  roles>"`) sans jamais donner l'identifiant exact, alors que le Validator
  exige une égalité stricte. Chaque prompt contient désormais :
  `YOUR EXACT AGENT ID IS: <id>`, l'obligation de champ `agent` exact, et un
  schéma individualisé (`agent_schema()`) avec `agent` et `role` remplis.
- `validate_report()` affiche la valeur reçue :
  `agent must be '<id>', received 'Bear Researcher'` ou `received <missing>`.
  Aucune normalisation n'est appliquée : la correspondance reste stricte.

### 21.3 Diagnostic des réponses (P1)

`research-evaluate` renvoie pour chaque agent `{status, ok, errors}` avec
`status ∈ success | validation_failed | parse_error | llm_error`, plus
`raw_excerpt` (1000 caractères) pour une réponse non parsable et `error`
pour un échec LLM. `reports` reste compatible (mêmes clés `ok`/`errors`).
Cela permet de diagnostiquer Red Team ou tout autre agent sans deviner.

### 21.4 Tests

- `test_every_prompt_states_its_exact_identity` (les dix agents)
- `test_agent_identity_error_shows_received_value` (valeur reçue, champ absent)
- `test_evaluate_reports_expose_diagnostics` (parse_error + raw_excerpt,
  validation_failed + valeur reçue, success)
- `test_engine_version_is_reported_by_plan_and_decision`

Suite complète : **211 tests Python verts**. Toujours aucune modification du
moteur SMC/MTF/Validator. Les 211 tests prouvent les contrats couverts, pas
que les dix modèles produisent des rapports conformes en conditions réelles :
cela reste à démontrer par un run complet avec un provider LLM réel.

## 22. P3.13 - Cross-Agent Intelligence & Scenario Integrity

### 22.1 Métadonnées LLM (P0)

Les champs `provider/model/started_at/completed_at/response_chars/retry_count`
étaient nuls parce que l'exe installé est antérieur à l'enveloppe C++ (le
Python déployé, lui, sait déjà la lire). Rien n'est rempli artificiellement :
`agent_trace` expose désormais `meta_available` (false = l'hôte n'a rien
envoyé), et les champs restent null. Le prochain build Windows les renseignera.

### 22.2 Red Team réellement inter-agents (P1)

Le plan statique était généré avant toute réponse : Red Team ne voyait donc
jamais les autres rapports. Ajouts :

- `plan_research(..., prior=...)` et CLI
  `research-plan --agent <id> --prior <json>` ;
- `agent_prompt()` compacte les enveloppes hôte (`{response, ...}`) et les
  entrées bibliothèque (`{payload, ...}`) en substance seulement, sous le
  titre `PRIOR AGENT REPORTS (claims from other agents - audit them...)` ;
- `AiResearchScreen` re-planifie les agents des rounds debate/closing/
  synthesis (lus dans `team_config.rounds`) avec les réponses déjà obtenues ;
  l'enveloppe brute n'est jamais transmise. En cas d'échec de re-planification,
  le prompt statique est utilisé et l'état est affiché (pas de dégradation
  silencieuse).

### 22.3 Invalidations structurées et dédupliquées (P1/P2)

- Contrat : `invalidations` accepte une chaîne ou un objet
  `{scenario, event, level, timeframe}`. Le validateur exige `scenario` et
  (`event` ou `level`) pour un objet, et refuse les sentinelles
  (`NOT_APPLICABLE`, `N/A`, `none`, …).
- Taxonomie proposée aux agents : `bearish_continuation`,
  `bearish_invalidation`, `bullish_reversal`, `bullish_correction`,
  `execution_timing`.
- Regroupement : identité canonique `direction:niveaux` (ex.
  `above:69884.22`), ce qui fusionne les paraphrases
  « Break above… », « Close above… », « Breach above… ». Les textes sans
  niveau restent séparés (fusion = deviner).
- Attribution de scénario : scénario explicite de l'objet, sinon l'unique
  scénario déclaré par l'agent, sinon `unspecified` - jamais les deux à la
  fois. `unspecified` disparaît d'un groupe dès qu'un scénario réel existe.
- Chaque groupe porte `agents`, `scenarios`, `events`, `levels`,
  `timeframes`, `variants`.
- `NOT_APPLICABLE` est aussi filtré à la construction de `invalidations`.

### 22.4 Restitution Bull/Bear (P2)

`case_framing {htf_bias, bull_case_kind, bear_case_kind, note}` distingue
`correction`, `reversal`, `continuation`, `unclassified`, dérivé du texte
des agents et déclaré comme tel. `bull_case`/`bear_case` restent les listes
brutes validées.

### 22.5 Historique exploitable

- `workspace start` enregistre `--as-of` et `--context-hash` (l'écran les
  transmet depuis le Market Context).
- `workspace list --status <statut>` filtre l'historique (`--status` n'a
  plus de valeur par défaut ; `save` applique `completed` si absent).
- En cas d'échec, la session est marquée `failed` **avec un résultat
  partiel** `{stage, error, agent, agent_index, answers}` : l'historique de
  l'écran permet de rouvrir ce qui s'est réellement passé.

### 22.6 Tests

- `test_invalidation_contract_accepts_objects_and_rejects_sentinels`
- `test_synthesizer_filters_sentinels_and_merges_paraphrases`
- `test_plan_with_prior_feeds_other_reports_to_red_team`
- `test_case_framing_distinguishes_correction_and_continuation`
- `test_trace_reports_meta_availability`
- `test_workspace_history_filters_and_context_hash`
- `test_research_plan_cli_with_prior`

Suite complète : **218 tests Python verts**. Aucun run CI lancé. Le C++ de
re-planification et d'enveloppe n'entre dans l'exe qu'au prochain build
Windows ; les scripts Python sont déployables immédiatement.

## 23. P3.13.1 - Correctif ciblé après le premier run réel

### 23.1 Version

`ENGINE_VERSION = fincept-agent-engine/3.13` : un résultat se distingue
désormais de la révision précédente sans ambiguïté.

### 23.2 Niveaux de prix

- Les jetons de timeframe (`H4`, `H1`, `M15`, `M5`, `M1`, `D1`, `W1`) sont
  retirés avant l'extraction numérique : `H4 closes below 120990.49` donne
  le niveau `120990.49`, plus jamais `4`.
- Pour une invalidation structurée, `level` est la source du prix ; le texte
  `event` ne sert plus qu'à décrire la condition et à déterminer la
  direction (`above`/`below`).

### 23.3 Trois collections distinctes

`invalidations`, `execution_blockers` et `activation_conditions` sont
désormais des champs séparés du contrat, du rapport de décision et du
groupement (`*_grouped`). Une entrée peut aussi être routée par son `kind`
(`invalidation|execution_blocker|activation_condition`). Les blockers sans
scénario explicite prennent `execution_timing`. Les anciennes chaînes restent
dans `invalidations` : rien n'est reclassé par devinette.

### 23.4 Quant Analyst

Le prompt impose : si `history_stats` est indisponible ou vide, alors
`insufficient_evidence=true`, aucune statistique citée (pas de win rate,
profit factor, probabilité ni pourcentage), et seules les observations réellement
accessibles sont rapportées. Le validateur le vérifiait déjà ; le contrat le
dit maintenant.

### 23.5 case_kind déclaré

`case_kind ∈ correction|reversal|continuation|unclassified` fait partie du
schéma. Il est obligatoire pour `bull_researcher` et `bear_researcher`. Le
moteur ne le devine plus à partir de mots : `case_framing` recopie la
déclaration (ou `unavailable` si le rapport n'a pas été validé).

### 23.6 Provenance des rapports antérieurs

Quand l'écran re-planifie un agent avec les réponses précédentes, l'enveloppe
porte `prior_agents_received`, `prior_reports_count` et `replanning_status`
(`pending|success|fallback|empty_plan`), reprises dans `agent_trace`.
`meta_available=false` reste la marque honnête d'un hôte qui n'envoie pas
provider/modèle/horodatages.

### 23.7 Tests

Sept nouveaux tests (identité des niveaux, niveau structuré, séparation des
trois collections, prompt Quant, case_kind obligatoire, provenance prior,
case_framing déclaré). Suite complète : **224 tests Python verts**. Aucun
changement SMC/MTF/Validator.

## 24. P3.13.2 - Fiabilité du transport et cohérence des preuves

### 24.1 Contenu canonique (C++)

`AiResearchScreen` transmet désormais `LlmResponse::content` (contenu final
du fournisseur) et non plus uniquement `reply_buffer_` (fragments de
streaming, collectés en asynchrone). Le buffer ne sert que de repli si
`content` est vide ; `content_chars` et `buffer_chars` sont enregistrés dans
l'enveloppe pour comparer les deux. Une réponse vide est distinguée d'un JSON
mal formé (`empty answer`).

### 24.2 Reprise ciblée sur JSON invalide

Quand une réponse a bien été reçue mais ne contient aucun objet JSON
parsable, un seul retry ciblé est effectué (`kParseRetries=1`), en plus des
retries sur erreur de requête (`kAgentRetries=2`). Le compteur reste
`agent_retries_`, donc la trace indique le nombre réel de tentatives.

### 24.3 Cohérence Red Team / agent_trace

Chaque finding du cross-examinateur porte maintenant les faits mesurés sur
le même payload : `observed_confidence`, `evidence_count` et
`payload_hash`. `agent_trace` expose `confidence`, `payload_hash` et les
mêmes valeurs : un finding ne peut plus contredire la trace sans que le hash
le révèle. Un test vérifie l'égalité stricte.

### 24.4 Identité des conditions

- Seuls les nombres plausibles comme prix sont extraits des chaînes
  (`69884.22`, `1.0854`) : un entier nu (`Jump 10 Index`) ou un score court
  (`0.6`, `0.4`) n'est plus un niveau.
- Pour les chaînes, la clé textuelle conserve le texte intégral, timeframes
  comprises.
- Les timeframes sont extraites du texte et stockées dans `timeframes`
  (`M5`, `M1`…) même sans objet structuré.
- Pour un objet structuré, `level` reste la seule source du prix.

### 24.5 Collections étendues

`kind` accepte désormais `structural_guard`, `research_requirement`,
`sizing_prerequisite` et `not_applicable`, exposés dans
`other_conditions_grouped`. Une entrée qui se déclare `NOT_APPLICABLE`,
`informational only` ou `non-contributory` est automatiquement re-routée :
elle ne peut jamais devenir un execution blocker ou une activation
condition.

### 24.6 Rapports antérieurs : utilisables vs inutilisables

L'écran classe les réponses antérieures au niveau du transport :
`prior_parseable_agents` (JSON parsable, sans erreur) et
`prior_unusable_agents` (vide ou JSON invalide). Les inutilisables sont
transmis au re-planner comme diagnostic de disponibilité
(`status: unusable answer`, `transport_status`, `response_chars`), jamais
comme conclusion analytique. Ces listes remontent dans `agent_trace`. La
validation complète du Validator, elle, n'a lieu qu'à l'évaluation finale :
ces noms décrivent le transport, pas une approbation d'analyse.

### 24.7 attempts et meta_available

`attempts` est envoyé par l'hôte (`retry_count + 1`) et dérivé du
`retry_count` s'il manque. `meta_available` n'est vrai que si de vraies
métadonnées (`provider`, `model`, `started_at` ou `completed_at`) sont
présentes, plus la simple existence d'un objet `execution`.

### 24.8 Tests

Six nouveaux tests (cohérence des findings, compaction des réponses
inutilisables, identité instrument/score + timeframes, NOT_APPLICABLE
re-routé, attempts/meta_available). Suite complète : **229 tests Python
verts**. Aucun changement SMC/MTF/Validator.

## 25. P3.13.3 - Transparence de la délibération et diagnostic des échecs

### 25.1 Statut de délibération (P0)

`decision.debate_status` vaut :

- `complete_debate` : Bull, Bear et Red Team ont tous un rapport validé ;
- `partial_debate` : au moins un de ces trois manque ;
- `insufficient_context` : aucun verdict MTF exploitable dans le contexte.

Une réponse valide du Synthesizer ne suffit donc plus à faire croire à une
confrontation complète.

### 25.2 Réponses vides et métadonnées (P0)

`LlmResponse` expose `provider`, `model`, `prompt_tokens`, `completion_tokens`,
`total_tokens`, mais **pas** `finish_reason` ni `provider_request_id` : ces
champs ne sont pas inventés. L'enveloppe enregistre maintenant le provider et
le modèle qui ont réellement répondu (pas seulement ceux configurés au
dispatch), les tokens, `content_chars`, `buffer_chars` et `response_empty`.
Une réponse vide est distinguée d'un JSON mal formé (`empty answer`).

### 25.3 Diagnostics de parsing (P1)

`parse_agent_json()` renvoie la position exacte de l'erreur :
`<message> at line L column C (char N)`, y compris après extraction de
l'objet entre accolades. Avec `raw_excerpt`, un JSON coupé ou mal échappé
est maintenant localisable sans deviner.

### 25.4 Réparation ciblée Quant (P1)

Quand `research-evaluate` signale un `validation_failed` dû à une statistique
citée sans `history_stats`, l'écran effectue **une seule** passe de
réparation avec l'instruction explicite (retirer la statistique,
`insufficient_evidence=true`), puis ré-évalue. Aucun retry aveugle n'est
ajouté : la réponse réparée repasse par le Validator, qui reste strict.
Un agent n'est réparé qu'une fois par run.

### 25.5 Macro / news et indices synthétiques (P1)

Pour un instrument `synthetic`, une condition d'exécution provenant de
`macro_analyst` ou `news_analyst` est re-routée vers `not_applicable` :
l'absence de macro ou d'actualité ne peut pas bloquer une configuration
technique. La règle dépend de la catégorie et du rôle, pas du vocabulaire.
Les groupes re-routés portent `routing_reasons`.

### 25.6 Conditions structurées (P1)

Le contrat accepte `logic` (`all|any`) et `sequence` (entier) par condition.
Le validateur les contrôle ; les groupes exposent `logic` (ou
`unspecified`) et la séquence minimale. Une liste plate n'est donc plus
implicitement une conjonction.

### 25.7 Provenance des preuves (P2)

Un rapport qui cite `journal:<agent>` alors que cet agent n'a pas de rapport
validé dans le run reçoit un finding `provenance_ambiguous` : une donnée
historique ne peut pas être présentée comme la contribution courante de
l'agent.

### 25.8 Budgets de retry indépendants (P2)

`agent_retries_` (erreur de requête) et `agent_parse_retries_` (réponse reçue
non JSON) sont séparés. La colonne d'essais et l'enveloppe somment les deux,
sans qu'un type d'échec consomme le budget de l'autre.

### 25.9 Tests et limites

Six nouveaux tests (debate_status, position d'erreur, reroutage synthétique,
logic/sequence, validation, provenance). Suite complète : **235 tests Python
verts**. Les échecs de Bear/Risk/Red Team restent à confirmer sur un vrai run
avec un provider : le code fournit maintenant le diagnostic exact
(`raw_excerpt`, position, tokens, réponse vide) mais ne peut pas garantir que
le modèle produira un JSON valide.

## 26. P3.13.4 - Audit et correction du budget de tokens

### 26.1 Audit du HEAD

Branche `main`, HEAD `bb9629e` (P3.13.3), arbre de travail propre avant ce
chantier. Aucune note de projet plus récente que ces commits.

### 26.2 Constats de l'audit (avant modification)

Chemin réel : réglage utilisateur → `LlmService::max_tokens_` →
`resolved_max_tokens()` → `apply_openai_token_limit()` → corps HTTP
OpenAI-compatible → réponse SSE → `LlmResponse` → enveloppe C++ →
`analyst.py` → `agent_trace`.

1. **Contradiction réelle entre global et profil.** La base live contenait
   `llm_global_settings.max_tokens = 9999` mais le profil par défaut
   `Openrouter` `max_tokens = 4096`. `LlmService::snapshot_for()` applique
   `s.max_tokens = prof.max_tokens` dès que la valeur du profil est > 0 :
   le 4096 du profil écrasait donc silencieusement le 9999 global.
2. `resolved_max_tokens()` clampe la valeur utilisateur au plafond du
   catalogue modèle (OpenRouter : 16384), sinon utilise ce plafond, sinon
   8192. Pour OpenRouter, 9999 passe donc intact.
3. `apply_openai_token_limit()` est l'unique endroit qui pose le champ du
   corps. OpenRouter, route OpenAI-compatible mais non OpenAI/xAI/AIHubMix,
   reçoit bien `max_tokens` (et non `max_completion_tokens`).
4. Autres 4096 résiduels : valeur initiale du membre dans `LlmService.h`,
   défauts `LlmConfigRepository` / `LlmProfileRepository`, schéma de
   migration `v010`, valeurs par défaut de l'UI de profil, et surtout
   `finagent_core/main.py` qui forçait `max_tokens = 4096` quand l'hôte
   envoyait 0 ou rien.
5. **Usage de streaming non demandé sur OpenRouter** :
   `stream_options.include_usage` n'était envoyé que quand le corps contenait
   `max_completion_tokens`, donc jamais sur OpenRouter.
6. `LlmResponse` ne conservait ni `finish_reason`, ni `reasoning_tokens`, ni
   `request_id`, et le `finish_reason` du flux n'était qu'un booléen interne
   (`saw_finish`). Un arrêt sur `length` était indiscernable d'une fin normale.

### 26.3 Corrections

- `LlmResponse` gagne `requested_max_output_tokens`, `reasoning_tokens`
  (-1 = non communiqué), `visible_output_tokens` (-1 = non calculable),
  `finish_reason` et `request_id`.
- `do_streaming_request()` lit le plafond **réellement présent dans le corps
  construit**, conserve le dernier `finish_reason`, et récupère l'en-tête
  `x-request-id` / `request-id` / `x-openrouter-request-id` quand il existe.
- `parse_usage()` lit `completion_tokens_details.reasoning_tokens` (ou
  `reasoning_tokens`) et calcule la sortie visible. Rien n'est fabriqué si le
  provider ne les envoie pas.
- `stream_options.include_usage` est activé pour OpenRouter.
- Un `LOG_DEBUG` « Output cap: provider=… field=… value=… » prouve la valeur
  posée dans le corps (jamais le prompt).
- `chat_streaming()` accepte un plafond explicite par requête
  (`max_output_tokens`), toujours clampé par `resolved_max_tokens()`.
  `AiResearchScreen` passe explicitement le réglage Max Tokens de
  l'utilisateur : le 4096 d'un profil ne peut plus l'écraser pour la recherche
  IA. Une politique par rôle est lisible dans
  `FINCEPT_AI_RESEARCH_TOKEN_POLICY` (JSON `{agent: tokens}`), point unique
  `output_budget_for()`.
- `finagent_core/main.py` n'invente plus 4096 : une valeur absente ou ≤ 0 est
  omise pour laisser le défaut du modèle s'appliquer.
- L'enveloppe et `agent_trace` transmettent les nouvelles métadonnées, et
  `generation_status` classe : `complete`, `truncated`, `reasoning_only`,
  `empty_response`, `malformed_json`, `provider_error`, `validation_failed`,
  `not_run`.

### 26.4 Tests et validation

- Nouveaux tests : classification des échecs de génération, conservation des
  métadonnées, enveloppe CLI.
- Suite complète : **237 tests Python verts**.
- C++ : compilation Windows x64 par la CI sur ce commit (voir le run cité
  dans le compte rendu).
- **Non validé avec données réelles** : aucun appel LLM n'a été exécuté
  depuis cet environnement. La preuve du corps HTTP repose sur le code
  unique qui pose le champ, le log DEBUG et `requested_max_output_tokens`
  restitué dans la trace d'un run réel. Il faut relancer l'application avec
  Max Tokens = 9999 et vérifier `requested_max_output_tokens = 9999`,
  `finish_reason`, les tokens et `request_id`.
- Limites : `finish_reason` et `request_id` ne sont conservés que si le
  provider les expose ; Anthropic ne sépare pas les tokens de raisonnement ;
  le profil stocké garde 4096 mais il est contourné pour AI Research
  uniquement (les autres écrans conservent leur profil).

## 27. P3.13.5 - Fiabilisation finale de l'Agent Engine

### 27.1 Applicabilité Macro/News avant appel (P3.13.5.1)

Sur un instrument `synthetic`, `AiResearchScreen` n'appelle plus les modèles
pour `macro_analyst` et `news_analyst`. Le rôle est enregistré avec un
payload déterministe marqué `host_generated`, un statut `not_applicable` et
une raison explicite. Ce payload est valide au sens du Validator
(`insufficient_evidence=true`, note NOT_APPLICABLE, aucun chiffre) mais il
n'est jamais présenté comme une réponse du modèle : provider/modèle restent
vides, `meta_available=false`. La trace le classe `not_applicable` (ni erreur,
ni `not_run`), et `failed_validation_agents` ne le contient pas. Deux appels
LLM sont ainsi économisés par run synthétique.

### 27.2 Provenance des références SMC (P3.13.5.2)

Le Red Team déterministe vérifie chaque niveau « prix » cité à côté d'un mot SMC
(OB, FVG, BOS, CHoCH, zone, protected, liquidité, support, résistance) contre
les nombres du snapshot partagé. Un niveau introuvable produit un finding
`unverified_reference` marqué `advisory: true` avec la valeur citée. Il ne
devient jamais un blocker dur : le Validator et le verdict moteur sont
inchangés. Objectif : exposer pourquoi un agent cite un niveau que la
synthèse ne peut pas authentifier, sans assouplir la validation.

### 27.3 request_id (P3.13.5.3)

La capture ne dépend plus seulement des en-têtes HTTP : l'identifiant de
génération présent dans les chunks SSE (`id`, ex. `gen-…`) est conservé en
repli, ainsi que `id`/`responseId` du corps JSON pour les appels non
streaming. Il traverse ensuite l'enveloppe, `_META_KEYS`, `agent_trace` et la
session persistée. Si le provider n'en expose aucun, le champ reste absent.

### 27.4 Contrats, débat et rapports antérieurs (P3.13.5.4)

Vérifiés par les tests existants : identité exacte des dix prompts, schéma
individualisé, `case_kind` déclaré, `debate_status`
(`complete_debate|partial_debate|insufficient_context`), prior transmis aux
rounds ultérieurs avec provenance, et classification
`success|validation_failed|parse_error|llm_error|not_run|not_applicable`.

### 27.5 Persistance et restauration (P3.13.5.5)

Le test de chaîne complète vérifie désormais l'identifiant de session, la
sauvegarde SQLite, puis la réouverture via `workspace get` : `engine_version`,
`debate_status`, les dix `agent_trace` et leur `generation_status` sont
restitués après le round-trip.

### 27.6 Tests et limites

Deux nouveaux tests plus un test étendu. Suite complète : **239 tests Python
verts**. Aucun changement SMC/MTF/Validator.
Reste P3.13.6 : refaire le run intégré avec exactement
`deepseek/deepseek-v4.1-flash-1017:floor`. Le run du 9 décembre a validé
l'orchestration et le budget avec un autre modèle OpenRouter, pas ce modèle.
Le saut Macro/News, la capture `request_id` et la provenance advisory sont
côté C++ pour partie : ils nécessitent le rebuild en cours.

### 16.2 Architecture AgentService / LlmService - décision documentée

L'écran appelle `LlmService::chat_streaming` agent par agent au lieu de passer
par `AgentService::run_team`.

Pourquoi c'est conservé :

1. `AgentService`/`finagent_core` possède sa propre boucle d'outils et son
   schéma d'équipe, alors que nos agents ont des contrats JSON, des données
   autorisées par rôle, une validation et un Red Team déterministes.
2. L'appel direct réutilise **exactement le même** `LlmService`, `ModelRouter`
   et `ProviderCatalog` : ce n'est pas un second système de providers ou de
   clés.
3. La boucle de l'écran est du transport (prompt -> réponse -> prompt suivant),
   sans aucun calcul SMC, risque ou performance.
4. `ToolPolicy::None` est délibéré : recherche en lecture seule, sans outils
   d'exécution.

Compromis assumés : pas de bibliothèque de runs durables ni de scheduler
d'`AgentService` ; annulation via `LlmService::cancel_active_request` et le
drapeau `cancel_requested` du workspace.

Migration possible plus tard sans refonte : brancher le même couple
`research-plan` / `research-evaluate` sur un exécuteur `AgentService`, les
moteurs Python et les contrats restant identiques.

### 16.3 Instrument et catégorie

`market_context.resolve_category()` :

- `auto` (défaut du CLI et de l'écran) déduit la catégorie du nom
  (`Volatility 75 Index` -> synthetic, `EURUSD` -> fx, `XAUUSD` -> commodity,
  `US30` -> index, `BTCUSD` -> crypto) ;
- un choix explicite incohérent est **conservé mais signalé**
  (`instrument.category_mismatch = true` et un avertissement dans
  `data_quality`), et l'écran refuse de lancer la recherche dans ce cas ;
- changer d'instrument remet la catégorie sur `auto`.

### 16.4 Retry LLM

- Python : `ResearchConfig.max_retries` (1 par défaut). Une exception du
  fournisseur est retentée en respectant le budget d'appels ; le rapport garde
  `attempts`, et un échec définitif n'empêche pas les autres agents.
- C++ : l'écran retente deux fois un agent en échec avant de poursuivre, sauf
  annulation. L'annulation interrompt aussi la temporisation de retry.

Tests : `test_llm_failure_is_retried_once`,
`test_exhausted_retry_keeps_the_error_and_the_other_reports`.

### 16.5 Scénario de démonstration (premier run LLM réel)

À exécuter dans le terminal, avec MT5 connecté et un provider configuré :

1. Ouvrir MetaTrader 5, se connecter au compte voulu, le laisser ouvert.
2. Lancer Fincept en administrateur, ouvrir `AI Research`.
3. Instrument `Volatility 75 Index`, catégorie `auto`, attendre les bougies
   H4/H1/M15/M5/M1.
4. `Run research` : contexte commun -> plan -> 10 agents -> évaluation.
5. Vérifier dans la table que chaque agent passe `done` (ou `retry` puis `done`),
   que les sessions sont corrélées et que le rapport final affiche
   `engine_verdict` inchangé et `ai_conclusion`.
6. Cliquer `Cancel` en cours de route : la session doit finir `cancelled`.
7. Rouvrir la recherche depuis l'historique.

Vérifié aujourd'hui par tests : contexte, plan, contrats, Red Team, décision,
sauvegarde, annulation, retry, historique. Non vérifié : les réponses réelles du
modèle, faute de provider LLM joignable dans cet environnement.

Suite complète : **198 tests** Python verts.
