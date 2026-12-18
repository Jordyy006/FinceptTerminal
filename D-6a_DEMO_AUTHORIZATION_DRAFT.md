# D-6a - Amendement borné à D-6 : exécution démo manuelle supervisée (BROUILLON NON SIGNÉ)

Statut : **SIGNÉ par le décideur le 2026-12-18** (voir §6). En vigueur
dans le périmètre borné ci-dessous jusqu'au 2027-03-31 sauf révocation.
Le reste de D-6 demeure intégral.

## 0. Autorisation déjà exercée (reproduction mot pour mot)

Le test démo du 2026-12-18 (un ordre Drift Switch 10, 0,13 lot, fermé par
ticket) a été autorisé par le message suivant du décideur, reproduit
verbatim :

> « j'autorise D-6 et H3 comme on pourra directement faire les test en Démo sans attendre 6 mois »

Contexte : envoyé le 2026-12-18, en réponse au rapport proposant les voies
d'utilisation immédiate (paper trading, tickets manuels, levée de D-6).
Aucune autre formulation d'autorisation d'exécution n'existe dans les
échanges au-delà des « GO » de session (lancements de collecte/tests),
qui ne mentionnent pas les ordres. Le présent brouillon demande une
autorisation **écrite et bornée** pour tout usage futur ; le test passé
est documenté, pas ratifié rétroactivement par ce texte.

## 1. Périmètre autorisé (si signé)

- **Compte** : uniquement un compte dont `trade_mode` égale la constante
  DEMO du package MT5 **et** dont login + serveur figurent dans les listes
  blanches d'environnement du poste (`FINCEPT_DEMO_ALLOWED_LOGINS`,
  `FINCEPT_DEMO_ALLOWED_SERVERS`). Tout compte réel est refusé par le code.
- **Instruments** : uniquement ceux de `FINCEPT_DEMO_ALLOWED_SYMBOLS`
  (décision n°3 ; à ce jour proposés : Volatility 75 (1s) Index,
  Drift Switch Index 10/20/30 - aucun autre sans modification signée).
- **Script manuel** : `demo_executor.py` lancé à la main par le décideur,
  un ordre à la fois, avec `--confirm-demo`, `FINCEPT_DEMO_EXEC_CONFIRM=1`
  et un `--intent-id` unique par intention.
- **Risque maximal par ordre** : 0,25 % du capital alloué (décision n°2 ;
  capital alloué par défaut 1 000 USD, soit 2,50 USD maximum par ordre),
  perte journalière du système ≤ 2 % du capital alloué.
- **Durée de vie de l'autorisation** : jusqu'au **2027-03-31** inclus,
  sauf révocation antérieure. Renouvellement par nouvelle signature.
- **Journal** : intentions et résultats dans le journal configuré par
  `FINCEPT_DEMO_JOURNAL` (hors dépôt), sans login en clair.

## 2. Ce que D-6 conserve intégralement

- Aucune exécution automatique, aucune boucle, aucun déclenchement depuis
  le scanner, le Monitor, les agents ou le paper tracker.
- Aucun compte réel. Aucun ordre sans SL/TP. Aucune réémission automatique
  après timeout/erreur (vérification d'idempotence obligatoire).
- Aucun lien avec la lecture de validation ni avec un candidat verrouillé :
  D-6a ne valide aucune stratégie et ne change ni N, ni α, ni le protocole gelé.
- Le passage à l'automatique ou à un compte réel requiert une levée de D-6
  distincte et postérieure à un statut `VALIDATED` (voir
  `FQI-002-11_EXECUTION_GAP.md`).

## 3. Révocation

Révocation immédiate par : (a) création du fichier kill-switch pointé par
`FINCEPT_DEMO_KILL_SWITCH`, ou `FINCEPT_DEMO_KILL=1` dans l'environnement,
ou (b) décision écrite datée du décideur versée au présent document.
Effet : tout envoi refusé ; les fermetures explicites restent possibles.

## 4. Mise à jour des décisions

Après signature : ajouter une entrée datée dans `SMC_02B_DECISIONS.md`
(référence D-6a + périmètre ci-dessus), sans rien changer d'autre à ce
fichier ni au protocole gelé.

## 5. Décisions numériques (prises le 2026-12-18)

| # | Décision |
|---|---|
| 2 | Capital alloué et % risque : **décidés par le décideur à chaque session de trading** (paramètres de lancement), défauts du script 1 000 USD / 0,25 %, plafonds durs du code inchangés (refus au-delà des gardes) |
| 3 | Liste blanche : Volatility 75 (1s) Index, Drift Switch Index 10/20/30. Plafonds : 1 position/symbole, 1 position simultanée (défaut code), perte journalière 2 % du capital alloué |
|   | Validité : jusqu'au 2027-03-31 inclus |

## 6. Signature

Décideur : Jordy (approbation par message du 2026-12-18 : « j'accepte le 1 »,
le point 2 relevant d'une décision par session, le point 3 délégué au choix
de l'agent dans les bornes proposées, fusions approuvées pour les PRs #10-#13)
Date : 2026-12-18

(En l'absence de signature, ce document n'autorise rien.)
