# FQI-002 - Stratégies propres (hypothèses falsifiables, screening exploratoire)

Statut : **pré-enregistrement v1 du 2026-12-16, avant exécution.**
Décideur : « en fonction des données recueillies, crée ta propre stratégie…
des stratégies qui ont fonctionné sur des données ». Cadre repris du brief
quant fourni (mécanisme, règle reproductible, régime, critères de mort),
adapté à nos données. **Exploratoire uniquement** : hors N=6 gelé, rien
n’est promouvable ; le candidat verrouillé S-H3 reste inchangé.

## Données (existantes, déjà collectées)

- Source : MT5 via Fincept (`mt5_provider`, lecture seule), exports
  collecteur G2 : `SMC-LONG-HISTORY/PRE-FNCPT-002-calibration` (EURUSD,
  GBPUSD, XAUUSD, Volatility 75 (1s)) et `PRE-FNCPT-002-synth-explore`
  (17 synthétiques : Jump 10/25/50/75/100, Ladder Up/Down, Volatility
  10/25/50/75/100 en plain + (1s)).
- M15 + H1 + H4, fenêtre gelée 2025-06-12T00:00Z → 2025-12-12T00:00Z.
  Champs : OHLC, tick_volume, spread_points, real_volume.
- **Ce que nous n’avons pas** : carnet d’ordres, profondeur, funding ;
  spread par bougie (médiane de calibration utilisée), swaps/commission
  réelles broker (constantes harnais déclarées).
- Qualité : 0 erreur v2, gaps 446 (week-ends des réels, rampes de
  profondeur) ; Ladder ≈ moitié de fenêtre (≈8 689 barres M15) ;
  V75 (1s) démarre 2025-07-12. Générateurs synthétiques = boîtes noires
  Deriv (ticks simulés à volatilité constante / sauts).

## Contraintes d’exécution (héritées du harnais gelé)

Entrée à l’ouverture suivant la clôture du signal (t+1) ; stop propre à
chaque stratégie plus buffer 0,25×ATR14 ; cible 2R ; horizon 20 barres
M15 ; intrabar gap > stop > cible ; coûts = spread médian calibration
par symbole + commission_R 0,02 + glissement 0,25×spread médian/côté ;
garde `cost_R ≤ 0,15` ; capacité replay 4 positions / 1 % / 1 par
instrument ; short autorisé (CFD synthétiques/forex) ; risque simulé
0,25 %/trade (comptable, pas de sizing réel).

## Split imposé

IS : entrées 2025-06-12 → 2025-09-12. OOS : 2025-09-12 → 2025-12-12.
Aucun paramètre n’est ajusté sur l’OOS (constantes rondes ci-dessous).
**Critère de vie** (par hypothèse et univers poolé) : moyenne OOS > 0,
borne inférieure bootstrap synchronisé (α/test 0,008333, 2000 tirages
déclarés) > 0 en OOS, même signe IS/OOS, n_OOS ≥ 100. Sinon : park/reject.
Divulgation : les hypothèses sont informées par les résultats antérieurs
(H3/FVG positif sur synthétiques, H1/H2/S4–S7 négatifs) sur la même
fenêtre — l’OOS est donc contaminé au niveau génération d’hypothèse.
Toute promotion exigerait une tranche vierge future + amendement.

## Hypothèses

### A — DISP-CONT : continuation après displacement confirmé
- Mécanisme : les générateurs synthétiques produisent des jambes
  impulsionnelles autocorrélées ; après un displacement (corps >
  1,5× moyenne des 5 corps précédents, moteur SMC), la clôture au-delà
  de l’extrême du displacement confirme la jambe et le mouvement se
  prolonge (momentum de générateur, pas de contrepartie économique —
  on le dit).
- Règle : barres M15 closes ; displacement en `d` de sens `s` ; si une
  clôture dans `d+1..d+3` dépasse l’extrême du displacement dans le
  sens `s` ET biais H1 (confluence moteur, barres H1 closes) = `s`,
  entrée à l’ouverture suivante. Stop : extrême opposé de la bougie
  de displacement ∓ 0,25×ATR14(M15).
- Marche si : jambes autocorrélées. Échoue si : générateur en marche
  aléatoire pure (alors espérance ≈ −coûts).

### B — BRK-RETEST : retest de cassure Donchian H1
- Mécanisme : cassures vraies (participation) retiennent le niveau ;
  les fausses réintègrent. Le retest sans réintégration profonde >
  0,25×ATR(H1) filtre les fausses cassures que S6 (cassure directe)
  a subies.
- Règle : clôture H1 au-delà du plus-haut/bas des 20 H1 précédentes ;
  dans les 10 H1 suivantes, première bougie dont le range touche le
  niveau et dont la clôture reste à ≥ niveau ∓ 0,25×ATR1(H1) du niveau
  ⇒ entrée à cette clôture. Stop : niveau ∓ 0,25×ATR1(H1). Annulation
  si clôture au-delà du niveau + 0,25×ATR avant retest.
- Marche si : cassures de régime. Échoue en range pur.

### C — SQUEEZE : expansion après compression NR7
- Mécanisme : clustering de volatilité — les générateurs alternent
  phases calmes/actives (Ladder change littéralement de volatilité
  par niveau de prix) ; la sortie de compression donne la direction
  de la phase active suivante.
- Règle (H1) : `range[t] = min(range[t-6..t])` et `< 0,7 × médiane
  (range[t-20..t-1])` ⇒ compression ; première clôture `u ∈ t+1..t+5`
  au-delà de `high[t]` (long) ou sous `low[t]` (short) ⇒ entrée à la
  clôture de `u`. Stop : extrême opposé de la compression ∓ buffer.
- Marche si : clustering réel. Échoue si : volatilité constante
  (alors ~bruit, espérance ≈ −coûts).

### D — JUMP-DRIFT : dérive post-saut (Jump uniquement)
- Mécanisme : les indices Jump = marche + sauts de Poisson (≈3/h) ;
  si le générateur lisse le saut sur plusieurs ticks, les barres
  suivant un saut continuent dans le sens du saut.
- Règle (M15) : range > 3×ATR14 et corps directionnel `s` ⇒ entrée
  sens `s` à l’ouverture suivante. Stop : extrême opposé de la bougie
  de saut ∓ buffer. Univers : les 5 Jump uniquement.
- Marche si : lissage post-saut. Échoue si : saut instantané sans
  inertie (alors ≈ −coûts).

## Métriques et classement (remplis après exécution)

Par hypothèse × univers (synthétiques poolés, forex poolé, XAUUSD) :
mean net R IS/OOS, lb bootstrap α corrigé, n, win rate, drawdown
réalisé, turnover (trades/mois). Classement pursue/park/reject motivé
par le critère de vie ci-dessus. Benchmarks de contexte déjà mesurés :
aléatoire (moyenne ≈ −0,03…−0,12 R) et tendance Donchian+SMA (≈0).

## Limites des données (ne pas conclure au-delà)

- 6 mois, 1 régime ; générateurs synthétiques propriétaires opaques :
  aucun mécanisme de contrepartie réel n’est observable.
- IS/OOS contaminés par l’historique de recherche ci-dessus.
- Coûts forfaitaires déclarés (commission/slippage constants), pas de
  swap réel ni de profondeur ; spreads synthétiques quasi constants.
- Ladder/V75 : profondeur partielle en début de fenêtre.
