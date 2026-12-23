# D-6a-AUTO - Amendement mode automatique démo (BROUILLON, signature requise)

Statut : **SIGNÉ par le décideur le 2026-12-19** (« Oui, je signe » aux
bornes ci-dessous, stratégie Drift M5 retenue après méga-screening).
Il complète `D-6a_DEMO_AUTHORIZATION_DRAFT.md` (signé le 2026-12-18).
Validité : jusqu'au 2027-03-31, révocable par kill-switch ou décision écrite.

## Autorisation demandée

Le décideur autorise un mode **automatique borné** du script d'exécution
démo, uniquement dans les bornes suivantes :

- **Compte** : démo vérifié par le code (trade_mode == constante DEMO du
  package, login/serveur en whitelists d'environnement). Compte réel :
  refus automatique, aucun contournement.
- **Lancement** : commande explicite du décideur dans un terminal, avec
  **obligatoirement** `--capital-allocated` et `--risk-pct` fournis à
  chaque session (aucun défaut : le script refuse sans eux), plus la
  phrase interactive et la confirmation d'environnement existantes.
- **Stratégie déclencheuse** : une seule famille à la fois, choisie au
  lancement (`--detector drift|h3`) ; symboles limités à la whitelist
  D-6a (Volatility 75 (1s) Index, Drift Switch Index 10/20/30).
- **Bornes dures pendant la session** : un ordre à la fois en vol ;
  1 position/symbole ; perte journalière du système > 2 % du capital
  alloué ⇒ arrêt des envois ; drawdown cumulé ≥ 10 % du capital alloué
  ⇒ arrêt jusqu'à décision écrite ; kill-switch fichier/env honoré à
  chaque cycle ; SL/TP obligatoires ; jamais de renvoi aveugle
  (idempotence par intent-id).
- **Durée** : la session se termine à la commande du décideur, sur
  kill-switch, ou sur breach des bornes ci-dessus. Validité de
  l'amendement : jusqu'au 2027-03-31 (alignée D-6a), révocable à tout
  moment par écrit ou kill-switch permanent.

## Ce que cet amendement n'autorise pas

- Aucun compte réel, aucun dépassement des plafonds, aucun changement
  de stratégie/paramètres en cours de session.
- Aucun branchement scanner/Monitor/agents : le déclencheur lit les
  détecteurs directement sur les barres du courtier.
- Aucune affirmation de rentabilité : le mode auto démo est un outil
  d'apprentissage supervisé ; aucune stratégie n'est `VALIDATED`
  (H3 corrigé est rejeté en recalibration v2 ; Drift n'a pas encore
  de lecture de validation).

## Signature

Décideur : Jordy (approbation par message du 2026-12-19 : « Oui, je signe »,
bornes ci-dessus, stratégie Drift M5) Date : 2026-12-19
Capital et risque : **obligatoires à chaque lancement, sans défaut**
(les montants sont ceux fournis par le décideur à la session).
