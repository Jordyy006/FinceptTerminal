# FQI-002 - Amendement proposé : fuite d'information du filtre H3 (BROUILLON)

Statut : **DÉCISIONS PRISES par le décideur le 2026-12-18** (voir §7).
Ce document reste le brouillon de référence ; les décisions ci-dessous
sont en vigueur pour la suite des travaux.

## 1. Constat

`calibration_eval.outcome_trade` annulait une entrée H3 si la **clôture**
de la barre d'entrée dépassait le bord éloigné de la zone, alors que
l'entrée se fait à l'**ouverture** de cette barre : décision basée sur une
information future. Reproduit par contrôle négatif (marche aléatoire
exacte) : H3 affiché +0,296 R, lb > 0, `PROMISING` avant correctif ;
+0,088 R, lb −0,090 après. La règle figurait dans
`FQI-002-H23_DEFINITIONS_DRAFT.md` (règle 5 de H3) : c'était une erreur de
conception écrite, pas seulement de code.

Correction retenue (déjà appliquée sur la branche locale
`fix/h3-lookahead`, non poussée) : **suppression** de l'annulation. Justification
sans ajustement aux données : le détecteur `detect_h3` interrompt déjà le
scan sans émettre de signal quand la clôture de la barre de touche dépasse
le bord éloigné - l'invalidation causale existe donc à la clôture du
signal, avant l'entrée. L'annulation au harnais était redondante dans le
meilleur cas, informationnelle dans le pire.

## 2. Défaut d'implémentation ou nouvel essai ? (décision n°2)

- **Option A - défaut d'implémentation (recommandée)** : l'hypothèse H3
  (mitigation FVG) est inchangée ; seule son *évaluation* était fausse.
  Conséquences : N=6 inchangé (α/essai = 0,008333), les résultats H3
  antérieurs sont retirés (addendum d'invalidation), 002-S n'a plus de
  candidat verrouillé, la lecture de validation unique reste à consommer
  une seule fois avec un futur lock sur code corrigé.
- **Option B - nouvel essai** : considérer le H3 corrigé comme un essai
  distinct (002-S2) car ses chiffres diffèrent. Conséquences : N=7
  (α/essai ≈ 0,007143), 002-S est clos avec ses résultats invalides, et un
  futur lock référence explicitement 002-S2.

Règle proposée : un correctif de look-ahead n'est **pas** une nouvelle
hypothèse (option A) - il ne crée aucune nouvelle règle de trading ; il
annule des résultats faussés et exige un re-lock. L'option B n'aurait de
sens que si le décideur jugeait le H3 corrigé « différent par nature »,
ce que rien dans les définitions ne soutient.

## 3. Sort du candidat 002-S et de l'amendement poolé (décision n°4)

- `candidate_lock_v1.json` : invalidé (H3 rejeté sous harnais corrigé,
  S −0,041 R). Aucun candidat verrouillé n'existe plus ; aucun re-lock
  n'est proposé tant qu'aucun détecteur ne survit au harnais corrigé.
- Amendement poolé : **suspendu**. Il reposait sur le screening H3
  invalidé ; une éventuelle relance devra repartir de
  `calibration_report_v2_h3fix.json` et d'un nouveau contrôle négatif.
- La tranche forward déjà collectée reste **non lue** ; le marqueur
  d'usage unique n'est pas créé.

## 4. Procédure de re-verrouillage (si un futur candidat survit)

1. Appliquer les tests du Lot B (causalité par préfixe + contrôle négatif
   rapide) sur le code candidat ; tous verts exigés.
2. Recalculer les stats de calibration avec ce code exact (harnais hashé).
3. Écrire un nouveau `candidate_lock_v2.json` : SHA-256 du document de
   définitions, du détecteur, du harnais, du manifeste de collecte et des
   rapports ; y joindre la preuve que le code verrouillé passe les tests
   du Lot B (sortie des tests + hashes des fichiers de test).
4. Toute modification postérieure d'un fichier verrouillé invalide le
   lock ; la lecture de validation reste unique et non consommée.

## 5. Conséquences sur α et N

| Option | N | α/essai | Effet sur la lecture |
|---|---|---|---|
| A (défaut) | 6 | 0,008333 | inchangé |
| B (nouvel essai) | 7 | 0,007143 | seuil plus strict |

## 6. Décisions demandées

1. Règle de remplacement : suppression de l'annulation (recommandée) vs
   règle causale alternative (annuler à la clôture du signal si le bord
   éloigné est déjà franchi - équivalent au comportement du détecteur).
2. Option A ou B.
3. Après approbation : inscription des tests du Lot B dans la CI de `main`.

## 7. Décisions enregistrées (2026-12-18)

- **Règle H3 : suppression** de l'annulation sur la barre d'entrée
  (déjà appliquée sur `fix/h3-lookahead`).
- **Nature : nouvel essai (option B).** Le H3 corrigé constitue l'essai
  **002-S2** ; budget porté à **N=7**, α/essai = 0,05/7 ≈ **0,007143**
  pour toute lecture confirmatoire sous cet amendement. 002-S est clos
  avec des résultats invalides ; l'amendement poolé reste suspendu.
- **CI : approuvé** - les tests de causalité et de contrôle négatif
  rapide sont inscrits dans la liste de `build-cpp.yml`.
- **002-S / poolé** : invalidation et suspension entérinées (addendum).
- **Lot E** : poursuite autorisée vers les familles à états.
