"""Read local configuration files only. Do not start a program or probe the radio."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QCheckBox, QFormLayout, QLineEdit, QPushButton, QSpinBox
from serial.tools import list_ports

from wsjtx_autopilot.wsjtx_process import discover_wsjtx_executable

from .settings_pages import hint
from .station_tools import ToolDialog


@dataclass(frozen=True)
class Station:
    name: str = ""
    call: str = ""
    rig: str = ""
    serial: str = ""
    port: int = 2237
    local: bool = False
    accepts: bool = False


def detect_station(directory=None, *, prefer_ap1=False):
    base = directory or Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
    found = []
    for name in ("WSJT-X", "WSJT-X - AP1"):
        path = base / name / (name + ".ini")
        if not path.is_file():
            continue
        ini = QSettings(str(path), QSettings.Format.IniFormat)
        ini.beginGroup("Configuration")

        def read(key, default="", source=ini):
            return str(source.value(key, default) or "").strip()

        try:
            port = int(read("UDPServerPort", "2237"))
        except ValueError:
            port = 0
        local = read("UDPServer", "127.0.0.1").lower() in {"localhost", "127.0.0.1"}
        rig = read("Rig")
        found.append(Station(name, read("MyCall").upper(), "" if rig == "None" else rig,
                             read("CATSerialPort"), port if 0 < port <= 65535 else 2237,
                             local and 0 < port <= 65535, read("AcceptUDPRequests").lower() in {"true", "1"}))
    return max(found, key=lambda x: (bool(x.call), bool(x.rig), prefer_ap1 and x.name.endswith("AP1")),
               default=Station())


class SetupDialog(ToolDialog):
    def __init__(self, parent, settings, first=False):
        super().__init__(parent, "Assistant de station", (580, 465))
        t = self.language
        data = detect_station(prefer_ap1=settings.launch_wsjtx_with_autopilot and not settings.wsjtx_executable_path)
        program = discover_wsjtx_executable(settings.wsjtx_executable_path)
        try:
            ports = ", ".join(sorted(p.device for p in list_ports.comports()))
        except OSError:
            ports = ""
        self.program = program
        self.station = data
        self.ports = ports
        self.details = [hint("") for _ in range(3)]
        for label in self.details:
            self.body.addWidget(label)
        self.call = QLineEdit((data.call if first else settings.local_callsign) or data.call)
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(data.port if data.local else settings.udp_port)
        form = QFormLayout()
        form.addRow(t("Indicatif"), self.call)
        form.addRow(t("Port UDP"), self.port)
        self.body.addLayout(form)
        self.launch = QCheckBox(t("Lancer WSJT-X réduit avec AutoPilot"))
        self.launch.setChecked(settings.launch_wsjtx_with_autopilot)
        self.launch.setEnabled(program is not None or self.launch.isChecked())
        self.body.addWidget(self.launch)
        self.body.addWidget(hint(t("Vérifie le port dans WSJT-X et active l’acceptation des requêtes UDP. Garde un port CAT distinct pour AutoPilot.")
                                 if not data.accepts or not data.local else t("UDP local détecté. Garde un port CAT distinct pour AutoPilot.")))
        self.warning = hint("")
        self.body.addWidget(self.warning)
        self.body.addStretch()
        footer = self.footer()
        apply = QPushButton(t("Enregistrer et démarrer" if first else "Reprendre ces réglages"))
        footer.addWidget(apply)
        apply.clicked.connect(self.accept)
        self.language.changed.connect(self.translate)
        self.translate()

    def translate(self):
        t = self.language
        t.apply(self)
        data = self.station
        self.details[0].setText(t("Programme · {}", str(self.program) if self.program else t("Introuvable")))
        self.details[1].setText(t("Profil · {}   Radio · {}   CAT · {}", data.name or "—", data.rig or "—", data.serial or "—"))
        self.details[2].setText(t("Ports visibles · {}. Aucun port ne sera ouvert par cet assistant.", self.ports or "—"))

    def accept(self):
        if not re.fullmatch(r"(?=.*[A-Z])(?=.*\d)[A-Z0-9]+(?:/[A-Z0-9]+)*", self.call.text().strip().upper()):
            self.warning.setText(self.language("Vérifie ton indicatif avant de continuer."))
            return
        super().accept()


def first_setup(store, settings):
    from PySide6.QtWidgets import QWidget

    from .language import Language

    owner = QWidget()
    owner.language = Language(store.path.with_name("interface.ini"))
    dialog = SetupDialog(owner, settings, first=True)
    if not dialog.exec():
        return False
    settings.local_callsign = dialog.call.text().strip().upper()
    settings.udp_port = dialog.port.value()
    settings.launch_wsjtx_with_autopilot = dialog.launch.isChecked()
    try:
        store.save(settings)
    except OSError:
        from .window_frame import Prompt

        Prompt.critical(dialog, "Assistant de station", "Enregistrement impossible. Vérifie les droits du dossier de préférences.")
        return False
    return True
