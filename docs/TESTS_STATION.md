# Essais en station · FT8 AutoPilot

## À paraître · Profils de trafic

### Vérifié hors antenne

- [x] **Démarrage simulé.** Les tests sans interface vérifient que le choix apparaît une seule fois après l’assistant validé ou la relance par l’installateur, avant le démarrage du moteur. Une annulation de l’assistant, un aperçu et un lancement ordinaire ne le déclenchent pas. Le changelog reste proposé à la mise à jour.
- [x] **Fenêtres en français et en anglais.** Essais sur profil temporaire avec sauvegarde sous un nom, changement de langue, annulation et retour aux réglages précédents. Une réponse tardive du moteur après un arrêt ou la fermeture de la fenêtre ne déclenche aucune bascule.
- [x] **Fichiers locaux.** Le test simule un verrouillage de `settings.json` et vérifie que la copie précédente reste disponible. Les clés chiffrées et les réglages inconnus restent intacts.

### À vérifier sur PC en réception, AutoPilot désarmé

- [ ] **Première installation.** Terminer l’assistant, garder les réglages, puis relancer normalement. Vérifier que le choix n’apparaît qu’une fois et reste accessible dans **Préférences → Station → Profils de trafic**.
- [ ] **Mise à jour.** Avec des limites personnalisées, installer la mise à jour depuis AutoPilot. Garder les réglages, ouvrir le changelog et vérifier que les limites et les profils personnels sont conservés. Fermer puis relancer normalement, sans nouvelle offre.
- [ ] **Préréglages.** Comparer le résumé et les préférences après chaque choix. Vérifier les plafonds d’appels et d’émissions par étape, première émission comprise, et le classement. Équilibré donne 3/4 et score, Appels rapides 2/3 et signal, DX patient 5/6 et distance. Seuls ces trois champs changent.
- [ ] **Retour arrière.** Basculer sans donner de nom puis restaurer **Avant le dernier changement**. Refaire une bascule en donnant un nom aux réglages en cours. Vérifier que ce profil nommé reste disponible après deux autres changements et un redémarrage.
- [ ] **Gestion.** Enregistrer un profil avec des filtres, cibles DX, réglages CQ et horaires de rotation reconnaissables. Le renommer, le rappeler puis le remplacer par les réglages actuels et le supprimer. Vérifier que la suppression laisse les réglages actifs intacts.
- [ ] **Protection.** Vérifier les profils ALC, les exclusions ROS, les paramètres du poste et des carnets après bascule. AutoPilot doit rester désarmé. Rétablir les réglages de départ avant toute reprise du trafic.

## À paraître · Réponses FT8 et répétitions

### Vérifié hors antenne

- [x] **Réglages.** Le profil neuf utilise 2 et 3 répétitions. Un profil enregistré avec « Sans limite » ou 0 conserve son choix.
- [x] **Décompte.** L’activation seule ne compte pas. Une trame signalée plusieurs fois, même avec un texte tardif, compte une fois. Sans réponse, la demande d’arrêt suit le troisième appel.
- [x] **Progression.** Une réponse au troisième appel permet ensuite quatre reports à la même étape. La variation du rapport signal/bruit ne remet pas le compteur à zéro. Un RR73 reçu à la dernière écoute permet de passer au 73.
- [x] **Dernier créneau RX.** La demande d’arrêt intervient à 0,5 s de la fin de l’écoute. Si ce contrôle est manqué, le premier statut du TX suivant déclenche la demande d’arrêt. Une confirmation RX provenant d’une autre adresse est écartée. Sans confirmation sous 2 s, AutoPilot se désarme.
- [x] **Pause.** Après confirmation RX, le simulateur choisit un autre correspondant et respecte la pause du premier indicatif. Délais vérifiés de 300 et 60 secondes.
- [x] **Cadran.** Le compteur reste actif avec les écarts de 500, 1 000 et 2 000 Hz testés. Aucun changement de fréquence envoyé. Un changement de bande et un écart de 3 000 Hz restent exclus.

### À vérifier en station

- [ ] Pendant le trafic normal sous surveillance, si la limite est atteinte, comparer les trames de `ALL.TXT` aux étapes et à la demande d’arrêt du journal AutoPilot. Vérifier le retour en réception avant tout nouvel appel. Ne pas provoquer d’émissions supplémentaires pour atteindre une limite et garder les protections actives.

## À paraître · WSJT-X AP1-CQ1-R2

### Vérifié hors antenne

- [x] **Décompte.** Le [test natif](../tests/native/test_ap1_watchdog.cpp) simule 60 secondes de départ différentes. Les seuils de 2 et 4 minutes correspondent à 120 et 240 secondes. Le compteur reste à 3 minutes écoulées à 239,999 s.
- [x] **Remises à zéro.** Le test couvre la continuité entre les trames, la remise à zéro explicite, la désactivation suivie d’une réactivation et un contrôle tardif.
- [x] **Compatibilité.** En simulation, R1 conserve les CQ locaux avec avertissement de version. Le banc refuse R1 avant toute commande au poste.

### Contrôles en station à faire

- [ ] **Mise à jour.** En réception, vérifier le voyant **AP1-CQ1-R2** et la révision `260818-AP1-CQ1-R2` dans le journal. Comparer **Settings → General → Tx watchdog** et **Enable Wait features** aux valeurs d’avant la mise à jour. La valeur choisie doit être conservée, même si elle diffère de l’exemple de 4 minutes.
- [ ] **Trafic normal sous surveillance.** Garder les protections actives et comparer les changements du compteur aux messages réellement émis. Ne pas prolonger une émission ou répéter des appels pour provoquer une alerte. Si une alerte survient, vérifier l’arrêt du TX, le retour en réception et la réaction d’AutoPilot.

## FT8 AutoPilot v1.0.44 · 2 janvier 2027

### Vérifié hors antenne · Poste et WSJT-X AP1 simulés

- [x] **Relecture de neuf trames enregistrées sur 20 m à 50 W.** Chaque trame a été rejouée séparément avec son niveau initial. Pour 26,7 W mesurés à ATT 62, le simulateur demande ATT 56 dès le premier retour en réception. La puissance après correction reste à mesurer sur le poste.
- [x] **Départ et retour au dernier bon niveau.** Dans le scénario avec référence 38 et ancienne protection 62, le départ à 50 W passe à 40 après les contrôles en réception. Les essais couvrent la confirmation AP1, une baisse ou un plafonnement de puissance après une hausse, la montée de l’ALC en fin de trame et la séparation des niveaux à 50 et 65 W.

### À vérifier sur PC · Mise à jour v1.0.43 → v1.0.44

- [ ] Terminer le QSO, désarmer et utiliser **MAJ**. Vérifier la version, l’affichage du changelog, la langue, les profils et la révision **AP1-CQ1-R1** en réception.
- [ ] Dans **Détails radio → Profils ALC**, comparer les niveaux de la colonne **ATT par consigne FT8** pour les bandes déjà utilisées. Après une mise à jour Android sans désinstallation, vérifier que l’association au PC est conservée.

### À vérifier en station

Pendant une session normale sous surveillance, relever les points suivants uniquement si le cas se présente. **Ne pas provoquer d’émission pour déclencher le watchdog.** Conserver les réglages de gain et les protections.

- [ ] **Après une alerte du watchdog.** Si deux statuts RX de WSJT-X espacés d’au moins deux secondes pendant la pause confirment le même décalage sur la même bande, comparer les deux fréquences affichées et leur écart en Hz avec les cadrans. Vérifier la disparition de l’alerte au retour à la fréquence initiale ou à la fin du suivi. L’écart seul ne permet de conclure ni sur la cause ni sur la fréquence RF émise.
- [ ] **FTX-1 en FT8.** Lors du prochain QSO surveillé, relever l’ATT de départ, la consigne et les valeurs de PO, d’ALC et de ROS. Vérifier que l’audio reste fixe pendant le TX et que chaque ajustement attend le retour en réception et la confirmation d’AP1. Une seule trame complète exploitable suffit. Avec 50 W demandés, le niveau peut se stabiliser entre 40 et 45 W si la hausse dégrade le résultat. Vérifier le départ lors du prochain armement sur la même bande à la même puissance.
- [ ] **CQ dirigé.** En réception, si un CQ vise un autre pays, vérifier que la station n’est pas choisie en mode Réponses, y compris avec un fichier CTY sans numéros DXCC.
- [ ] **Réapprentissage ALC classique.** Comparer le compteur aux trames admissibles du journal. Vérifier **Puissance basse** (1/3, 2/3 ou 1/2 sous conditions), **Départ protégé** (80 % à moins de 85 %) et **TX dans la cible** (85 à 103 %). Hors progression, vérifier le minimum visé ou l’attente de mesures.
- [ ] **Interruption.** Vérifier qu’un TX interrompu sans mesures remet la série à zéro et qu’un changement de fréquence efface les mesures et la série, même sur la même bande.
- [ ] **ATT provisoire sur 20 m en FT8.** Si le cadran se décale pendant le réapprentissage protégé à un niveau confirmé par AP1 et éloigné de la référence, vérifier la mention **Réapprentissage suspendu**, la fréquence initiale et l’absence de hausse audio. Ce suivi est indépendant de l’alerte après watchdog.
- [ ] **Retour à la fréquence initiale.** Dans la même session armée, hors QSO et après la pause éventuelle, vérifier deux statuts RX stables à au moins deux secondes d’intervalle. Comparer les cadrans, vérifier le PTT au repos et la consigne inchangée. Dans le journal, contrôler la relecture de l’ATT exacte par la même instance AP1 en moins de deux secondes.
- [ ] **Après reprise.** Vérifier que la reprise seule ne déplace pas le curseur, ne modifie pas le profil et ne déclenche ni réarmement, ni QSY, ni accord. En réapprentissage classique, une hausse attend trois nouvelles trames faibles et fiables. Sur FTX-1 en FT8, elle peut intervenir dès la première nouvelle trame exploitable.
- [ ] **Reprise impossible.** En cas de confirmation absente ou tardive, vérifier que la hausse reste bloquée. Un désarmement ou un geste manuel sur le curseur annule la reprise. Distinguer une ATT provisoire connue d’un **Écart d’ATT** inexpliqué dans **Détails radio → Profils ALC**.
- [ ] **Spot après émission.** En Chasse DX et en Réponses, vérifier que tout QSY suggéré par un spot attend au moins deux secondes après le retour en réception et que le spot est toujours valable à ce moment.

## FT8 AutoPilot v1.0.43 · 1er janvier 2027

### Vérifié hors antenne · Poste et WSJT-X AP1 simulés

- [x] **Relecture du 20 m à 50 W.** Après un accord réussi et une confirmation AP1 simulée à ATT 62, la relecture des mesures donne 30,7, 30,0 puis 29,3 W de puissance médiane. La deuxième trame descend sous 30 W. AutoPilot attend la troisième pour demander ATT 61 (+0,1 dB). La référence validée reste à 38. Une confirmation absente ou incohérente empêche la reprise.
- [x] **Contrôle de la reprise.** La demande de lecture de l’atténuation ne déplace pas le curseur. Si le PTT reste actif ou inconnu à la confirmation AP1, AutoPilot demande l’arrêt et bloque le réarmement tant que la réception reste incertaine.
- [x] **Simulation du 10 m.** Après le défaut ROS en trafic, le FTX-1 simulé fournit une seule mesure sous porteuse à 6,5 W avec un ROS de 5,00. Une fois la fin d’accord, le PTT coupé et la puissance restaurée confirmés, AutoPilot exclut le 10 m, passe sur 40 m et attend le profil AP1. Il ne relance aucun accord. Le test couvre aussi une autre rotation, une bande déjà exclue et l’absence de destination.

### À vérifier sur PC · Mise à jour v1.0.42 → v1.0.43 en réception

- [ ] **Depuis la v1.0.42.** Terminer le QSO, désarmer et vérifier le retour en réception. Cliquer sur **MAJ** en haut de la fenêtre. Vérifier que la v1.0.43 est proposée, puis installer la mise à jour.
- [ ] **Au redémarrage.** Contrôler la version **v1.0.43**, le maintien du désarmement, la langue, les profils audio et la rotation. Ouvrir **Voir les nouveautés** et vérifier que les notes décrivent la reprise après défaut ROS. À la relance suivante, vérifier que les notes restent accessibles par **ⓘ → Voir les nouveautés** sans nouvelle invitation.
- [ ] **Bandeau AP1.** Attendre le voyant vert **AP1-CQ1-R1** près de la bande. Comparer la fréquence de WSJT-X à celle du poste et vérifier les décodages. En cas d’alerte, rester désarmé et relever la révision dans le journal de session.
- [ ] **Bande chargée.** Cliquer sur plusieurs lignes de **Décodages** et vérifier le score ou le motif affiché. Contrôler que la carte conserve la sélection et l’heure du QSO à l’arrivée d’un nouveau spot.
- [ ] **Bilan.** Rejouer une période connue de ALL.TXT, vérifier les doublons et comparer le nombre de contacts à l’ADIF. La simulation doit rester sans émission, sans changement de fréquence et sans écriture au carnet.

### À vérifier avec l’opérateur devant le poste

Vérifier l’antenne, la fréquence et la puissance avant de confirmer l’armement. Contrôler l’installation avant de réutiliser le 10 m. Garder une coupure physique à portée de main. **F12** fonctionne lorsque FT8 AutoPilot est au premier plan. Arrêter dès la première anomalie et contrôler le retour en réception sur le poste. **Ne pas provoquer de ROS élevé.**

- [ ] **Si un accord interrompt le réapprentissage protégé.** Après un accord réussi sur la même bande, vérifier la relecture de l’atténuation AP1 sans déplacement du curseur. Contrôler les deux ou trois trames suivantes dans le journal. Aucune hausse ne doit avoir lieu sur la première trame.
- [ ] **Si le cas du 10 m se reproduit.** Pour un unique relevé valide et récent au seuil ou au-dessus sur tout le cycle, contrôler la fin de l’accord, le retour RX, le PTT coupé et la puissance restaurée. Vérifier **Repli en cours**, puis **Exclusion ROS**, le passage à la prochaine bande admissible sans deuxième porteuse et la confirmation du cadran et du profil AP1 avant reprise. Sans destination admissible, vérifier le désarmement et le maintien de l’exclusion.
- [ ] **Armement et départ.** Sur banc avec émission inhibée, annuler une confirmation en mode Réponses. Vérifier l’absence de QSY. Essayer ensuite **Départ → 40 m** si cette bande est autorisée. Avec les réglages standard, vérifier 7,074 MHz sur les deux cadrans et la confirmation du profil actif avant le premier appel. Contrôler l’arrêt par F12.
- [ ] **Premier TX et puissance.** Après redémarrage, vérifier le départ protégé puis comparer **Dernier TX** au poste et, si disponible, à un wattmètre indépendant. Relever consigne, puissance au début et à la fin de la trame, ALC, ROS et atténuation. La flèche nécessite au moins neuf couples puissance/ALC valides et continus avec PTT confirmé.
- [ ] **Fin de contact.** Sur un vrai QSO en Réponses, demander **Arrêter après ce QSO**. Vérifier la fin du 73, le retour RX, le PTT coupé, le désarmement et une seule inscription dans le carnet choisi.
- [ ] **Rotation.** Lors d’une autre session, laisser arriver une échéance pendant un QSO. Vérifier que la bascule attend sa fin, respecte les créneaux UTC et les exclusions ROS, puis confirme le cadran et le profil de destination. Laisser l’option ATU-100 désactivée et vérifier l’absence d’accord au QSY ordinaire.
- [ ] **CQ.** Sur une fréquence principale, comparer le TX DF au waterfall et à la marge de la parité retenue. Vérifier la priorité à l’appel direct, puis la reprise après QSO. Un spot seul ne doit déclencher ni QSY ni réponse en CQ pur.

### Essais distincts à prévoir

- [ ] **ATU-100 externe, expérimental.** Réserver ce test à un banc équipé de cet accordeur et à un opérateur présent. L’option peut déclencher une porteuse après un QSY. Vérifier la demande d’arrêt cinq secondes après la demande initiale et le retour effectif en RX. Simuler les confirmations manquantes ou tardives hors antenne. Laisser l’option désactivée sur la station équipée uniquement de l’accordeur interne.
- [ ] **Android.** Reprendre séparément les contrôles manuels d’association, de reconnexion et d’arrêt après perte de liaison. Aucun essai téléphone inclus dans la validation PC.

En cas d’écart, conserver l’heure UTC, le mode, la bande, la révision AP1, le journal de session et les lignes correspondantes de ALL.TXT. Masquer les données privées avant partage.

## Historique des essais antérieurs à la v1.0.43

### 1er janvier 2027 · PC de référence avant les correctifs de la v1.0.43

- **Liaison et armement.** La liaison Hamlib et WSJT-X AP1 a été rétablie en réception. L’armement de la version de travail a ensuite été confirmé en session.
- **40 m à 10 h 31.** L’opérateur a validé l’accord automatique interne du FTX-1 Optima. Sur 26 mesures, les deux dernières indiquent un ROS de 1,00.
- **10 m à 10 h 36 · accord non validé.** Deux mesures de ROS à 5,00 en trafic ont déclenché la protection. L’accordeur interne s’est activé puis est revenu au repos. Une seule mesure sous porteuse était disponible pendant l’accord, avec un ROS de 5,00 à 6,5 W. AutoPilot a arrêté le trafic et s’est désarmé sans exclure la bande.

### Régulation du 29 décembre 2026 · FTX-1 Optima

- [x] Essai supervisé en arrière-plan sur 20 m en Réponses. Consigne CAT 65 W, neuf trames complètes et 207 mesures RF exploitables. Après deux trames à 45 puis 43 W de médiane, AP1 a confirmé le passage de 62 à 60 en réception. Les deux corrections suivantes ont demandé trois trames chacune, de 60 à 59 puis de 59 à 58.
- [x] Un contact terminé et accepté par Wavelog. Arrêt au premier watchdog de WSJT-X, PTT coupé et retour en réception confirmés. Départ protégé et référence validée inchangés.
- [ ] **Puissance à vérifier.** Les médianes par trame restent entre 41 et 45 W, avec ROS maximal de 1,026 et ALC maximale de 0,266. Lors d’un prochain essai supervisé, comparer en même temps l’indicateur du poste, la télémétrie et un wattmètre indépendant. Relever les valeurs en début et en fin de trame avant de modifier les limites.

### Contrôles du 28 décembre 2026 · PC après v1.0.41

- **Réception réelle.** Parcours manuel dans AutoPilot, désarmé, sur 40, 20, 15 et 10 m puis retour sur 20 m. Fréquences concordantes dans AP1 et Hamlib. Aucun accord ni TX. La rotation adaptative a aussi été observée du 20 vers le 15 m en mode Réponses.
- **Émission surveillée sur 20 m.** Deux pics d’ALC à 1,00 lors de la première séquence. Le second essai a démarré avec l’atténuation corrigée. Un QSO complet, RR73 reçu, dernier 73 émis jusqu’au bout, ADIF et réponse positive de Wavelog puis désarmement demandé en fin de contact. Sur ces trois TX, ALC à 0,234 et puissance médiane par période de 52,3 à 53,4 W pour 65 W demandés. Le niveau de départ protégé est resté distinct de la référence après relance. Ces valeurs sont propres à cette station.
- **Hors antenne.** Relecture des mesures et des échanges. Tests simulés de l’arrêt, y compris F12 dans la confirmation, des profils sans accusé AP1 et du délai de fin de QSO.
- **Accord réel avant le correctif.** Sur 20 m en détection par le poste, la commande d’accord a lancé un cycle de 6,7 s. Dernier pic à 5,00 à 5,953 s, puis ROS de 1,00 à 6,201 et 6,453 s sous porteuse. Retour en réception à 6,703 s, voyant TUNE maintenu. La commande a été testée séparément de la reprise automatique.
- **Rejeu hors ligne après le correctif.** La séquence complète autorise la reprise sur 20 m. En retirant un ou deux des derniers relevés sous porteuse, le logiciel se désarme sans écarter la bande ni modifier les exclusions existantes.

## Contrôles complémentaires par fonction

### Préparation

Les essais automatisés utilisent un poste simulé. Pour l’essai sur l’air, restez devant le poste, vérifiez l’antenne et la puissance, et gardez la commande de désarmement accessible. Arrêtez à la première anomalie. Ne débranchez rien en émission et ne provoquez pas de ROS élevé.

## v1.0.41 · Rythme CQ et répétitions FT8

- [ ] Sur banc, vérifier les réglages par défaut (60 s, 30 s, 3 CQ, 30 s). Passer à 30 s d’écoute, 60 s d’intervalle, 5 CQ et 180 s de pause. Relancer le logiciel et contrôler les quatre valeurs.
- [ ] Comparer **CQ au plus tôt** avec les créneaux UTC. Vérifier la dernière période RX, les deux parités, le refus sur TX DF occupé et la bascule après la pause. Un appel direct admissible annule la bascule. En alternance, conserver un cycle pour les réponses.
- [ ] En **CQ et appels directs**, vérifier qu’un CQ prioritaire ou un spot ne déclenche ni réponse ni annonce de candidat. Vérifier la réponse à un appel adressé à la station. En MIX, un CQ admissible doit redevenir candidat.
- [ ] Sur banc, essayer 3 répétitions d’appel, 2 par étape, 1 pour le 73 et 120 s d’attente. Contrôler les TX dans ALL.TXT, le passage à l’étape suivante après une réponse tardive, l’arrêt en RX avant la répétition de trop et la reprise après abandon. Vérifier qu’un appel conservé depuis plus de 15 s nécessite un nouveau décodage.
- [ ] En cas d’écart, conserver le journal AutoPilot, l’extrait ALL.TXT, l’heure UTC, le mode et la révision AP1. Masquer les données privées avant partage.

## v1.0.41 · FTX-1 et réapprentissage ALC

- [ ] En trafic normal et sous surveillance, si une forte baisse automatique se produit, vérifier la confirmation d’AP1 puis le compteur **Réapprentissage ALC**. Ne pas provoquer de saturation ni de ROS élevé.
- [ ] Sur 20 m, après trois émissions stables dans la cible, vérifier le niveau mémorisé dans **Détails radio → Profils ALC** puis sa restauration au prochain passage. Les valeurs d’atténuation dépendent de la station.
- [ ] Sur 15 m, si la puissance reste basse après la réduction, contrôler qu’aucune hausse ne précède trois émissions faibles propres et que le pas est limité à 0,1 dB. Aucun enregistrement sur puissance basse. Un pic d’ALC doit bloquer toute hausse.
- [ ] Si l’avertissement persiste, conserver l’heure, la bande, la consigne de puissance, les deux valeurs d’atténuation et le journal local.

## v1.0.40 · diagnostic, Chasse DX, bilan et Android

- [ ] Pour un indicatif signalé sur deux bandes, vérifier qu’une bande déjà exclue laisse l’autre disponible. Le QSY doit attendre la fin du QSO. Aucun appel sans décodage local. Après une minute sans décodage, vérifier la pause de cinq minutes pour cet indicatif sur toutes les bandes.
- [ ] Si une commande reste sans TX, relever le compteur dans **Décisions**, exporter le ZIP et vérifier dans la rubrique « tx_incidents » de diagnostic.json la cause et les secondes avant l’incident. Contrôler l’absence d’indicatifs et de messages. Ne pas provoquer de défaut en émission.
- [ ] Rejouer le même extrait avec puis sans les réglages personnels. Vérifier un seuil SNR, une cible prioritaire et un doublon. Un QSO enregistré après le créneau ne doit pas faire écarter la station à cette heure-là.

- [ ] En RX, ouvrir **Bilan → Simulation** sur ALL.TXT. Rejouer une ancienne période UTC, comparer une réponse directe et un CQ, puis contrôler le TX inscrit au créneau suivant. La simulation seule ne doit produire ni TX, ni QSY, ni enregistrement de QSO.
- [ ] Pendant un échange supervisé, comparer **Décisions** au mode armé, à Enable Tx, au TX puis RX de WSJT-X et au PTT du poste si disponible. En cas d’écart, conserver l’heure UTC, la bande et le ZIP anonymisé.
- [ ] En chasse, vérifier l’effacement du décodage local au QSY puis après une minute sans nouvelle réception. Comparer les heures des spots sur deux bandes et l’âge du dernier succès HamQTH.
- [ ] Dans **Rendement CQ et QSO**, rapprocher les CQ confirmés et les appels directs du créneau suivant avec ALL.TXT. Deux appelants sur le même CQ ne doivent compter qu’une seule réponse. Distinguer une tentative en cours d’un abandon.
- [ ] Téléphone et PC mis à jour, station désarmée, activer les alertes en arrière-plan sur le réseau privé habituel. Masquer l’appli, vérifier une perte de liaison en fermant WSJT-X en RX, sa reprise sans réarmement, puis l’arrêt de la veille depuis la notification. Vérifier également l’absence d’alertes répétées. Ne pas provoquer de défaut ROS.

## Chasse DX sans clé · v1.0.39

- [ ] En RX, vérifier les bandes autorisées puis actualiser **Chasse DX → Indicatifs spéciaux** avec une configuration sans clé. Vérifier les dates, les crédits au survol et l’absence de doublons. Une liste vide est possible sans activité FT8 récente.
- [ ] Vérifier que la chasse mixte affiche la source de l’écoute. Pour une cible sur une autre bande, finir le QSO avant tout QSY et vérifier qu’aucun appel à la cible ne part sans décodage local de WSJT-X.
- [ ] Sans décodage local, vérifier la reprise après une minute et le délai de cinq minutes avant un nouvel essai. En CQ pur, un spot seul ne doit déclencher ni déplacement ni réponse.
- [ ] En cas de problème, conserver le journal de session, l’indicatif, la bande, la source et l’heure UTC. Ne pas joindre de clé ou de fichier de réglages.

## CQ et compagnon AP1 · v1.0.39

- [ ] En RX avec un WSJT-X externe ancien, vérifier le voyant orange. Annuler puis confirmer **Utiliser la version intégrée**. Vérifier que le programme externe reste ouvert. Le fermer en RX, relancer AutoPilot et vérifier **AP1-CQ1-R1** en vert et le profil habituel.
- [ ] Sur une principale FT8 chargée, comparer les décodages pairs et impairs au waterfall et à la marge du créneau choisi. Attendre deux périodes complètes de chaque parité. Vérifier 90 Hz minimum en automatique, 150 Hz sur les deux en fixe.
- [ ] Comparer sur PC et téléphone le compteur d’écoute, le prochain créneau possible et les indicatifs écartés. Vérifier qu’un appel direct garde la priorité et qu’un spot seul ne déclenche rien en CQ pur.
- [ ] En l’absence de TX DF pendant 2 min après écoute complète, vérifier le maintien sans rotation puis le QSY avec rotation, hors QSO, hors bande exclue et sans accord automatique. Vérifier le retour à l’écoute après le QSY.
- [ ] En cas d’écart, conserver le journal AutoPilot, les lignes correspondantes de ALL.TXT, l’heure UTC, le TX DF et la bande.

## Commandes Android · v1.0.39

- [ ] En réception, vérifier que **Bandes** change immédiatement le cadran sans accord et que **Départ** reste indépendant. Comparer WSJT-X et le poste.
- [ ] Tester deux listes différentes, leur ordre, la durée programmée et la conservation des horaires UTC et exclusions ROS après enregistrement et reconnexion.
- [ ] Vérifier les filtres de réponse et l’action Ignorer sur une station décodée.
- [ ] Sur charge adaptée, devant le poste, confirmer une seule mesure ROS. Contrôler la consigne et la puissance réelle, le retour en RX, le PTT et la restauration de la consigne. Interrompre localement en cas d’anomalie.
- [ ] Après un défaut réel corrigé, vérifier la réinitialisation sans réarmement. Ne pas provoquer de ROS élevé.

## Pilotage Android et voyant AP1 · v1.0.38

- [ ] En réception, installer la MAJ Windows. Vérifier AP1-CQ1-R1 dans le bandeau, puis la disparition et le retour du voyant au redémarrage du moteur.
- [ ] Sur Android 8 ou plus récent, installer l’APK et scanner le QR du PC avec la caméra. Vérifier d’abord la lecture seule et comparer fréquence, RX, QSO et décodages.
- [ ] Avec le VPN actif sur les deux appareils, tester la reprise en 4G, puis relancer l’appli et la liaison du PC sans nouveau QR. Vérifier la révocation depuis le PC.
- [ ] Sur banc d’essai, émission RF bloquée, autoriser le pilotage et armer depuis Android. Vérifier l’arrêt demandé après huit secondes de perte de liaison et l’absence de réarmement à la reconnexion. Contrôler le PTT et le retour réel en RX sur charge adaptée sous surveillance.
- [ ] Lors de la prochaine mise à jour Android, vérifier la proposition au lancement, l’installation et la conservation de l’association.

## Mise à jour intégrée · v1.0.36

- [ ] Poste désarmé et en réception, lancer la mise à jour depuis AutoPilot. Vérifier la version au redémarrage, lire les nouveautés, puis les rouvrir dans **ⓘ** en français et en anglais, même hors ligne.
- [ ] Redémarrer normalement et vérifier que la proposition ne revient pas. Sur une autre installation, choisir **Fermer** dès le premier affichage et vérifier le même comportement.

## Priorité · Bande de départ · v1.0.36

- [ ] En réception, émission matériellement inhibée, partir de 21,074 MHz. Après la réouverture de la liaison, choisir **Départ → 20m**, cliquer une fois sur **Armer** et laisser WSJT-X renvoyer sa fréquence. Vérifier la cible 14,074 MHz dans la confirmation avec les réglages standard. Avant confirmation, aucun QSY ni armement.
- [ ] Confirmer uniquement si la station est prête. Vérifier le cadran du poste et WSJT-X à 14,074 MHz puis le profil 20 m, sans accord automatique. Vérifier que le délai de rotation commence après la confirmation de fréquence, puis désarmer.
- [ ] Pendant une attente, cliquer sur **Annuler**. Vérifier que la bande reste sélectionnée et qu’aucune demande ne repart à la réception tardive de la fréquence. Tester le délai de 15 secondes et les pertes de liaison en simulation.

## Accord automatique interne du FTX-1 Optima · diagnostic par bande

Ces points de diagnostic servent en cas de nouvel incident. Si un ROS élevé apparaît naturellement, noter l’heure UTC, la bande et le seuil choisi. Ne pas déclencher volontairement la protection.

- Vérifier que le TX s’arrête avant l’accord et qu’aucun nouvel appel ni QSY ne part pendant la vérification. Contrôler le retour RX, le PTT, l’accordeur et la puissance réglée.
- Relever les lignes « tune poll » et leur champ « cat_ms ». Vérifier le temps écoulé entre les deux dernières lectures sous porteuse puis jusqu’à la première puissance nulle. Si un intervalle dépasse 400 ms, vérifier que les mesures périmées sont écartées (« Discarding stale tune SWR »).
- Si la puissance tombe avant le passage de l’état 3 à 1, vérifier que le logiciel conserve des mesures fraîches pendant la transition, au plus une seconde après le dernier relevé sous porteuse. Vérifier le PTT après 0,5 s de réception stable et la restauration de la consigne.
- Comparer les deux dernières mesures de ROS sous porteuse dans le journal (ligne `tune end`). Si elles sont toutes deux sous le seuil, vérifier la reprise après la temporisation. Ignorer le ROS à 0 W.
- Depuis la v1.0.43, si toute la porteuse n’a donné qu’une seule mesure valide et récente au seuil ou au-dessus, vérifier l’exclusion préventive de la bande après confirmation du retour en réception et de la puissance restaurée. Une mesure isolée ne valide jamais la reprise sur place.
- Si la mesure unique est basse ou si les données sont absentes, périmées ou contradictoires, vérifier le désarmement sans exclusion supplémentaire, sans changement de bande et sans second accord. Contrôler l’installation avant de réarmer.
- [ ] En simulation uniquement, vérifier que deux valeurs finales au seuil ou au-dessus excluent encore la bande pour la session. Vérifier la bascule sur une bande autorisée ou le désarmement si aucune ne reste.

## En réception

- [ ] **Assistant.** Ouvrir Préférences → Station → Assistant de station. Comparer indicatif, port UDP et poste avec le profil WSJT-X utilisé. Fermer sans enregistrer et vérifier que les réglages sont inchangés.
- [ ] **Reconnexion.** En réception et désarmé, fermer puis rouvrir WSJT-X. Après expiration de l’ancienne session, vérifier que les données reviennent et qu’AutoPilot reste désarmé. Refaire le contrôle après veille de Windows, puis après reconnexion USB en réception. Vérifier le port COM si Windows le renumérote.
- [x] **Accordeur interne de la station d’essai.** Les deux prises étaient réglées sur INT. Le poste a renvoyé AC100 avec TUNE éteint et AC101 avec TUNE allumé. La commande AC001 n’a pas activé l’accordeur de cet exemplaire. La sélection « Détection par le poste » a permis de conserver le chemin observé. Vérifier séparément les autres configurations.
- [ ] **DXCC.** Comparer deux bandes du même profil Wavelog avec un indicatif confirmé sur une seule bande. Le total toutes bandes doit compter l’entité une fois. Vérifier les QSO non classés.

- [ ] **Créneaux UTC.** Programmer deux bandes adaptées à la station, avec un créneau traversant minuit. Vérifier la réouverture des préférences, la traduction et l’ordre. Dans une période sans bande ouverte, vérifier l’attente en réception et la prochaine ouverture.
- [ ] **Carrés.** Saisir un champ et un carré dans la liste personnelle, par exemple `@JN` et `@IO91`. Vérifier que le locator de l’émetteur est utilisé et qu’aucun spot distant ne déclenche seul un appel.

## Sélection et CQ expérimental

- [ ] **Armement par onglet**. Après un CQ, désarmer et réarmer depuis Réponses. Vérifier la confirmation, le mode actif et la sélection d’un CQ local. Refaire le test depuis Chasse DX puis CQ, MIX et alternance. Pendant un QSO, consulter un autre onglet et vérifier que le mode actif reste le même.
- [ ] **Annulation**. Changer d’onglet pendant l’attente du cadran, puis annuler une confirmation. Vérifier l’absence de QSY et d’armement. Vérifier qu’Android utilise le mode choisi dans Trafic et que les exclusions ROS persistent.

- [ ] **Onglet CQ de la fenêtre principale**, vérifier que le mode et la recherche audio précédents sont conservés et absents de Préférences → Réponses. Désarmé, vérifier Annuler, puis Appliquer et la persistance au redémarrage. Vérifier qu’ouvrir l’onglet ou changer de langue ne modifie pas le mode. Une fois armé, les réglages sont verrouillés. Comparer le dernier TX DF, le numéro de l’appel et la prochaine parité au journal.

- [ ] **Spots en CQ et appels directs**, sans chasse active, simuler un spot PSK Reporter sur 15 m pendant l’écoute du 20 m. Tester un indicatif rare et un DXCC non confirmé, y compris quand le TX DF est occupé. Vérifier que le spot reste visible, sans QSY ni réponse à son CQ local, même avec une priorité temporaire. Vérifier qu’un appel direct admissible passe et que la rotation suit la bande prévue à l’échéance.
- [ ] **Changement de mode**, vérifier que le suivi des spots reste disponible avec le CQ automatique désactivé et en alternance. Lancer une chasse manuelle, puis l’arrêter et vérifier le retour au mode CQ sans suivi automatique des spots.

- [ ] **Séries sans réponse avec les réglages par défaut**, en simulation ou sur banc avec réception FT8 et charge adaptée, vérifier trois CQ à 00, 30, 00 s puis deux créneaux RX complets. Le CQ suivant peut partir à 45 s, puis à 15 et 45 s, avant retour aux créneaux pairs. Comparer les lignes `[CQ]` du journal (parité et numéro d’essai) à WSJT-X. Vérifier aussi l’alternance avec un cycle supplémentaire de 30 s pour les réponses ordinaires.
- [ ] **Réponse au troisième CQ**, vérifier qu’un appel direct admissible est traité avant tout nouveau CQ et annule le changement de parité. Après un QSY, attendre une nouvelle écoute et un premier CQ pair.
- [ ] **Stabilité du TX DF**, en recherche automatique, vérifier que le dernier TX DF est conservé même si un meilleur emplacement apparaît, y compris au changement de parité. À 90 Hz d’écart il reste disponible. À 89 Hz, AutoPilot doit se déplacer ou attendre.

- [ ] **Après un QSY en milieu de période avec l’écoute par défaut**, vérifier qu’aucun CQ ne part au bout de 25 s. Attendre au moins deux périodes paires et deux impaires décodées intégralement, avec un décodage fiable dans la dernière. Vérifier également après réarmement.
- [ ] **TX DF avant chaque CQ**, comparer le waterfall et la ligne `[CQ]` du journal. Un signal à 454 Hz entendu 90 s plus tôt doit encore interdire 500 Hz. Recherche désactivée, le TX DF doit rester silencieux sous 150 Hz d’écart.
- [ ] **Recherche automatique en bande chargée**, vérifier que le CQ utilise le plus grand espace libre si la marge de 150 Hz manque, avec au moins 90 Hz de chaque côté. En simulation, entre 2 266 et 2 461 Hz, vérifier le choix de 2 363 Hz. Si la meilleure marge est de 89 Hz, contrôler l’attente à l’écran et la ligne `[CQ] wait` dans le journal. Aucun ordre CQ ne doit partir.

- [ ] En réception, sur une fréquence secondaire comme 14,090 MHz, vérifier que le mode CQ refuse l’armement sur **Actuelle**. Sur charge fictive, sélectionner **20 m** et vérifier le passage à **14,074 MHz** avant tout appel. Refaire en alternance. Ne jamais tester en émettant sur la secondaire.

- [ ] En réception, tester séparément chaque exclusion et les trois classements. Observer deux CQ de distances différentes et un CQ sans locator avec un minimum non nul.
- [ ] Après deux vrais QSO, comparer les reports au journal, vérifier le signe de la médiane et l’ouverture de QRZ uniquement sur clic. Surveiller le délai et la disparition d’un appel en file.
- [ ] Avant tout essai sur l’air, utiliser une charge fictive adaptée et la puissance minimale. Choisir AP1-CQ1, mode FT8 standard, premier onglet, Tx6 standard. Observer une seule émission, puis le retour en réception et l’arrêt immédiat sur demande.
- [ ] Contrôler la fréquence audio avec le waterfall. Vérifier la priorité d’un appel direct, la pause après trois essais, l’alternance, puis désactiver le CQ automatique. L’absence de décodage ne garantit pas une fréquence libre.

## Pendant une session surveillée

- [ ] **Profils FTX-1.** Passer du 15 m à une bande sans profil, par exemple le 10 m. Contrôler le niveau provisoire, la puissance, l’ALC, le ROS et le retour en réception pendant le trafic normal. Vérifier le profil appris au prochain passage. Ne pas effacer de profil pour cet essai.
- [ ] **CQ et MIX.** Avec AP1-CQ1-R1 et Quick Call, vérifier la réponse au premier appel direct après un CQ, le retour RX et la reprise après le QSO. En MIX sur bande chargée, contrôler la priorité aux CQ admissibles. Tester le retrait individuel des priorités temporaires.

- [ ] **Priorité.** Clic droit sur une station décodée, vérifier le bandeau, remplacer la cible puis la retirer avec ×. Vérifier la disparition après un vrai QSO enregistré et après désarmement, sans modification de la liste DX.
- [ ] **Arrêt après QSO.** Essayer une demande puis son annulation. Sur un autre QSO, laisser le dernier 73 se terminer et vérifier le désarmement sans nouvelle réponse ni rotation. Sans QSO, l’arrêt doit être immédiat.
- [ ] **Fin de créneau.** Si un QSO est actif à la fermeture, contrôler sa fin puis la fréquence et le profil de la prochaine bande ouverte. Ne pas provoquer d’incident de ROS pour le test.

- [ ] **Départ et rotation.** En mode FT8 et en réception, partir d’une fréquence hors FT8, choisir une bande adaptée à l’antenne puis armer. Vérifier la fréquence demandée sur le poste et dans WSJT-X. Le délai démarre sur la bande confirmée. Attendre la bascule suivante sans accord automatique ni interruption de QSO.
- [ ] **Rotation après émission.** Si une rotation arrive à échéance pendant un QSO, surveiller le retour en réception puis la bascule sur une bande adaptée à l’antenne. Vérifier les deux secondes d’attente, la même fréquence sur le poste et dans WSJT-X puis le profil de destination avant tout nouvel appel. Si « Nouvel essai AP1 » apparaît, relever l’heure, les deux fréquences et le résultat. Ne pas provoquer de défaut ni de coupure pendant le trafic.
- [ ] **ALC.** Utiliser deux bandes dont les profils TX diffèrent. Comparer l’atténuation AP1 au profil de destination avant le premier appel. En cas de doute, désarmer immédiatement. Vérifier le retour en réception et l’absence de saturation.
- [ ] **Stabilité de la puissance.** Sur 40 m, si la consigne habituelle est de 50 W, vérifier qu’entre 42,5 et 51,5 W avec une ALC normale, l’atténuation reste fixe. Relever puissance, ALC et atténuation sur plusieurs émissions. En cas de puissance naturellement plus basse, vérifier les indications 1/3 puis 2/3 avant toute hausse et le pas de 0,1 dB près de la cible.
- [ ] **Diagnostic ALC.** Si un pic isolé se présente, vérifier qu’il n’entraîne aucune hausse. Ne pas provoquer de saturation. Si elle survient, interrompre les essais et contrôler dans le journal la correction au retour en réception. Au prochain retour sur la bande, contrôler le rappel du dernier niveau validé ou de la réduction de protection.
- [ ] **Chasse DX.** Choisir une cible signalée sur une bande autorisée. Vérifier que le QSO en cours se termine et que seul un décodage local autorise l’appel. Sans décodage exploitable, attendre une minute, puis vérifier la reprise de la rotation et les cinq minutes sans nouvelle bascule pour ce même indicatif.
- [ ] **Carnet.** Pour un vrai QSO, vérifier l’indicatif, l’heure UTC, le mode et la bande dans WSJT-X et dans le profil Wavelog voulu. Lancer deux comparaisons en lecture seule. Le QSO enregistré ne doit plus être proposé. Éviter deux logiciels d’envoi vers le même carnet.
- [ ] **Protection ROS.** Seulement si un incident réel se présente, relever l’état PTT, le retour RX, le comportement de l’accordeur et l’exclusion éventuelle de la bande. Ne pas réarmer avant contrôle de l’installation.

## Déjà vérifié hors émission

Rejeu des 52 relevés de deux autres accords du 26 décembre. Sur 15 m, la première lecture à 0 W précède de 0,31 s le signal de fin d’accord. La paire 1,46 puis 1,04 permet la reprise après contrôle du retour en réception. Sur 20 m, la paire 3,25 puis 5,00 maintient l’exclusion au seuil de 2,00. Les contrôles PTT et de puissance ont été simulés.

Rejeu des trois séquences du 26 décembre sur 15, 20 et 40 m avec confirmation RX supplémentaire simulée. Les trois paires de mesures contradictoires entraînent un désarmement sans exclusion ni nouvel accord. La cadence de lecture et les confirmations du poste restent à valider en station.

Simulation des rotations de 40 vers 20 m et de 40 vers 15 m après émission. Les tests couvrent un affichage WSJT-X resté sur 40 m, un retour du poste à la fréquence de départ, une seule relance, le refus de déplacer un cadran sur une autre fréquence et le désarmement si le désaccord persiste.

Rejeu hors ligne de six émissions sur 40 m, soit 138 relevés. Avec une consigne de 50 W, le relevé à 42,8 W est resté stable à 4,2 dB sur vingt répétitions. La saturation prolongée à 47,8 W a déclenché une réduction audio dès le retour en réception simulé. La réponse réelle du poste reste à vérifier.

Migration Inno Setup 1.0.18 vers 1.0.19 dans un dossier isolé avec raccourcis et données factices. Départs FT8 simulés sur onze bandes par CAT ou UDP, restauration du profil de destination, expiration des confirmations, perte USB, reprise UDP, temporisations DX et protection ROS simulées. Les contrôles de lecture Wavelog ne valident pas un envoi réel.

Pour signaler une anomalie, noter la version, l’heure UTC, la bande, le mode, les états RX/TX et le résultat attendu. Relire le diagnostic avant de le partager.
