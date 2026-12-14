# PRE-FNCPT-002 — Cartographie de l’architecture existante (lecture seule)

Aucune nouvelle architecture parallèle n’est proposée. Points d’ancrage
futurs du module d’exécution notés sans code d’ordre (D-6 inchangée).

| Composant | Emplacement (main `9bfe937`) | Rôle 002 |
|---|---|---|
| MT5 Provider (read-only) | `fincept-qt/scripts/custom/data_providers/mt5/mt5_provider.py` | Collecte exports ; offset mesuré (sonde bornée, jamais supposé) |
| Moteur SMC | `trading_engines/smc/smc.py` + `smc_lifecycle.py` (blobs 1462749/5df6dcc) | Événements déterministes versionnés par blob |
| Sélection de zones | `zone_select.py` (clé composite direction+origine) | Mode strict opt-in ; legacy par défaut |
| MTF | `mtf.py` | Contexte H4→M1 ; consomme encore les listes legacy (divergence documentée) |
| Validator | `validator.py` (zone_mode legacy/strict) | Cohérence de règle uniquement, jamais un signal |
| Scanner | `scanner.py` (ob_mode) | Détection ; disclaimer NO_EDGE porté |
| DataHub | C++ (`fincept-qt/src`) | Transport des topics ; aucun calcul SMC en C++ |
| Monitor | `src/monitor/*`, `screens/monitor/*` | Surveillance/qualifications ; rendu NO_EDGE câblé en source, non vérifié visuellement |
| Agent Engine | `ai_agents/agent_engine.py`, rôles inchangés | Supervision/explication/veto possible ; jamais d’augmentation de taille ni de contournement |
| LlmService / profils | C++ `src/services/llm/*`, `AgentService` | Provider configuré dans Fincept (profil global hérité) |
| Risque | `trading_engines/risk/risk.py` | Non exécutant, fail-closed typé ; contrat 1 % app vs 0,25 % étude documenté |
| Harnais recherche | `scripts/custom/tools/*` | Garde multi-worktree, jeton lié à usage unique, provenance recomputée, journal machine |

Ancrages futurs (spécification seulement, aucun code) : Risk Manager
déterministe entre Validator/Agent Engine et un hypothétique Order
Manager ; réconciliation broker via les lectures provider existantes.
