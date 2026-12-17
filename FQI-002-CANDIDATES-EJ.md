# FQI-002 - Candidats E–J (pré-enregistrement avant run)

Statut : **pré-enregistré le 2026-12-16 avant exécution**, sur brief du
décideur. Exploratoire : hors N=6 gelé, rien n’est promouvable sans
amendement + tranche vierge future. Candidat verrouillé S-H3 inchangé.

Critère de mort commun (primaire poolé par candidat) : moyenne OOS > 0,
borne inférieure bootstrap synchronisé (α/test 0,008333, 2000 tirages
déclarés) > 0 en OOS, même signe IS/OOS, n_OOS accepté ≥ 100.
Split IS/OOS : 2025-09-12. Mêmes géométrie/coûts/capacité que le harnais
de calibration. Signal à la clôture, entrée à l’ouverture suivante
(ou clôture H1 pour les stratégies H1, via le même simulateur M15).

## G — H3-EXT (priorité 1)
H3 tel que défini (mitigation FVG, filtre biais H4+H1) sur EURUSD/GBPUSD
(poolé FX) et XAUUSD, données de calibration existantes.
(a) brut ; (b) filtre session : barre de signal M15 avec heure UTC dans
[13, 17) (overlap Londres/NY approché en UTC fixe, déclaré).
Primaire : FX poolé (a) et (b) séparément ; XAUUSD rapporté séparément.

## E — LIQ-SWEEP (priorité 2, FX + XAUUSD, H1)
Fade de balayage : swing confirmé le plus récent (moteur SMC,
`index ≤ t−2`). Balayage haut : `high[t] > swing.price`,
`close[t] ≤ swing.price`, pénétration de mèche ≥ 0,10×ATR14(H1).
Premier balayage par instance de swing uniquement. Entrée à la clôture
H1 en sens opposé au balayage ; stop = extrême de la barre de balayage
± 0,25×ATR14(H1) ; cible 2R, horizon 20 barres M15. Symétrique bas.
Aucun filtre de biais (le mécanisme testé est le rejet lui-même).

## H — REGIME-GATE (priorité 3, FX+XAUUSD poolé primaire)
Régime : percentile de l’ATR14(H1) courant dans les 120 dernières
valeurs ATR H1 (≤ t) ; bas ≤ 50e, haut > 50e. Seuil pré-enregistré.
Jambe MR : signaux Bollinger(20, 2σ) re-entry M15 (S7) uniquement en
régime bas. Jambe tendance : cassure Donchian-20 H1 (S6, sans filtre
SMA) uniquement en régime haut. Chaque jambe jugée seule sur le poolé
primaire ; pas de combinaison.

## I(a) — TOM daily (priorité 4, descriptif park)
Long EURUSD/GBPUSD pendant les jours de turn-of-month (2 derniers jours
ouvrés du mois + 2 premiers du suivant) : entrée à l’ouverture du
1er jour, sortie à la clôture du dernier, coûts = 2× spread médian.
n≈12 épisodes poolés < 100 : **park par puissance pré-enregistré**,
résultat descriptif seulement.

## F — XS-CARRY-MOM (priorité 5) : PARK sans test
Panier 8 majeures requis ; exports actuels = EURUSD/GBPUSD seulement.
n de rebalances ≈ 26 < 100. Non testé, classé park (données + puissance).

## J — GAP-FADE XAUUSD (priorité 6, descriptif park)
Gap week-end (Vendredi clôture M15 → Lundi ouverture) |gap| >
0,3×ATR14 journalier (daily reconstruit des M15) ⇒ fade à l’ouverture
du lundi, stop = clôture du vendredi ∓ buffer 0,25×ATR14(M15), cible 2R,
horizon 20 M15. Événements attendus < 15 : **park par puissance
pré-enregistré**, descriptif seulement.

## Limites communes
Fenêtre 6 mois déjà regardée (contamination en génération) ; coût
forfaitaire harnais ; H1/H4 de sept. 2025 (session) approximée en UTC fixe.
