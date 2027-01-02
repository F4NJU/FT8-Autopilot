# WSJT-X AP1-CQ1-R2 · 2 janvier 2027

## R2 · Watchdog TX

Le watchdog TX démarre à l’activation d’**Enable Tx**. Il mesure le temps écoulé sur une horloge monotone. Les intervalles en réception comptent tant que l’option reste active. Les remises à zéro de WSJT-X sont conservées, notamment au changement du message effectivement émis. Pour un délai de 4 minutes, AP1 demande l’arrêt au premier contrôle après 240 secondes depuis le dernier départ. Le réglage du profil reste libre. Le watchdog d’accord fonctionne séparément.

The TX watchdog uses a monotonic clock while **Enable Tx** is active, including receive slots. WSJT-X retains its existing resets, including a change in the transmitted message. With a four-minute setting, AP1 requests a stop at the first check at or beyond 240 seconds since activation or the last reset. The profile setting and the separate Tune watchdog are unchanged.

## R1 · 26 décembre 2026

Le correctif R1 permet à **Quick Call** de traiter une réponse FT8 ou FT4 standard adressée à votre indicatif, même quand **Hold Tx Freq** est décoché. Le message doit correspondre à un décodage local. La commande UDP Reply exige désormais la boucle locale et la bonne instance. Gardez **Quick Call** activé pour répondre automatiquement. Une commande envoyée ne garantit pas une émission.

R1 lets **Quick Call** handle a standard FT8 or FT4 answer addressed to your callsign with **Hold Tx Freq** off. The message must match a local decode. UDP Reply now requires loopback and the correct instance. Keep **Quick Call** enabled for automatic replies. A command alone does not confirm transmission.

**Version expérimentale.** Le compagnon AP1 v1.0 publié précédemment ne reconnaît pas le CQ automatique. Laissez le CQ automatique désactivé avec cette version. La variante CQ1 fournit son propre code source. Le bouton ⓘ du paquet CQ1 ouvre l’archive locale.

**Experimental version.** Keep automatic CQ disabled with earlier AP1 v1.0 builds. Automatic CQ requires the CQ1 build. The ⓘ dialog in this build links to the locally bundled source archive.

## Fonctionnement / Operation

AP1-CQ1 accepte une demande pour le seul créneau FT8 courant. Le premier onglet de messages, Tx6 standard, la réception active, l’indicatif et la fréquence du cadran sont vérifiés dans AP1. Un changement de contexte, une commande d’arrêt ou la fin du créneau annule l’appel. Désactiver les automatismes CQ concurrents dans WSJT-X. Vérifier la puissance et utiliser une charge adaptée avant tout essai. Les tests UDP ne valident ni la modulation ni la coupure du PTT sur le poste.

Use normal FT8, the first message tab, Monitor on and a standard Tx6 with callsign and grid. Disable competing CQ automation. Check power and use a suitable dummy load first. UDP tests cannot establish actual RF output or PTT release.

## Fréquences principales / Primary dials

Les modes CQ, MIX et alternance excluent toutes les fréquences secondaires. AP1 contrôle séparément cette liste pour la commande 26. All three CQ modes restrict operation to these primary FT8 dials. AP1 independently checks the same list for type 26.

| Bande / Band | MHz | Bande / Band | MHz |
| --- | ---: | --- | ---: |
| 160 m | 1.840 | 17 m | 18.100 |
| 80 m | 3.573 | 15 m | 21.074 |
| 40 m | 7.074 | 12 m | 24.915 |
| 30 m | 10.136 | 10 m | 28.074 |
| 20 m | 14.074 | 6 m | 50.313 |

## UDP

The heartbeat revision ends in `AP1-CQ1-R2`. Standard WSJT-X header, schema 2 or 3, type 26, exact instance ID. Payload in network byte order.

| Field | Encoding |
| --- | --- |
| Dial | quint64 Hz |
| Audio | quint16 Hz, 500–2500 |
| UTC slot | quint32 Unix seconds on a 15 s boundary |
| Local callsign | QByteArray, ASCII |

Loopback only. AutoPilot requests a single Tx6 at the start of an even or odd slot. AP1 sets and verifies TX parity from the UTC slot number. AP1 rejects an expired or repeated slot. It disables automatic TX at the end of the transmission, with a second timer before the next period. AutoPilot checks TX and RX Status. The patch also carries the optional ATU control messages 24 and 25 from the local AP1 branch. CQ never requests tuning.

## Source and build

Unofficial WSJT-X Improved PLUS 3.2.0 derivative by F4NJU under GNU GPL v3. Original authors and terms are in the included AUTHORS and COPYING files. No warranty. The complete modified WSJT-X source is `wsjtx-ap1/AP1-CQ1-source.zip` in the bundle. The [additional inventory](AP1-CQ1.json) records the source and binary hashes. Other files retain the [base inventory](AP1-INVENTORY.json).

The bundled source already contains all changes. To recreate it separately, extract the [AP1 v1.0 source](https://github.com/F4NJU/WSJTX-AutoPilot-AP1/releases/download/v1.0/WSJTX-AutoPilot-AP1-v1.0-source.zip). From its wsjtx-autopilot directory, apply [CQ1](../packaging/ap1-cq1.patch), [R1](../packaging/ap1-cq1-r1.patch) and [R2](../packaging/ap1-cq1-r2.patch) in order with `git apply --ignore-space-change <patch-file>`. Use a clean build or recompile all users of mainwindow.h including main.cpp and widgets/mainwindow.cpp. R2 adds a member to MainWindow.

The [native clock test](../tests/native/test_ap1_watchdog.cpp) runs without Qt or radio access. Compile it with `g++ -std=c++11 -Iwidgets /path/to/test_ap1_watchdog.cpp -o test-watchdog` and run the resulting executable.

Follow the [AP1 Windows build guide](https://github.com/F4NJU/WSJTX-AutoPilot-AP1/blob/v1.0/BUILD_AP1.md). This build uses MinGW64 GCC 16.2, Qt 5.15.19 and [Hamlib 4.7.2 x64](https://github.com/Hamlib/Hamlib/releases/download/4.7.2/hamlib-w64-4.7.2.zip). Set Hamlib_INCLUDE_DIR to the archive’s include directory and Hamlib_LIBRARY to lib/gcc/libhamlib.dll.a. Regenerate Qt moc files, rebuild wsjt_qt and wsjtx and place bin/libhamlib-4.dll beside wsjtx.exe. The DLL is replaceable. [Hamlib source](https://github.com/Hamlib/Hamlib/releases/download/4.7.2/hamlib-4.7.2.tar.gz) · [Credits and licenses](THIRD_PARTY.md).
