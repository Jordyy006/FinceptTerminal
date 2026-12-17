# Addendum d'invalidation H3 (BROUILLON, daté 2026-12-17)

Motif : fuite d'information confirmée dans `calibration_eval.outcome_trade`
(annulation d'entrée H3 sur la clôture de la barre d'entrée, alors que
l'entrée se fait à l'ouverture de cette barre). Reproduite par contrôle
négatif : H3 +0,296 R, lb > 0, `PROMISING` sur marche aléatoire pure avant
correctif ; +0,088 R, lb −0,090 après. Le détecteur H3 lui-même est causal
(l'invalidation y est évaluée à la clôture du signal) : seuls les résultats
passés par le harnais fautif sont concernés.

## Sont INVALIDÉS (ne plus citer comme résultats)

| Résultat antérieur | Statut après correctif |
|---|---|
| `calibration_report_v1.json` - lignes **H3** uniquement (S +0,157 PROMISING ; F +0,0385 INSUFFICIENT_DATA ; X +0,1293) | INVALIDÉ. Remplacement : `calibration_report_v2_h3fix.json` (S −0,0407 REJECTED ; F −0,1016 REJECTED ; X −0,0256). H1/H2 identiques (non affectés). |
| `candidate_lock_v1.json` - candidat S-H3 verrouillé | INVALIDÉ : le candidat est rejeté sous harnais corrigé. Aucun candidat verrouillé n'existe plus. |
| `FQI-002-AMENDMENT-POOLED-SYNTH-DRAFT.md` (amendement poolé) | SUSPENDU : repose sur le screening H3 invalidé. Toute version future repart du harnais corrigé. |
| Screening des 17 synthétiques - colonne **H3** (`synth_explore_report_v1.json` et sensibilité) | INVALIDÉ (colonne H3 seulement). |
| `FQI-002-CANDIDATES-EJ.md` / `candidates_ej_report_v1.json` - lignes **G (H3-EXT)** | INVALIDÉ (G seulement). |

## Restent inchangés

H1, H2 (harnais : aucune différence v1→v2), stratégies non-H3 (S4-S7,
A-D, E-J hors G), journal paper trading H3 (le tracker n'appliquait pas
l'annulation ; détecteur causal inchangé) - tous toujours **exploratoires**
et non promouvables, sur une fenêtre contaminée.

## Conséquence

Aucun essai confirmatoire n'est actuellement en état « candidat verrouillé ».
La lecture de validation unique reste non consommée (marqueur absent).
