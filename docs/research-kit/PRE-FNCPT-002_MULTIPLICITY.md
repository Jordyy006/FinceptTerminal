# PRE-FNCPT-002 — Multiplicité et méthode statistique (cadre, valeurs au gel)

## Registre de multiplicité

- PRE-FNCPT-001 : **2 tests primaires** (synthetic, real) — décision du
  2026-12-13 : ils **comptent** pour tout protocole ultérieur.
- PRE-FNCPT-002 : nombre de tests primaires par univers à déclarer avant
  gel (proposition : 1 test poolé par univers pour les hypothèses
  retenues en calibration, le reste en descriptif non promouvable).
- Alpha familial global à fixer au gel ; par-test = alpha / N_total
  (Bonferroni appliqué dans `research_stats.summary`, pas seulement
  déclaré). Toute hypothèse regardée en validation compte, y compris
  les variantes écartées après coup.

## Méthode (réutilisation du harnais éprouvé)

- R en unités de risque (`research_stats`) ; coûts en prix
  (points × point), swaps signés par changement de date UTC.
- IC : bootstrap par blocs (bloc = horizon de tenue), borne inférieure
  unilatérale au alpha corrigé ; résamplages et graine consignés au pin.
- Référence aléatoire : entrées aléatoires, même géométrie/coûts/instrument,
  RNG `numpy.random.default_rng`, nombre de simulations fixé au gel
  (PRE-FNCPT-001 utilisait 5 000 / graine 20261212 comme référence de
  conception).
- Statuts distincts : `REJECTED` / `INSUFFICIENT_DATA` (puissance) /
  `NO_EDGE` / `EDGE` côté code ; `PROMISING` reste un jugement de
  calibration, jamais une promotion automatique.
- Robustesse exigée en validation : stabilité temporelle (sous-périodes),
  dépendance instrumentale, coûts dégradés ×[facteur gelé].

## Ce qui n’est pas hérité automatiquement de 001

Seuils numériques (trades minimum, drawdown limite, alpha, simulations)
sont des décisions 002 prises avant gel. Les valeurs de 001 servent de
repères de conception uniquement.
