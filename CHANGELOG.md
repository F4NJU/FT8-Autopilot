# Changelog de FT8 AutoPilot

## À paraître

- **Bandes chargées sur PC.** Traitement des nouveaux décodages par petits groupes, classement à la fermeture de la fenêtre et recherche accélérée des fréquences audio libres en CQ. Les protections et les priorités restent actives.
- **Interface.** Moins de mises à jour identiques, sélection conservée sur la carte et heure UTC du QSO préservée lors d’un nouveau spot.
- **Bilan et rotation.** Reprise ADIF, chronologie ALL.TXT et calcul de l’activité par bande accélérés. Les heures ADIF à 24 h sont rejetées. Correction du jour et de la nuit polaires dans le filtre de propagation.
- **Station.** Le diagnostic distingue un port CAT absent de la liste Windows d’un échec de vérification Hamlib. Le délai de lecture des paramètres reste borné même si la réponse arrive par fragments. **Dernier TX** compare le début et la fin des trames exploitables sans changer le niveau audio.

- **Régulation de puissance.** Une consigne entière que Hamlib tronque de 1 mW ne permet plus de revenir à un niveau audio qui a provoqué une surcharge. Vérification en simulation avec une consigne de 65 W et une puissance décroissante de 43 à 39 W.

- **Accord externe ATU-100.** L’avertissement précise le risque d’émission. Le délai de cinq secondes commence dès la demande de porteuse. Les confirmations tardives ou provenant d’un autre port ne permettent plus de reprendre le trafic. Option toujours désactivée par défaut.

- **Profils audio sur PC.** Une confirmation AP1 hors plage, issue d’une autre instance ou d’un autre port ne peut plus modifier le niveau. Une sauvegarde manuelle en attente expire après deux secondes. Une correction ALC tardive ou reçue après un changement de fréquence ne peut plus écraser le profil.

- **Décodages sur PC.** Les décalages DT ou DF invalides ne peuvent plus déclencher une réponse ou une relance de fin de QSO. Un DF aberrant ne peut plus bloquer le tracé du graphique. Le CQ continue d’éviter un signal dont seul le DT est invalide.

- **Réponses et CQ.** Les décodages sans mode reconnu ne prennent plus le mode du poste. Ils ne peuvent plus déclencher une réponse ou terminer un échange. Le choix du TX DF de CQ tient aussi compte des signaux explicitement marqués `FT8`.

- **Carnets sur PC.** AutoPilot écarte les notifications `QSOLogged` incomplètes et les horodatages Qt invalides avant leur enregistrement. Le contact valide suivant reste traité normalement.

- **Hamlib sur PC.** Une fréquence invalide ne peut plus confirmer le poste ou le changement de bande. Une consigne mal formée ou une coupure des mesures de puissance ou d’ALC en cours de trame bloque la hausse audio et la validation du profil. Les réductions de protection restent possibles.

- **Import ADIF.** La lecture par blocs et les écritures groupées accélèrent la synchronisation. Les fiches inachevées et les balises présentes dans les commentaires ne créent plus de faux doublons. Le filtre quotidien tient compte de la fin des QSO à cheval sur minuit UTC.

- **Simulation.** La chronologie de 24 h respecte la fin UTC choisie même après une interruption du trafic. La relecture de ALL.TXT réutilise les horaires communs aux décodages et les recherches de doublons, tout en vérifiant chaque créneau séparément.

- **Rotation.** Une bascule automatique en attente est annulée si le créneau UTC se ferme ou si la destination devient indisponible. AutoPilot contrôle aussi la fréquence et le PTT à la confirmation du profil des rotations pilotées par Hamlib.

- **Carnets.** Chaque reprise conserve son propre résultat, même si la tentative précédente se termine en retard. Le rattrapage Wavelog filtre les sélections répétées et reconnaît les modes FT8 et FT4 malgré les espaces superflus.

- **Fin du QSO.** Un ancien enregistrement ou un contact sur une autre bande ou dans un autre mode ne clôt plus l’échange en cours. Un RRR ou RR73 tardif ne relance plus le 73. AutoPilot demande l’arrêt si le retour en réception reste sans confirmation après un RR73 enregistré pendant l’émission.

- **Réponses et CQ.** Les appels en attente expirent au changement de fréquence, de mode ou d’instance WSJT-X. AutoPilot filtre les décodages hors session et respecte aussi les délais de reprise pour les indicatifs rares.
- **Protections.** Les exclusions ROS restent prioritaires sans profil automatique. Les modes CQ, MIX et alternance vérifient également le cadran CAT avant les réponses.

- **Repli après ROS élevé.** AutoPilot attend aussi la coupure de **Enable Tx** avant l’accord. Le repli respecte les bandes autorisées, l’ordre programmé et les créneaux UTC. La reprise vérifie la réception, la fréquence et, si activé, le profil audio AP1 de la nouvelle bande. Une confirmation manquante bloque la reprise sans effacer les exclusions.

- **Diagnostic anonymisé.** Le ZIP distingue les délais PTT dépassés, les refus et les erreurs de liaison. Il compte aussi les retours en réception confirmés après un échec.

- **FTX-1.** L’arrêt PTT part immédiatement. La réponse bénéficie d’une marge limitée et le journal distingue son délai de celui de la relecture du PTT.
- **Régulation.** Si le ROS ne peut pas être vérifié pendant l’émission avec la protection active, la trame ne peut plus autoriser une hausse audio ou valider le profil.

- **Fin d’essai.** Le banc reconnaît désormais l’arrêt programmé après le dernier contact et vérifie toujours le retour en réception et la coupure du PTT.

- **Diagnostic FTX-1.** L’option `--power-trace` de l’essai supervisé permet de comparer puissance, ALC, ROS et indicateurs bruts d’alimentation au fil de chaque trame.

- **Régulation FTX-1.** Au départ protégé mémorisé, deux trames FT8 nettement sous la consigne et vérifiées peuvent autoriser une première hausse de 0,2 dB au maximum. Le journal donne les puissances minimale, médiane et maximale par trame.
- **Essai supervisé en arrière-plan depuis les sources Windows.** Contrôle RX par défaut, réponses FT8 sur une seule bande sur autorisation explicite, comparaison des consignes CAT et Hamlib, arrêt sur watchdog, anomalie ou limite de durée. La commande `--stop` retrouve le profil actif, même après migration.
- **Watchdog TX de WSJT-X.** Après une coupure, AutoPilot attend la confirmation RX avec TX désactivé et laisse passer une période avant de rappeler. Si la confirmation manque ou que le TX repart pendant la pause, il redemande l’arrêt et se désarme. La pause s’applique aussi aux appels directs et aux stations rares, même si WSJT-X indique déjà le retour en réception lors de l’alerte.

- **FTX-1 Optima.** Correction du wattmètre SPA-1 avec Hamlib 4.7.0 à 4.7.2. Le test ROS journalise la valeur brute RM5 et les watts estimés. La coupure au-delà de 5,5 W reste active.

- **Test ROS manuel.** Le journal PC conserve la puissance, le ROS brut, le temps écoulé et le motif de rejet, même si le test s’arrête au premier relevé. Les seuils de protection et les délais restent inchangés.

- **Accord du FTX-1.** Lecture du ROS sous porteuse toutes les 200 ms si possible. Au-delà de 400 ms entre les relevés finaux ou avant la détection de la chute de puissance, les mesures anciennes sont écartées. Si les preuves manquent, le trafic s’arrête sans exclure la bande. Le journal indique le temps de lecture CAT et les intervalles trop longs.

- **Arrêt du trafic.** F12 agit aussi pendant la confirmation d’armement sur PC. AutoPilot annule les actions en attente, demande HaltTx et contrôle séparément le PTT quand Hamlib le permet.
- **FTX-1.** Une forte baisse d’audio confirmée par AP1 peut donner lieu à un départ protégé après trois TX stables, sans effacer la référence. Un échec d’envoi ou une absence de confirmation du profil bloque la reprise, y compris après un changement manuel de bande.
- **Fin de QSO.** Les indicatifs entre chevrons sont reconnus dans le dernier 73. Les répétitions ne peuvent plus laisser le logiciel bloqué en fin d’échange. Un délai expiré ne crée aucun QSO.
- **Diagnostic.** Motif par décodage, chronologie locale des échanges FT8 dans ALL.TXT et trois minutes de codes d’événement dans le ZIP. Le menu Signaler sépare l’export local du formulaire GitHub. Les sélections en réception, logiciel désarmé, ne remplacent plus les vrais incidents.
- **Windows.** Démarrage de Hamlib plus fiable avec contrôle du port série et du débit. Fermeture normale de la copie de WSJT-X lancée par AutoPilot.

## [v1.0.41](https://github.com/F4NJU/FT8-Autopilot/releases/tag/v1.0.41) — 28 décembre 2026

### CQ et répétitions FT8

- Dans **CQ → Rythme CQ**, réglez l’écoute initiale, l’intervalle entre deux CQ, la taille de la série et la pause. La console indique le prochain créneau possible et la progression de la série. Les valeurs par défaut restent inchangées.
- En **CQ et appels directs**, les CQ et QRZ restent utiles au choix du TX DF sans apparaître comme candidats.
- **Réponses → Appels et répétitions FT8** regroupe la durée de conservation des appels directs, les nouvelles limites facultatives pour l’appel initial et les étapes du QSO, les cycles sans progression et les répétitions du 73. Un décodage récent reste nécessaire.

### FTX-1 · Réapprentissage ALC

- Après une baisse automatique d’au moins 1,2 dB par rapport à la référence, trois émissions stables dans la cible peuvent valider le nouveau niveau confirmé par AP1. La console affiche la progression.
- Une puissance encore faible ne valide pas le profil. Trois émissions faibles comparables sans pic permettent une remontée limitée à 0,1 dB. Les protections contre la surcharge et le ROS restent actives.
- Les modifications manuelles, les confirmations tardives et les mesures incohérentes ne servent pas à réapprendre un profil.

## [v1.0.40](https://github.com/F4NJU/FT8-Autopilot/releases/tag/v1.0.40) — 27 décembre 2026

### Chasse DX, diagnostic TX et simulation

- La **Chasse DX multibande** conserve le dernier spot de chaque indicatif sur chaque bande. Le choix tient compte de vos priorités, de la fraîcheur et des exclusions. Un décodage local reste obligatoire avant tout appel.
- Le suivi des **incidents TX** conserve automatiquement jusqu’à cinq chronologies par session dans le diagnostic anonymisé. Le suivi est passif et ne relance jamais une émission.
- La **simulation personnalisée** applique vos filtres, priorités et cibles DX actuels. Elle vérifie les doublons en lecture seule dans le carnet local en excluant les QSO postérieurs au créneau rejoué.

- Sur PC et Android, **Décisions** suit le mode, l’attente, les refus, Enable Tx, le TX et le retour RX signalés par WSJT-X. Le PTT est affiché si disponible. Le ZIP anonymisé ajoute les étapes sous forme de booléens.
- **Chasse DX** distingue un décodage local récent des spots par bande. L’état HamQTH indique les retards et une connexion MQTT silencieuse est relancée pendant la chasse.
- **Bilan** ajoute le rendement des CQ et les QSO terminés ou abandonnés par bande. La simulation rejoue les choix de réponse sur ALL.TXT sans commande radio.
- **Android** propose une veille en lecture seule avec notification permanente et arrêt explicite. Elle ne renouvelle pas l’armement distant. L’accès privé via Tailscale est conservé.
- Les essais sur poste et téléphone restent à effectuer selon la [fiche station](docs/TESTS_STATION.md).

## [v1.0.39](https://github.com/F4NJU/FT8-Autopilot/releases/tag/v1.0.39) — 27 décembre 2026

### Chasse DX sans clé

- Le calendrier public afu.tools est croisé avec les spots FT8 HamQTH et PSK Reporter. Une clé existante reste facultative pour l’historique.
- La chasse mixte vérifie HamQTH environ chaque minute. Les doublons sont regroupés et la source du signalement apparaît pendant l’écoute. Les bandes autorisées, les protections et l’exigence d’un décodage local sont conservées.
- En cas de panne, les autres sources continuent de fonctionner. Le cache ne sert pas de nouveau spot.
- À vérifier en station, le suivi d’une cible sur une autre bande après un QSO et le retour à la rotation sans décodage.

### CQ, diagnostics et compagnon AP1

- En recherche automatique, les périodes paires et impaires sont analysées séparément. La marge minimale reste de 90 Hz sur la séquence TX et de 150 Hz sur les deux en TX DF fixe.
- Deux minutes sans TX DF utilisable peuvent avancer la rotation si elle est active. Une bande sans décodages suffisants ne déclenche pas ce départ anticipé.
- Le PC et Android précisent les délais, marges et raisons des refus. Le prochain créneau reste conditionnel.
- Le lancement vérifie le chemin de WSJT-X et la copie AP1 fournie. En cas d’alerte, **Utiliser la version intégrée** prépare le prochain démarrage sans fermer de programme.
- À vérifier en station sur bande chargée, sur le téléphone et avec une ancienne instance WSJT-X en réception.

### Armement sur PC

- Le bouton Armer suit l’onglet affiché et indique le mode avant confirmation. Réponses quitte le CQ, Chasse DX lance ou reprend la chasse et CQ utilise le sous-mode sélectionné.
- Consulter les onglets pendant un QSO conserve le mode actif. Les réglages CQ ne redémarrent plus le moteur et préservent les exclusions ROS. Sur Android, Trafic conserve la main sur les armements à distance.

### Bandes et contrôle ROS depuis Android

- Changement de bande FT8 sans armement, choix et ordre des deux listes de rotation, durée programmée et conservation des créneaux UTC et exclusions ROS.
- Filtres de réponse, priorité et mise à l’écart temporaire des stations décodées.
- Contrôle ROS en lecture seule, réinitialisation sans réarmement et mesure expérimentale séparée sur FTX-1. Arrêt TX disponible sur les deux appareils. La mesure émet après confirmation, avec vérification de la consigne à 5 W maximum et demande d’arrêt sous deux secondes.
- À tester devant le poste sur charge adaptée. Vérifier la puissance réelle, le retour RX, la restauration de puissance et le changement de bande sans accord. Aucun essai RF réel effectué pour cette version.

## [v1.0.38](https://github.com/F4NJU/FT8-Autopilot/releases/tag/v1.0.38) — 26 décembre 2026

### Pilotage Android · v1.0.38

- Liaison privée en lecture seule par défaut, QR à usage unique et reconnexion chiffrée après redémarrage ou mise à niveau. Autorisation et révocation sur le PC.
- Tableau de bord, décodages, alertes au premier plan, commandes de trafic, rotation, priorités et chasse DX. Après un armement distant, le PC demande l’arrêt TX et se désarme après huit secondes sans liaison.
- Recherche automatique des mises à jour Android au lancement. Vérification du téléchargement et de la signature avant confirmation.
- À tester en station avec surveillance directe du poste. Vérifier la caméra, le VPN en 4G, la reprise après coupure et le retour effectif en réception. Tester la mise à jour intégrée dès la prochaine publication Android.

### Version AP1 connectée · v1.0.37

- Le bandeau affiche **AP1-CQ1-R1** en vert quand l’instance WSJT-X connectée annonce la révision attendue. Un point d’exclamation orange signale une révision différente ou inconnue. Le survol indique les deux révisions et la marche à suivre.
- Le voyant se réinitialise à la déconnexion ou après 35 secondes sans nouveau signal de présence. L’avertissement de version n’interrompt pas le trafic.
- À tester en réception sur la station, vérifier le voyant après redémarrage de WSJT-X et comparer l’infobulle à la révision du journal de session.

## [v1.0.36](https://github.com/F4NJU/FT8-Autopilot/releases/tag/v1.0.36) — 26 décembre 2026

### Nouveautés après mise à jour · v1.0.36

- Au redémarrage après une mise à jour lancée dans AutoPilot, **Voir les nouveautés** ouvre le journal de la version installée. **Fermer** permet de passer cette étape sans rappel au prochain démarrage.
- Les notes sont disponibles hors ligne en français et en anglais, y compris depuis **À propos → Voir les nouveautés**.
- À vérifier lors de la prochaine mise à jour Windows depuis l’application, avec un profil actuel et un ancien profil WSJTX-AutoPilot.

### Apprentissage des profils du FTX-1 · v1.0.35

- À l’armement et lors des changements de bande, un profil absent peut être appris avec AP1, Hamlib, la protection ROS et la régulation ALC. Les profils existants restent prioritaires.
- Le niveau initial est atténué et confirmé en réception. L’apprentissage utilise uniquement le trafic normal. L’interface indique le profil provisoire et les bandes écartées.
- Les corrections provisoires restent en mémoire jusqu’à validation de la puissance, de l’ALC, du ROS et du PTT. Si les mesures sont incohérentes, la rotation reprend sur une autre bande après retour en réception confirmé. Les sécurités du poste restent prioritaires.
- Essai station à faire sous surveillance — passer du 15 m au 10 m sans profil, vérifier le niveau provisoire, les mesures en émission puis le profil enregistré et son rappel au passage suivant.

### Réponses au CQ et sélection des stations · v1.0.34

- Correction des réponses directes après un CQ confirmé. Un appel frais dans la période suivante peut lever le délai lié à une station précédemment occupée. Les blocages consécutifs à un abandon et les conflits de la même période restent actifs.
- Le compagnon AP1-CQ1-R1 prend en compte les réponses directes standard avec **Quick Call** actif même si **Hold Tx Freq** est décoché. La commande UDP Reply est limitée à la boucle locale et à l’instance correspondante. Le paquet inclut les sources modifiées.
- **MIX** répond aux CQ locaux admissibles et peut appeler CQ quand la collecte est terminée sans candidat. Le CQ pur et l’alternance conservent leurs cadences.
- Le diagnostic CQ affiche les émissions confirmées sur cinq minutes, les motifs d’attente, les plages audio estimées et la fin du décodage.
- Les priorités temporaires s’ajoutent dans l’ordre. Les exclusions acceptent préfixes, suffixes, entités et continents.
- À tester sur la station, sous surveillance — réponse au premier appel après un CQ, confirmation TX puis retour RX, MIX sur bande chargée et retrait individuel des priorités.

### CQ et choix du TX DF

- L’onglet **CQ** de la fenêtre principale regroupe le mode de trafic et la recherche du TX DF, auparavant dans les préférences de réponse. La case **Activer le CQ automatique** donne accès aux trois modes CQ. Décochez-la pour revenir aux réponses ordinaires. Les choix enregistrés sont conservés. Une fois armé, les commandes sont verrouillées et le suivi affiche l’état, le dernier TX DF, la série et la prochaine parité.
- En **CQ et appels directs**, les spots PSK Reporter des indicatifs rares et des DXCC non confirmés restent informatifs. Ils ne détournent plus la rotation. Une priorité temporaire ne déclenche plus de réponse au CQ d’une autre station. Les appels directs restent acceptés.
- Après trois CQ sans réponse, AutoPilot écoute pendant 30 s après la fin du dernier créneau TX et change de parité. Une réponse directe admissible remet le compteur à zéro et annule la bascule. Le mode alterné conserve son cycle réservé aux réponses ordinaires.
- Avant chaque CQ, il faut au moins deux périodes paires et deux impaires avec décodage fiable, dont la dernière période terminée. Une arrivée en cours de période ne suffit plus. L’historique de 120 s peut s’étendre à 135 s à la bascule.
- Le TX DF fixe et le réglage initial exigent 150 Hz de marge. En recherche automatique, AutoPilot peut sélectionner le meilleur emplacement à partir de 90 Hz et le conserve tant que cet écart reste disponible, même quand la parité change. Sans place, il indique pourquoi il attend.
- Le journal indique le TX DF précédent, le choix effectué, le décodage le plus proche et l’écart. Les signaux visibles uniquement sur le waterfall restent à surveiller en station.

### Bande de départ

- Après ouverture de la liaison, AutoPilot demande la fréquence à WSJT-X si elle manque. Il ignore les anciens décodages renvoyés avec cette demande.
- Avec une bande de départ sélectionnée, le bouton **Armer** attend la fréquence jusqu’à 15 secondes avant de demander confirmation. L’attente est annulable et ne déclenche aucun armement automatique.
- À vérifier en réception après un changement de réglages, en particulier le départ du 15 m vers le 20 m et le chargement du profil de destination.

### Accord automatique et protection ROS

- Le FTX-1 est interrogé plus souvent pendant l’accord. AutoPilot attend au moins une demi-seconde de retour stable en réception et contrôle le PTT avant de décider.
- Si le FTX-1 coupe la porteuse juste avant de signaler la fin de l’accord, AutoPilot conserve les mesures RF pendant une seconde au maximum à compter de la dernière mesure sous porteuse. Une nouvelle porteuse démarre une série distincte. Les valeurs à 0 W ne participent jamais à la décision.
- Deux mesures finales consécutives sous porteuse doivent atteindre ou dépasser le seuil pour exclure la bande. Deux valeurs sous le seuil permettent la reprise. Si elles manquent ou se contredisent, AutoPilot se désarme sans exclure la bande ni relancer l’accord.
- Le journal conserve les dernières valeurs dans leur ordre de lecture. Les essais sur le poste restent à faire lors d’un incident naturel, sans provoquer de ROS élevé.

## [v1.0.24](https://github.com/F4NJU/FT8-Autopilot/releases/tag/v1.0.24) — 26 décembre 2026

### Sélection, bilan et CQ expérimental

- En CQ et en alternance, émission et rotation limitées aux fréquences principales FT8, même avec une fréquence personnalisée. AP1 vérifie indépendamment chaque demande de CQ. Un passage manuel sur une secondaire désarme AutoPilot.
- Classement par score, meilleur signal ou distance entre locators. Seuil minimal facultatif pour les CQ.
- Exclusions indépendantes pour les initiatives et les appels reçus. L’ancienne liste noire reste valable dans les deux sens.
- Âge et motif de retrait des appels en attente, fiche QRZ sur clic, derniers reports et médiane des écarts reçu − envoyé.
- Deux modes CQ FT8 facultatifs avec AP1-CQ1 sur le même PC. Une seule émission par demande, pause après trois essais et recherche audio facultative sur les décodages récents.
- À vérifier en station, le Tx6 standard, la coupure après une période, la prise en compte des appels directs, l’alternance et la marge audio sur le waterfall.

### Trafic et chasse DX

- Un clic droit sur un décodage permet de donner la priorité à une station jusqu’à son enregistrement, au retrait manuel ou au désarmement. Les appels directs et les filtres restent prioritaires.
- **Arrêter après ce QSO** laisse finir le contact et la séquence finale avant de désarmer. L’arrêt immédiat reste accessible.
- La rotation programmée accepte un créneau quotidien par bande en UTC, y compris à cheval sur minuit. En dehors des horaires disponibles, AutoPilot attend en réception.
- La liste personnelle accepte les champs et carrés Maidenhead, par exemple `@JN` et `@JN29`. Un spot distant peut guider l’écoute, seul un décodage local permet d’appeler.
- À tester en station, le dernier 73, la fin de créneau pendant un QSO, le retrait de la priorité après enregistrement et le locator de la station émettrice.

### Rotation après émission

- La rotation programmée et la rotation selon l’activité attendent deux secondes après le retour en réception. Avec Hamlib, AutoPilot relit la fréquence du poste à la confirmation de WSJT-X.
- En cas de désaccord persistant, une seule relance via WSJT-X AP1 est possible si la liaison est récente, le PTT au repos et les fréquences cohérentes avec la bascule. Les réponses restent bloquées durant la vérification. Sans confirmation, AutoPilot se désarme.
- Les scénarios 40 → 20 m et 40 → 15 m ont été simulés. Le délai et la concordance des cadrans restent à vérifier en station.

### Régulation ALC et puissance

- Avec une ALC normale, le niveau audio reste stable de 85 à 103 % de la consigne, soit 42,5 à 51,5 W pour 50 W demandés.
- Trois émissions faibles consécutives et comparables sont nécessaires avant une hausse. Près de la cible, le pas ordinaire passe à 0,1 dB.
- La console distingue pic isolé, pics intermittents et saturation prolongée. Une saturation prolongée fait baisser l’audio dès le retour en réception, même si la puissance est basse.
- Le profil de bande conserve le niveau validé. La régulation évite de revenir au réglage qui a provoqué une surcharge pendant la session.
- À vérifier sur le poste lors d’une session surveillée, notamment la stabilité autour de 43 W pour 50 W demandés et le rappel du profil au retour sur la bande.

## [v1.0.20](https://github.com/F4NJU/FT8-Autopilot/releases/tag/v1.0.20) — 23 décembre 2026

### Station, armement et suivi DXCC

- L’**Assistant de station** détecte les profils WSJT-X et AP1, le poste configuré et les ports visibles. Il propose l’indicatif et le port UDP au premier démarrage et reste accessible dans les préférences.
- Les refus d’armement et les confirmations de fréquence ou de profil TX manquantes indiquent le contrôle à effectuer.
- Après une veille ou une perte de liaison, AutoPilot réessaie la connexion UDP ou CAT. Il attend des données fraîches après une coupure WSJT-X et reste désarmé. Les exclusions pour ROS sont conservées.
- La rotation selon l’activité tient compte du temps d’écoute et de la récence des décodages. Une infobulle indique la durée observée et le nombre moyen de stations par minute.
- **Chasse DX → DXCC** affiche les entités contactées, confirmées et en attente par bande et au total. Les confirmations sont associées au QSO concerné.

### Distribution et contrôles

- La CI Windows utilise l’archive AP1 publiée et vérifie son SHA-256 avant extraction.
- L’[inventaire AP1](docs/AP1-INVENTORY.json) relie les binaires aux notices et sources. La vérification de l’installateur refuse les bibliothèques modifiées ou non référencées. Le test de migration Windows utilise des profils et des raccourcis isolés.
- Les [essais en station](docs/TESTS_STATION.md) restent à réaliser sur le poste, notamment le départ FT8, les profils ALC, l’accordeur interne, la chasse DX, la reconnexion et l’envoi aux carnets.

### Nom et mise à jour

- **FT8 AutoPilot** devient le nom unique dans l’interface, l’installateur Windows, les raccourcis, les mises à jour et les guides. Les nouvelles installations utilisent `FT8-AutoPilot.exe` et `FT8-AutoPilot-Setup.exe`.
- Les mises à jour conservent les dossiers existants. Une copie identique de l’installateur reste disponible sous l’ancien nom pour les clients jusqu’à la v1.0.18.
- Le [guide français](README.md) et sa [traduction anglaise complète](README.en.md) disposent chacun d’un bouton de langue en haut de page.

### Vérifications

732 tests automatisés réussis et 264 départs FT8 simulés via CAT ou UDP. La migration de la v1.0.18 à la v1.0.19 a été testée dans un environnement Windows isolé. Les contrôles UDP locaux et la comparaison Wavelog en lecture seule ont été effectués sans émission.

## [v1.0.18](https://github.com/F4NJU/FT8-Autopilot/releases/tag/v1.0.18) — 23 décembre 2026

### Bande de départ FT8

- Un sélecteur **Départ** apparaît au-dessus d’**Armer**. Laissez **Actuelle** pour conserver la fréquence du poste ou choisissez une bande, même hors de la liste de rotation. La sélection seule ne commande pas le poste.
- En mode FT8 et en réception, confirmez l’armement pour lancer le QSY. Si vous choisissez **20m** depuis 14,250 MHz, AutoPilot demande 14,074 MHz par défaut. La fenêtre de confirmation affiche la fréquence prévue.
- AutoPilot attend la confirmation de WSJT-X et, si nécessaire, celle du profil TX de destination avant le premier appel. Il se désarme si la confirmation manque.
- Le délai de rotation commence sur la bande confirmée. Votre mode de fonctionnement, la liste de rotation et les exclusions pour ROS sont conservés. Le QSY de départ ne lance aucun accord automatique.

### Interface et documentation

- Le bouton **ⓘ** ouvre **À propos** en français ou en anglais, avec les sources d’AutoPilot et du moteur AP1, les crédits et les licences installées.
- Le README propose une présentation et un guide rapides, suivis de la présentation complète et du guide détaillé.
- L’installateur inclut les notices du moteur et les textes des principales licences tierces. La préparation de la release vérifie la correspondance de l’exécutable AP1 avec la référence documentée.

### Vérifications

720 tests automatisés réussis et 264 départs simulés via Hamlib et UDP. Le QSY de départ reste à valider sur un FTX-1 réel. Pour ce premier essai, inhibez matériellement l’émission et vérifiez la fréquence, le profil TX et le délai avant la première rotation.

[Comparer avec la v1.0.17](https://github.com/F4NJU/FT8-Autopilot/compare/v1.0.17...v1.0.18)
