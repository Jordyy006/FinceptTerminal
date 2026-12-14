# PRE-FNCPT-002 — Questions ouvertes et décisions requises (avant gel)

## Décisions du décideur

1. **Univers précis** : liste synthétique admissible (Volatility/Crash/
   Boom/Step/Jump — seuils de profondeur) ; marchés réels (FX majeurs,
   XAUUSD, actions oui/non) et sous-familles rapportées séparément.
2. **Hypothèses retenues** : quelles fiches du registre passent en tests
   primaires (proposition : au plus 1 test poolé par univers) ; les
   autres restent descriptives.
3. **Seuils gelés** : trades minimum par test, drawdown limite, alpha
   familial et N total (001 inclus), simulations de bruit, horizon,
   fenêtre d’entrée, buffer ATR, facteur de stress des coûts.
4. **Collecte** : autoriser la collecte forward (période, TF, profondeur)
   après gel du protocole ; confirmer le schéma d’export et la rédaction
   des identifiants de compte.
5. **Fenêtres temporelles** : dates UTC calibration/embargo/validation
   de la nouvelle collecte, disjointes de toute donnée déjà lue.

## Questions méthodologiques

6. Définition observable de la liquidité sur indices synthétiques
   (générateurs) : le sweep y a-t-il un sens testable distinct du bruit
   du générateur ?
7. Regroupement des sous-familles réelles (FX/métaux/actions) : justification
   en calibration uniquement, jamais après validation.
8. Le benchmark simple (suivi de tendance) suffit-il comme référence
   d’apport du SMC, ou faut-il un second benchmark ?

## Bloqueurs d’exécution (hors protocole)

9. CI manuelle sur le HEAD courant à confirmer par SHA de run.
10. Rendu NO_EDGE vérifiable seulement avec une vraie qualification Monitor.
11. Tests live agents (20 runs) : résultats à rendre persistants d’abord.
12. Jeton MCP exposé à régénérer dans l’app (déjà signalé).

## Interdits rappelés

Aucun gel sans les décisions 1–5 ; aucune lecture de validation 001 ou
002 avant la porte unique ; aucun code d’ordre (D-6) ; aucun commit de ce
brouillon sans revue du rapport FQI-002-01.
