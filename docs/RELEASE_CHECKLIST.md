# Checklist de préparation de release

Cette procédure prépare les fichiers d'une release sans la publier. Aucune
release GitHub n'est créée tant que l'opérateur n'a pas donné une validation
explicite.

## Documentation à chaque modification

- Utiliser **FT8 AutoPilot** pour l’application et **WSJT-X AP1** pour le moteur. Conserver les liens vers le dépôt et les archives d’origine du moteur.
- À chaque modification, relire les quatre parties des guides [français](../README.md) et [anglais](../README.en.md), mettre à jour les deux versions ensemble, vérifier les boutons de langue et publier les deux fichiers complets sur GitHub avec les changements. Conserver la présentation rapide, le guide rapide, la présentation complète et le guide complet.
- Tenir [CHANGELOG.md](../CHANGELOG.md) à jour au fil des modifications. Regrouper les changements en attente sous « À paraître », puis les dater et les rattacher à la version publiée.
- À chaque release demandée, publier le changelog de la version directement dans la description GitHub, avec les essais restant à faire et les crédits AP1. Utiliser le titre « FT8 AutoPilot vX.Y.Z — WIP », le tag « vX.Y.Z » et une release normale pour le client de mise à jour.

## Sources et licences à chaque publication

- [ ] Pour la variante CQ1, vérifier le [guide du compagnon](AP1-CQ1.md), le ZIP source dans le paquet, la DLL Hamlib, les [empreintes](AP1-CQ1.json) et le lien local dans ⓘ. Ne pas annoncer le CQ dans un paquet qui contient seulement AP1 v1.0. Contrôler le retour RX sur charge avant de recommander l’usage en station.

- [ ] Vérifier la révision réelle du moteur et le SHA-256 de ses sources dans [AP1-SOURCE.txt](AP1-SOURCE.txt). Télécharger le ZIP sans être connecté et contrôler les fichiers modifiés et le guide de compilation.
- [ ] Vérifier les [composants tiers](THIRD_PARTY.md), leurs notices, les sources correspondant aux DLL et les éléments de reconstruction des bibliothèques liées statiquement. Conserver les preuves avec la version.
- [ ] Ouvrir **ⓘ** en français et en anglais dans le logiciel installé. Contrôler les sources AutoPilot et AP1, les licences locales et les auteurs.
- [ ] Dans la description GitHub, reprendre les crédits et liens directs de la section « Moteur radio » de THIRD_PARTY.md et ajouter le lien vers le tag AutoPilot. Garder WIP dans le titre.

- [ ] Vérifier [l’inventaire d’AP1](AP1-INVENTORY.json) lors de tout changement de DLL ou d’exécutable. Comparer les empreintes des DLL aux manifestes de paquets et celles des recettes aux archives sources. Vérifier la réédition des liens Hamlib et les conditions des binaires OpenSSL issus de `contrib/tls`.
- [ ] Reprendre la [fiche des essais en station](TESTS_STATION.md) en séparant les tests simulés et les essais réels.
- [ ] Pour reproduire la migration 1.0.18 vers 1.0.19 sous Windows, utiliser `python tools/test_windows_upgrade.py --iscc CHEMIN_ISCC --previous DOSSIER_1.0.18 --current DOSSIER_1.0.19` avec les répertoires décompressés contenant les exécutables. Le script utilise les deux scripts Inno épinglés dans Git, une identité unique, des profils factices et des raccourcis de test, sans lancer la station.

## 1. État du dépôt

- [ ] La branche `main` est à jour et la CI est verte.
- [ ] Aucun changement fonctionnel non validé n'est en attente.
- [ ] La version lisible dans `src/wsjtx_autopilot/__init__.py` est la bonne.
      C'est la seule source de vérité : ne pas modifier `pyproject.toml` ni le
      script Inno Setup pour changer le numéro.
- [ ] Si la version doit changer, le faire dans `__init__.py`, puis vérifier
      avec `py -3.14 tools\release.py check`.

## 2. Contrôles locaux

Depuis la racine du dépôt :

```powershell
py -3.14 -m ruff check .
py -3.14 -m compileall -q src tests
py -3.14 -m pytest -q
py -3.14 tools\release.py check
py -3.14 tools\release.py version
```

La suite doit rester verte ; l'unique avertissement `pytest_asyncio` connu est
toléré.

## 3. Construction des fichiers

Fournir le runtime AP1 intégré et l'URL de sa source, puis lancer :

```powershell
.\packaging\release.ps1 -Ap1RuntimePath <chemin> -Ap1SourceUrl <url>
```

Le script effectue, dans cet ordre :

1. lecture et contrôle de la version source ;
2. construction du bundle PyInstaller intégré ;
3. génération de l'installateur avec Inno Setup ;
4. génération puis vérification de `SHA256SUMS.txt` avec le parseur utilisé par
   le client de mise à jour ;
5. validation finale avec `tools\release.py check-artifact`.

Joindre les trois fichiers produits ensemble.

| Fichier | Utilisation |
| --- | --- |
| `dist\FT8-AutoPilot-Setup.exe` | Installateur principal |
| `dist\compat\WSJTX-AutoPilot-Setup.exe` | Copie identique pour les clients jusqu’à la v1.0.18. Utiliser le libellé GitHub « FT8 AutoPilot — compatibilité v1.0.18 et antérieures ». |
| `dist\SHA256SUMS.txt` | Deux lignes avec la même empreinte et les noms exacts des deux fichiers, sans chemin. |

Tester la détection et la vérification avec l’ancien client et le client actuel. Pour la première publication sous le nouveau nom, basculer le lien direct des deux README sur `releases/latest/download/FT8-AutoPilot-Setup.exe` dès que cet actif est public.

### Android à partir de la v1.0.38

- Dans PowerShell 7, définir ANDROID_HOME (SDK 35 avec build-tools 35.0.0) et JAVA_HOME (JDK 21), puis lancer `./android/build.ps1` sur le poste de signature. Contrôler la même empreinte publique de signature que sur l’APK précédent. Sauvegarder la clé et son mot de passe séparément, hors Git. Une clé différente empêche la mise à niveau.
- Joindre `dist-android/FT8-AutoPilot-Android.apk` sous son nom exact à la release normale avec les installateurs Windows. Vérifier le SHA-256 local et le digest GitHub, la version, le paquet fr.f4nju.ft8pilot, la signature, la mise à niveau et la conservation de l’association.
- Contrôler le contenu des archives et des sources. Exclure les données de station, sauvegardes, journaux, fichiers de signature, QR, jetons et données de l’émulateur. Ne publier que les fichiers construits depuis les sources vérifiées.

## 4. Points d'attention

- L'extension ATU-100 (`SetTune` / `TuneState`) reste expérimentale et
  désactivée par défaut. Le runtime AP1 embarqué dans la v1.0.4 ne contient pas
  ces messages : ne pas annoncer cette fonctionnalité dans les notes de release.
- Le patch AP1 local reste en attente de reconstruction et de validation ; ne
  pas le présenter comme livré.
- La CI ne fait que valider le « plumbing » de release : artifact PyInstaller,
  version source unique, somme de contrôle et détection d'une somme corrompue.
  Elle ne publie aucune release.

## 5. Publication

- [ ] Mettre à jour [les notes en anglais](../CHANGELOG.en.md) avec les mêmes rubriques que le journal français. Dans les deux fichiers, conserver un titre de rubrique se terminant par `· vX.Y.Z` pour la version en préparation, puis utiliser le titre de publication `## [vX.Y.Z](…)`. Vérifier les notes intégrées depuis **ⓘ** dans les deux langues.
- [ ] Comparer les changements au tag précédent et relire le changelog. Préciser ce qui a été testé en simulation et ce qui reste à vérifier sur le poste.
- [ ] Vérifier que le tag pointe sur le commit intégré dans l’installateur. Publier les trois fichiers ci-dessus avec le changelog de cette version dans la description, les liens vers le guide, les sources et les crédits AP1.
- [ ] Vérifier sur GitHub le titre, le tag, la description et les deux pièces jointes. Depuis la version précédente, contrôler la détection et le téléchargement avec vérification SHA-256, sans lancer l’installation.

## 6. Essais en station avant diffusion

- [ ] Après confirmation de l’armement, appuyer sur Espace et Entrée. L’état doit rester inchangé. Un clic sur **Désarmer** doit couper le contrôle immédiatement.
- [ ] Dans **Radio > Émission**, sélectionner **Interne (Optima)**, rouvrir les préférences et vérifier que le choix persiste en français et en anglais.
- [ ] Vérifier en réception qu’un changement de bande manuel ou programmé ne déclenche ni accord Hamlib ni commutation d’antenne.
- [ ] Lors d’un véritable incident SWR, relever l’heure UTC et le journal CAT. Ne pas provoquer de ROS élevé. Vérifier le retour en RX, la confirmation du tuner interne avant accord, la fin de porteuse et la puissance restaurée. Un refus ou un délai dépassé doit désarmer sans exclure la bande.
- [ ] Sur le prochain vrai QSO absent de Wavelog, désactiver les envois concurrents, sélectionner le bon profil et vérifier une seule fiche avec la bonne heure UTC, la bonne bande et les deux rapports.
- [ ] Pour QRZ, saisir la clé dans les préférences et vérifier le QSO dans le carnet. Pour LoTW, contrôler la station TQSL puis vérifier le traitement du fichier dans le compte LoTW. Ne jamais joindre les clés au compte rendu.
- [ ] Dans **Journal et outils**, lancer le diagnostic désarmé en RX et vérifier la fréquence et le code CAT. Une discordance de tuner doit être signalée sans lancer d’accord.
- [ ] Vérifier dans l’historique qu’un envoi confirmé est verrouillé et qu’un échec se renvoie uniquement vers la destination sélectionnée après contrôle du carnet.
- [ ] En réception, interrompre WSJT-X plus de 45 secondes puis le relancer. Vérifier la reconnexion, l’absence de réarmement automatique et le maintien des exclusions SWR.

### v1.0.12 — essais en station

- [ ] Wavelog Gate arrêté, comparer les 7 derniers jours avec le bon profil. Vérifier qu’aucune ligne n’est cochée et que les QSO déjà présents sont exclus. Pour un vrai QSO manquant, confirmer uniquement sa ligne, vérifier la fiche dans Wavelog puis comparer à nouveau. Aucun autre carnet ne doit recevoir de copie.
- [ ] En réception, observer une rotation **Selon l’activité** sur trois bandes. Vérifier le passage sur chaque bande, le maintien des exclusions SWR, le délai après changement manuel et l’absence d’accord automatique. Repasser en **Rotation programmée** et vérifier l’ordre configuré.
- [ ] Ouvrir **Bilan**, comparer les chiffres sur 7 jours avec le journal WSJT-X puis contrôler le prochain QSO dans **Session en cours** après actualisation. Redémarrer et vérifier que le QSO apparaît une seule fois dans le bilan du jour UTC. Vérifier aussi les libellés en anglais.

### v1.0.13 — rotation et diagnostic du poste

- [ ] En réception et désarmé, ouvrir **Journal et outils > Tester la station**. Comparer les fréquences WSJT-X et Hamlib au cadran. Vérifier le code de l’accordeur et l’état de l’envoi automatique Wavelog. **Actualiser le poste** doit laisser le poste en réception.
- [ ] Après une attente désarmée supérieure à l’intervalle, vérifier au prochain armement volontaire que le délai repart en entier. Observer aussi le délai après un changement manuel et l’ordre programmé avec le filtre de propagation activé.
- [ ] Lors d’un QSO normal, vérifier que la rotation attend la fin du TX et que **Dernier TX** conserve la fréquence de l’émission après changement de bande. Ne pas provoquer d’alerte SWR.
- [ ] En simulation uniquement, refuser une commande de fréquence et omettre la confirmation WSJT-X. Vérifier le désarmement, le motif affiché et l’absence de nouvelle commande.

### v1.0.14 WIP — régulation ALC

- [ ] En réception, AutoPilot désarmé, vérifier l’atténuation WSJT-X et le profil de chaque bande utilisée avant de réactiver la régulation. Les anciennes valeurs sont conservées.
- [ ] Lors d’un prochain QSO normal, comparer la puissance affichée par le poste à celle de **Journal et outils > Tester la station > Dernier TX**. Vérifier que le niveau ne change pas pendant le TX.
- [ ] En simulation uniquement, rejouer trois séquences de 23 relevés à 0 W. Vérifier la demande d’arrêt et le désarmement dès le premier retour en réception, l’alerte en français et en anglais, l’absence de correction et la conservation du profil.
- [ ] En simulation, vérifier qu’un zéro isolé en fin de TX ne désarme pas AutoPilot et que des mesures manquantes ne provoquent aucune hausse. Ne pas débrancher l’antenne pour reproduire le défaut.

### v1.0.15 WIP — contrôles en station

- [ ] En réception, ouvrir **Détails radio > Profils ALC**. Les profils existants sans référence doivent rester marqués **Non validé**. Vérifier le niveau actuel dans WSJT-X avant tout armement.
- [ ] Sur un QSO normal, comparer **Tester la station > Diagnostic TX** avec les indications du poste. Contrôler le PTT, la fréquence, la puissance mesurée et demandée et le pic d’ALC. Ne pas provoquer de défaut ni de ROS élevé.
- [ ] Après une séquence stable et une correction ultérieure, vérifier qu’une confirmation AP1 seule conserve la référence. Si une restauration est nécessaire, désarmer et couper **Enable Tx**. Vérifier que seule la bande choisie change et que le niveau actif reste intact.
- [ ] En mode **Selon l’activité**, observer un tour complet. Vérifier le passage sur les bandes autorisées, les exclusions SWR, le respect du changement manuel et l’absence d’accord automatique. Contrôler séparément l’ordre en **Rotation programmée**.
- [ ] Dans **Bilan**, comparer les QSO et les indicatifs uniques avec le carnet. Contrôler les réponses abouties par mode, bande et heure UTC. Vérifier l’affichage en français et anglais avec les détails radio repliés puis ouverts.


### v1.0.16 WIP — réglages, diagnostic et premier appel

- [ ] **Avant tout essai**, en réception et désarmé, vérifier le niveau actif et les profils de bande, notamment les anciennes valeurs non validées. Vérifier la puissance et l’ALC au poste. Ne pas provoquer de saturation ou d’incident SWR.
- [ ] En simulation, choisir une bande de départ hors rotation depuis une fréquence non FT8. Vérifier le QSY après confirmation, le profil de destination, le délai complet avant rotation et le désarmement si la fréquence n’est pas confirmée. Sur le poste, rester en réception avec émission matériellement inhibée.
- [ ] Avec AP1 et les profils automatiques activés, changer de bande désarmé. Lors du prochain armement volontaire, vérifier le profil de la dernière bande sélectionnée et sa confirmation avant le premier appel. Aucun accord ne doit démarrer.
- [ ] Sur une émission normale, comparer les relevés Hamlib au poste. Un pic bref d’ALC ne doit pas provoquer la correction accélérée. Tester la saturation prolongée, le défaut de confirmation AP1 et la perte du PTT uniquement en simulation.
- [ ] Désarmé et en réception, sauvegarder les réglages, modifier une préférence anodine, restaurer sur le même compte Windows et vérifier la préférence, la langue, les profils et le maintien du désarmement. Vérifier la présence de la copie de secours.
- [ ] Exporter le ZIP anonymisé. Vérifier les trois fichiers JSON et l’absence de journaux bruts, de clés, d’indicatifs et de chemins. Ne pas partager le fichier privé .ft8backup.


### v1.0.17 WIP — Chasse DX et QSL

- [ ] Désarmé, ouvrir Chasse DX et vérifier le profil Wavelog ainsi que le nombre de QSL en attente.
- [ ] Vérifier une fiche QRZ, saisir une date et une note, relancer et vérifier leur conservation.
- [ ] Après une confirmation réelle, actualiser et vérifier le retrait de l’indicatif.
- [ ] Choisir une cible, vérifier la liste des bandes autorisées, les profils de puissance et AP1 avant d’armer.
- [ ] Surveiller la fin complète d’un QSO avant la bascule. Vérifier la fréquence, le profil et l’absence d’accord automatique.
- [ ] Sans décodage de la cible, contrôler la reprise à 60 s puis les 5 min sans nouvelle bascule pour ce même indicatif.
- [ ] Vérifier la priorité des appels directs, le trafic normal, Pause, Reprendre et Arrêter.
