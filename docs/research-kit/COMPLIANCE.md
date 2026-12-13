# Notes de conformité — Deriv / AGPL-3.0 (recherche web du 2026-12-13)

Résumé factuel avec citations, **sans conseil juridique**.

## Deriv — « Trading terms » (version R26|03, mise à jour 20/08/2026)
Source : https://deriv.com/terms-and-conditions/trading-terms

- §1.4 : l'usage d'un fournisseur tiers (ex. MT5) engage la responsabilité
  de l'utilisateur pour la sécurité du compte.
- §6 « Abnormal trading activity and resource abuse » : Deriv peut agir, à
  sa seule discrétion, si l'activité dépasse sa tolérance intégrée —
  notamment redistribution du flux Deriv, surutilisation des ressources,
  requêtes/trafic excessifs. Conséquences énumérées §6.2.1–6.2.7 :
  suspension/fermeture de trading, blocage IP, coupure de connexion,
  inversion de trades, liquidation, fermeture permanente, révocation de
  fonds, avec ou sans préavis selon le cas.
- §7 « Expert Advisor » : définition (§7.1 : programme via terminal
  automatisant le trading), fonctions permises listées (§7.2 : alertes,
  exécution automatique, ajustement SL/TP, trailing stops), §7.3–7.5 :
  tester en démo d'abord, usage à ses risques, utilisateur seul responsable
  des résultats de l'EA, Deriv neutre et tiers développeurs des EA.
- §1.16 : erreurs de flux/latence de pricing — Deriv peut annuler/inverser/
  amender ; interdiction d'abuser ou d'arbitrer ces erreurs à profit.

Limites de cette lecture : les expressions exactes « spam orders » /
« latency exploitation » ne figurent pas telles quelles dans les §§6–7
récupérés ; les « Terms and Conditions for API users » distincts (référencés
par la FAQ API Deriv) n'ont pas pu être extraits dans cette passe. Une
variante « General terms » pour l'entité UAE (U25|03, 19/02/2025,
https://docs.deriv.ae/tnc/ae/general-terms.pdf) impose une licence
« personal use » (§3.2) — entité distincte, ne pas généraliser sans vérifier
les conditions applicables au compte concerné.

Lecture factuelle pour le poste actuel : l'usage est local, personnel et
read-only (flux consulté, aucun EA exécutant, aucune redistribution) ;
les risques textuels à éviter sont ceux du §6 (redistribution du flux,
requêtes excessives/surutilisation) et du §1.16 (arbitrage d'erreurs).

## AGPL-3.0 (texte officiel, https://www.gnu.org/licenses/agpl-3.0.html)
- Usage privé sans transfert de copie : pas de « convey » (§0) ; permission
  illimitée d'exécuter (§2).
- Distribution (§§4–6) : notices de licence conservées, modifications
  signalées avec date, œuvre dérivée licenciée sous AGPL-3.0 dans son
  ensemble, code source correspondant fourni pour l'objet.
- §10 : aucune restriction supplémentaire sur l'exercice des droits ;
  §11 : licence de brevets des contributeurs ; §7 : ajouts limités aux
  seuls termes énumérés.
- §13 (réseau) : une version modifiée offerte à des utilisateurs distants
  via un réseau doit leur proposer de recevoir le code source correspondant,
  gratuitement, par un serveur réseau.

Lecture factuelle pour le poste actuel : usage personnel local sans
distribution ni offre réseau — les obligations de fourniture de source ne
sont pas déclenchées par cet usage ; elles le seraient en cas de
distribution du fork modifié ou d'hébergement pour des clients.

## Licence du dépôt et marques (ajout 2026-12-13)

Le README de `main` indique que ce dépôt ouvert reste sous AGPL-3.0 et
qu'une édition Enterprise propriétaire distincte est vendue séparément
(README.md:14,36,103-111 de `main`). Aucune licence commerciale séparée
pour ce dépôt n'est proposée dans ces pages. Les noms « Fincept » et
« Fincept Terminal » doivent être traités comme des marques : tout
produit fork, dérivé, rebaptisé ou commercial exige une autorisation
écrite préalable de Fincept. En conséquence, le nom « Fincept Quant
Intelligence » ne doit pas être commercialisé sans cet accord écrit ;
l'usage actuel reste personnel, local et sans redistribution.

## Exposition du login démo (ajout 2026-12-13)

Le login du compte Deriv-Demo de mesure figure dans
`docs/protocol/account_and_instrument_specs.json` (fichier gelé de
PRE-FNCPT-001 : toute modification casserait le manifeste de gel, il est
donc conservé tel quel) et figurait dans `AUDIT_PHASE2.md`, où il est
rédigé le 2026-12-13 sur les trois branches. Compte démo sans fonds ;
aucun mot de passe n'a été trouvé dans le dépôt lors de l'audit
(recherche limitée aux mentions « investor » dans docs/ et
`data_providers/`). L'historique Git conserve l'identifiant dans les
anciens commits : aucune réécriture d'historique n'a été effectuée.
