# FQI-002-06 — Matrice de portes G0/G1/G2 et autorisations manquantes

| Porte | Exigence | État | Autorisation manquante |
|---|---|---|---|
| G0 CI | Run `build-cpp.yml` rattaché au SHA gelé | Vert rapporté sur antérieur ; SHA du run à fournir | Lancement manuel par le décideur |
| G0 Sécurité | Jeton MCP régénéré ; config temporaire supprimée | Config locale supprimée ; jeton à régénérer dans l’app | Action décideur |
| G0 Branches | Protection de `main` | Non activée | Décision + réglage GitHub |
| G1 Protocole | Dates UTC calibration/embargo/validation | Non fixées (intentionnel avant preuves) | Décision après sonde |
| G1 Protocole | N par périmètre avec dépendance | Sensibilités calculées ; valeurs à figer | Approbation écrite |
| G1 Protocole | Seuil coût/stop | Candidat 0,15 R à tester en calibration | Approbation au gel |
| G1 Protocole | Comptage H1 (N=5 ou 6) | Ouvert | Décision explicite |
| G1 Collecteur | Preuves fixture (04A) | Fait (18/18) | — |
| G2 Collecte | Adaptateur MT5 réel audité | Non écrit (interdit sans autorisation) | Autorisation distincte post-gel |
| G2 Collecte | Sonde horodatage (profondeur) | Non exécutée | Autorisation distincte |
| G2 Collecte | Collecte forward puis calibration | Non démarrée | Gel + autorisation collecte |
| G3 Validation | Lecture unique après verrouillage candidat | Non démarrée | Instruction datée du décideur |

Aucune porte n’est franchie par ce document. D-6 reste intégrale :
aucun ordre, aucune exécution, aucun merge.
