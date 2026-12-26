# Composants et licences

FT8 AutoPilot est distribué sous [GPL-3.0-or-later](https://github.com/F4NJU/FT8-Autopilot/blob/main/LICENSE), sans garantie. Les droits et mentions de chaque composant restent applicables. Dans l’installation Windows, les textes sont dans `_internal/licenses` et les notices du moteur dans `_internal/wsjtx-ap1`. Dans le dépôt, voir [les textes des licences](https://github.com/F4NJU/FT8-Autopilot/tree/main/docs/licenses).

## Pilotage Android

Le client Android inclut [ZXing Core 3.5.3](https://github.com/zxing/zxing) pour la lecture du QR code, sous [licence Apache 2.0](licenses/ZXing.txt). L’APK contient cette licence et celle de FT8 AutoPilot dans ses ressources. Le PC utilise [Segno](licenses/segno.txt) pour afficher le QR code et [cryptography](licenses/cryptography.txt) pour le certificat TLS, avec [cffi](licenses/cffi.txt) et [pycparser](licenses/pycparser.txt).

## Moteur radio

**WSJT-X AP1** est un fork non officiel de [WSJT-X Improved PLUS 3.2.0](https://sourceforge.net/projects/wsjt-x-improved/), distribué sous GNU GPL v3. Merci à Joe Taylor K1JT, Steve Franke K9AN, Bill Somerville G4WJS, à Uwe Risse DG2YCB pour Improved PLUS et à tous les contributeurs. F4NJU a ajouté des commandes UDP pour les réponses, la période TX, la fréquence et l’atténuation audio. Modifications enregistrées le 3 septembre 2026 et publiées dans AP1 v1.0 le 20 octobre 2026.

[Sources modifiées AP1 v1.0 (ZIP)](https://github.com/F4NJU/WSJTX-AutoPilot-AP1/releases/download/v1.0/WSJTX-AutoPilot-AP1-v1.0-source.zip) · [Compilation d’AP1](https://github.com/F4NJU/WSJTX-AutoPilot-AP1/blob/v1.0/BUILD_AP1.md) · [GNU GPL v3](https://www.gnu.org/licenses/gpl-3.0.html)

Le moteur s’exécute dans un processus distinct et communique avec AutoPilot par UDP. L’archive AP1 contient les sources du moteur modifié. Le [dépôt du fork au tag v1.0](https://github.com/F4NJU/WSJTX-AutoPilot-AP1/tree/v1.0) fournit les instructions complémentaires. Les archives automatiques de FT8 AutoPilot ne contiennent pas le code du moteur. Voir aussi `AP1-SOURCE.txt`, `share/doc/wsjtx/AUTHORS`, `share/doc/wsjtx/COPYING` et `share/wsjtx/cty.dat_copyright.txt` dans le dossier du moteur.

La variante expérimentale [AP1-CQ1](AP1-CQ1.md) inclut les sources complètes modifiées dans le dossier du moteur. F4NJU a ajouté la commande de CQ unique le 25 décembre 2026. Cette variante reprend les commandes d’accord facultatives et utilise la [DLL Hamlib 4.7.2](https://github.com/Hamlib/Hamlib/releases/download/4.7.2/hamlib-w64-4.7.2.zip) remplaçable avec [ses sources](https://github.com/Hamlib/Hamlib/releases/download/4.7.2/hamlib-4.7.2.tar.gz). Les [empreintes CQ1](AP1-CQ1.json) complètent l’inventaire AP1 d’origine.

## Bibliothèques principales du paquet Windows

Les versions ci-dessous décrivent les fichiers examinés pour FT8 AutoPilot 1.0.20 et AP1 v1.0. Elles peuvent différer selon la compilation. Les liens amont permettent de retrouver les projets et leurs conditions.

| Composant | Distribution et sources |
| --- | --- |
| [Qt 5](https://download.qt.io/archive/qt/5.15/) et [Qt 6](https://download.qt.io/archive/qt/6.11/) | DLL séparées pour AP1 (QtCore 5.15.19) et AutoPilot. Les licences varient selon le module. Voir les [conditions Qt](https://www.qt.io/development/open-source-lgpl-obligations), la GPL v3 et la LGPL v3. |
| [PySide6 et Shiboken6](https://code.qt.io/cgit/pyside/pyside-setup.git/) 6.11.2 | [Licences Qt for Python](https://doc.qt.io/qtforpython-6/licenses.html). Les bibliothèques dynamiques restent remplaçables. |
| [Hamlib 4.7.2](https://github.com/Hamlib/Hamlib/tree/4.7.2) | Bibliothèque sous LGPL v2.1 ou ultérieure, outils sous GPL. La construction AP1 décrit une liaison statique. Voir les [licences Hamlib](https://github.com/Hamlib/Hamlib/wiki/Licensing). |
| [FFTW 3.3.11](https://www.fftw.org/download.html) | DLL simple précision et threads. [GPL v2 ou ultérieure](https://www.fftw.org/faq/section1.html). |
| [OpenSSL 1.1.1w](https://github.com/openssl/openssl/tree/OpenSSL_1_1_1w) | This product includes software developed by the OpenSSL Project for use in the OpenSSL Toolkit (https://www.openssl.org/). This product includes cryptographic software written by Eric Young (eay@cryptsoft.com). This product includes software written by Tim Hudson (tjh@cryptsoft.com). |
| [PortAudio](https://www.portaudio.com/) et [Boost](https://www.boost.org/) | Textes PortAudio et Boost Software License 1.0. |
| [GCC](https://gcc.gnu.org/) | Bibliothèques d’exécution MinGW, voir notamment la [GCC Runtime Library Exception](https://www.gnu.org/licenses/gcc-exception-3.1.html) pour les fichiers concernés. |
| [Python](https://www.python.org/downloads/), [pywin32](https://github.com/mhammond/pywin32), [pySerial](https://github.com/pyserial/pyserial), [pypresence](https://github.com/qwertyquerty/pypresence), [PyInstaller](https://pyinstaller.org/) | Textes séparés, dont l’exception applicable au chargeur PyInstaller. |
| [Natural Earth](https://www.naturalearthdata.com/about/terms-of-use/) | Fond de carte du domaine public. |

Les versions modifiées des bibliothèques sous LGPL peuvent être utilisées conformément à leur licence, y compris pour le débogage de ces modifications par rétro-ingénierie.

## Vérification de distribution

L’[inventaire AP1](https://github.com/F4NJU/FT8-Autopilot/blob/main/docs/AP1-INVENTORY.json) donne les empreintes SHA-256 des 31 exécutables et 57 DLL, les notices associées et les liens vers les paquets et sources. Il est également fourni dans `_internal/licenses`. Le contrôle `check-artifact` compare le paquet construit à cet inventaire et refuse un binaire supplémentaire, absent ou modifié ou une notice référencée manquante ou modifiée.

- **53 DLL MSYS2** correspondent par SHA-256 aux manifestes `.MTREE` de 30 paquets MINGW64. Pour les 30 paquets, la recette `PKGBUILD` de l’archive source a la même empreinte que celle indiquée dans `.BUILDINFO`. Chaque entrée donne le lien de téléchargement de l’archive source avec ses correctifs.
- **4 DLL OpenSSL 1.1.1w** correspondent octet pour octet au répertoire `contrib/tls` du ZIP AP1. La notice issue de ce répertoire figure dans `AP1-OpenSSL.txt`. Ces quatre fichiers y sont déjà compilés. Les options de compilation d’origine ne sont pas établies.
- **Hamlib 4.7.2** est lié statiquement selon le [guide de compilation AP1](https://github.com/F4NJU/WSJTX-AutoPilot-AP1/blob/v1.0/BUILD_AP1.md). Utiliser le tag 4.7.2 et les options de ce guide pour reconstruire le moteur. La réédition des liens avec une bibliothèque modifiée reste à vérifier.

Conserver les archives de sources et correctifs correspondants lors de chaque distribution. L’inventaire vérifie la provenance des fichiers livrés. Il ne valide ni une reconstruction complète ni la compatibilité juridique de toutes les licences.
