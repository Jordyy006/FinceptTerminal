# PRE-FNCPT-002 — Protocole de recherche (BROUILLON, non gelé)

Statut : brouillon de conception du 2026-12-14. Aucun gel, aucune lecture
de données de validation, aucun backtest confirmatoire dans ce document.
PRE-FNCPT-001 reste historique et intact (`docs/protocol/`, tag
`pre-fncpt-001-v1`) ; son verdict `NO_EDGE` ne sera ni réévalué ni réutilisé
comme donnée.

## 1. Objet

Identifier, **séparément par univers**, des configurations de prix dont
l’espérance nette après coûts est statistiquement positive sur des données
**jamais lues** (collecte forward nouvelle). Deux études indépendantes :

- **Étude A — Indices synthétiques** (Volatility, Crash/Boom, Step, Jump…).
- **Étude B — Marchés réels** (FX, métaux, actions — sous-familles distinctes
  tant que leur regroupement n’est pas justifié).

Aucun résultat synthétique ne valide un marché réel, et inversement. Aucune
performance moyenne inter-univers ne sera fabriquée.

## 2. Mécanisme et hypothèses

Trois familles candidates par univers (détail dans
`PRE-FNCPT-002_HYPOTHESIS_REGISTER.md`) :

- **H1 — Structure MTF** : alignement HTF, CHoCH/BOS confirmé, pullback
  sur timeframe inférieur.
- **H2 — Liquidité** : sweep d’un pool, réintégration, déplacement,
  confirmation structurelle.
- **H3 — Zones** : OB/FVG avec cycle de vie (fraîcheur, invalidation),
  entrée sur réaction mesurable.

Chaque définition doit être observable et testable **dans son univers** :
les notions de liquidité des marchés réels ne sont pas transposées
mécaniquement aux indices synthétiques (générateurs à sauts/steps).

## 3. Données

- Collecte **forward nouvelle** via le provider MT5 read-only (aucune
  tranche PRE-FNCPT-001, aucun overlap avec les données déjà lues).
- Exports bruts + manifestes SHA-256 par fichier (schéma §4 de
  `PRE-FNCPT-002_DATA_INVENTORY.md`).
- Séparation temporelle fixée avant gel : calibration / embargo (≥ horizon
  de tenue) / validation, dates UTC explicites et horodatage serveur
  mesuré (contrat temporel du provider, jamais supposé).
- Bougies ouvertes exclues des signaux ; coûts par instrument depuis les
  specs du broker (spread médian en points × point = prix, glissement,
  swaps signés sur rollover), vérifiés par test unitaire d’unités.

## 4. Statistique (détail dans `PRE-FNCPT-002_MULTIPLICITY.md`)

- Tests primaires par univers déclarés avant gel ; multiplicité incluant
  les 2 tests primaires de PRE-FNCPT-001 (décision du 2026-12-13).
- IC bootstrap par blocs (bloc = horizon), borne inférieure au alpha
  corrigé (Bonferroni appliqué dans le code, pas seulement déclaré).
- Référence de bruit : entrées aléatoires même géométrie/coûts, RNG et
  graine consignés (§7 de PRE-FNCPT-001 comme référence de conception,
  valeurs PRE-FNCPT-002 à fixer avant gel).
- Statuts : `REJECTED` / `INSUFFICIENT_DATA` / `PROMISING` / `VALIDATED`.
  Aucun agent IA ne transforme `PROMISING` en `VALIDATED`.

## 5. Critères d’acceptation (à fixer avant gel)

Espérance nette positive ; borne inférieure > 0 après correction ;
supérieur à la référence aléatoire ; drawdown ≤ seuil préenregistré ;
trades ≥ seuil préenregistré ; stabilité temporelle et instrumentale ;
résistance à des coûts dégradés. Les seuils numériques sont des décisions
du décideur au gel, pas des valeurs par défaut héritées.

## 6. Gouvernance

- Journal §13 généré par la machine depuis le pin ; provenance recomputée
  par le runner avant consommation du jeton (commit + hashes + arbre
  propre) ; `--protocol` explicite obligatoire.
- Incidents : addendum daté hors gel + décision datée avant toute relance.
- D-6 inchangée : aucun chemin d’ordre avant autorisation écrite distincte.

## 7. Hors périmètre de ce protocole

Trading automatique, exécution MT5, optimisation de paramètres sur la
validation, réutilisation des données PRE-FNCPT-001, fusion des univers.
