# FQI-002 — Propositions de correction PRE-FNCPT-002 (Phase 5, à approuver)

Aucune valeur gelée n’est modifiée ici ; ce sont des propositions pour
le gel FQI-002-04.

## 1. Relation 001 → variante H1/H4

La règle 001 (CHoCH + OB récent) devient **H1** avec un filtre de biais
H4/H1 ajouté. Proposition : la compter comme **essai supplémentaire**
(N_total passe de 5 à 6 si les 3 périmètres confirment H1 comme candidat)
**ou** conserver N=5 si le décideur la déclare variante de la même
hypothèse — décision explicite requise, pas de défaut silencieux.

## 2. Garde-fou coût / distance de stop

Éligibilité calculée sur la calibration seule :
`cost_R = (spread_médian_points × point + commission_R) / distance_stop`.
Proposition de seuil à geler : exclure les setups dont `cost_R > 0,15`
(candidats 0,10 / 0,15 / 0,20 à trancher). Le seuil est appliqué avant
sélection du candidat, jamais ajusté en validation.

## 3. Entrées simultanées (atomique)

Ordre déterministe sans biais de symbole : trier par
`(entry_utc, entry_price, symbol)` puis appliquer la capacité ; toute
entrée refusée est journalisée avec son motif. Alternative à approuver :
tirage aléatoire seedé — déconseillée (non reproductible par lecture).

## 4. Benchmark de tendance (formule fixe)

Breakout H1 : plus-haut/plus-bas des 20 dernières bougies H1 closes,
sens confirmé par pente SMA20 H4 dans le même sens ; entrée à la clôture
de cassure, stop = ATR14 H1 × 1,0 en sens inverse, cible 2R, horizon
20 bougies M15 équivalent temps, coûts identiques. Paramètres fixes,
aucun ajustement.

## 5. Audit de fuite (univers synthétique positif)

Avant tout statut `VALIDATED` : (1) test de non-regard-vers-l’avenir sur
préfixes tronqués ; (2) permutation temporelle des étiquettes (le
résultat doit s’effondrer) ; (3) réplication sur tranche vierge séparée ;
(4) vérification des artefacts générateur (sauts calendaires, fuseaux,
bougies synthétiques régénérées). Audit clos = condition de promotion.

## 6. `PROMISING` (définition opérationnelle)

Attribution : borne inférieure calibration > 0 mais validation non
encore lue, ou validation positive sans robustesse complète.
Confirmation : nouvelle tranche vierge + nouveau protocole gelé +
multiplicité recomptée. Un `PROMISING` n’ouvre ni paper trading ni
exécution.

## 7. Détecteurs H2/H3 : auteur et versionnage

Nouveau module expérimental séparé (`smc_experimental.py` proposé),
moteur SMC inchangé ; chaque détecteur versionné (schéma de sortie,
hashes ajoutés à la provenance) ; cycle de vie FVG défini dans ce module
(`active/touched/invalidated`, mitigation = définition expérimentale).
Aucun code écrit dans ce lot.
