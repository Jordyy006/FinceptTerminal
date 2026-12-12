# PRE-FNCPT-001 - addendum de provenance (hors gel)

Date : 2026-12-12

## Qualification de la signature

Les valeurs portées au protocole gelé (`a9d0b11`) sont des **propositions de
l'agent acceptées tacitement** par le décideur, et non une validation explicite,
champ par champ. La mention « signed by the decider's written instruction »
signifie : instruction écrite du décideur de figer le protocole ; elle ne
signifie pas que chaque valeur a été revue individuellement.

## Ce qui n'est pas modifié

Les paramètres, périodes, coûts et critères restent exactement ceux du gel. Les
cinq fichiers gelés ne sont pas touchés : leurs SHA-256 dans le manifeste de gel
restent la preuve d'immutabilité.

## Ouverture de la validation

L'ouverture de la tranche de validation n'est pas implicite : elle reste une
décision consignée sur instruction écrite du décideur, après vérification du
harnais de mesure sur la calibration.

## Portée

Cet addendum est un fichier hors gel. Sa valeur SHA-256 est consignée dans
`PRE-FNCPT-001_PROVENANCE_ADDENDUM.sha256`, et le tag `pre-fncpt-001-v1`
identifie l'ensemble gelé + addendum.
