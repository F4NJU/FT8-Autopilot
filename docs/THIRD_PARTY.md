# Composants et licences

FT8 AutoPilot est distribué sous [GPL-3.0-or-later](https://github.com/F4NJU/FT8-Autopilot/blob/main/LICENSE), sans garantie. Les droits et mentions de chaque composant restent applicables. Dans l’installation Windows, les textes sont dans `_internal/licenses` et les notices du moteur dans `_internal/wsjtx-ap1`. Dans le dépôt, voir [les textes des licences](https://github.com/F4NJU/FT8-Autopilot/tree/main/docs/licenses).

## Moteur radio

**WSJT-X AutoPilot AP1** est un fork non officiel de [WSJT-X Improved PLUS 3.2.0](https://sourceforge.net/projects/wsjt-x-improved/), distribué sous GNU GPL v3. Merci à Joe Taylor K1JT, Steve Franke K9AN, Bill Somerville G4WJS, à Uwe Risse DG2YCB pour Improved PLUS et à tous les contributeurs. F4NJU a ajouté des commandes UDP pour les réponses, la période TX, la fréquence et l’atténuation audio. Modifications enregistrées le 3 septembre 2026 et publiées dans AP1 v1.0 le 20 octobre 2026.

[Sources modifiées AP1 v1.0 (ZIP)](https://github.com/F4NJU/WSJTX-AutoPilot-AP1/releases/download/v1.0/WSJTX-AutoPilot-AP1-v1.0-source.zip) · [Compilation d’AP1](https://github.com/F4NJU/WSJTX-AutoPilot-AP1/blob/v1.0/BUILD_AP1.md) · [GNU GPL v3](https://www.gnu.org/licenses/gpl-3.0.html)

Le moteur s’exécute dans un processus distinct et communique avec AutoPilot par UDP. L’archive AP1 contient les sources du moteur modifié. Le [dépôt du fork au tag v1.0](https://github.com/F4NJU/WSJTX-AutoPilot-AP1/tree/v1.0) fournit les instructions complémentaires. Les archives automatiques de FT8 AutoPilot ne contiennent pas le code du moteur. Voir aussi `AP1-SOURCE.txt`, `share/doc/wsjtx/AUTHORS`, `share/doc/wsjtx/COPYING` et `share/wsjtx/cty.dat_copyright.txt` dans le dossier du moteur.

## Bibliothèques principales du paquet Windows

Les versions ci-dessous décrivent les fichiers examinés pour AutoPilot 1.0.17 et AP1 v1.0. Elles peuvent différer selon la compilation. Les liens amont permettent de retrouver les projets et leurs conditions.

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

Cette liste couvre les principaux composants identifiés. Pour chaque construction, conserver les sources exactes, correctifs, scripts et informations de réédition des liens nécessaires, y compris pour les dépendances statiques. Les pages amont seules ne garantissent pas la correspondance avec les paquets binaires MSYS2. L’origine exacte de ces paquets et les dépendances transitives restent à vérifier avant redistribution.
