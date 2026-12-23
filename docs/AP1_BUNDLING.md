# Moteur AP1 intégré

La version distribuable d'AutoPilot contient l'exécution complète de WSJT-X
Improved / AP1 sous `wsjtx-ap1`. AutoPilot démarre ce moteur réduit et ne ferme
que l'instance qu'il a lui-même créée.

Au premier lancement du moteur intégré, `WSJT-X.ini` est copié de
`%LOCALAPPDATA%\WSJT-X` vers `%LOCALAPPDATA%\WSJT-X - AP1\WSJT-X - AP1.ini`
seulement si ce dernier fichier n'existe pas. La configuration d'origine n'est
jamais modifiée ; un profil AP1 déjà présent n'est jamais remplacé.

## Sources du moteur

[Notice AP1 v1.0](AP1-SOURCE.txt) · [Compilation](https://github.com/F4NJU/WSJTX-AutoPilot-AP1/blob/v1.0/BUILD_AP1.md) · [Composants tiers](THIRD_PARTY.md)

Pour une nouvelle révision, actualiser la notice datée, les empreintes, les liens du README et le guide de compilation. La distribution doit donner accès aux sources modifiées de cette révision et aux éléments de reconstruction de ses dépendances.

## Construire une distribution intégrée

Le runtime AP1 ne doit pas être commité dans ce dépôt. Construire avec le
répertoire complet du runtime et l'URL exacte de ses sources GPL :

```powershell
.\packaging\build-integrated.ps1 `
  -Ap1RuntimePath 'C:\chemin\vers\WSJTX-AP1-install-stage' `
  -Ap1SourceUrl 'https://github.com/F4NJU/WSJTX-AutoPilot-AP1/releases/download/v1.0/WSJTX-AutoPilot-AP1-v1.0-source.zip'
```

La construction échoue volontairement s'il manque le runtime complet ou l'URL
des sources. Le dossier produit est le seul dossier distribuable :
`dist\FT8-AutoPilot`. PyInstaller place les données internes sous
`_internal`, qui contient donc aussi `wsjtx-ap1\AP1-SOURCE.txt`, la licence
AutoPilot et les notices AP1 livrées par le runtime.

Pour produire l'installateur Windows unique, compiler ensuite
`packaging\FT8-AutoPilot.iss` avec Inno Setup 6 en définissant
`AppSourceDir` sur le dossier `dist\FT8-AutoPilot`. L'installateur est produit sous
`dist\FT8-AutoPilot-Setup.exe` et ne supprime jamais les profils WSJT-X ou
AP1 stockés dans AppData.

