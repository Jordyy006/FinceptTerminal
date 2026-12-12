# PRE-FNCPT-001 - Protocole de recherche Fincept (version finale)

> **Figé le 2026-12-12** sur instruction explicite du décideur (« Signe et fais le
> commit pour le figer »). Aucune donnée de validation n'a été lue. Le hash du
> présent document et de ses annexes est consigné dans
> `PRE-FNCPT-001_FREEZE_MANIFEST.json`, commité avec le protocole.
> Toute modification après ce gel est interdite (section 12).

## 1. Objet et statut
Établir si une règle de détection et d'entrée a une espérance positive après
coûts, hors-échantillon, sur les marchés Deriv. Statut : **figé**. Aucun résultat.
Aucune exécution d'ordre n'est autorisée.

## 2. Univers de marchés
- Liste Deriv capturée le 2026-12-12 : 25 instruments visibles, hash dans
  `SMC-LONG-HISTORY/manifest.json` (`catalog_visible_sha256`).
- Classement : 14 synthétiques (`Volatility`, `Crash/Boom`, `Step`, `Jump`),
  11 réels (`FX`, `XAUUSD`, `AAL.OQ`).
- **Watchlist retenue : 24 instruments.** `USDCHF` est exclu (1 jour
  d'historique M15). La liste peut être réduite mais plus élargie sans nouveau gel.

## 3. Hypothèse
- **Timeframe** : M15, bougies clôturées uniquement, sans filtre MTF.
  Variantes M5/M1 : exploratoires, non promouvables.
- **Détection** : CHoCH confirmé par `market_structure()` (commit épinglé) puis
  OB unique de même direction, connu (`known_at <= index`), non invalidé
  (`zone_lifecycle`, D-1/D-3), le plus récent (`created_index` max, doublons
  retirés via `order_blocks_unique`).
- **Entrée** : clôture de la première bougie M15 dont le range recouvre la zone,
  dans les ≤ 20 bougies après le CHoCH ; sens = direction du CHoCH ; une
  position à la fois par instrument ; signal annulé si la zone est invalidée
  avant contact.
- **Sortie** : stop = bord opposé + 0,25 × ATR14 (à l'entrée) ; cible = 2R ;
  sortie temporelle à la clôture de la 20e bougie.
- **Horizon** : 20 bougies M15 (5 h).
- **H0** : la règle n'a pas d'espérance positive après coûts.

## 4. Données et séparation temporelle
- Source : `SMC-LONG-HISTORY` (100 CSV, 25 instruments × 4 TF, cutoff
  `2026-12-12T09:45Z`, 0 bougie après cutoff, SHA-256 par fichier).
- Début commun : `2025-12-12T14:30Z` (limité par AAL.OQ).
- **Calibration** : `2025-12-12T14:30Z` → `2026-06-13T00:07:30Z`.
- **Embargo** : 10 h (40 bougies M15).
- **Validation** : `2026-06-13T10:07:30Z` → `2026-12-12T09:45Z` (181 jours).
- Fenêtre totale 364 jours (≥ 6 mois). Validation jamais ouverte.

## 5. Coûts
- Spread : médiane mesurée par instrument sur 12 mois M15 (1 à 1 224 points),
  tableau dans `PRE-FNCPT-001_F2B_RESULTS.md`.
- Point par instrument : `SMC-LONG-HISTORY/account_and_instrument_specs.json`.
- Commission : 0 (compte non Zero Spread ; type non exposé par l'API, inférence
  documentée). Swaps : valeurs du terminal par instrument, appliqués seulement si
  rollover franchi.
- **Glissement** : 1 × spread médian par côté.

## 6. Multiplicité
- **N = 2** tests primaires poolés : `synthetic`, `real`.
- **Bonferroni**, α famille 0,05 → **α = 0,025 par test**.
- Résultats par instrument : descriptifs, jamais promouvables.

## 7. Référence de bruit
5 000 simulations, `numpy.random.default_rng` (PCG64), graine **20261212**,
version consignée ; entrées aléatoires avec mêmes stop/cible/tenue/coûts.

## 8. Critères de décision (fixés à l'avance)
Sur la validation :
- **100 trades minimum par test primaire**, sinon rejet pour manque de puissance ;
- confiance 95 % famille, bootstrap par blocs (bloc = 20 trades, 10 000
  rééchantillonnages), borne inférieure de l'IC > 0 à α corrigé ;
- au-delà du 95e percentile du hasard ;
- drawdown ≤ 10 % du capital simulé.

## 9. Gestion du risque
Fichier `risk_params` saisi à chaque lancement, jamais persisté ; champs
`capital_alloue`, `perte_max_par_trade_pct`, `perte_max_journaliere_pct`,
`drawdown_max_pct`, `nombre_max_positions`, `levier_max`. Pour cette étude :
risque 0,25 % par trade, drawdown max 10 %, capital simulé arbitraire.

## 10. Détection sans IA, puis IA sur déclenchement
Le scanner évalue la watchlist sans IA ; l'IA explique ensuite le contexte sans
modifier règle, paramètres ni décision d'entrée. Version du modèle et hash de
l'entrée journalisés.

## 11. Source de connaissance sur les marchés
Affirmations sourcées, datées, marquées synthétique/réel ; aucune ne justifie une
règle sans test indépendant sur la validation.

## 12. Interdits
Modifier une règle, un seuil ou un instrument après lecture de la validation.
Relancer une validation consommée. Passer à l'exécution avant paper trading et
revue des limites. Laisser l'IA dimensionner ou déclencher un ordre.

## 13. Journal
Chaque mesure consigne : hash du document, hash des données, version du code,
graine, nombre de tests déclarés, résultat brut, décisions prises.

## 14. Engagement
- [x] Je figerai les champs avant de regarder la validation.
- [x] J'accepte un résultat négatif comme réponse valide.

Signature : décideur, par instruction écrite du 2026-12-12 (« Signe et fais le
commit pour le figer »). Le manifeste de gel est commité avec ce document.

## Annexe - Fréquence en calibration (seule lecture autorisée)
6 698 entrées sur 182 jours et 24 instruments (`PRE-FNCPT-001_CALIBRATION_FREQUENCY.json`).
Le critère de puissance (≥ 100 trades) est largement satisfait.
