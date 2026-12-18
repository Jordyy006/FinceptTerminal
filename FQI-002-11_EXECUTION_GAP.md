# FQI-002-11 - Écart vers un trading autonome (document seulement)

Statut : **analyse, aucun code nouveau.** Référence : brouillon
`D-6a_DEMO_AUTHORIZATION_DRAFT.md` (non signé). Tant que D-6a n'est pas
signé, seul le script manuel gardé (PR fix/demo-guards) est autorisé,
dans ses bornes.

## 1. Chaîne cible et état actuel

| Maillon | Existe aujourd'hui (chemins) | Manque |
|---|---|---|
| Scanner (détection de signaux) | `trading_engines/smc/scanner.py` (modes zone), `mt5_scanner.py` via SMC Lab onglet Scanner | Aucun branchement vers l'exécution ; filtre de session/régime non unifié |
| Validator | `trading_engines/smc/validator.py` (statuts VALID/CAUTION/REJECT), service Monitor | Pas de veto formalisé vers un gestionnaire d'ordres (le Monitor produit des qualifications, aucun consommateur d'exécution) |
| Agent Engine (veto seulement) | Monitor Qualification Service (états BLOCKED/NOT_RUN visibles en UI) | Aucun rôle de veto branché ; à définir : jamais initiateur d'ordre, veto motivé journalisé |
| Gestionnaire de risque | `tools/risk_sizing.py` (capital alloué pur) + gardes de `demo_executor.py` | Registre PnL persistant scopé système au-delà du jour (drawdown capital alloué, arrêt X %), corrélation d'exposition entre symboles |
| Gestionnaire d'ordres | `tools/demo_executor.py` (manuel, un ordre, journal, idempotence) | File d'intentions, machine d'états persistante, annulation/modification, ordres en attente (SL/TP natifs uniquement aujourd'hui) |
| Adaptateur MT5 | `mt5_provider.py` (lecture), `Mt5Producer` C++ (DataHub), `mt5_collector_adapter.py` (lecture) | Adaptateur d'écriture borné au seul `demo_executor` ; pas d'abstraction testable au-delà (faux MT5 de test seulement) |
| Réconciliation | Journal local `demo_orders.jsonl` (hors dépôt) + `history_deals_get` scopé magic | Réconciliation périodique positions/magic vs journal (détection d'écart = arrêt), rapprochement serveur |
| Arrêt d'urgence | Kill switch fichier/env dans l'exécuteur | Coupure globale (tous scripts), procédure de reprise après déclenchement |

## 2. Ordre de construction proposé et critères d'acceptation

1. **Registre PnL du système** (capital alloué) : critères - exactitude
   face à un faux MT5 sur deals simulés (partiels inclus), arrêt à X %
   de perte journalière et drawdown capital alloué testés.
2. **Gestionnaire d'ordres persistant** : machine d'états (§3) testée
   sur faux MT5 pour chaque transition et chaque panne (timeout inclus :
   jamais de renvoi aveugle, vérification par magic+intent à reprendre).
3. **Réconciliation** : écart journal/positions > 0 => arrêt automatique
   des envois ; test sur faux MT5 avec position fantôme.
4. **Veto Validator/Agent** : interfaces lecture-seule vers l'OM ;
   acceptation = un veto simulé bloque un envoi par ailleurs valide.
5. **Adaptateur MT5 d'écriture** : extraire l'envoi de l'exécuteur manuel
   vers l'OM uniquement après 1-4 verts ; compte démo uniquement tant
   que D-6a est le régime en vigueur.

## 3. Machine d'états d'un ordre

`intention → validée → envoyée → confirmée | partielle | rejetée |
expirée → fermée`.

- Transitions autorisées : intention→validée (garde-fous verts),
  validée→envoyée (un seul envoi, journalisé avant), envoyée→confirmée
  (10009), envoyée→partielle (10010 : position partielle à gérer,
  jamais de renvoi), envoyée→rejetée (10004/10006/10016/10017/10018/
  10019/10030 : motif journalisé, retour intention pour nouvelle
  décision humaine), envoyée→expirée (timeout sans réponse : vérifier
  positions/ordres par magic+intent avant toute décision).
- Redémarrage entre les états : l'état vient du journal + de
  l'interrogation du serveur (magic), jamais de la mémoire du processus.
- Double exécution : impossible par construction (intent-id unique
  vérifié avant envoi ; un seul envoi par intention dans le code).

## 4. Capital alloué

- Référence unique : `capital_alloue` (paramètre), effectif =
  min(alloué, équité). Toutes les limites (risque/trade, perte
  journalière, drawdown, kill) se calculent sur l'alloué.
- Registre PnL : deals réels du système uniquement (magic), fermetures
  incluses (profit+commission+swap des deals OUT).
- Équité < alloué : l'effectif suit l'équité (les limites se resserrent
  automatiquement) ; équité ≤ 0 ou alloué ≤ 0 = refus total.
- Arrêt capital : perte cumulée ≥ X % de l'alloué (X = décision n°2/3,
  proposé 10 %) => envois refusés jusqu'à décision écrite.

## 5. Portes G4–G7 et levée de D-6

- **G4 - Validation** : lecture unique sur tranche vierge → statut
  `VALIDATED` selon les critères gelés (borne > 0 au α/essai, hasard
  dépassé, drawdown, N effectif, stabilité, coûts dégradés, audit de
  fuite). Aucune construction d'automatique avant G4.
- **G5 - Démo supervisée** : chaîne complète (§1-2) tournant sur compte
  démo avec exécution logicielle bornée (D-6a étendue ou nouvelle
  autorisation), reconciliation propre sur N trades.
- **G6 - Réel taille minimale** : levée de D-6 par autorisation écrite
  distincte, capital alloué minimal, revue des conditions du courtier
  (§6) signée.
- **G7 - Autonomie** : seulement après G6 stable ; veto humain conservé
  un temps défini ; kill switch testé en conditions réelles simulées.

## 6. Conformité : à lire avant tout compte réel (sans conclure)

- Conditions Deriv sur les conseillers experts (EA) : autorisation,
  stratégies interdites éventuelles (arbitrage, latence), limites de
  fréquence de requêtes.
- Politique d'activité anormale / trading à haute fréquence.
- Conditions de l'offre démo vs réel (mêmes instruments ? spreads ?).
- Fiscalité et règles applicables à l'exécution automatisée pour un
  particulier (à confirmer par soi-même ou un conseil).
Aucun de ces points n'est tranché ici.
