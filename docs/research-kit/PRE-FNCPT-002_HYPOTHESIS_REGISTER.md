# PRE-FNCPT-002 — Registre des hypothèses candidates (pistes, non validées)

Chaque fiche définit des conditions observables. Les paramètres entre
crochets sont à fixer au gel ; aucun n’est une valeur retenue.

## Commun aux deux univers

- Entrée uniquement sur bougies **closes** ; signal calculé à `as_of` UTC.
- Stop au-delà du bord opposé + buffer ATR ; cible en multiple R ; sortie
  temporelle à horizon fixe ; une position par instrument.
- Coûts systématiques : spread médian (points × point), glissement 1× par
  côté, swap signé si rollover franchi.

## Étude A — Indices synthétiques

| ID | Famille | Activation | Entrée | Invalidation |
|---|---|---|---|---|
| A-H1 | Structure MTF | Alignement de biais HTF (H4/H1) + CHoCH confirmé sur M15 | Retrait sur zone OB même sens ≤ 20 barres | Clôture au-delà du bord opposé |
| A-H2 | Liquidité synthétique | Mèche au-delà d’un extremum récent sans clôture franche (définition observable propre aux générateurs) | Réintégration + displacement | Clôture persistante au-delà du pool |
| A-H3 | Zones | OB/FVG frais (âge ≤ [N] barres), non invalidé | Première touche dans la fenêtre | Traversée en clôture |

Benchmarks obligatoires : entrée aléatoire même géométrie/coûts ; règle
simple de suivi de tendance (même horizon, mêmes coûts) pour mesurer
l’apport du SMC au-delà d’un benchmark trivial.

## Étude B — Marchés réels

| ID | Famille | Activation | Entrée | Invalidation |
|---|---|---|---|---|
| B-H1 | Structure MTF | Alignement HTF + CHoCH/BOS confirmé | Pullback OB/FVG sur TF inférieur | Clôture au-delà du bord opposé |
| B-H2 | Liquidité | Sweep d’un pool de liquidité (session/premium-discount) | Réintégration + confirmation structurelle | Échec de réintégration en clôture |
| B-H3 | Zones | OB/FVG avec cycle de vie complet (création, touche, mitigation définie, invalidation) | Réaction mesurable dans la zone | Invalidation en clôture |

Sous-familles à rapporter séparément : FX majeurs, métaux (XAUUSD),
actions si incluses. Regroupement seulement si la calibration le justifie
avant gel.

## Métriques communes (par hypothèse et par univers)

Espérance nette en R, win rate, profit factor, drawdown max, IC bootstrap
de l’espérance, stabilité par sous-périodes, dépendance instrumentale
(résultat sans le meilleur instrument), sensibilité aux paramètres
(buffer ATR, fenêtre d’entrée, horizon) en calibration seulement.

## Rejet pré-défini

Hypothèse rejetée si, en validation : trades < seuil gelé
(`INSUFFICIENT_DATA` si puissance insuffisante), borne inférieure ≤ 0,
ou résultat ≤ p95 de la référence aléatoire. Aucune promotion
post-hoc d’une variante non pré-enregistrée.
