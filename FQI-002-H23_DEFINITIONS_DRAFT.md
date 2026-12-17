# FQI-002 - Définitions H2/H3 (BROUILLON pré-enregistrement calibration)

Statut : **ACCEPTÉ par le décideur le 2026-12-16** (« Rédige les comme tu
veux » puis acceptation du brouillon). Rédigé le 2026-12-16 sur autorisation
expresse. Gel par SHA-256 : l'enregistrement `candidate_lock_v1.json`
(produit avec l'évaluation de calibration v1) fige ce texte, le code
`smc_experimental.py`/`calibration_eval.py` et les exports de collecte ;
toute modification postérieure invalide le gel et exige un nouvel
enregistrement horodaté.

Références gelées : PRE-FNCPT-002_FROZEN.md §4 (géométrie), §5 (sélection),
§6 (statistique) ; FQI-002-05_PROPOSALS.md §1 (H1), §7 (module expérimental) ;
FQI-002-07_STATISTICAL_PROTOCOL.md (coûts, garde cost_R = 0,15).

## Règles communes (H1/H2/H3)

- Timeframes : signal M15, confirmations H1/H4 (bougies closes uniquement).
- Signal confirmé à la clôture de la bougie M15 `t` ; entrée à l'ouverture
  de `t+1`. Aucune donnée postérieure à `t` n'entre dans la décision.
- Stop : distance jusqu'au niveau d'invalidation propre au détecteur,
  plus un buffer de `0,25 × ATR14(M15)` au-delà. Si la distance résultante
  est `< 0,5 × ATR14`, setup rejeté AVANT sélection (règle écrite, pas un
  ajustement).
- Cible : `2R`. Horizon maximal : 20 bougies M15 après l'entrée.
  Intra-bougie : gap > stop > cible (convention gelée §4/benchmark).
- Coûts : spread médian de calibration par symbole (points × point),
  appliqué entrée + sortie ; glissement/commission/swap selon le modèle
  du protocole statistique, constantes figées dans le harnais
  d'évaluation avant le run (jamais ajustées après lecture).
- Garde pré-sélection : `cost_R > 0,15` ⇒ setup exclu (gelé §4).
- Entrées simultanées : ordre déterministe `(entry_utc, entry_price,
  symbol)`, capacité 4 positions / 1 % simultané (gelé §4) ; refus
  journalisés avec motif.
- Un signal = une entrée. Pas de ré-entrée sur le même objet (OB/FVG/sweep)
  après sortie.

## H1 (rappel, défini par FQI-002-05 §1)

Règle 001 : CHoCH + OB récent dans le sens du CHoCH, filtrée par biais
H4 et H1 alignés dans le sens de la transaction. Moteur SMC inchangé.

## H2 - Reversal sur sweep de liquidité (« sweep-reversal »)

Hypothèse : un sweep de liquidité (prise de stops au-delà d'un plus-haut /
plus-bas de swing marqué) suivi d'un displacement en sens inverse marque
un rejet ; le retour dans la zone déplacée offre l'entrée contrarian.

Déclenchement (toutes conditions, bougies closes M15) :

1. Sweep : une bougie M15 clôture au-delà d'un swing high/low confirmé
   (structure du moteur SMC, dernier swing majeur), puis la bougie
   suivante (ou l'une des 2 suivantes) est un displacement en sens
   opposé au sweep (détection displacement du moteur : corps ≥ 1,0 ×
   ATR14 et clôture au-delà du sens opposé de l'origine du mouvement).
2. Filtre de tendance CONTRARIAN explicite : le biais H1 (confluence)
   n'est PAS aligné dans le sens du sweep (neutre ou opposé au sweep) ;
   H2 est un détecteur de retournement, le filtre de H1 l'annulerait.
3. Entrée : à l'ouverture suivant la clôture de la 1re bougie M15 qui
   retrace ≥ 50 % du corps du displacement (mitigation), ou à défaut
   à l'expiration de 5 bougies après le displacement si aucun retracement
   (entrée retardée = `entry_utc` de la bougie d'expiration), une seule
   fois par sweep.
4. Invalidation/stop : extrême du sweep (mèche de la bougie de sweep)
   ± buffer 0,25 × ATR14. Invalidation temporelle : si le prix clôture
   au-delà de l'extrême avant l'entrée, signal annulé.
5. Cible 2R, horizon 20 bougies M15 (communs).

## H3 - Continuation sur mitigation FVG (« fvg-mitigation »)

Hypothèse : dans une structure orientée (biais H4+H1 alignés), la première
mitigation d'un FVG non touché dans le sens de la tendance est une entrée
de continuation à faible distance de stop.

Cycle de vie FVG (défini ici, conformément à FQI-002-05 §7) :
`active` à la clôture de la bougie qui complète le FVG ; `touched` à la
première bougie M15 dont le range intersecte la zone (signal consommé,
une entrée maximum par instance) ; `invalidated` si une clôture M15
franchit le bord éloigné de la zone avant tout touché. Identité d'instance :
`(symbol, timeframe, origin_bar_index)` — même discipline que
`zone_select` (identité composite, D-5).

Déclenchement :

1. Filtre de tendance : biais H4 ET H1 alignés dans le sens du FVG
   (confluence du moteur, bougies closes uniquement).
2. Âge du FVG au touché ≤ 50 bougies M15, état `active`.
3. Entrée : à l'ouverture suivant la clôture de la bougie de premier
   touché. Sens : celui du FVG.
4. Stop : bord éloigné du FVG ± buffer 0,25 × ATR14(M15).
5. Cible 2R, horizon 20 bougies M15 (communs). Si la clôture de la bougie
   d'entrée est au-delà du bord éloigné, entrée annulée (le FVG est
   invalidé, pas touché).

## Ce que ce brouillon ne fait pas

- Aucun paramètre n'est ajusté sur les données : les constantes ci-dessus
  (50 %, 5 bougies, 50 bougies d'âge, buffers) sont écrites AVANT le run
  d'évaluation et gelées avec lui.
- Aucune lecture de validation : la calibration 2025-06-12 → 2025-12-12
  seule est évaluée (outil de collecte G2, manifest v2
  `dea14156…`).
- D-6 intacte : aucun ordre, aucune exécution ; simulation uniquement.
