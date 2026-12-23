# Chasse DX et suivi QSL · v1.0.17 WIP

## Démarrer

Dans **Chasse DX → Priorités**, saisir des cibles séparées par des virgules. Par exemple, `3Y0K, TM*, EA8, Japan` suit un indicatif, un préfixe, une entité par son préfixe principal et un pays par son nom CTY. La liste peut rester vide. L’ordre des trois catégories est réglable.

1. Liste personnelle.
2. DXCC jamais contactés dans le profil Wavelog, puis contactés sans confirmation.
3. Indicatifs spéciaux et expéditions du catalogue.

Si une cible relève de plusieurs catégories, la première dans l’ordre choisi l’emporte. Les entités inconnues sont exclues du calcul DXCC. Le fichier CTY.DAT configuré améliore la couverture du résolveur intégré.

**Démarrer la chasse** enregistre la liste et les priorités. L’armement reste séparé. La chasse démarre désactivée à chaque lancement. **Pause** suspend le suivi DX et permet de modifier la liste. La rotation et le trafic normal restent disponibles. **Arrêter** rétablit les options habituelles de réponse. Le suivi exclusif de l’onglet **Indicatifs spéciaux** reste disponible et remplace la chasse mixte.

## Pendant le trafic

Un spot FT8 PSK Reporter sert à choisir une bande en réception. L’appel exige un décodage WSJT-X local récent et admissible. Les appels directs restent prioritaires. Les règles de doublons, les exclusions SWR, la liste noire et le seuil de réception continuent de s’appliquer.

Quand le poste est armé, la chasse attend la fin du QSO, de la transmission finale et des demandes directes avant de changer de bande. Elle utilise les bandes autorisées, les fréquences FT8 configurées et, avec la gestion de puissance du poste, les profils disponibles confirmés par AP1. La bascule DX ne déclenche aucun accord. En l’absence de décodage exploitable au bout de 60 secondes sur la bande confirmée, la rotation configurée reprend. Le même indicatif ne peut plus provoquer de déplacement pendant cinq minutes. Un décodage local reste utilisable.

## QSL en attente

Renseigner l’URL, le jeton et le profil dans **Préférences → Journal et outils → Wavelog**. La lecture demande les autorisations `station:read`, `qso:read` et `confirmation:read`. L’envoi automatique de QSO reste indépendant.

La première ouverture de **QSL en attente** et le démarrage de la chasse lancent une synchronisation. **Actualiser Wavelog** force une nouvelle lecture, en plus de la périodicité Wavelog configurée. Le rapprochement porte sur le profil de station sélectionné, toutes bandes et tous modes. Une confirmation Wavelog, quel que soit le moyen, retire l’indicatif à la synchronisation suivante. Une liste incomplète ne remplace jamais la dernière liste valide. La priorité DXCC est suspendue en cas d’erreur.

Sélectionner un indicatif et cliquer sur **QRZ** pour ouvrir sa fiche. **Demandée aujourd’hui** inscrit la date locale. Double-cliquer sur la date ou la note pour les modifier. Ces annotations restent dans `qsl-notes.sqlite3` à côté des préférences, séparées par station, même après confirmation. Elles ne sont ni publiées ni incluses dans les sauvegardes de préférences. Aucune demande de QSL n’est envoyée par AutoPilot.
