# PRE-FNCPT-002 — Addendum de conception (FQI-002-02, définitions à geler)

Ce document précise la conception avant tout gel. Il ne modifie ni
`docs/protocol/` ni le moteur SMC, et n’autorise aucune collecte ni aucun
backtest.

## 1. Multiplicité : convention conservatrice explicite

- Record historique : PRE-FNCPT-001, alpha familial 0,05, N=2, alpha/test
  0,025 — déjà évalué à ce seuil.
- Décision du 2026-12-13 : les essais 001 comptent pour 002.
- **Convention retenue (à valider au gel)** : pénalité historique
  conservatrice — N_total = 2 (001) + tests primaires 002 gelés ;
  alpha par test 002 = 0,05 / N_total. Ce n’est **pas** présenté comme un
  budget d’erreur familial cumulatif exact sur les quatre tests (les
  tests 001 ont été conclus à 0,025) ; c’est une borne conservatrice
  documentée, préférable à l’oubli des essais passés.
- Configuration par protocole : les valeurs du harnais actuel
  (`family_alpha=0,05`, `declared_tests=2`, `min_trades=100`, bloc 20,
  10 000 rééchantillonnages, graine 20261212, drawdown `None` par défaut)
  sont celles de 001. Pour 002, un objet de configuration de protocole
  versionné fournira alpha, N, minimum de trades, bloc, rééchantillonnages,
  graine et limite de drawdown ; `summary()` les recevra explicitement
  plutôt que de retomber sur les défauts de 001.

## 2. Sélection du candidat confirmatoire

H1/H2/H3 sont des candidates en **calibration**. Un seul modèle final par
univers est promu en test confirmatoire, selon une règle déterministe
pré-enregistrée au gel — proposition : rang par borne inférieure du revenu
moyen net en R en calibration, départage par (a) nombre de trades,
(b) première fiche du registre. Le candidat est verrouillé (hash du code
et des paramètres) avant toute lecture de validation. Les autres
configurations restent descriptives, jamais promouvables.

## 3. Remplissage et ordre intrabougie (convention OHLC conservative)

Sans données ticks, la séquence intrabougie est inconnue : on adopte la
convention déjà éprouvée du harnais, explicitée ici comme règle 002 :

- Entrée sur la **clôture** de la bougie de déclenchement (jamais au prix
  de zone pendant la bougie).
- Par bougie suivante, priorité : gap à l’ouverture au-delà du stop
  (remplissage à l’ouverture), puis stop, puis cible — le stop gagne tout
  tie intrabougie.
- Sortie temporelle à la clôture de la 20e bougie (horizon à geler).
- Toute variante tick-level exigera une simulation d’exécution dédiée,
  hors périmètre de ce protocole OHLC.

Définitions à opérationnaliser au gel, composant par composant :
« première touche » = première bougie postérieure dont [low,high]
recouvre la zone ; « zone fraîche » = âge ≤ seuil gelé depuis la
création ; « réintégration » = clôture revenue du côté d’origine après
excursion ; « displacement » = bougie de déplacement ≥ seuil ATR gelé
dans le sens opposé au sweep ; « mitigation » n’est **pas** un état du
cycle de vie actuel (`active/touched/invalidated`, `smc_lifecycle.py`) —
si 002 l’utilise, c’est une définition expérimentale nouvelle, pas un
existant. Idem pour FVG : `zone_select` strict ne le gère pas.

## 4. Drawdown et bootstrap multi-instruments

Le modèle 001 concaténait les trades par instrument puis calculait le
drawdown cumulatif dans cet ordre : ce n’est pas une courbe de capital
réelle. Pour 002 :

- Les trades sont horodatés (entrée/sortie) et **fusionnés par temps
  d’événement** ; la courbe de capital agrège les positions simultanées
  (risque par trade appliqué au capital courant, plafond de positions
  concurrentes déclaré).
- Le bootstrap est **temporel synchronisé** : blocs de calendrier
  (ex. jours ouvrés) tirés avec toutes leurs observations instrumentales
  conservées ensemble, pour garder les dépendances inter-instruments.
  Le bloc de 20 trades successifs de 001 ne suffit pas multi-instruments.
- Implémentation : extension du harnais en Phase 2, testée sur données
  synthétiques multi-instruments avant tout usage.

## 5. Coûts broker et rollover réel

- Rollover : heure réelle du broker par instrument (champ specs), pas le
  changement de date UTC ; jour de swap triple selon le calendrier du
  broker, appliqué une fois par franchissement.
- Commission réelle par instrument/lot lue dans les specs figées.
- Spread : médiane figée **sur la calibration uniquement** (jamais sur
  la validation — pas d’information future), ou coût événementiel mesuré
  à l’entrée/sortie si le collecteur le fournit ; scénario de coûts
  dégradés préenregistré (ex. spread ×2) en robustesse.

## 6. Collecteur MT5 fixe et complet (spécification)

Le provider actuel (`copy_rates_from_pos` par nombre, `_candle()`
conservant `tick_volume`, sans `spread_points` ni `real_volume`) ne
suffit pas. Collecteur requis, avant toute collecte :

- Plage **temporelle fixe** explicite (début/fin UTC), pas un nombre de
  bougies flottant.
- Conservation des champs bruts MT5 : OHLC, tick_volume, spread (points),
  real_volume quand disponible.
- Catalogue d’instruments gelé : liste éligible + hash du catalogue au
  gel ; aucun ajout automatique de symboles apparus après coup ;
  exclusions motivées et consignées.
- Manifeste SHA-256 par fichier + specs rédigées (aucun login).
- Donnée déjà observée à inventorier : les 300 bougies EURUSD M1 du test
  live du 2026-12-14 09:34:43 UTC (vue en preview, non persistée comme
  dataset) — comptée comme « déjà vue », exclue de toute validation.

## 7. Statuts : table de correspondance

| Harnais (code) | Protocole 002 | Signification |
|---|---|---|
| `EDGE` | candidat `VALIDATED` seulement si coûts, robustesse, stabilité et chaîne de preuve sont aussi verts | `EDGE` seul ne suffit jamais |
| `NO_EDGE` | `REJECTED` | avantage non démontré |
| `REJECT_POWER` | `INSUFFICIENT_DATA` | puissance insuffisante |
| (calibration) | `PROMISING` | encourageant, confirmation requise ; aucun agent ne promeut |

## 8. Agents : consultatif aujourd’hui, veto formel demain

`agent_engine.synthesize()` copie le verdict MTF et produit des états
consultatifs (`WAIT`, `NO_SETUP`, `WATCH_OPPORTUNITY`…). Ce n’est pas un
veto technique sur un ordre. Le futur veto formel appartiendra à la
chaîne Risk/Execution (Phase 5, D-6) et, s’il filtre les opérations d’une
stratégie, devra être évalué statistiquement comme partie de la règle.

## 9. Cohérence documentaire

- Empreintes complètes des composants critiques dans
  `PRE-FNCPT-002_ARCHITECTURE_MAP.md` (SHA-1 Git intacts).
- Renvois corrigés (sections non numérotées) ; le brouillon est commité
  pour revue (`d070216`), pas « sans commit ».
