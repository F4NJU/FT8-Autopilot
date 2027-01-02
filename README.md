# FT8 AutoPilot

[![Read the guide in English](docs/assets/english.svg)](README.en.md)

**Windows + Android · FT8 et FT4 · WSJT-X AP1 intégré · Français / English**

[**FT8 AutoPilot v1.0.44 — WIP**](https://github.com/F4NJU/FT8-Autopilot/releases/tag/v1.0.44) · 2 janvier 2027 · [Changelog](CHANGELOG.md)

[**Télécharger l’installateur Windows**](https://github.com/F4NJU/FT8-Autopilot/releases/latest/download/FT8-AutoPilot-Setup.exe) · [APK Android v1.0.44](https://github.com/F4NJU/FT8-Autopilot/releases/download/v1.0.44/FT8-AutoPilot-Android.apk) · [Sommes SHA-256](https://github.com/F4NJU/FT8-Autopilot/releases/tag/v1.0.44)

Le moteur intégré est un fork non officiel de WSJT-X Improved PLUS. [Sources modifiées AP1-CQ1-R1](https://github.com/F4NJU/FT8-Autopilot/releases/download/v1.0.44/AP1-CQ1-source.zip) · [Crédits et licences](docs/THIRD_PARTY.md)

[Présentation rapide](#présentation-rapide) · [Guide rapide](#guide-rapide) · [Présentation complète](#présentation-complète) · [Guide complet](#guide-complet)

## Présentation rapide

FT8 AutoPilot choisit les stations à rappeler parmi les décodages locaux de WSJT-X et suit chaque QSO jusqu’au message final. Vous choisissez les priorités, la bande de départ et la rotation. En FT8, vous pouvez également lancer des CQ ou rechercher des cibles DX. Les carnets en ligne et les services DX sont facultatifs.

**Nouveautés de la v1.0.44 · [Radio et protections](#radio-et-protections)**

- **FTX-1 en FT8.** AutoPilot peut ajuster l’audio dès le retour en réception après une seule trame complète et fiable. Il mémorise le niveau de départ par bande et par puissance demandée.
- **Suivi de la fréquence.** Après une alerte du watchdog, la console signale un décalage persistant en réception. Si le cadran se décale pendant le réapprentissage protégé, AutoPilot suspend les hausses audio.
- **[Android](#pilotage-android).** Surveillez la station ou pilotez-la depuis le téléphone. Le PC reste connecté au poste.

**À paraître · WSJT-X AP1-CQ1-R2.** Le watchdog TX mesurera le temps écoulé depuis l’activation ou sa dernière remise à zéro. La [v1.0.44](CHANGELOG.md) reste fournie avec R1.

**À paraître · [Profils de trafic](#profils-de-trafic).** Choisissez un préréglage ou retrouvez vos réglages de trafic sous un nom. Une installation neuve autorisera par défaut jusqu’à **3 appels initiaux**, puis **4 émissions par étape du QSO**. Lors d’une mise à jour, le choix par défaut conserve vos réglages.

> **AutoPilot démarre désarmé.** Une fois armé, il peut enchaîner plusieurs émissions. Vous restez responsable des émissions et du respect de la réglementation. Un spot Internet seul ne déclenche jamais d’appel.

## Guide rapide

**Déjà installé ?** Terminez le QSO, désarmez puis cliquez sur **MAJ** en haut de la fenêtre. Après la mise à jour, vérifiez la station en réception à l’étape 4. Sur FTX-1, vérifiez les bandes autorisées et leur ordre dans **Préférences → Bandes**. Avant d’armer en FT8, vérifiez la consigne au poste et le niveau de départ dans **Détails radio → Profils ALC**.

**Dans la prochaine version**, le choix du profil apparaîtra après l’assistant de station ou au redémarrage lancé par l’installateur. Gardez vos réglages ou choisissez **Équilibré** pour utiliser le score habituel et les plafonds de 3 et 4 émissions. Pour modifier uniquement les plafonds, saisissez **2** et **3** dans **Préférences → Réponses → Appels et répétitions FT8**. Ces champs comptent les répétitions après la première émission.

1. **Installez FT8 AutoPilot** sur Windows et ouvrez-le depuis le menu Démarrer. Vérifiez l’indicatif et le port UDP proposés dans l’**Assistant de station**.
2. **Ouvrez WSJT-X AP1**, qui démarre en mode réduit sur une installation neuve. Vérifiez l’indicatif, le locator, le poste et les périphériques audio. Activez **Quick Call** pour les réponses automatiques et appliquez les réglages du tableau ci-dessous.
3. **Dans AutoPilot**, ouvrez **Préférences → Station**. Utilisez le même indicatif et le même port UDP. Pour le premier QSO, choisissez **Manuel** dans **Bandes** et laissez les envois automatiques aux carnets désactivés. Enregistrez.
4. **Restez en réception.** Vérifiez la fréquence, les décodages et le voyant AP1 vert (**AP1-CQ1-R1** pour la v1.0.44, **AP1-CQ1-R2** pour la prochaine version). Ouvrez **Préférences → Journal et outils → Diagnostic → Tester la station**. Ce contrôle ne lance ni émission ni accord. La commande distincte **Mesurer le ROS** émet une porteuse.
5. **Choisissez Réponses**, puis **Départ** au-dessus d’**Armer**. Laissez **Actuelle** pour conserver la fréquence ou utiliser le FT4. En FT8, une bande choisie ici devient la première destination à l’armement.
6. **Vérifiez l’antenne, la puissance et le niveau audio TX.** Cliquez sur **Armer**, contrôlez le mode et la fréquence proposés puis confirmez. Surveillez l’échange. Si le poste reste silencieux, ouvrez **Décisions**.

| Dans WSJT-X AP1 | Réglage |
| --- | --- |
| **Reporting** | Serveur UDP `127.0.0.1`, port `2237` par défaut |
| **Reporting** | Cocher **Accept UDP requests** |
| **General** | Cocher **Double-click on call sets Tx enable** |

**Arrêt immédiat.** Cliquez sur **Désarmer** ou appuyez sur **F12** avec AutoPilot au premier plan, même dans la confirmation d’armement. Vérifiez le retour en réception sur le poste. Gardez une coupure physique à portée de main et le watchdog TX de WSJT-X actif. Pour terminer l’échange en cours, cliquez sur **Arrêter après ce QSO**.

Pour découvrir l’interface sans connecter le poste, lancez `FT8-AutoPilot.exe --preview-ui` ou [Apercu-AutoPilot.cmd](Apercu-AutoPilot.cmd) depuis les sources. La démonstration utilise des données simulées.

## Présentation complète

**Profils de trafic à paraître.** Vous pourrez enregistrer un profil « Soir » avec vos bandes, vos horaires et vos filtres, puis retrouver ces réglages après une session de chasse DX. Les profils ALC du poste restent communs à tous les profils de trafic.

**Décodages.** Survolez une ligne de **Décodages** ou cliquez dessus pour consulter le score du candidat, un motif de refus ou l’état de la sélection au moment du décodage. Une présélection ne garantit aucune émission. Pour revoir l’échange réel, ouvrez la chronologie locale dans **Bilan → Simulation**. Le bilan distingue les alertes du watchdog WSJT-X des limites propres à AutoPilot.

**Puissance du FTX-1.** En FT8, AutoPilot peut revenir au dernier niveau audio satisfaisant si une hausse fait baisser la puissance ou si l’ALC devient trop élevée. La régulation utilise les émissions du trafic normal.

**Accord du FTX-1.** Le ROS peut monter pendant la recherche puis redescendre juste avant la fin. Deux relevés finaux valides sous le seuil sont nécessaires pour reprendre sur place. En cas d’exclusion, le bandeau indique **Repli en cours** pendant la bascule, puis **Exclusion ROS** avec les bandes écartées. Lors d’un test ROS manuel distinct de l’accord, le PC enregistre la puissance et le ROS brut même si la porteuse est trop brève pour lire le cadran.

Dans le mode **CQ et appels directs**, les CQ et QRZ des autres stations servent à repérer les fréquences occupées et restent visibles dans les décodages. Ils ne sont plus annoncés comme candidats. Le mode MIX continue à les prendre en compte pour les réponses.

**Rendement CQ et QSO** sépare les réponses reçues à vos CQ des contacts que vous engagez. Les indicatifs spéciaux affichent la bande et l’âge du dernier décodage local. La veille Android signale les changements d’état même quand le tableau de bord est masqué. Le réapprentissage ALC distingue les baisses de niveau confirmées par AP1 des changements manuels.

Vous pouvez modifier les filtres de réponse et les priorités pendant la session. Le contrôle ROS sépare la consultation, la mesure avec porteuse et la réinitialisation sans réarmement. La confirmation sur PC indique le mode choisi. Une fois armé, vous pouvez consulter les autres onglets sans changer le trafic.

Le tableau de bord Android affiche l’état RX/TX, la bande, AP1, le QSO, les derniers décodages et les mesures disponibles (puissance, ROS et ALC). Le graphique place les signaux décodés sur l’axe des fréquences audio. Avec l’appli ouverte, les notifications peuvent signaler un QSO enregistré, une cible DX, un défaut ROS, un désarmement ou une rupture de liaison.

### Pendant une session

| Fonction | Comportement |
| --- | --- |
| **Réponses** | Classe les stations, applique les exclusions et suit le QSO. En FT8, chaque progression de l’échange ouvre un nouveau décompte pour l’étape suivante. Le bouton QRZ ouvre la fiche du correspondant sur demande. |
| **CQ** | Choisissez le CQ pur, l’alternance ou MIX. Suivez les émissions confirmées, les attentes et les plages audio disponibles. |
| **Chasse DX** | Donne la priorité aux cibles FT8 décodées localement. Un signalement de PSK Reporter ou de HamQTH peut orienter l’écoute vers une autre bande après le QSO. La liste personnelle accepte aussi les carrés Maidenhead. |
| **Départ FT8** | Prépare un changement de fréquence à l’armement. Le choix reste indépendant des bandes de rotation. |
| **Rotation** | Essaie l’autre cycle TX si vous l’autorisez, puis cherche de l’activité sur les bandes choisies ou suit un ordre programmé. Avec Hamlib, le poste et WSJT-X doivent confirmer la nouvelle fréquence. Chaque bande programmée peut avoir son propre créneau UTC. |
| **Radio** | Selon le poste et les mesures fournies par Hamlib, surveille la puissance, régule le niveau audio et protège la station en cas de ROS élevé. Le profil mémorise un niveau stable pour chaque bande. |
| **Carnets et QSL** | Transmet les nouveaux QSO aux destinations activées, compare le journal local à Wavelog et regroupe les confirmations en attente. |
| **DXCC** | Affiche les entités contactées et confirmées par bande et toutes bandes confondues pour le profil Wavelog choisi. |
| **Bilan** | Compare les QSO, les indicatifs distincts et la réussite des réponses par bande, mode et heure UTC. |

Les réponses automatiques nécessitent toujours un décodage local. Le **CQ automatique** est une option séparée, désactivée par défaut. Le moteur AP1 v1.0 des versions précédentes reste compatible avec les réponses. AutoPilot ne commute pas les antennes et ne modifie pas le gain USB MOD du poste.

### Lire la console

**Carte et stations rares.** La carte garde la ligne sélectionnée quand un QSO s’ajoute. Dans les stations rares, un nouveau spot de la même station sur la même bande conserve l’heure UTC du contact déjà réalisé.

Le bandeau indique la fréquence, la bande, le mode, l’heure UTC et l’état RX/TX. La bande affichée près du mode est celle signalée par WSJT-X. **Départ** indique le choix pour le prochain armement. Le bouton **ⓘ** donne accès aux nouveautés de la version installée, aux crédits, aux licences et aux sources. Le graphique **DF** place les décodages des 30 dernières secondes selon leur fréquence audio. La hauteur des barres indique le rapport signal/bruit.

**Voyant AP1.** Le bandeau affiche la révision annoncée par l’instance WSJT-X connectée. Survolez le point d’exclamation orange pour comparer la révision reçue à celle attendue. L’avertissement n’interrompt pas le QSO. Dans la prochaine version, R1 reste compatible avec les CQ locaux malgré cet avertissement. L’armement à distance et le banc d’essai exigent R2. **À propos** identifie le compagnon fourni avec l’application.

**Décisions** affiche les trois derniers événements. Vous y retrouvez aussi jusqu’à trois indicatifs écartés avec leur motif, visibles également sur le téléphone. Juste à côté, **Bilan** présente les résultats de la session, du jour UTC ou des 7, 30 ou 90 derniers jours. Les QSO importés depuis le journal ADIF comptent dans le bilan. Seules les réponses envoyées par AutoPilot servent au calcul du taux de réussite.

## Guide complet

[Station](#station-et-ap1) · [Profils de trafic](#profils-de-trafic) · [Réponses](#choix-des-correspondants) · [CQ](#cq-automatique-expérimental) · [Diagnostic](#diagnostic-et-simulation) · [Bandes](#rotation-des-bandes) · [Chasse DX](#chasse-dx-et-qsl) · [Carnets](#carnets-et-rattrapage) · [Radio](#radio-et-protections) · [Android](#pilotage-android) · [Dépannage](#dépannage)

Dans **Préférences**, utilisez **Ctrl+F** pour trouver un réglage, par exemple `SWR`, `Wavelog` ou `rotation`. Le bouton de langue se trouve dans la barre de titre.

### Station et AP1

**Windows et Hamlib.** Si la connexion au port TCP local dépasse le délai prévu, AutoPilot vérifie qu’il peut réserver ce port en exclusivité sur `127.0.0.1`. Il lance alors `rigctld` uniquement si ce contrôle réussit. Un service déjà actif doit confirmer le port CAT et le débit configurés. En cas d’échec, restez en réception et consultez le [dépannage](#dépannage).

**Arrêt du trafic.** À l’arrêt, AutoPilot annule les commandes en attente et demande à WSJT-X de couper le TX. Avec Hamlib compatible, il demande aussi la coupure du PTT et contrôle son état. Si l’arrêt reste incertain, contrôlez le poste et la liaison CAT avant de réarmer. F12 fonctionne dans la fenêtre AutoPilot et ses boîtes de dialogue. Ce raccourci ne fonctionne pas en arrière-plan.

**À paraître · Décompte du watchdog TX dans AP1-CQ1-R2.** WSJT-X mesure le temps écoulé avec une horloge monotone (`std::chrono::steady_clock`). Le décompte démarre à l’activation d’**Enable Tx** et repart de zéro lorsque le watchdog est réinitialisé, notamment quand le message effectivement émis change. Les périodes de réception entre les trames comptent tant qu’**Enable Tx** reste actif. Répéter le même message ne remet pas le compteur à zéro.

Dans **WSJT-X → Settings → General → Tx watchdog**, un réglage de **4 minutes** correspond à **240 secondes** depuis le dernier départ du compteur, quelle que soit la seconde affichée à cet instant. C’est un exemple de réglage en station. La durée reste configurable et la mise à jour conserve votre valeur. Gardez les protections actives. Le correctif ne modifie ni **Enable Wait features** ni le watchdog d’accord.

**Watchdog TX de WSJT-X.** Lorsqu’une nouvelle alerte interrompt un échange, AutoPilot écarte les réponses en attente. Si le TX est actif ou programmé, il demande l’arrêt et attend un nouveau statut RX avec TX désactivé. Même si WSJT-X signale déjà le retour en réception, AutoPilot laisse passer au moins une période depuis l’alerte (15 s en FT8, 7,5 s en FT4). Si la réception reste incertaine après 2 s ou si WSJT-X réactive **Enable Tx** ou signale une émission pendant la pause, AutoPilot redemande l’arrêt et se désarme. Pendant cette pause, les nouveaux décodages ne déclenchent aucune réponse, même pour un appel direct ou une station rare. Ils ne sont pas remis en file à la reprise.

**Fréquence après le watchdog.** Pendant la pause, AutoPilot compare les fréquences signalées en réception par WSJT-X sur la même bande. Si deux relevés espacés d’au moins deux secondes confirment le même décalage, la console affiche les deux fréquences et leur écart en Hz. L’alerte visuelle disparaît au retour à la fréquence initiale, à tout autre changement de fréquence en réception ou à la fin du suivi. Comparez les cadrans de WSJT-X et du poste. Cet écart ne permet de déduire ni la cause de l’arrêt ni la fréquence RF réellement émise.

**Préférences → Station → Assistant de station** rouvre l’assistant du premier démarrage. Il lit les profils locaux WSJT-X et AP1, affiche le poste configuré et les ports COM visibles, puis propose un indicatif et un port UDP local. Vérifiez le nom du profil. L’assistant n’ouvre aucun port série et ne modifie pas WSJT-X. Enregistrez les préférences pour appliquer les changements.

Au premier lancement intégré, AutoPilot copie les réglages WSJT-X existants dans un profil AP1 séparé si celui-ci n’existe pas encore. Le profil d’origine reste intact. AutoPilot ne ferme que l’instance qu’il a lancée.

Dans **Préférences → Station → Démarrage de WSJT-X**, laissez **Programme** vide pour utiliser AP1 intégré. Pour gérer vous-même le lancement, décochez **Lancer WSJT-X réduit avec AutoPilot**. Vérifiez ensuite que la bonne instance envoie ses décodages au port UDP choisi.

**Vérifier la version connectée.** Repérez le voyant vert près de la bande. Dans **Préférences → Journal et outils → Diagnostic → Ouvrir les journaux**, recherchez `[WSJTX] revision=260818-AP1-CQ1-R1` pour la v1.0.44 ou `[WSJTX] revision=260818-AP1-CQ1-R2` pour la prochaine version.

**Récupération AP1.** Avant le lancement automatique, AutoPilot vérifie le chemin, reconnaît l’ancienne copie AP1 répertoriée et contrôle l’empreinte de la version fournie. Une autre compilation personnalisée reste possible. L’indicateur du bandeau confirme la révision réellement connectée. En cas d’alerte, terminez le QSO et désarmez. En RX, cliquez sur **Utiliser la version intégrée** (**AP1 intégré** sur petit écran) et confirmez. Fermez WSJT-X vous-même, relancez AutoPilot et vérifiez le voyant vert. Le bouton mémorise ce choix sans fermer l’instance active. Si la copie intégrée est absente ou modifiée, réinstallez AutoPilot.

### Profils de trafic

**À paraître · Préférences → Station → Profils de trafic.** Le choix apparaît une seule fois après l’assistant de première configuration ou au redémarrage lancé par l’installateur, y compris après une mise à jour. **Garder mes réglages** est le choix par défaut. La fenêtre ne revient pas au démarrage ordinaire.

Les **préréglages** modifient uniquement les trois réglages du tableau. Les plafonds FT8 incluent la première émission.

| Préréglage | Appels initiaux maximum | Émissions maximum par étape du QSO | Classement |
| --- | ---: | ---: | --- |
| Équilibré | 3 | 4 | Score habituel |
| Appels rapides | 2 | 3 | Meilleur signal |
| DX patient | 5 | 6 | Plus loin |

Un **profil personnel** reprend aussi les délais, les critères de réponse et de doublon, les priorités et cibles DX, les réglages CQ, les fréquences et horaires de rotation, les options adaptatives et le filtre de propagation. L’indicatif, les listes d’exclusion, le poste, les protections ROS et ALC, les carnets et les clés restent inchangés.

1. Terminez le QSO, désarmez et appliquez les modifications en attente. **Enregistrer le profil actuel** permet de nommer vos réglages. Vous pouvez ensuite renommer ce profil, le remplacer par vos réglages actuels ou le supprimer.
2. Sélectionnez un profil et vérifiez le résumé. Pour conserver vos réglages actuels sous un nom, cochez la case proposée avant de cliquer sur **Utiliser ce profil**. AutoPilot vérifie que la station est disponible et désarmée, puis conserve automatiquement une copie des réglages de trafic précédents, même sans nom.
3. Pour revenir en arrière, choisissez **Avant le dernier changement**. Cette copie est renouvelée à chaque bascule. AutoPilot reste désarmé. Vérifiez le mode et les bandes avant de réarmer vous-même.

Les profils personnels et la copie précédente restent dans `traffic-profiles.json`, à côté de `settings.json`. La [sauvegarde des préférences](#sauvegarde-mises-à-jour-et-assistance) inclut les réglages actifs et les profils ALC. La bibliothèque de profils de trafic reste dans son fichier séparé.

### Choix des correspondants

Dans **Préférences → Réponses**, réglez le seuil de réception, la liste noire, les préférences géographiques et le traitement des appels directs.

- **Doublons** — choisissez **Jamais**, **Si la station m’appelle** ou **Toujours**. Pour écarter un indicatif déjà travaillé sur une autre bande ou un autre jour, activez **Exclure tout l’historique, toutes bandes confondues** et vérifiez le chemin du journal ADIF dans **Journal et outils → Carnet de trafic**.
- **Trajets favorables** — le SFI, le Kp, l’heure et la distance aident à départager les CQ ordinaires.
- **Stations rares uniquement** — écarte les stations ordinaires. Pour continuer le trafic courant tout en privilégiant certaines cibles, utilisez plutôt **Chasse DX → Priorités**.

**Priorités temporaires.** Dans **Décodages**, faites un clic droit sur chaque station à privilégier. Les CQ locaux admissibles passent dans l’ordre d’ajout, même sans chasse DX. Une station absente ne bloque pas la suivante. Les appels directs prioritaires et les exclusions restent respectés. Cliquez sur l’indicateur de priorité pour retirer une station ou vider la liste. Un QSO enregistré retire uniquement son correspondant. Le désarmement vide les priorités temporaires et conserve la liste DX permanente.

**Arrêt en fin de contact.** Une fois le logiciel armé, **Arrêter après ce QSO** remplace le sélecteur de départ. AutoPilot termine l’échange et la dernière émission, puis se désarme, même en cas d’échec de la tentative. Entre-temps, il suspend la rotation normale et n’engage aucun autre QSO. Sans contact en cours, il se désarme immédiatement. **Annuler l’arrêt** permet de poursuivre le trafic. **Désarmer** reste accessible à tout instant.

### Sélection, file d’attente et reports

**Bandes chargées.** Le PC lit jusqu’à 16 paquets par passage. Après chaque nouveau décodage, il vérifie si le budget de 8 ms est atteint. Un changement d’armement ou un message d’état termine le groupe. Les paquets gardent leur ordre d’arrivée. La sélection définitive tient compte des priorités à la fermeture de la fenêtre. La recherche d’une fréquence audio libre en CQ conserve les marges et distingue les deux périodes.

Dans **Préférences → Réponses → Appels directs, signal et zones**, choisissez **Score habituel**, **Meilleur signal** (SNR le plus élevé) ou **Plus loin**. Les appels directs déclarés prioritaires, la priorité temporaire et le classement DX restent devant ce choix. Le score départage les égalités.

La distance utilise le locator de votre station et celui du message décodé. Sans les deux, la station passe après les distances connues. Une **distance minimale** non nulle écarte les CQ sans distance connue, y compris si votre propre locator manque. Les appels directs restent admissibles. Le centre d’un pays ne sert jamais de substitut.

**Préférences → Réponses → Appels et répétitions FT8**

**À paraître.** Les champs comptent les répétitions **après la première émission**. Les nouveaux réglages par défaut concernent uniquement les nouvelles installations. Une mise à jour conserve vos valeurs, y compris **Sans limite**.

| Réglage | Répétitions | Maximum, première émission comprise |
| --- | --- | --- |
| **Répétitions de l’appel initial** | 2 | 3 appels au même correspondant sans réponse |
| **Répétitions par étape du QSO** | 3 | 4 émissions à chaque étape de l’échange |

Avec **0**, une seule émission est permise. **Sans limite** désactive le plafond du champ choisi. Les autres protections restent actives.

- **Décompte.** AutoPilot compte une seule émission par créneau FT8 quand WSJT-X signale un TX pour ce correspondant. Plusieurs statuts pour la même trame ne la font compter qu’une fois. Activer **Enable Tx** seul ne compte pas. Chaque progression de l’échange ouvre un nouveau décompte. Une réponse au troisième appel permet donc encore quatre émissions à l’étape suivante.
- **Décalage du cadran.** Le compteur suit le même correspondant sur la même bande si WSJT-X signale un décalage par pas de 500 Hz, jusqu’à 2 kHz de la fréquence de départ. Ce contrôle peut arrêter les répétitions. Il ne change jamais la fréquence.
- **Dernière écoute.** Une fois le plafond atteint, AutoPilot écoute jusqu’à environ 0,5 s avant la fin du créneau RX. Si l’échange n’a pas progressé, il demande l’arrêt avant la prochaine émission. Si le logiciel traite l’échéance en retard, il demande l’arrêt dès qu’il constate le dépassement. La sélection suivante attend la confirmation du retour en réception avec le TX désactivé.
- **Pause pour cet indicatif.** Après l’arrêt à la limite, le délai avant de rappeler le même correspondant est réglable avec `stalled_qso_cooldown_seconds` (300 s, soit 5 minutes par défaut). AutoPilot peut sélectionner une autre station dès que la réception est confirmée. Les **répétitions du 73** après un nouveau RRR ou RR73, les **cycles sans progression** et le watchdog TX de WSJT-X gardent leurs propres règles.
- **Fin du QSO.** Un contact enregistré par WSJT-X reste dans l’historique. Pour clore l’échange en cours, il doit correspondre à la station, à la bande, au mode et à l’heure de cet échange. Le décalage audio est accepté. AutoPilot ne répète le 73 que pendant le délai prévu, si WSJT-X est en réception, TX désactivé et sans autre correspondant sélectionné. Si le retour en réception après le dernier TX reste sans confirmation à la limite du délai de sécurité, AutoPilot demande l’arrêt et se désarme.
- **Âge maximal en file d’attente** garde un appel direct de 1 à 600 s depuis son dernier décodage (30 s par défaut). Pour deux minutes, choisissez 120 s. Au-delà de 15 s, AutoPilot attend un nouveau décodage avant de répondre.

Dans **Exclusions** (anciennement **Exclusions et fin de QSO**), séparez les indicatifs par des virgules. **Ne pas appeler** bloque les initiatives vers ces stations. **Ignorer leurs appels directs** bloque leurs demandes entrantes. **Exclure dans les deux sens** reprend l’ancienne liste noire. Aucune priorité ne lève ces exclusions.

Les trois champs acceptent un indicatif exact, un préfixe (`DL*`), un suffixe (`*/R`), une entité (`DXCC:EA8` ou `DXCC:Canary Islands`) ou un continent (`CONT:NA`). Utilisez AF, AN, AS, EU, NA, OC ou SA. Le pays et le continent dépendent des données locales CTY. Une station non identifiée reste admissible pour ces deux critères. Les exclusions sortantes s’appliquent aussi aux cibles signalées à distance.

La file indique l’âge du dernier appel direct. Survolez-la pour voir les autres appels. Un ancien décodage doit être renouvelé. Par défaut, l’appel disparaît après 30 s sans nouvelle réception. Un changement de bande, de mode ou un effacement de WSJT-X peut aussi le retirer. **QRZ** ouvre le navigateur uniquement sur clic pendant un QSO.

Dans les détails de session, consultez la dernière paire de reports et la médiane des écarts **reçu − envoyé** en dB. Un report envoyé de −12 et un reçu de −8 donnent +4 dB. Seules les paires FT8/FT4 numériques complètes enregistrées par WSJT-X comptent. Cet écart ne mesure pas à lui seul la qualité du poste.

### CQ automatique expérimental

Sur PC, **Armer** utilise l’onglet affiché. **Réponses** répond aux CQ admissibles, même si vous aviez utilisé le CQ automatique auparavant. **Chasse DX** démarre ou reprend la chasse avec les priorités affichées et conserve une chasse ciblée déjà lancée. **CQ** utilise le sous-mode sélectionné ci-dessous. Armer depuis Réponses ou CQ arrête une chasse en cours après confirmation.

**Après un changement de fréquence, de mode ou d’instance WSJT-X**, AutoPilot efface les candidatures et appels en attente de l’ancienne session. Même sur la même bande, il faut un nouveau décodage. Une réponse rapide à une station rare attend aussi la fin de la stabilisation et la confirmation de l’atténuation.

**Mode du décodage.** Un message sans mode reconnu ou d’un autre mode ne déclenche aucune réponse et ne termine pas le QSO. Pour choisir une fréquence audio de CQ, AutoPilot évite aussi les signaux marqués `FT8` en toutes lettres sur les deux parités. Seul le marqueur WSJT-X `~` peut valider une période d’écoute FT8.

**Décalage DT ou DF invalide.** Pour répondre, AutoPilot conserve la fréquence audio exacte du décodage entre 1 et 4 000 Hz. Le décalage temporel doit être inférieur en valeur absolue à une période, soit 15 s en FT8 ou 7,5 s en FT4. Un DT invalide bloque la réponse. Si le DF reste exploitable, le CQ évite ce signal sur les deux parités sans compter la trame comme période d’écoute valide.

**Bande exclue pour ROS élevé.** L’armement sur la fréquence actuelle est refusé, même sans profil automatique. Choisissez une autre bande dans **Départ**. Revenir manuellement sur une bande exclue pendant le trafic désarme AutoPilot. En mode CQ, MIX ou alternance, une lecture CAT disponible doit confirmer la fréquence principale FT8 avant un CQ ou une réponse. Le mode **Réponses** conserve ses fréquences secondaires.

Vérifiez **Mode de départ** avant de confirmer. Changer d’onglet pendant l’attente de la fréquence annule la demande. Après armement, **Mode actif** reste affiché pendant la consultation des autres onglets. Désarmez pour choisir un autre mode. Sur Android, le sélecteur **Trafic** reste indépendant de l’onglet affiché sur le PC.

Dans **CQ**, choisissez le mode et la recherche du TX DF. **Armer** depuis cet onglet applique le choix confirmé. **Appliquer** l’enregistre sans armer. **Annuler** rétablit le choix précédent. Ces changements conservent les exclusions ROS de la session.

Choisissez **CQ et appels directs** pour appeler au plus toutes les 30 s. Dans **Alterner CQ et réponses**, AutoPilot réserve un cycle sur deux aux réponses ordinaires et espace les CQ d’au moins 60 s. Une chasse active suspend les CQ.

En **MIX**, AutoPilot traite les décodages locaux selon vos règles de réponse. S’il n’y a aucun candidat admissible à la fin de la collecte, il peut lancer un CQ. Un décodage encore en cours ou une fenêtre de décision dépassée fait attendre le prochain créneau. Aucun spot seul ne déclenche de réponse.

En **CQ et appels directs**, les spots PSK Reporter restent visibles. Ni un indicatif rare ni un DXCC non confirmé ne provoque de changement de bande. AutoPilot répond uniquement aux stations qui vous appellent directement, même si vous avez donné une priorité temporaire à un autre indicatif. La rotation programmée continue, y compris si aucun TX DF n’est libre. Une chasse lancée manuellement suspend ce mode. Le suivi des spots reste disponible en MIX, en alternance et lorsque le CQ automatique est désactivé.

**CQ → Rythme CQ** · L’écoute initiale dure au minimum 30, 60, 90 ou 120 s par bande (60 s par défaut). Réglez la série de 1 à 20 CQ, l’intervalle entre deux débuts de CQ et la pause après la fin de la série. Ces deux durées vont de 30 à 600 s par pas de 30 s. La prochaine émission doit respecter les deux délais et la nouvelle parité. **CQ au plus tôt** indique les minutes et secondes restantes si les décodages le permettent. Un tiret indique que le créneau ne peut pas être annoncé. Un appel direct ou un TX DF occupé peut encore le reporter.

**Par défaut, après trois CQ sans réponse**, AutoPilot écoute pendant 30 s après la fin du troisième créneau TX puis passe de la séquence paire (secondes 00 et 30) à l’impaire (15 et 45), ou inversement. En alternance, le cycle de 30 s réservé aux réponses ordinaires s’ajoute à cette écoute. Un appel direct admissible passe en priorité, remet le compteur à zéro et annule la bascule prévue. Après un changement de bande, la séquence paire reste le choix par défaut. En v1.0.39, la recherche automatique peut choisir l’impaire si la paire est encombrée.

Si une station répond directement dans la période suivant un CQ confirmé, son ancien échange avec une autre station ne bloque plus la réponse. Un échange concurrent pendant la même période, un abandon de QSO ou une exclusion restent bloquants. Le compagnon R1 utilise **Quick Call** même si **Hold Tx Freq** est décoché.

**Fréquences principales uniquement.** En CQ, MIX et alternance, les réponses, la rotation et la chasse restent aussi sur les fréquences principales FT8. Les fréquences personnalisées sont ignorées dans ces trois modes. Sur 20 m, par exemple, AutoPilot utilise **14,074 MHz** et exclut 14,090 MHz. Si le cadran est sur une secondaire, choisissez la bande de départ pour rejoindre sa principale avant le premier appel. Avec **Actuelle**, l’armement est refusé. Un passage manuel sur une secondaire désarme AutoPilot. Pour reprendre les réponses ordinaires, désarmez et réarmez depuis **Réponses**.

Il faut le [compagnon AP1-CQ1](docs/AP1-CQ1.md) sur ce PC, en FT8 standard, avec le bon indicatif, le locator, le premier onglet des messages et le Tx6 standard « CQ INDICATIF LOCATOR ». Vérifiez la fréquence, l’antenne et la puissance avant d’armer. Si le compagnon ne convient pas, restez désarmé et vérifiez la version AP1.

**Choix du TX DF.** Après l’armement ou un changement de bande, comptez par défaut au moins une minute d’écoute. Avant chaque CQ, AutoPilot exige un décodage fiable dans au moins deux périodes par parité, dont la dernière période terminée. Le réglage de 30 s réduit ce minimum à une période par parité. La dernière reste obligatoire. Une période déjà commencée à l’arrivée sur la bande ne compte pas. L’historique de deux minutes peut couvrir une période supplémentaire de 15 s lors de la bascule, car le poste n’écoute pas pendant ses propres émissions.

Le TX DF reste entre 500 et 2 500 Hz. Pour le premier CQ, AutoPilot garde le réglage actuel à partir de **150 Hz** d’écart avec chaque signal décodé. Cette marge reste obligatoire en fréquence fixe. Si **Chercher une fréquence audio libre pour le CQ** est activé et que la marge manque, AutoPilot choisit le point le plus éloigné des signaux, à **90 Hz au minimum**. Il garde ensuite le TX DF du dernier CQ tant que ces 90 Hz sont disponibles, même après un changement de parité. Un décodage incertain ou tardif peut bloquer un emplacement.

**Recherche par parité.** La recherche privilégie un espace commun. Au départ, si la meilleure marge paire est inférieure à 150 Hz, une marge impaire supérieure et exploitable peut faire décaler le premier CQ de 15 s. Si aucun espace commun ne convient, les 90 Hz sont vérifiés sur la séquence d’émission. Un signal de l’autre séquence peut donc être au même endroit sur le waterfall. Les décodages incertains, partiels ou tardifs bloquent les deux séquences. Avant d’émettre, AutoPilot refait le contrôle. Le TX DF fixe conserve 150 Hz sur les deux séquences.

Si aucun emplacement ne convient, le CQ attend. Après deux minutes de contrôles infructueux avec des décodages suffisants, il peut passer à la prochaine bande autorisée si la rotation est active. Les horaires UTC, exclusions ROS, contrôles RX et fréquences principales restent en vigueur. Sans autre bande autorisée, il reste en écoute. Une absence de décodages ne déclenche pas ce raccourci. L’écran indique si le TX DF fixe est occupé ou si la recherche ne trouve pas les 90 Hz requis. Le journal détaille l’attente et les choix de fréquence. Surveillez le waterfall, car AutoPilot ne voit que les décodages transmis par WSJT-X. Un CQ sans confirmation d’émission ou de retour en réception provoque un arrêt de sécurité.

**Diagnostic sur cinq minutes.** Le panneau compte les CQ dont WSJT-X a signalé le passage en émission puis le retour en réception sur la bande en cours. Il indique le dernier motif d’attente. Survolez le bilan pour voir le détail par motif et les plages estimées entre 500 et 2 500 Hz. La fin du décodage est mesurée par rapport à la limite du créneau FT8, en millisecondes. Une valeur positive indique une fin tardive. Un tiret indique une mesure indisponible. Le statut TX ne mesure pas la puissance rayonnée. En v1.0.39, le PC et le téléphone indiquent le temps minimal d’écoute restant, le prochain créneau envisagé, le signal voisin du TX DF et la meilleure marge par parité. Par exemple, **40/90 Hz** signifie 40 Hz disponibles pour 90 requis. Une nouvelle occupation ou une protection peut encore annuler l’émission.

### Diagnostic et simulation

**Historique local.** Le bilan de session et la rotation consultent directement les plages utiles de l’historique local. Les index occupent un peu plus de place sur le PC. Au démarrage, AutoPilot évite de recalculer la distance des contacts déjà connus et de reconstruire les fiches ADIF pour le bilan. Les heures de 00 à 23 sont acceptées. Pour minuit, utilisez `000000` avec la date du nouveau jour.

**Chronologie.** Dans **Bilan → Simulation**, cochez **Chronologie de mes échanges FT8** et ouvrez ALL.TXT. La liste regroupe par tentative jusqu’à 240 messages des 24 heures précédant la fin UTC choisie, même après une période de silence. Si vous laissez le champ vide, les 24 heures se terminent à la dernière ligne FT8 valide du fichier. Comparez les reports, les répétitions et le dernier 73. Un indicatif entre chevrons est reconnu. Un 73 seul ne prouve pas l’inscription au carnet. La lecture reste locale et ne pilote pas le poste.

Avec **Signaler → Créer un ZIP local sans envoi**, vous pouvez examiner le diagnostic avant de le partager. En complément des incidents, il contient jusqu’à 192 codes d’événement sur les trois dernières minutes, sans messages bruts. Le formulaire GitHub s’ouvre séparément. Désarmé, AutoPilot continue de montrer les candidats sans compter ces propositions comme des échecs TX.

**Décisions** indique le mode actif et la raison de l’attente. La dernière commande est repérée par l’heure UTC et l’indicatif ou la mention CQ. Vérifiez le refus éventuel, puis **Enable Tx**, le passage en émission et le retour en réception signalés par WSJT-X. Après 31 secondes sans TX correspondant, vérifiez Quick Call et AP1. **PTT —** signifie que la mesure manque. Contrôlez la puissance sur le poste. Le ZIP anonymisé inclut ces étapes sous forme de témoins oui/non, sans indicatif ni texte des messages.

**Incidents TX.** Une commande refusée, en échec ou interrompue, un CQ non confirmé ou une réponse sans TX observé après 31 s déclenchent une capture locale. Le compteur dans **Décisions** indique combien de captures sont disponibles en mémoire. Le ZIP de diagnostic regroupe jusqu’à cinq incidents par session pour la session en cours et les traces disponibles de la précédente. Chaque incident contient au plus 32 événements sur 90 s, avec des temps relatifs et des codes prédéfinis. Aucune relance TX, aucun envoi automatique.

Dans **Bilan → Rendement CQ et QSO**, un CQ compte après le passage TX puis RX confirmé par WSJT-X. Le taux indique la part des CQ suivis d’au moins un appel direct valide au créneau suivant. Plusieurs réponses au même CQ comptent une seule fois. Les colonnes QSO terminés et abandons suivent les tentatives de réponse d’AutoPilot. Un échange en cours reste hors des abandons. Les nouveaux compteurs ne reconstituent pas les anciens CQ ou abandons depuis l’ADIF.

Dans **Bilan → Simulation**, ouvrez le fichier local ALL.TXT du répertoire des journaux WSJT-X. Pour viser une ancienne session, indiquez une fin UTC au format AAMMJJ_HHMMSS, puis **Rejouer**. Comparez les 120 dernières périodes RX FT8 jusqu’à cette heure avec le TX inscrit au créneau suivant sur le même cadran. Sélectionnez une ligne pour voir les refus. Cochez **Appels directs uniquement** pour écarter les CQ reçus.

**Mes filtres, mes priorités et mon carnet local** applique une copie des réglages actuels, y compris les priorités de session et les cibles de la Chasse DX active. Seuls les QSO locaux antérieurs au créneau simulé comptent comme doublons, selon vos règles de bande et de date. Les recherches sont réutilisées pendant la simulation. Cliquez sur **Rejouer** pour prendre en compte un carnet modifié. Décochez cette option pour comparer avec les règles de base.

Chaque période est indépendante et suppose la station libre. Les réglages et confirmations DXCC sont ceux disponibles au lancement du test. La simulation ne reconstitue pas les anciens spots, les mesures du poste ou le déroulement complet d’un QSO. Elle ne commande pas la radio et ne modifie pas le carnet. Une session déjà armée continue indépendamment.

### Essai supervisé du FTX‑1 en arrière-plan

**À paraître.** Le banc exige **AP1-CQ1-R2**, y compris pour le contrôle en réception.

L’option `--power-trace` ajoute au journal les indicateurs bruts de tension (VDD) et de courant (IDD) en réception. Pendant une émission autorisée, les lignes `[POWER-TRACE]` alternent ces lectures après les contrôles de protection et indiquent le temps écoulé, le décalage audio, l’atténuation, la puissance, l’ALC et le ROS. Comparez les valeurs au cœur de chaque trame, en écartant la retombée du PTT. L’échelle CAT de 0 à 255 ne donne ni volts ni ampères. L’option ne commande aucune émission et ne modifie pas la régulation. Une lecture indisponible interrompt cet essai.

Depuis les sources Windows avec les dépendances de l’interface installées, fermez d’abord FT8 AutoPilot en réception. Dans l’environnement Python du projet, lancez `python -m wsjtx_autopilot.station_test --band 20m --watts 65`. Cette commande contrôle la bande actuelle, la liaison AP1, le PTT et la consigne. Elle affiche le chemin du journal et quitte sans armer. Un port UDP occupé bloque le lancement.

**Uniquement en présence de l’opérateur**, ajoutez `--live --seconds 360` pour autoriser le changement de bande en réception puis de vraies réponses FT8 sur la fréquence principale. Le poste doit déjà être réglé à la puissance demandée (65 W maximum). AutoPilot compare les consignes CAT et Hamlib. Il exige un profil audio et une bande autorisée par la rotation et ses horaires. Les protections ROS et ALC restent actives. Aucun CQ, accord ou changement de bande supplémentaire. Les QSO réels suivent les réglages des carnets.

La durée va de 90 à 600 secondes. La dernière minute est réservée au QSO en cours. À l’échéance, AutoPilot demande l’arrêt même si le contact est incomplet. Au premier déclenchement du watchdog WSJT-X, l’essai prend fin sans réarmement. Pour interrompre la session, utilisez Ctrl+C dans son terminal ou lancez `python -m wsjtx_autopilot.station_test --stop` depuis un second terminal dans le même environnement. La commande affiche le chemin du fichier `DISARM_AUTOPILOT` créé dans le profil actif. Vérifiez le retour en réception avant de retirer ce fichier pour un futur armement. Le mode de test surveille aussi le dossier FT8-AutoPilot si les données se trouvent encore dans WSJTX-AutoPilot. F12 est propre à l’interface graphique. Surveillez le poste, gardez une coupure physique accessible et vérifiez le retour en réception.

### Rotation des bandes

Dans la console, choisissez **Départ** pendant qu’AutoPilot est désarmé. **Actuelle** conserve la fréquence affichée. Sélectionner une bande ne change rien au poste avant la confirmation de l’armement. Pour partir d’une fréquence hors FT8, laissez WSJT-X en mode FT8 et en réception, choisissez par exemple **20m**, puis confirmez **Armer**. AutoPilot demande 14,074 MHz (ou la fréquence configurée), attend la confirmation de WSJT-X et, si nécessaire, celle du profil TX. Sans confirmation, il se désarme.

**Après un démarrage ou un changement de préférences.** Si la fréquence manque, AutoPilot la demande à WSJT-X dès son premier signal de présence et ignore les anciens décodages renvoyés. Avec une bande de départ choisie, cliquez une seule fois sur **Armer**. AutoPilot reste désarmé et attend jusqu’à 15 secondes avant d’afficher la confirmation. Vous pouvez cliquer sur **Annuler**. Si le délai expire, vérifiez la liaison UDP et le cadran de WSJT-X, puis recommencez. Aucun changement de fréquence ne part sans confirmation.

Ce choix reste affiché pour le prochain armement de la session. Il ne modifie ni la liste des bandes ni le mode de rotation. Une bande exclue pour ROS reste bloquée. Aucun accord automatique n’est lancé au départ.

Dans **Préférences → Bandes**, cochez les bandes utilisables avec votre antenne pour la recherche adaptative et la chasse DX. **La rotation programmée utilise sa propre liste.** Vérifiez-la aussi avant d’armer.

| Mode | Quand la bande change |
| --- | --- |
| **Manuel** | Vous choisissez la bande. Pour y rester, suspendez aussi la chasse et les suivis de stations à distance. |
| **Selon l’activité** | AutoPilot tient compte des décodages récents et, si l’option est active, des résultats locaux à la même heure UTC sur les 30 derniers jours. |
| **Rotation programmée** | AutoPilot suit la liste dans l’ordre et à l’intervalle indiqués. |
| **Activité et rotation** | La recherche adaptative reste active. L’intervalle programmé remplace la durée maximale sur une bande. |

**Créneaux UTC.** Dans **Préférences → Bandes**, choisissez la rotation programmée ou le mode combiné et renseignez l’ordre des bandes. Dans **Créneaux UTC**, choisissez une bande, cochez **Limiter** puis réglez le début et la fin. Exemple pour le 20 m de 08 h à 18 h et le 40 m de 18 h à 08 h. L’heure de fin est exclue. Une bande de la liste sans limite reste disponible toute la journée. Sans aucun créneau, le fonctionnement habituel est conservé.

Dès qu’une limite est active, les changements automatiques, chasse DX comprise, restent sur les bandes ouvertes de cette liste. Si les créneaux se chevauchent, la rotation programmée conserve l’ordre choisi. AutoPilot finit le QSO avant de quitter une bande dont le créneau se ferme. Si tous les créneaux sont fermés, il attend en réception et affiche la prochaine ouverture disponible. Les exclusions pour ROS restent prioritaires. Avec les profils du poste, une bande sans profil peut entrer dans la rotation si l’apprentissage est disponible. Les créneaux UTC et la chasse DX respectent cette règle.

En mode selon l’activité, si l’apprentissage est activé, le classement tient compte du temps d’écoute, y compris des minutes silencieuses. Les sept derniers jours pèsent davantage et les ouvertures très brèves ont moins d’influence. Survolez la prochaine bande pour voir la durée d’écoute et le nombre moyen de stations décodées par minute à cette heure UTC. L’ordre programmé et les exclusions pour ROS restent respectés.

Si vous demandez un QSY au départ, le délai de rotation commence lorsque WSJT-X confirme la fréquence, même si la bande choisie est hors liste. Dans ce cas, la rotation programmée rejoint ensuite la première bande disponible de la liste. Avec **Actuelle**, le délai repart à l’armement. Un changement manuel le relance aussi. Un QSO en cours, un TX activé ou la stabilisation du poste retardent la bascule. Si la fréquence demandée n’est pas confirmée, AutoPilot se désarme. Les bandes exclues pour ROS restent écartées pendant la session.

**Après émission.** La rotation programmée ou selon l’activité attend au moins deux secondes après le retour en réception. Si Hamlib pilote la fréquence, AutoPilot relit celle du poste quand WSJT-X annonce la destination. Les réponses automatiques restent suspendues jusqu’à concordance des fréquences et validation du profil TX si nécessaire.

Si la confirmation manque à l’expiration du délai (cinq secondes par défaut), **Nouvel essai AP1** signale une relance unique. Elle exige une liaison AP1 récente, un PTT confirmé au repos et des cadrans indiquant chacun la fréquence de départ ou celle demandée. Si la seconde vérification échoue, AutoPilot se désarme. Comparez les fréquences du poste et de WSJT-X et vérifiez la liaison CAT avant de réarmer.

**Créneau fermé pendant la bascule.** AutoPilot vérifie la destination jusqu’à la confirmation du profil TX. Si le créneau se ferme après la demande de changement de bande, le poste a pu déjà changer de fréquence. AutoPilot annule la relance et se désarme. La mention **UTC** accompagne alors la fréquence non confirmée. Vérifiez les deux cadrans et choisissez une bande ouverte avant de réarmer.

### Chasse DX et QSL

Dans les indicatifs spéciaux, **DÉCODÉ ICI** expire après 60 secondes et disparaît dès un changement de fréquence, de mode ou une déconnexion. Les spots PSK Reporter expirent séparément par bande selon la durée configurée. Survolez la ligne pour voir les heures UTC. Le bandeau de chasse indique l’âge du dernier contrôle HamQTH réussi et signale les retards. Un ancien signalement ne vaut jamais décodage local.

**Chasse DX → DXCC → Actualiser Wavelog** lit le profil choisi. Chaque entité compte une fois par bande et une fois au total. Une confirmation vaut pour la bande du QSO correspondant. Sélectionnez une ligne pour voir les entités à confirmer. L’identification repose sur le fichier CTY local ou les préfixes. Les QSO non classés sont comptés à part. Cette vue n’envoie rien.

1. Dans **Chasse DX → Priorités**, saisissez par exemple `3Y0K, TM*, EA8, Japan` pour suivre un indicatif, un préfixe, une entité DXCC et un pays. La liste peut rester vide. Ajoutez `@JN` pour tout le champ ou `@JN29` pour un carré. Le signe @ distingue un locator d’un préfixe. Un spot distant utilise le locator de la station émettrice. L’appel exige toujours un décodage local.
2. Choisissez l’ordre de priorité. Par défaut, la **liste personnelle** passe avant les **DXCC manquants**, puis les **indicatifs spéciaux**. Parmi les DXCC, une entité jamais contactée passe avant une entité travaillée mais non confirmée.
3. Cliquez sur **Démarrer la chasse**. L’armement reste séparé. **Pause** permet de modifier la liste. **Arrêter** rétablit les réglages de réponse habituels.

**Une cible sur plusieurs bandes.** La chasse conserve le dernier spot de chaque couple indicatif et bande. Elle privilégie votre ordre de priorité, puis le spot le plus récent, puis l’ordre des bandes autorisées en cas d’égalité. Si le 15 m est exclu pour ROS, un spot encore valide sur 20 m reste utilisable. Le signal reçu par un observateur distant ne remplace jamais un décodage local avant l’appel.

Les appels directs restent prioritaires. AutoPilot attend la fin du QSO avant de changer de bande, puis écoute la cible pendant **1 minute**. Sans décodage exploitable, la rotation reprend et le même indicatif ne peut plus provoquer de déplacement pendant **5 minutes**. Vous pouvez toujours lui répondre si vous le décodez localement.

**Changement de fréquence suggéré par un spot.** Après une émission, la Chasse DX et le mode Réponses respectent les deux secondes de stabilisation en réception déjà prévues pour la rotation. AutoPilot réévalue ensuite le spot et la fréquence avant tout QSY.

Pour identifier les pays, AutoPilot utilise le fichier `cty.dat` de **Journal et outils → Carnet de trafic** si vous en avez choisi un, avec une liste de préfixes intégrée en complément.

**CQ dirigés.** Si le fichier ne donne pas de numéro DXCC, AutoPilot compare les préfixes principaux. Deux champs vides ne suffisent jamais à autoriser une réponse. Par exemple, depuis la France métropolitaine, le filtre laisse passer les appels généraux, `CQ F` et `CQ EU`, et écarte `CQ RU`, `CQ DL` et `CQ JA`.

**Sources de la chasse DX.** Le PC peut fonctionner sans compte de spots ni clé API. La priorité aux DXCC manquants continue d’utiliser votre carnet Wavelog.

| Source | Utilisation |
| --- | --- |
| [PSK Reporter](https://www.mqtt.pskreporter.info/band.html) | Spots FT8 en direct sur les bandes autorisées pendant la chasse. Le locator de l’émetteur permet de suivre les carrés. |
| [HamQTH](https://www.hamqth.com/developers) | À chaque actualisation, et environ une fois par minute en chasse mixte, le PC consulte jusqu’à 200 spots numériques récents. Il garde les mentions explicites de FT8 dont la fréquence correspond à la bande. |
| [Calendrier public afu.tools](https://afu.tools/en/api) | Annonces DX en cours, mises en cache 12 h. Une annonce seule ne donne aucune priorité. Les sources d’origine figurent dans l’infobulle de chaque ligne. |

**Indicatifs spéciaux** regroupe les observations par indicatif après recoupement d’une annonce active et d’un signalement FT8. Survolez la ligne pour voir les bandes, heures UTC et sources. Un spot hors calendrier peut toujours servir pour une cible personnelle ou un DXCC recherché. Le suivi exclusif se lance par double-clic ou avec **Suivre tout**.

En cas de panne, la source indisponible est signalée. Le calendrier déjà téléchargé peut servir pendant sept jours au maximum, dans les dates de l’activité. Les observations encore valides restent visibles. Le cache ne déclenche aucun nouveau déplacement à lui seul. Un spot récent peut orienter l’écoute vers une fréquence FT8 autorisée. Seul un décodage local admissible permet de répondre.

Une [clé afu.tools](https://afu.tools/en/api) existante reste facultative et complète l’historique. Dans **Préférences → Réponses → Indicatifs spéciaux et chasse DX**, laissez le champ vide pour utiliser uniquement les flux publics. La durée d’historique limite les observations conservées, sans garantir que le cluster fournisse toute cette période.

Après avoir [configuré Wavelog](#carnets-et-rattrapage), ouvrez **Chasse DX → QSL en attente**. Sélectionnez un indicatif et cliquez sur **QRZ** pour ouvrir sa fiche. **Demandée aujourd’hui** inscrit la date sans envoyer de demande. Double-cliquez sur une date ou une note pour la modifier. Une confirmation dans Wavelog, quel que soit le moyen, retire la ligne à la prochaine synchronisation. Les notes restent locales.

[Guide détaillé de la Chasse DX et des QSL](docs/CHASSE_DX_PROJET.md)

### Carnets et rattrapage

Ouvrez **Préférences → Journal et outils → Enregistrement automatique**. Toutes les destinations sont désactivées par défaut. Une fois activées, elles reçoivent les nouveaux QSO enregistrés par WSJT-X sur ce PC avec votre indicatif, **même si AutoPilot est désarmé**. Un décodage, un simple 73 ou un import ADIF ne déclenche aucun envoi.

AutoPilot ignore une notification `QSOLogged` sans indicatif distant exploitable, sans mode, à fréquence nulle ou dont la date ne peut pas être convertie en UTC. Elle ne clôt pas le QSO en cours et ne crée aucun doublon. Le locator et les reports restent facultatifs.

**Doublons au démarrage.** La synchronisation lit le journal ADIF par blocs. Si WSJT-X écrit encore le dernier contact, AutoPilot attend la prochaine synchronisation pour lire la fiche complète. Pour le filtre quotidien, un QSO terminé après minuit UTC compte le jour de sa fin, comme en direct. Sans heure de fin, AutoPilot utilise le début du contact. Le rattrapage Wavelog conserve la date et l’heure de début pour identifier le QSO.

| Destination | Configuration |
| --- | --- |
| Wavelog | URL de l’API v2, jeton et numéro du profil de station |
| QRZ Logbook | Clé API du carnet et abonnement compatible |
| LoTW | Programme TQSL, certificat valide et nom exact de la station |
| Log4OM | Entrée UDP locale `ADIF_MESSAGE`, port `2235` proposé |
| Fichier ADIF | Fichier `.adi` ou `.adif` distinct du journal WSJT-X |

**Wavelog en lecture seule.** Recherchez `Wavelog` avec **Ctrl+F** pour afficher les champs sans activer l’envoi. La chasse DXCC et le suivi QSL demandent `station:read`, `qso:read` et `confirmation:read`. Ajoutez `qso:write` uniquement pour envoyer des contacts.

Évitez les transferts concurrents vers le même carnet, notamment avec Wavelog Gate. Pour récupérer un QSO manquant, ouvrez **Rattrapage Wavelog**, choisissez la période UTC, cliquez sur **Comparer**, vérifiez le profil et cochez les contacts voulus. **Envoyer la sélection** vérifie de nouveau leur absence. Pour un envoi en échec, consultez **Historique des envois** et vérifiez le carnet avant de réessayer.

**Doublons et reprises.** Pour chaque destination configurée, la file locale identifie un QSO par les deux indicatifs, la date et l’heure de début UTC à la seconde, la bande et le mode. Modifier la fréquence audio sur la même bande ne crée donc pas un autre envoi. Si vous relancez un envoi interrompu, un résultat tardif de la première tentative ne peut plus remplacer celui de la reprise. Vérifiez tout de même le carnet distant, qui peut avoir reçu le premier envoi sans le confirmer.

### Radio et protections

**Dernier TX.** Par exemple, `PO 41.0/65 W · ALC max. 0.27 · 42.8 → 39.2 W` indique une médiane de 41 W pour 65 W demandés. La flèche compare les médianes des trois premiers et des trois derniers relevés utiles. Elle apparaît à partir de neuf couples puissance/ALC valides et continus avec PTT actif observé, sans lecture PTT contraire. Un zéro final au relâchement est écarté. Cette comparaison sert uniquement au diagnostic. Le journal `[HAMLIB] TX measurements` indique aussi l’atténuation au début et à la fin.

Dans le ZIP anonymisé, les compteurs d’arrêt distinguent un dépassement de délai, un refus et une erreur de liaison. Le compteur `ptt_rx_after_failed_command` indique combien de commandes en échec ont tout de même été suivies d’une lecture du PTT coupé.

- **Coupure PTT du FTX-1.** AutoPilot envoie l’arrêt à WSJT-X AP1 puis au poste. Sur un FTX-1 reconnu, il accorde jusqu’à 100 ms supplémentaires à la réponse de coupure, soit 350 ms avec le réglage par défaut. Une réponse fragmentée partage le même délai. AutoPilot relit ensuite le PTT indépendamment de la réponse. Le journal sépare l’attente de l’accusé de réception (`ack_wait_ms`) de la vérification (`readback_ms`).
- **ROS non validé pendant l’émission.** Avec la protection ROS active, une mesure de ROS absente ou invalide pendant une lecture de puissance d’au moins 1 W interrompt la série de trames faibles et empêche de valider le profil sur cette trame. Les réductions de protection restent possibles. Le zéro de fin d’émission ne bloque pas la trame suivante.
- **Mesures Hamlib incomplètes.** Une seule interruption des mesures de puissance ou d’ALC, ou un passage sous 1 W en cours de trame, remet le compteur de trames faibles à zéro et empêche de mémoriser le niveau. Un zéro isolé à la fin reste admis. Une consigne illisible reçue de Hamlib bloque aussi la hausse audio. Les réductions de protection restent prioritaires. Si le poste ne fournit pas de conversion en watts, la régulation par ALC seule reste disponible.

**Régulation FT8 sur FTX-1, trame par trame.** AutoPilot utilise ce réglage si le FTX-1 est identifié, si la régulation ALC et la protection ROS sont activées et si Hamlib fournit la consigne en watts et un ROS numérique. Le réglage audio reste fixe pendant l’émission. AutoPilot utilise les trames du trafic normal.

- **Départ par bande et par puissance.** Une seule trame complète, stable et proche de la consigne peut mémoriser le niveau audio de départ. Le réglage appris sur 20 m à 50 W reste distinct de celui de la même bande à 65 W.
- **Sans départ adapté.** Si l’ancienne protection commune à la bande atténue trop le signal, AutoPilot peut partir de la référence validée avec deux crans d’atténuation supplémentaires (0,2 dB). Les contrôles en réception et les limites de protection de la session restent prioritaires.
- **À chaque retour en réception**, une trame complète avec des mesures fiables suffit pour ajuster l’audio. Avec le pas par défaut et peu d’ALC, AutoPilot peut retirer jusqu’à 6 crans d’ATT sous 65 % de la consigne, puis 4 sous 75 %, 2 sous 80 % et 1 à proximité de la cible. Une ATT plus basse augmente l’audio. AP1 doit confirmer chaque correction.
- **Mesures requises.** AutoPilot vérifie le PTT, les mesures simultanées de puissance, d’ALC et de ROS, et la concordance entre la consigne Hamlib et celle du poste. Entre 5 et 9 mesures valides, ou si le ROS dépasse 1,5 tout en restant sous la limite réglée, la hausse se limite à un cran. Une trame incomplète, une mesure manquante ou un pic d’ALC empêche la hausse.
- **Si la correction dégrade le résultat**, AutoPilot peut revenir au dernier niveau satisfaisant. Pour 50 W demandés, il peut conserver 40 à 45 W si l’ALC limite la hausse ou si augmenter l’audio fait baisser la puissance. Les protections ALC et ROS gardent la priorité.

**Régulation classique.** Si le poste n’est pas identifié comme un FTX-1 ou si le mode n’est pas FT8, les règles habituelles restent en vigueur. Après une forte réduction confirmée par AP1, trois trames stables entre 80 % inclus et 85 % exclus de la consigne peuvent mémoriser un départ protégé distinct. Ouvrez **Détails radio → Profils ALC** pour comparer le départ et la référence validée. Si le profil enregistré ne peut pas être envoyé ou si AP1 ne le confirme pas, la reprise automatique reste bloquée, même après un changement manuel de bande.

**Lire le compteur de réapprentissage ALC.** Les compteurs ci-dessous décrivent le suivi classique. La régulation FT8 trame par trame peut corriger l’audio sans attendre deux ou trois émissions. Les pourcentages se rapportent à la puissance demandée.

| Affichage | Ce qui est suivi |
| --- | --- |
| **Puissance basse** | 1/3 ou 2/3 avant une éventuelle correction audio. Après un départ protégé mémorisé, 1/2 indique que la première trame FT8 de la paire permet d’envisager une correction plus rapide. |
| **Départ protégé** | Trois trames admissibles entre 80 % inclus et 85 % exclus peuvent mémoriser un départ prudent. |
| **TX dans la cible** | Trois trames admissibles entre 85 et 103 % peuvent valider la nouvelle référence. |

Sans progression, **Minimum visé** indique le seuil de validation en watts. Si la consigne est inconnue, la console indique **En attente de mesures**. Un TX interrompu sans mesures remet la série à zéro. Tout changement de fréquence efface les mesures et la série en cours, même sur la même bande.

**ATT provisoire après un décalage du cadran.** En FT8 sur le FTX-1, l’atténuation (ATT) confirmée par AP1 pendant le réapprentissage protégé peut rester bien supérieure à la référence de la bande. Si le cadran se décale sur la même bande, par exemple sur 20 m, la console indique **Réapprentissage suspendu** et la fréquence initiale. Aucune hausse audio n’est permise sur la fréquence décalée. L’alerte visuelle après un watchdog reste indépendante.

1. La reprise exige le retour à la fréquence FT8 initiale dans la même session armée. Hors QSO et après toute pause, la console indique **Vérification RX/AP1 en attente**. AutoPilot attend deux statuts de réception stable espacés d’au moins deux secondes, sans TX programmé.
2. AutoPilot vérifie la fréquence CAT, le PTT au repos, la disponibilité du ROS numérique et la consigne de puissance inchangée avant et après avoir interrogé AP1. La même instance doit confirmer l’ATT exacte en moins de deux secondes. Cette lecture ne déplace pas le curseur, ne modifie pas le profil et ne déclenche ni réarmement, ni QSY, ni accord.
3. Le compteur repart de zéro. Seules les nouvelles trames fiables comptent. En réapprentissage classique, il en faut trois avant une hausse. Un désarmement ou un déplacement manuel du curseur annule la reprise.

Si **Reprise non confirmée** apparaît, la hausse reste bloquée. Vérifiez la liaison AP1. En cas d’**Écart d’ATT** inexpliqué, comparez le niveau actuel et la référence dans **Détails radio → Profils ALC** avant de modifier le gain.

**Configuration du FTX-1.** Pour l’apprentissage des profils, activez Hamlib, la protection ROS, la régulation ALC et la restauration de l’atténuation par bande. Dans **Préférences → Radio → Émission**, vérifiez l’accordeur. **Détection par le poste** reprend le choix signalé par le FTX-1. Surveillez la première émission sans déplacer le curseur audio.

Configurez le poste, le port CAT et le débit dans **Préférences → Radio**. Les options de régulation et de protection se trouvent dans **Émission**.

**Accord externe ATU-100 · expérimental.** Cette option est désactivée par défaut. Si vous l’activez, WSJT-X AP1 peut émettre une porteuse après un changement de bande. Surveillez le poste. AutoPilot demande l’arrêt cinq secondes après la demande initiale, même si la confirmation de départ tarde. Si le départ reste sans confirmation après trois secondes, si l’arrêt reste sans confirmation à huit secondes ou si la fréquence change, AutoPilot demande l’arrêt et se désarme. Ces délais logiciels ne garantissent pas la coupure physique. Cette option est indépendante de l’accordeur interne du FTX-1.

**Confirmation du niveau audio.** Si le niveau est inconnu au moment d’enregistrer un profil, AutoPilot attend au maximum deux secondes la réponse de la même instance de WSJT-X AP1. Un changement de fréquence, de mode ou d’instance, une émission ou un TX programmé annule cette sauvegarde. Une réponse tardive peut actualiser le niveau affiché sans modifier le profil. Pour réessayer, attendez le retour en réception et relancez la sauvegarde.

- **Profils ALC.** Consultez **Détails radio → Profils ALC**. Avec la restauration activée, le niveau enregistré est prioritaire. AP1 doit le confirmer dans les deux secondes à l’armement.
- **Premier passage sans profil.** À l’armement ou au changement de bande, AutoPilot vérifie en réception le PTT, les fréquences CAT et WSJT-X, la consigne de puissance et la disponibilité du ROS numérique. Il demande à AP1 au moins 6 dB d’atténuation et 0,6 dB de plus que la référence validée la plus atténuée. Sans référence, il part à 7 dB. Il conserve toute atténuation déjà supérieure. Il attend la confirmation d’AP1 avant d’autoriser le trafic. Le gain USB MOD reste inchangé.
- **Apprentissage du profil de bande.** AutoPilot utilise les émissions normales. En régulation classique, la validation de la référence exige un PTT actif observé, au moins trois mesures simultanées fiables de puissance, d’ALC et de ROS, et une majorité de relevés de puissance dans la cible de 85 à 103 % sans alerte. En FT8 sur FTX-1, la première trame stable dans la cible peut créer la référence si elle manque. La colonne **ATT par consigne FT8** indique les départs appris séparément pour chaque puissance. Un niveau à 12 crans ou plus de la référence ne sert pas au démarrage d’une nouvelle session.
- **En cas d’échec.** Des mesures incohérentes pendant l’apprentissage font interrompre le trafic. Après confirmation du retour en réception, la rotation passe à une autre bande admissible et écarte la bande en cause jusqu’au désarmement. Sans rotation ou sans autre bande admissible, AutoPilot se désarme. Une puissance nulle sur toute la séquence, une confirmation AP1 absente ou un PTT incertain entraînent un arrêt de sécurité. Un ROS excessif reste traité par la protection ROS habituelle.
- **Puissance.** La régulation ALC ajuste le niveau audio au retour en réception. Si Hamlib indique 0 W sur toute une séquence (au moins trois relevés), AutoPilot armé avec régulation active demande l’arrêt du TX et se désarme. Vérifiez la puissance au poste avant de réarmer. Une lecture à 0 W ne prouve pas l’absence d’émission.
- **FTX-1 Optima.** Avec le SPA-1 reconnu et Hamlib 4.7.0 à 4.7.2, AutoPilot applique la [courbe corrigée par Hamlib](https://github.com/Hamlib/Hamlib/commit/90ff19026d9690c0f10ad813bb9b9dcf38615ddb) au relevé brut RM5. Par exemple, 50 correspond à 5 W au lieu de 8 W. Une lecture RM5 invalide ne valide pas le ROS. Les autres configurations conservent les watts fournis par Hamlib. La correction ne change ni la consigne ni les seuils de sécurité.
- **Plage de puissance classique.** Avec une ALC normale, le niveau audio reste stable entre 85 et 103 % de la consigne, soit 42,5 à 51,5 W pour 50 W demandés. AutoPilot retient la médiane des relevés valides de chaque émission.
- **Après une surcharge.** Sur une même bande et dans le même mode, AutoPilot conserve la limite audio la plus prudente si Hamlib indique par exemple 64,999 W puis 65 W. Les mesures de deux consignes différentes ne se cumulent pas pour autoriser une hausse. Le réglage audio reste inchangé pendant la trame.
- **Corrections audio classiques.** Une hausse demande normalement trois émissions faibles consécutives à fréquence, mode, consigne et atténuation identiques. Près de la cible (75 à 110 %), les corrections ordinaires se font par pas de 0,1 dB. Le profil de bande ne mémorise une hausse qu’après une émission stable qui la valide.
- **Pics d’ALC.** Un pic isolé est signalé à titre informatif. Des pics intermittents déclenchent un avertissement. Dans les deux cas, la hausse est bloquée. Une ALC durablement élevée prime sur la puissance et fait baisser l’audio dès le premier retour en réception. Une saturation prolongée entraîne une baisse plus forte. Pendant la session, AutoPilot évite de revenir au niveau qui a provoqué la surcharge sur la même bande, dans le même mode et à la même consigne.
- **Réapprentissage ALC classique.** Si une réduction automatique atteint au moins 12 crans (1,2 dB) au-dessus de l’atténuation validée, AutoPilot attend la confirmation d’AP1 en réception. Trois émissions consécutives dans la cible à fréquence, mode, puissance demandée et atténuation identiques permettent de mémoriser le niveau réduit. Il faut un PTT actif observé et des mesures cohérentes de puissance, d’ALC et de ROS numérique. Le compteur revient à zéro si une émission ne remplit pas ces conditions. Un bref pic décroissant au début peut être accepté pour mémoriser une réduction. Il reste signalé et interdit toute hausse.

**Départ protégé classique en FT8.** Après un départ mémorisé, deux trames faibles et stables espacées de 28 à 32 s peuvent autoriser une correction en réception. Selon les mesures, le pas peut atteindre 0,3 dB entre 55 % inclus et 65 % exclus de la consigne, puis 0,2 dB jusqu’à 80 % exclus. Le pas configuré reste un plafond. La poursuite exige une confirmation d’AP1 et un gain mesuré. Après un décalage du cadran ou une surcharge, trois trames faibles comparables sans pic permettent de récupérer au plus 0,1 dB.

Le réapprentissage ne lance aucune émission. Un changement manuel du curseur, de bande ou de mode, une perte de liaison ou un désarmement annule le suivi. En cas de « Hausse audio bloquée » hors de ce suivi, vérifiez le profil et les niveaux avant de toucher au gain.

#### FTX-1 après un défaut ROS

**En cours de trafic**, AutoPilot demande l’arrêt du TX si la protection ROS se déclenche. Avant l’accord de récupération, il attend que WSJT-X coupe **Enable Tx** et que le poste repasse en réception. Dans **Accordeur FTX-1 après défaut SWR**, choisissez **Détection par le poste** pour suivre le choix signalé par CAT. Vérifiez le voyant TUNE avant de forcer une sélection. Un changement ordinaire de bande ne lance aucun accord Hamlib.

**Fin d’accord.** AutoPilot interroge le poste toutes les 200 ms si le CAT le permet. Il écarte les mesures trop anciennes si plus de 400 ms séparent deux relevés sous porteuse ou le dernier relevé de la première puissance nulle. L’accordeur peut signaler la fin de l’accord jusqu’à une seconde après le dernier relevé sous porteuse. Toute nouvelle porteuse démarre une nouvelle série. L’accordeur doit rester prêt et la porteuse coupée pendant au moins 0,5 s. AutoPilot confirme le retour en réception, la coupure du PTT et le rétablissement de la puissance réglée. À défaut, il se désarme.

| Relevés de ROS sous porteuse | Décision en v1.0.44 |
| --- | --- |
| Deux derniers relevés valides, récents et sous le seuil | Reprise possible sur la même bande après les autres vérifications. |
| Deux derniers relevés valides, récents et au seuil ou au-dessus | Exclusion de la bande pour la session et recherche d’une autre bande. |
| Un seul relevé sur tout le cycle d’accord, valide, récent et au seuil ou au-dessus | Exclusion préventive de la bande pour la session et recherche d’une autre bande. |
| Mesure basse isolée, données périmées, manquantes ou contradictoires, ou un seul relevé exploitable parmi plusieurs | Désarmement sans exclusion. Vérifiez l’installation et l’accord avant de réarmer. |

Un relevé isolé ne valide jamais l’accord. Le ROS à 0 W ne compte pas. Le journal donne le délai de chaque lecture. [Essais en station et simulation de la porteuse brève sur 10 m](docs/TESTS_STATION.md).

**Accord réussi sur la même bande.** Si un défaut ROS interrompt le réapprentissage ALC protégé, AutoPilot relit l’atténuation via AP1 sans la modifier. Il se désarme sans réponse valide ou si le poste n’est plus en réception sur la même fréquence. Seules les nouvelles mesures comptent et les protections ALC et ROS restent actives. En régulation classique, seul le premier pas de 0,2 dB au maximum reste possible en deux trames après un accord automatique.

**Après une exclusion.** Dans les deux cas, AutoPilot essaie la prochaine bande admissible dans l’ordre configuré, sans nouvel accord. Seules les bandes autorisées pour l’antenne sont possibles. En rotation programmée, la bande doit aussi figurer dans la liste et son créneau UTC doit être ouvert. Sans destination admissible, AutoPilot se désarme et conserve les exclusions.

AutoPilot contrôle la réception, le créneau UTC et la fréquence annoncée par WSJT-X. Si Hamlib pilote le changement, une nouvelle lecture CAT doit confirmer la fréquence. Avec les profils automatiques, AP1 doit confirmer le niveau audio de la nouvelle bande. AutoPilot revérifie alors le créneau, la fréquence et le PTT. Une confirmation absente ou incohérente entraîne le désarmement.

### Pilotage Android

1. Mettez à jour le PC avec **MAJ**. Sur le téléphone (Android 8 minimum), [téléchargez l’APK FT8 AutoPilot v1.0.44](https://github.com/F4NJU/FT8-Autopilot/releases/download/v1.0.44/FT8-AutoPilot-Android.apk) et ouvrez-le pour l’installer. La démo fonctionne sans station.
2. Sur le même réseau, choisissez l’IPv4 privée du PC dans la fenêtre **Android**. Pour un accès distant via Tailscale, connectez les deux appareils au même réseau privé et choisissez l’adresse VPN du PC dès l’association. Si nécessaire, autorisez TCP 47836 uniquement sur ce réseau privé. N’ouvrez aucun port public sur la box.
3. Affichez le QR code et scannez-le directement sur le PC. Le code expire après deux minutes et ne fonctionne qu’une fois. Ne le partagez pas. Le téléphone mémorise la connexion chiffrée avec Android Keystore. Windows protège sa clé et l’empreinte du jeton avec le compte Windows. Aucun identifiant de carnet n’est nécessaire sur Android.
4. La liaison commence en lecture seule. Pour piloter, cochez **Autoriser les commandes depuis Android** sur le PC. Pour retrouver la liaison et ces droits après redémarrage du PC, cochez **Rétablir la liaison et ces droits au lancement d’AutoPilot**. Sinon, cliquez sur **Reprendre la liaison**. Relancer le téléphone ou mettre à jour l’appli ne demande pas de nouveau QR code.
5. Avant d’armer, vérifiez la révision AP1 attendue (R1 en v1.0.44, R2 obligatoire dans la prochaine version), la fréquence, le mode de trafic, la bande de départ et les listes de rotation du PC. Confirmez sur le téléphone. Vous pouvez aussi régler la chasse DX, toucher un indicatif pour modifier sa priorité, arrêter après le QSO ou demander l’arrêt TX. Vérifiez le retour en RX sur le poste.
6. **Gardez l’appli ouverte et le téléphone déverrouillé.** Après un armement depuis le téléphone, huit secondes sans nouvelles entraînent une demande d’arrêt TX et de désarmement sur le PC. Cela ne garantit pas la coupure physique de l’émission. Un armement local reste sous le contrôle du PC. La reconnexion ne réarme jamais le poste.
7. Si l’adresse change, reprenez la liaison sur la nouvelle adresse privée et modifiez-la aussi dans l’appli. Pour changer de téléphone ou retirer l’accès, cliquez sur **Révoquer le téléphone** sur le PC. Une seule association est conservée. Oubliez ensuite la station sur Android avant de l’associer à nouveau.

L’appli recherche une mise à jour au démarrage et propose aussi un contrôle manuel. Une fois désarmé, confirmez le téléchargement. L’appli vérifie le SHA-256, le nom du paquet, la version et la signature avant de proposer l’installation. Android peut demander d’autoriser cette source et de confirmer l’installation.

#### Alertes en arrière-plan

Mettez à jour le PC et le téléphone. Autorisez les notifications Android, puis activez **Alertes en arrière-plan** sur le téléphone connecté. Une notification permanente permet d’arrêter la veille. Elle consulte la station environ toutes les quatre secondes et signale les QSO, cibles DX, défauts ROS, retours RX non confirmés, désarmements et pertes de liaison. Android ou une coupure réseau peuvent retarder les alertes.

La veille ne prolonge jamais un armement à distance. Pour piloter, gardez l’application au premier plan. La veille reste facultative et doit être relancée après l’arrêt du service. L’association et le réseau Tailscale restent inchangés.

#### Bandes et contrôle ROS depuis le téléphone

- **Bandes** propose les fréquences principales FT8. Désarmez, attendez RX et confirmez la destination. Le PC commande la fréquence par CAT si disponible, sinon par AP1 local. Attendez la confirmation du cadran. Aucun accord ni armement automatique. Les bandes exclues restent bloquées.
- **Rotation** permet de choisir Manuel, Activité, Horaires ou Les deux. Touchez les bandes dans l’ordre souhaité pour chaque liste et indiquez la durée programmée en minutes. Une liste active doit contenir au moins une bande. Les créneaux UTC en orange restent verrouillés sur le téléphone et se modifient sur le PC. Enregistrez désarmé. Les exclusions ROS restent en place.
- **Filtres de réponse** règle les contacts déjà faits, les stations rares, les trajets favorables, les indicatifs spéciaux et les DXCC non confirmés. Touchez un indicatif décodé pour lui donner la priorité ou l’ignorer temporairement.
- **Contrôle ROS** affiche le seuil, les exclusions et les derniers relevés disponibles. Un relevé sans puissance ne valide pas l’antenne. Après avoir corrigé le problème, **Réinitialiser sans armer** efface toutes les exclusions ROS de la session et le défaut. L’armement reste une action séparée.
- **Mesurer le ROS** déclenche une émission après confirmation. Ce test expérimental exige un FTX-1 reconnu, Hamlib, la protection ROS, la révision AP1 locale attendue (R1 en v1.0.44, R2 dans la prochaine version), une fréquence principale FT8 libre et le poste désarmé en RX. Le PC vérifie une consigne de 5 W maximum puis demande l’arrêt après deux mesures valides, dès le premier ROS excessif ou au bout de 2 s. Un ROS excessif exclut la bande. Il n’y a aucun accord automatique.
- **Lire le journal du test.** Après la demande d’arrêt, recherchez `[SWR_TEST]` dans le journal du PC. Chaque ligne indique le temps écoulé en millisecondes, la puissance en watts, le ROS brut et la décision. Les motifs `over_5.5W` (plus de 5,5 W) et `invalid_power` (puissance absente ou invalide) déclenchent tous deux l’arrêt. Seuls les relevés marqués `accepted` comptent pour le résultat du test. Le champ `rm5` donne la valeur brute de puissance quand la correction est active.
- Faites le premier essai devant le poste, sur charge adaptée. Pendant la mesure, **Arrêt TX** est disponible sur le téléphone et remplace **Armer** sur le PC. Le délai de 2 s concerne la commande logicielle. Surveillez la puissance réelle et le retour RX. Si le PTT ou l’arrêt d’AP1 reste incertain, utilisez l’arrêt local et vérifiez le poste. La puissance initiale n’est restaurée qu’après confirmation de la fin de porteuse et de la réception. Le résultat horodaté reste associé à sa fréquence.

### Dépannage

Si l’armement échoue, suivez le message sur le mode, le PTT, le ROS, la liaison CAT, la fréquence ou le profil TX. Après une veille ou une perte de session UDP, attendez de nouveaux messages Heartbeat et Status de la même instance WSJT-X. AutoPilot réessaie d’ouvrir un port UDP indisponible et contrôle la liaison CAT activée en réception. Vérifiez la fréquence puis réarmez manuellement. Si le numéro COM a changé, corrigez-le dans **Radio**.

| Symptôme | Premier contrôle |
| --- | --- |
| **Port CAT ou débit non confirmé par Hamlib** | Laissez AutoPilot désarmé en réception. Dans **Préférences → Radio**, comparez le port COM et le débit à ceux du poste. Vérifiez si un autre programme utilise le port, puis relancez **Tester la station**. |
| Port CAT absent de la liste Windows | Vérifiez l’alimentation du poste, le câble USB de données et le port choisi. Relancez **Diagnostic de la station** en réception, AutoPilot désarmé. Si le port est présent, comparez le débit configuré avec celui du poste. |
| **AP1 non détecté** ou aucun décodage | Vérifiez l’instance WSJT-X, l’adresse et le port UDP du [guide rapide](#guide-rapide). |
| **!** près d’AP1 | Terminez le QSO et désarmez AutoPilot. Choisissez **Utiliser la version intégrée**. Fermez WSJT-X en RX, relancez AutoPilot et attendez le voyant AP1 vert (R1 en v1.0.44, R2 dans la prochaine version). |
| Stations visibles, aucune réponse | Contrôlez les deux cases WSJT-X, l’armement, les filtres et les dernières **Décisions**. |
| Départ refusé ou fréquence non confirmée | Vérifiez le mode FT8, la réception, **Enable Tx** désactivé, la liaison CAT ou AP1 et les exclusions pour ROS. Comparez la fréquence affichée sur le poste à celle de WSJT-X avant de réarmer. |
| Bande inchangée | Lisez le motif d’attente sur la console. Vérifiez les bandes autorisées, les profils ALC et les exclusions SWR. |
| Désarmement inattendu | Consultez **Tester la station → Dernier TX**. Après plus de 45 secondes de silence UDP, AutoPilot se désarme. Attendez le retour de la liaison avant de réarmer manuellement. |
| QSL ou DXCC indisponibles | Vérifiez le profil et les droits du jeton, puis cliquez sur **Actualiser Wavelog**. |

### Sauvegarde, mises à jour et assistance

- **Sauvegarde** dans **Journal et outils** crée un fichier privé `.ft8backup` pour le même compte Windows sur le même PC. Il contient les réglages, les profils ALC, la langue et les clés. Les journaux de QSO, les notes QSL et le profil WSJT-X restent séparés. Pour restaurer, désarmez AutoPilot et coupez **Enable Tx**.
- Le [changelog](CHANGELOG.md) regroupe les changements par version. La [dernière release](https://github.com/F4NJU/FT8-Autopilot/releases/latest) donne le détail des nouveautés et des essais restant à faire.
- **Mise à jour** télécharge l’installateur après votre accord et vérifie son SHA-256 avant de proposer l’installation.
- Au redémarrage après une mise à jour lancée depuis l’application, cliquez sur **Voir les nouveautés** pour lire le journal des modifications ou sur **Fermer** pour continuer. La proposition ne revient pas au démarrage suivant. Retrouvez les notes hors ligne dans **ⓘ → Voir les nouveautés**, dans la langue de l’interface.
- Pour [signaler un problème](https://github.com/F4NJU/FT8-Autopilot/issues), précisez la version, la bande et les étapes pour reproduire le défaut. Utilisez **Diagnostic → Exporter le ZIP anonymisé**. Gardez vos clés, sauvegardes et journaux bruts privés.

Les journaux se trouvent dans `%LOCALAPPDATA%\FT8-AutoPilot\logs`. Sur une nouvelle installation à partir de la v1.0.19, les préférences se trouvent dans `%APPDATA%\FT8-AutoPilot\settings.json`. Une mise à jour réutilise les dossiers existants pour conserver les préférences, la langue, les clés, les QSO et les envois en attente. Aucun déplacement manuel n’est nécessaire.

### Développement et licence

La CI GitHub contrôle le SHA-256 de l’archive portable AP1 publiée avant de l’extraire. Elle vérifie ensuite les exécutables, les DLL et les notices du paquet à partir de l’inventaire. L’installateur Windows est construit séparément.

[Fiche des essais en station](docs/TESTS_STATION.md) · [Inventaire des binaires AP1, notices et archives sources correspondantes](docs/AP1-INVENTORY.json)

**WSJT-X AP1** est un fork non officiel de [WSJT-X Improved PLUS 3.2.0](https://sourceforge.net/projects/wsjt-x-improved/), distribué sous GNU GPL v3. Merci à Joe Taylor K1JT, Steve Franke K9AN, Bill Somerville G4WJS, à Uwe Risse DG2YCB pour Improved PLUS et à tous les contributeurs. F4NJU a ajouté des commandes UDP pour les réponses, la période TX, la fréquence et l’atténuation audio. Modifications enregistrées le 3 septembre 2026 et publiées dans AP1 v1.0 le 20 octobre 2026.

[Sources du moteur fourni AP1-CQ1-R1](https://github.com/F4NJU/FT8-Autopilot/releases/download/v1.0.44/AP1-CQ1-source.zip) · [Instructions de compilation AP1-CQ1-R1](docs/AP1-CQ1.md) · [GNU GPL v3](https://www.gnu.org/licenses/gpl-3.0.html)

FT8 AutoPilot est distribué sous GPL-3.0-or-later, sans garantie. Les licences installées sont accessibles depuis **ⓘ → Licences locales**.

Avec Python 3.12 ou plus récent, depuis la racine du dépôt sous Windows, installez les dépendances et lancez les tests.

```powershell
python -m pip install -e ".[gui,test,build]"
python -m pytest -q
```

[Distribution avec AP1](docs/AP1_BUNDLING.md) · [Protocole de réponse](docs/WSJTX_DIRECT_REPLY.md) · [Préparation d’une release](docs/RELEASE_CHECKLIST.md) · [Licence GPL-3.0-or-later](LICENSE)
