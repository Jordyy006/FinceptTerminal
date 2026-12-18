# FQI-002 - Protocole futur : continuation de régime Drift Switch (BROUILLON)

Statut : **proposition pré-enregistrée, non testée, non gelée.** Origine :
Lot E v2 (mesures descriptives sur la fenêtre de calibration contaminée).
Aucune exécution de backtest de cette stratégie sur la calibration n'est
autorisée par ce document : la première évaluation se fera sur tranche
vierge future, ou en paper trading forward à partir du gel.

## Mécanisme (hypothèse falsifiable)

Deriv décrit les Drift Switch comme alternant des régimes de dérive
(≈10/20/30 min selon l'indice). Mesuré sur la calibration (descriptif) :
autocorrélation des rendements M15 au lag 1 de +0,11/+0,16/+0,13 et
ratios de variance 1,11–1,41 (Holm), absents des autres familles
synthétiques. Hypothèse : à l'intérieur d'un régime, la dérive persiste
d'une barre M15 à la suivante ; un détecteur causal de drift récent peut
entrer dans le sens du régime et sortir à la bascule détectée ou aux
règles fixes ci-dessous. Réfutation attendue si l'ACF mesurée était un
artefact d'agrégation : alors l'espérance nette ≈ −coûts.

## Détecteur v1 (paramètres figés par le présent brouillon)

- TF : M15 uniquement, barres closes.
- Drift récent : `S = somme des différences de clôture des 8 dernières
  barres` (soit close[t] − close[t−8]).
- Seuil d'entrée : `|S| > 1,0 × ATR14(M15)` à la clôture de `t`
  (ATR de la machine gelée : moyenne SMA des true ranges).
- Sens : signe de `S`. Entrée à l'ouverture de `t+1`.
- Anti-répétition : un signal par franchissement de seuil ; pas de
  nouvelle entrée tant qu'une position (papier ou réelle) est ouverte
  sur le symbole.
- Stop : extrême inverse des 8 dernières barres (`min low` en long,
  `max high` en short) ∓ buffer 0,25×ATR14.
- Cible 2R, horizon 20 barres M15 (géométrie commune gelée).
- Symboles : Drift Switch Index 10/20/30 uniquement (les trois indices
  où la structure a été mesurée ; aucun autre symbole sans amendement).

## Protocole de test futur (à geler avant collecte)

1. Gel par hash : ce document + le code du détecteur + les coûts déclarés.
2. Collecte forward vierge ≥ 6 mois sur les 3 symboles (ou papier forward
   longue durée), lecture unique via le harnais gardé.
3. Critère de vie : moyenne nette OOS > 0, borne inférieure bootstrap
   synchronisé > 0 au α/essai de l'amendement en vigueur (N=7 ⇒
   α ≈ 0,007143 si classé nouvel essai), même signe sur les deux
   moitiés, n_OOS ≥ 100 trades poolés.
4. Benchmarks : aléatoire à exposition comparable + tendance Donchian.
5. Contrôle négatif du code de lecture exigé (marche aléatoire : jamais
   de borne positive sur cellule alimentée).

## Risques connus

- L'ACF lag-1 mesurée peut refléter l'agrégation tick→M15 du générateur
  plutôt qu'un régime exploitable après coûts.
- Durées de régime de l'ordre de 1-2 barres M15 : le drift sur 8 barres
  peut être trop lent ; le seuil ci-dessus est un choix de robustesse,
  pas un optimum — il ne sera pas ajusté sur les données de test.
