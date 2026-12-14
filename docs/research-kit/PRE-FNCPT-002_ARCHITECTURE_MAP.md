# PRE-FNCPT-002 — Cartographie de l’architecture existante (lecture seule)

Aucune nouvelle architecture parallèle n’est proposée. Points d’ancrage
futurs du module d’exécution notés sans code d’ordre (D-6 inchangée).

| Composant | Emplacement (main `9bfe937`) | Rôle 002 |
|---|---|---|
| MT5 Provider (read-only) | `fincept-qt/scripts/custom/data_providers/mt5/mt5_provider.py` | Collecte exports ; offset mesuré (sonde bornée, jamais supposé) |
| Moteur SMC | `trading_engines/smc/smc.py` + `smc_lifecycle.py` (blobs complets ci-dessous) | Événements déterministes versionnés par blob |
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

## Empreintes Git complètes (HEAD `9bfe937`, avant brouillon `d070216`)

- `mt5_provider.py` : `753d17b4479bfe691a5ce65faeb94ca9f77129b2`
- `smc.py` : `146274928c5bc7f191dfd44bdf8d58669a942d52`
- `smc_lifecycle.py` : `5df6dccb980e108bbe5997f3ae3a651c14e7e058`
- `zone_select.py` : `00cc42d3d6fcc700f05913c9b11467b4d562a94f`
- `mtf.py` : `86c7bf8fba7a8da5970fe0c57ce2e4c18176971a`
- `validator.py` : `247fd3cb8b864d596783eb7c72376f2f462da5f7`
- `scanner.py` : `712edf07d495e3937a492ea545b85a743511e6fa`
- `risk.py` : `90c3f8249ff4abeb7a444aaa89c69ba98c050360`
