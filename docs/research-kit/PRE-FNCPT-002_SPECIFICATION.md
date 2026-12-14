# PRE-FNCPT-002 — Spécification définitive (FQI-002-03, décisions du décideur)

Statut : spécification arrêtée le 2026-12-14 sur arbitrage du décideur.
Reste non gelée : les dates UTC et les preuves du collecteur précèdent le
gel (FQI-002-04). Aucune collecte, aucun backtest dans ce document.

## 1. Périmètres statistiques (décision : 3 tests séparés)

| Périmètre | Contenu | Test primaire |
|---|---|---|
| Synthétiques | Volatility, Crash, Boom, Step, Jump (catalogue PDG figé au gel) | 1 test poolé, familles rapportées séparément |
| Forex réel | Paires majeures du catalogue broker | 1 test poolé |
| Métaux réels | XAUUSD | 1 test dédié |

Actions exclues du premier 002. Aucun transfert de conclusion entre
périmètres ; un résultat XAUUSD n’est jamais présenté comme Forex.

## 2. Hypothèses et sélection

H1 (structure MTF), H2 (liquidité, définition propre à chaque univers),
H3 (zones OB/FVG) candidates en calibration dans chaque périmètre.
Benchmarks obligatoires : entrées aléatoires et suivi de tendance simple,
mêmes périodes/instruments/coûts.

Un seul candidat final par périmètre est confirmé : sélection en
calibration par borne inférieure de l’espérance nette en R, départages
pré-enregistrés (nombre de trades, ordre du registre) ; code et
paramètres verrouillés par hash avant validation. Les non-sélectionnées
restent descriptives.

## 3. Seuils statistiques gelés

| Paramètre | Valeur |
|---|---|
| Alpha familial conventionnel | 0,05 |
| Tests historiques (001) | 2 |
| Nouveaux tests primaires | 3 |
| N total conventionnel | 5 |
| Alpha par nouveau test | 0,01 |
| Trades minimum effectif | max(200, N requis pour 80 % de puissance à détecter +0,10 R/trade) |
| Simulations aléatoires | 10 000 |
| Seuil de supériorité au hasard | percentile 99 (compatible alpha 0,01) |
| Bootstrap | 10 000 rééchantillonnages, blocs synchronisés de 7 jours calendaires |
| RNG | NumPy PCG64, graine 20261215 |

Convention conservatrice documentée (addendum FQI-002-02) : 0,05/(2+3).
Si la supériorité au benchmark de tendance est exigée, elle fait partie
du test composite préenregistré avec sa méthode explicite au gel.

## 4. Géométrie de simulation commune

M15 déclenchement, H1/H4 confirmation, ATR14, buffer stop 0,25×ATR14,
cible 2R, fenêtre d’entrée 20 bougies, durée max 20 bougies M15,
risque simulé 0,25 %/opération, 4 positions simultanées max, risque
simultané max 1 %, drawdown max 10 %. Conventions de simulation
uniquement — aucune autorisation de trading réel.

## 5. Calendrier expérimental

Calibration 6 mois → embargo 24 h → validation 6 mois. Les dates UTC
exactes sont inscrites dans le protocole gelé **après** les preuves de
conformité du collecteur et **avant** la première collecte. Aucune
tranche déjà lue (001 incluse) ne peut servir de calibration 002.

## 6. Coûts (rappel de l’addendum)

Rollover réel du broker (+ jour triple), commissions réelles lues dans
les specs figées, médiane de spread figée sur la calibration seule,
glissement préenregistré, scénarios dégradés en robustesse.

## 7. Collecteur : preuves exigées avant gel

1. Plage temporelle fixe, champs bruts complets (`spread_points`,
   `real_volume` quand disponible), manifeste SHA-256.
2. Catalogue d’instruments gelé (hash) + exclusions consignées ; aucun
   ajout automatique post-gel.
3. Tests sur fixtures synthétiques : plages, trous, bougies ouvertes,
   horodatage mesuré, coûts.
4. Audit read-only : aucune écriture MT5, aucun `order_*`.

## 8. Autorisations séparées (décision du décideur)

| Autorisation | État |
|---|---|
| Développement/tests du collecteur sur fixtures | À ouvrir explicitement |
| Collecte réelle MT5 read-only | Après gel (FQI-002-04) seulement |
| Première lecture de validation | Après verrouillage du candidat, instruction datée |

## 9. Reste avant gel (FQI-002-03E puis 04)

Preuves du collecteur (§7) ; bootstrap synchronisé 7 jours validé sur
simulations multi-instruments (positions simultanées, trades à cheval
sur les frontières de blocs) ; dates UTC ; calcul de puissance chiffré ;
ensuite gel par approbation écrite et commit daté.
