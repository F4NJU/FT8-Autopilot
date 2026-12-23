# WSJTX AutoPilot

WSJTX AutoPilot est un assistant Windows pour les QSO FT8/FT4 avec WSJT-X.
Il choisit une station, répond aux appels directs, suit le déroulement du QSO
et peut changer automatiquement de cycle TX ou de bande lorsque la bande
actuelle n'offre plus de contact intéressant.

L'opérateur reste responsable de la station, des émissions et du respect de
la réglementation.

**Statut : version stable 1.0.5 ; version 1.0.6 en préparation.**

## Installation

La version prête à utiliser se trouve ici :

```text
dist\WSJTX-AutoPilot\WSJTX-AutoPilot.exe
```

La distribution intégrée contient AP1, le moteur FT8 nécessaire à AutoPilot :
il n'y a donc qu'un seul logiciel à installer. **Démarrer AP1 intégré avec
AutoPilot** est activé par défaut : AP1 est alors lancé réduit,
AutoPilot attend sa connexion UDP avant de permettre l’armement, puis ne ferme
que cette instance à sa fermeture. Une instance WSJT-X déjà ouverte manuellement
n’est jamais fermée.

Au premier démarrage intégré, les réglages existants de WSJT-X (indicatif,
locator, CAT, audio, UDP et macros) sont repris dans le profil AP1 sans modifier
le profil WSJT-X d'origine. Un profil AP1 déjà configuré est toujours conservé.

L’onglet **Hunt** nécessite également une clé API gratuite **afu.tools**.
La clé s’obtient sur [afu.tools/api](https://afu.tools/api), puis se renseigne
dans **Préférences > Réponses > Indicatifs spéciaux et Hunt**.

## Mises à jour

AutoPilot vérifie les releases stables de GitHub en arrière-plan au démarrage,
sans interrompre la réception ni le contrôle radio. Lorsqu'une version est
disponible, le bouton **MISE À JOUR** l'indique. Après validation de
l'opérateur, l'installateur est téléchargé puis comparé à la somme publiée dans
`SHA256SUMS.txt`; il n'est lancé qu'après cette vérification, et AutoPilot se
ferme avant l'installation.

Chaque release officielle doit donc joindre ces deux fichiers :

- `WSJTX-AutoPilot-Setup.exe`
- `SHA256SUMS.txt`, contenant le SHA-256 exact de l'installateur.

Pour préparer une release, utiliser `packaging\release.ps1` avec le chemin du
runtime AP1 et l'URL de sa source. Le script lit la version dans
`src/wsjtx_autopilot/__init__.py` (seule source de vérité), construit
l'installateur avec Inno Setup, puis génère et vérifie `SHA256SUMS.txt` avec
`tools\release.py`. La commande `check-artifact` contrôle ensuite que le bundle
construit porte la version source, un commit et une somme correcte. Le numéro
n'est plus dupliqué dans `pyproject.toml` ni dans le script Inno Setup. La CI
vérifie également ce fichier et teste la chaîne génération → vérification sur
l'artefact construit. Le déroulé complet est décrit dans
`docs/RELEASE_CHECKLIST.md`.

## Console FT8 AutoPilot

Le bandeau affiche la fréquence de WSJT-X, l’heure UTC, le mode, la bande et les états RX, TX prêt ou TX.
Le graphique DF place les décodages locaux des 30 dernières secondes selon leur fréquence audio en Hz.
La hauteur représente le SNR. Les barres sont bleues sous −10 dB, turquoise de −10 à moins de 0 dB et vert clair dès 0 dB.
Le graphique se vide au changement de fréquence ou de mode et à la perte de liaison.

**Décisions** déplie les trois derniers événements de la session. Sur un petit écran, un second clic ramène les tableaux.
**Filtres de réponse** ouvre directement la rubrique **Réponses** des préférences.
Un clic sur **Désarmer** agit immédiatement et annule tout accord SWR en attente ou en cours.
Espace et Entrée ne déclenchent ni l’armement ni le désarmement.
**Réinitialiser SWR** apparaît en cas d’alerte ou de bande exclue.

Pour explorer la console hors connexion, lancer `Apercu-AutoPilot.cmd` ou l’application avec `--preview-ui`.
La démonstration emploie des exemples simulés, sans démarrer le moteur radio ni enregistrer de préférences.

## Vérifier la station et les envois

Dans **Préférences > Journal et outils**, appliquer les réglages puis utiliser
**Tester la station**. Le diagnostic indique si AutoPilot reçoit WSJT-X.
Une fois le logiciel désarmé et le poste en réception, il lit la fréquence Hamlib
et l’état de l’accordeur. Sur FTX-1, il compare la réponse CAT au choix enregistré.
Le diagnostic ne commande ni accord ni émission.

**Actualiser le poste** relit uniquement les données radio. L’écran signale un écart de
plus de 5 Hz entre WSJT-X et Hamlib. Vérifier le décalage du poste et le mode split
avant de conclure à une panne. **Dernier TX** donne l’heure UTC du dernier échantillon,
la fréquence du cadran, la puissance médiane et le SWR médian et maximal de la dernière
émission exploitable de la session (au moins trois mesures avec puissance RF).
Ces mesures sont historiques. Elles ne donnent pas le ROS brut au pied de l’antenne.
La ligne Wavelog précise séparément si l’envoi automatique est activé.

- Wavelog vérifie le jeton et ses droits. Le contrôle de l’indicatif du profil
  nécessite aussi `station:read` ([API v2](https://docs.wavelog.org/developer/api-v2/)).
- QRZ utilise uniquement [STATUS](https://www.qrz.com/docs/logbook/QRZLogbookAPI.html).
- Le contrôle local de TQSL vérifie le programme, le nom de station et l’indicatif.
  Il ne signe rien et ne vérifie ni le certificat ni la réception par LoTW.

**Historique des envois** affiche une ligne par QSO et par carnet, avec l’heure UTC
et le dernier résultat connu. Sélectionner **Envois à vérifier uniquement**,
contrôler l’absence du QSO dans le carnet, puis **Renvoyer la sélection**.
Un envoi interrompu reste bloqué pendant deux minutes avant vérification manuelle.
Un changement de compte, de clé ou de profil empêche son renvoi vers la nouvelle
destination. Les anciens envois peuvent n’avoir qu’un état général.

Après plus de 45 secondes de silence UDP, AutoPilot se désarme et oublie le port
de WSJT-X. Une nouvelle connexion peut utiliser un autre port. Vérifier la station
avant de réarmer manuellement. Les exclusions SWR de la session restent en place.

## Signalements et suggestions

Le bouton **SIGNALER** de l'écran principal ouvre le formulaire GitHub des
issues : la version d'AutoPilot, le système et la version de Python y sont
préremplis. Décris le bug rencontré ou l'amélioration souhaitée ; pour un
problème lié à la radio ou au WSJT-X, joins le dernier journal
`FT8-AutoPilot_*.log` et précise la bande et la version du WSJT-X.

## Enregistrement automatique des QSO

Dans **Préférences > Journal et outils > Enregistrement automatique**, coche les destinations souhaitées et enregistre.
Tout est désactivé par défaut. Seuls les nouveaux messages `QSOLogged` de WSJT-X sur ce PC (127.0.0.1)
avec le même indicatif de station sont pris en compte, même si AutoPilot est désarmé. Un décodage, un 73
ou l’import de l’historique au démarrage ne déclenchent aucun envoi. Les données transmises comprennent
les indicatifs, les locators et, si renseignés dans WSJT-X, le nom et les commentaires du QSO.

| Destination | À configurer |
| --- | --- |
| [QRZ Logbook](https://www.qrz.com/docs/logbook/QRZLogbookAPI.html) | Clé API du carnet et abonnement compatible. AutoPilot demande une insertion sans remplacement. |
| [Wavelog](https://docs.wavelog.org/developer/api-v2/qso/) | URL HTTPS de l’API v2 (HTTP possible sur localhost), jeton avec le droit `qso:write` et numéro du profil de station. |
| [LoTW](https://lotw.arrl.org/lotw-help/cmdline/) | TQSL installé, certificat valide et nom exact de la station dans TQSL. Tester d’abord la signature dans TQSL. Un certificat protégé peut demander son mot de passe. |
| [Log4OM](https://www.log4om.com/l4ong/usermanual/Log4OMNG_ENU_ADV.pdf#page=87) | Créer une entrée UDP `ADIF_MESSAGE` sur le même port local (2235 proposé). Laisser Log4OM ouvert. L’envoi UDP ne garantit pas la réception. |
| Fichier ADIF séparé | Sélectionner un fichier .adi ou .adif distinct du journal WSJT-X. Chaque nouveau contact est ajouté à la fin. |

Le filtre **Réponses > Priorité aux DXCC non confirmés sur LoTW** utilise le même compte Wavelog,
avec le droit supplémentaire `confirmation:read`. La lecture des confirmations ne nécessite pas de cocher
l’envoi Wavelog. Sous Windows, les clés QRZ et Wavelog sont protégées pour le compte Windows courant.

**À tester avec un vrai QSO.** Désactiver tout autre transfert vers le même carnet, enregistrer un contact
dans WSJT-X et vérifier l’indicatif, la bande, le mode et l’heure UTC dans chaque destination. Pour LoTW,
vérifier aussi la liste des fichiers reçus. AutoPilot mémorise les envois par contact et par destination.
Après un redémarrage, les envois encore en attente reprennent avec la même configuration. En cas d’échec,
vérifier le carnet avant de cliquer sur **Réessayer les envois non confirmés**. Une nouvelle clé ou un nouveau
profil ne récupère pas les envois d’un autre compte. Le journal de WSJT-X reste la source de référence.

## Configuration obligatoire dans WSJT-X

Dans les paramètres de WSJT-X :

1. Dans **Reporting**, régler le serveur UDP sur `127.0.0.1` et le port sur
   `2237`.
2. Toujours dans **Reporting**, cocher **Accept UDP requests**.
3. Dans **General**, cocher **Double-click on call sets Tx enable**.

Ces deux cases sont indispensables. Si elles ne sont pas cochées, AutoPilot
peut recevoir et afficher les décodages, mais WSJT-X peut refuser la réponse ou
ne pas activer l'émission. C'était notamment la cause du problème où une station
était sélectionnée sans qu'aucune transmission ne démarre.

Le port UDP configuré dans AutoPilot doit être identique à celui de WSJT-X.

## Première utilisation

1. Lancer `WSJTX-AutoPilot.exe`.
2. La version intégrée d'AP1 démarre automatiquement. Dans **Préférences > Station**, ce comportement peut être désactivé ou un chemin AP1
   externe peut être choisi manuellement.
3. Ouvrir **Préférences** et renseigner l'indicatif, le port UDP, la radio et
   les bandes autorisées. Pour utiliser **Hunt**, renseigner aussi la clé API
   **afu.tools** dans **Réponses > Indicatifs spéciaux et Hunt**.
4. Vérifier que **WSJT-X AP1: Available** apparaît. En démarrage intégré,
   attendre cet état avant de cliquer sur **ARM**.
5. Cliquer sur **ARM** pour autoriser AutoPilot à répondre.

AutoPilot démarre désarmé. Il ne transmet rien tant que **ARM** n'a pas été
activé. Tant que le contrôle est armé, AutoPilot peut enchaîner les réponses :
il n'existe plus de limite du nombre de réponses par QSO ni d'arrêt automatique
après un certain nombre de réponses. **DISARM** reste le moyen de reprendre la
main, avec les arrêts de sécurité (SWR, perte de connexion, arrêt de WSJT-X).

## Retrouver un réglage

Ouvre **Préférences**, puis utilise **Ctrl+F** pour chercher un mot comme
« SWR », « LoTW » ou « rotation ». Les sections correspondantes se déplient.
Le bouton **Réglages Reply** ouvre directement la rubrique **Réponses**.

| Rubrique | Réglages |
| --- | --- |
| Station | Indicatif, UDP, démarrage de WSJT-X et Discord |
| Réponses | Filtres, doublons, priorités, fin de QSO, filtre LoTW et afu.tools |
| Bandes | Bandes autorisées, rotation, délais, cycle TX et propagation |
| Radio | Poste, port CAT, Hamlib, ALC, SWR et accord externe |
| Journal et outils | Carnets automatiques, compte Wavelog, fichiers ADIF et cty.dat, diagnostic ZIP |

Dans **Bandes**, le mode **Manuel** coupe la rotation automatique.
**Selon l’activité** utilise les bandes cochées. **Rotation programmée**
suit la liste ordonnée et son intervalle. **Activité et rotation** combine
les deux, avec l’intervalle programmé à la place de la durée maximale.
Les listes et les délais sont conservés quand tu changes de mode.

Le délai repart à l’armement et après un changement manuel de bande. Le temps passé
désarmé ne déclenche pas de saut à la reprise. En mode programmé, la liste conserve
son ordre même avec le filtre de propagation actif. Les bandes exclues pour SWR restent
écartées. Pendant un QSO, un TX activé dans WSJT-X ou la stabilisation du poste, la
rotation attend. L’écran principal indique le délai ou le motif de l’attente.
Si la commande de changement échoue ou si la fréquence n’est pas confirmée,
AutoPilot se désarme. Vérifier la fréquence du poste, WSJT-X et le profil TX
avant de réarmer.

### Sauvegarde privée et diagnostic à partager

Dans **Préférences > Journal et outils > Sauvegarde**, enregistrer les préférences
appliquées dans un fichier `.ft8backup`. Le fichier contient les réglages AutoPilot,
les profils ALC, la langue et les clés, protégés par Windows pour le compte courant
sur ce PC. Il ne contient ni journal de QSO, ni base de données, ni configuration
propre à WSJT-X. Garder ce fichier privé.

Pour restaurer, désarmer AutoPilot, désactiver **Enable Tx** et rester en réception.
Vérifier l’indicatif et le nombre de profils avant de confirmer. Une copie de secours
chiffrée des réglages précédents est créée dans le dossier `backups` à côté des
préférences. La restauration ne réarme pas la station.

Dans **Diagnostic**, **Exporter le ZIP anonymisé** inclut les versions, une sélection
d’options activées ou non et des compteurs d’incidents sur les deux derniers
journaux (jusqu’à 2 Mo par fichier). Le ZIP ne reprend aucune ligne de journal,
clé, adresse, configuration de port, chemin, grille ou indicatif. Il reste sur le PC.

### Choix des bandes selon l’activité

Dans **Bandes > Propagation**, **Utiliser les résultats locaux par heure UTC** est activé
par défaut. En mode **Selon l’activité**, AutoPilot combine les indicatifs récemment
décodés avec les résultats de la même heure UTC et du même mode sur les 30 jours
précédents, session en cours comprise. La réussite des réponses et les QSO
des sept derniers jours pèsent davantage. AutoPilot tient aussi compte du nombre
de stations entendues par minute et limite le poids des très petits échantillons.
Les bandes favorables passent en premier et chaque bande autorisée garde son tour.
Les exclusions SWR, le canal secondaire et la rotation programmée restent prioritaires.
Aucun accord n’est demandé lors d’un changement ordinaire de bande.

### Récupérer des QSO manquants dans Wavelog

1. Dans **Préférences > Journal et outils > Rattrapage Wavelog**, choisir une période UTC
   puis **Comparer**. Cette lecture fonctionne même si l’envoi automatique est désactivé.
   Il faut les droits `qso:read` et `station:read` de l’[API Wavelog](https://docs.wavelog.org/developer/api-v2/qso/).
   Sans numéro enregistré, un seul profil doit correspondre à l’indicatif de la station.
2. Vérifier le profil et les lignes proposées. Seuls les QSO FT8/FT4 du journal ADIF
   WSJT-X configuré avec le bon indicatif de station sont pris en compte. Un contact
   de même indicatif, bande et mode à deux minutes près est écarté, même à minuit.
3. Éviter les envois concurrents avec Wavelog Gate. Cocher uniquement les QSO voulus,
   puis **Envoyer la sélection** et confirmer (droit `qso:write`). AutoPilot compare
   à nouveau et envoie uniquement les lignes inchangées encore absentes, à Wavelog seul.
   Consulter **Historique des envois**. Après une interruption, refaire une comparaison.

### Lire le bilan

Le bouton **Bilan** ouvre les résultats de la session, du jour UTC ou des 7, 30 ou 90
derniers jours. **Actualiser** recharge les résultats. Les vues détaillent les QSO
par bande, mode, pays ou entité DXCC, jour et heure UTC. Le bilan compte
aussi les indicatifs distincts. Les vues par bande, mode et heure comparent
les réponses envoyées, celles qui ont abouti et leur taux de réussite. Les meilleures ouvertures sont
les douze créneaux d’une heure les plus productifs sur une même bande.
Le DX maximal est estimé quand les deux locators sont disponibles.
La réussite indique la part des réponses envoyées par AutoPilot qui ont abouti
à un QSO terminé. Les anciens QSO importés ne fournissent pas ce taux.

Avec la synchronisation ADIF au démarrage, le bilan reprend les 90 derniers jours
du journal local. Les mesures de réception et les réponses sont enregistrées à
partir de cette version. Le fichier local `station-history.sqlite3` sépare les
indicatifs de station et ne contient ni clé de carnet ni commentaire ADIF.

## Fonctions principales

- interface organisée en trois onglets : **Reply**, **Hunt** et **CQ — À venir** ;
- sélection automatique des CQ et des stations qui appellent directement ;
- priorité aux appels directs sans interrompre un QSO déjà engagé ;
- suivi du QSO jusqu'au message final ;
- filtrage des doublons, blacklist et priorités DXCC/continent ;
- filtre optionnel **DXCC non validés LoTW uniquement**, basé sur les
  confirmations LoTW visibles dans Wavelog ;
- option pour prioriser en mode **Reply** les indicatifs spéciaux FT8 actifs vérifiés dans **Hunt** ;
- option **Privilégier les trajets favorables (SFI / Kp)** dans **Préférences > Réponses** :
  départage les CQ ordinaires selon la distance, l'heure, la bande, le SFI et
  le Kp ; elle ne bloque aucun CQ et ne passe jamais devant un appel direct ;
- option **Exclure tout l’historique, toutes bandes confondues** dans **Préférences > Réponses**, sur
  l'historique ADIF/WSJT-X, même un autre jour ou sur une autre bande ;
- changement automatique de cycle TX puis de bande quand les contacts viables
  sont épuisés ;
- changement de bande forcé après une durée maximale réglable, fixée à
  **30 minutes par défaut**, même si les autres critères de rotation ne sont
  pas encore atteints ;
- lecture et commande de la radio par Hamlib ;
- régulation ALC et protection SWR lorsqu'elles sont compatibles avec la radio ;
- affichage Discord, par exemple `FT8 - 40m` et `Working EA7CTA`.

### Régulation du niveau audio

AutoPilot ajuste le niveau après le retour en réception. Il faut au moins deux
lectures simultanées de puissance (1 W ou plus) et d’ALC valides sur la même
fréquence, représentant plus de la moitié des relevés. Sinon, le réglage
et le profil de bande restent inchangés.

Si Hamlib indique **0 W sur toute la séquence** (au moins trois relevés),
AutoPilot affiche une alerte dans le panneau radio et dans **Tester la station**.
Si la régulation ALC est activée et AutoPilot armé, il demande aussi l’arrêt
du TX et se désarme. Une lecture à 0 W ne prouve pas une absence d’émission.
Vérifiez la puissance au poste et l’atténuation mémorisée avant de réarmer.
La mise à jour conserve les profils existants.

Quand l’application des profils est activée, un changement manuel de bande
en mode désarmé ne commande pas WSJT-X. À l’armement, si un profil existe
pour la bande courante, le premier appel attend la confirmation AP1 du niveau.
Le délai maximal est de deux secondes. Un refus, une perte d’AP1 ou une
bascule pendant cette attente annule l’armement.

Avec au moins trois mesures valides et une ALC médiane à 0,90 ou plus au-dessus
du plafond, la réduction du niveau audio est accélérée. Le pas par défaut passe
de 3 à 12 unités pour cette correction. Un pic isolé ne suffit pas.

Après une perte de liaison Hamlib, seule la lecture de fréquence est retentée
automatiquement sur une nouvelle connexion. AutoPilot vérifie le port CAT et le
débit avant de réutiliser un service existant. Après un arrêt demandé, un PTT
illisible ou toujours actif bloque la reprise même si WSJT-X indique RX.

### Diagnostic du dernier TX et profils ALC

Les alertes restent visibles sur la console lorsque **Détails radio** est fermé.
**Tester la station** affiche le diagnostic de la dernière séquence observée,
sans créer de journal des émissions. Le diagnostic rapproche le TX annoncé par
WSJT-X de trois lectures PTT au maximum, de la puissance mesurée et demandée et
du pic d’ALC. Deux lectures PTT inactives sans aucune lecture active sont requises
pour signaler un PTT inactif. Une incohérence avec la puissance bloque la correction.

Dans **Détails radio > Profils ALC**, chaque bande indique l’atténuation mémorisée
et la dernière référence validée. Les anciens profils sont conservés sans référence
inventée. Une confirmation de WSJT-X seule ne valide pas un niveau. La validation
demande au moins trois paires de mesures exploitables, une puissance comprise
entre 88 et 103 % de la consigne et une ALC maîtrisée avec régulation active.
À partir de 12 unités d’écart avec la référence, AutoPilot signale la dérive,
bloque une nouvelle hausse audio et préserve le profil. Une baisse du niveau
audio reste possible pour limiter une surcharge.

En réception, désarmer AutoPilot et couper **Enable Tx**. Sélectionner la bande
et confirmer **Restaurer la bande sélectionnée**. La référence est recopiée dans
le profil de cette seule bande. Elle prendra effet au prochain chargement du
profil. Vérifier séparément le niveau en cours dans WSJT-X avant de réarmer.

### Onglet Hunt

L’onglet **Hunt** affiche les indicatifs spéciaux annoncés dont une activité
FT8 récente a aussi été observée sur les clusters, le réseau RBN numérique ou
PSK Reporter via afu.tools. Les stations sans preuve d’activité FT8 ne sont pas
proposées. La liste peut être limitée aux
indicatifs français et elle est triée selon la fraîcheur, la bande, les heures
d’activité et une estimation simple de la probabilité de chemin radio.

Le service actuel utilise une clé API gratuite **afu.tools**, à renseigner dans
**Préférences > Réponses > Indicatifs spéciaux et Hunt**. En cas d’indisponibilité du service, le dernier
cache connu est affiché clairement comme tel.

Un double-clic surveille une seule station ; **HUNT TOUS** parcourt la liste.
AutoPilot reste limité aux bandes autorisées et n’appelle jamais une station
sur la seule foi d’Internet : il attend obligatoirement un vrai Decode local
de WSJT-X. Si le correspondant répond déjà à quelqu’un d’autre, il n’émet pas.
Les appels directs reçus et les QSO déjà engagés restent prioritaires.

La durée maximale sur une bande se règle dans les préférences. La valeur `0`
désactive uniquement cette limite de temps. Un QSO déjà engagé reste
prioritaire : le changement attend sa fin. Les bandes exclues par la protection
SWR sont ignorées et un changement de bande normal ne lance pas d'accord
automatique.

La protection SWR coupe immédiatement l'émission. Une fois le retour en RX
confirmé, AutoPilot tente un accord par Hamlib et vérifie l'état réel du tuner
ainsi que plusieurs mesures SWR. Si l'accord réussit, le trafic reprend après
un cycle de sécurité. Si le SWR reste trop élevé, la bande est exclue pour la
session et une autre bande autorisée est sélectionnée sans relancer d'accord.
La protection contrôlera naturellement cette nouvelle bande au premier TX. Une
commande non confirmée ou des mesures insuffisantes provoquent un arrêt de
sécurité sans exclure la bande.

Sur le FTX-1, **Préférences > Radio > Émission > Accordeur FTX-1 après défaut SWR**
permet de choisir **Interne (Optima)**, **Externe** ou **Détection par le poste** (par défaut).
Avant l’accord, AutoPilot vérifie le retour en réception et relit le type d’accordeur.
En cas de désaccord persistant avec le choix explicite, il se désarme sans lancer de
porteuse. Cette fonction ne pilote pas les antennes ATAS.

## Fonctions retirées ou volontairement non automatisées

- **Smart TX** et la planification automatique du décalage TX ont été retirés ;
- l'apprentissage automatique de drive a été retiré ;
- AutoPilot ne modifie plus l'**USB MOD gain** ;
- un changement de bande normal ne lance jamais d'accord automatique par
  Hamlib : l'accord Hamlib est réservé à la récupération après un incident SWR ;
- l'option expérimentale **ATU-100 : Tune après changement de bande**, désactivée
  par défaut, demande une version d'AP1 avec les messages privés 24/25
  (`SetTune` / `TuneState`). L'AP1 intégré à la v1.0.4 ne les contient pas :
  l'option n'a donc aucun effet avec cette version. Sans accusé de réception,
  AutoPilot attend un cycle de sécurité et reprend sans exclure la bande ;
- un spot Internet (Hunt ou MQTT) ne déclenche jamais seul une émission : un
  Decode local WSJT-X reste obligatoire.

Ces limites sont volontaires : elles réduisent les actions radio non
vérifiables et gardent le comportement prévisible.

## En cas de problème

Si AutoPilot voit les stations mais ne répond pas :

- vérifier **Accept UDP requests** ;
- vérifier **Double-click on call sets Tx enable** ;
- vérifier que WSJT-X et AutoPilot utilisent bien le même port UDP (`2237` par
  défaut) ;
- vérifier que **WSJT-X AP1: Available** est affiché ;
- vérifier qu'AutoPilot est armé ;
- vérifier qu'aucune alerte SWR ou erreur CAT/Hamlib n'est active.

Les journaux sont enregistrés dans :

```text
%LOCALAPPDATA%\FT8-AutoPilot\logs
```

Les réglages sont enregistrés dans :

```text
%APPDATA%\WSJTX-AutoPilot\settings.json
```

## Développement

```powershell
python -m pip install -e ".[gui,test,build]"
python -m pytest -q
pyinstaller -y packaging/wsjtx-autopilot.spec
```

## Licence

GPL-3.0-or-later
