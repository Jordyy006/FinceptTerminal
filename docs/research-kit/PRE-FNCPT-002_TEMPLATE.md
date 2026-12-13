# PRE-FNCPT-002 — Gabarit de protocole de recherche (à remplir avant tout gel)

> Règles issues de PRE-FNCPT-001 et de ses addenda. Aucune donnée de la
> tranche PRE-FNCPT-001 (consommée) ne peut être réutilisée pour ajuster
> une règle de ce protocole.

## 1. Objet et statut
[Question de recherche en une phrase ; statut : brouillon / gelé le AAAA-MM-JJ.]

## 2. Univers de marchés
[Instruments, familles poolées déclarées avant coup, critères d'exclusion.]

## 3. Mécanisme (écrit avant le test)
[Mécanisme causal/institutionnel précis, règle d'entrée/sortie complète,
horizon, conditions d'annulation, H0. Aucun paramètre ne change après gel.]

## 4. Données et séparation temporelle
- Échantillon **vierge** : collecte forward à partir d'un nouveau cutoff
  (export MT5 read-only, manifeste + SHA-256 par fichier), aucun overlap
  avec des tranches déjà consommées.
- Calibration / embargo / validation : dates UTC explicites.
- Validation jamais ouverte avant la lecture unique.

## 5. Coûts (réels dès le départ)
- Spread : médiane mesurée par instrument, **points × point = prix**
  (test unitaire d'unités obligatoire).
- Glissement par côté, commission, swaps signés appliqués si rollover.

## 6. Multiplicité
- Nombre de tests primaires déclaré (N = [ ]), alpha famille, correction.
- Politique explicite : les essais antérieurs (dont PRE-FNCPT-001) comptent
  ou non — décision écrite avant gel, pas après résultat.

## 7. Référence de bruit
[Nombre de simulations, RNG (`numpy.random.default_rng` PCG64), graine,
entrées aléatoires à géométrie et coûts identiques.]

## 8. Critères de décision (fixés à l'avance)
- Trades minimum par test primaire (sinon `REJECT_POWER`) ;
- borne inférieure IC bootstrap par blocs > 0 au alpha corrigé ;
- au-delà du percentile du bruit ;
- drawdown maximal en % du capital simulé.
Statuts distincts : `EDGE` / `NO_EDGE` / `REJECT_POWER`.

## 9. Gestion du risque (étude)
[Risque par trade en %, drawdown max, capital simulé arbitraire.]

## 10. Interdits
Modifier règle/seuil/instrument après lecture ; relancer une lecture
consommée ; exécution réelle ; IA dimensionnant ou déclenchant un ordre.

## 11. Journal §13
Hash du document, hash des données, version du code, graine, nombre de
tests déclarés, résultat brut, décisions — générés par la machine depuis
le pin, jamais saisis à la main. Incidents : addendum daté hors gel +
décision datée du décideur avant toute relance.

## 12. Plan de collecte forward (à joindre avant gel)
1. Nouveau cutoff ; export des bougies nécessaires (TF de la règle)
   via le provider MT5 read-only, à élévation égale Fincept/MT5.
2. Manifeste avec SHA-256 par fichier ; contrôle d'historique suffisant
   par instrument (exclusions déclarées).
3. Calibration de fréquence seule autorisée avant gel ; validation scellée
   (jeton) jusqu'à la lecture unique.
