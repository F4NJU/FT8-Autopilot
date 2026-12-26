"""Credits and links for the app and its separately packaged engine."""

import re
import sys
from html import escape
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QPushButton, QTextBrowser

from wsjtx_autopilot import APP_NAME

from .ap1_version import EXPECTED_VARIANT
from .station_tools import ToolDialog

REPOSITORY = "https://github.com/F4NJU/FT8-Autopilot"


class AboutDialog(ToolDialog):
    def __init__(self, parent):
        super().__init__(parent, "À propos", (565, 415))
        commit = str(parent._build_metadata.get("git_commit", ""))
        self.ref = commit if re.fullmatch("[a-f0-9]{7,40}", commit) else "main"
        self.version = parent._current_version
        self.browser = QTextBrowser()
        # QTextBrowser otherwise tries to render the local license directory as a document.
        self.browser.setOpenLinks(False)
        self.browser.anchorClicked.connect(QDesktopServices.openUrl)
        self.browser.setStyleSheet("QTextBrowser { background: #141c28; color: #e7edf5; border: 0; padding: 8px; }")
        self.body.addWidget(self.browser)
        notes = QPushButton("Voir les nouveautés")
        notes.clicked.connect(lambda: parent.show_changelog())
        self.footer().insertWidget(0, notes)
        self.language.changed.connect(self.render)
        self.render()

    def render(self):
        self.language.apply(self)
        t = self.language
        if hasattr(sys, "_MEIPASS"):
            base = Path(sys._MEIPASS)
            licenses = base / "licenses"
            notice = base / "wsjtx-ap1" / "AP1-SOURCE.txt"
        else:
            docs = Path(__file__).resolve().parents[3] / "docs"
            licenses = docs / "licenses"
            notice = docs / "AP1-SOURCE.txt"
        source = ""
        if notice.is_file():
            source = next((line.removeprefix("Corresponding source: ") for line in
                           notice.read_text(encoding="utf-8").splitlines() if line.startswith("Corresponding source: https://")), "")

        def link(url, label):
            return f'<a style="color:#9edbff" href="{escape(url)}">{escape(t(label))}</a>'

        web = f"{REPOSITORY}/blob/{self.ref}"
        folder = QUrl.fromLocalFile(str(licenses)).toString()
        links = [link(f"{REPOSITORY}/tree/{self.ref}", "Sources AutoPilot"), link(f"{web}/LICENSE", "GPL v3+")]
        if licenses.is_dir():
            links.append(link(folder, "Licences locales"))
        parts = [
            f"<h2>{APP_NAME} {escape(self.version)}</h2>",
            "<p>F4NJU · " + t("Logiciel libre, sans garantie.") + "</p>",
            " · ".join(links),
        ]
        local_source = notice.with_name("AP1-CQ1-source.zip")
        if local_source.is_file():
            source = QUrl.fromLocalFile(str(local_source)).toString()
        if source:
            edition = EXPECTED_VARIANT if local_source.is_file() else "AP1 v1.0"
            parts.extend([
                f"<h3>WSJT-X {edition} · GNU GPL v3</h3>",
                t("Fork non officiel de WSJT-X Improved PLUS 3.2.0."),
                "<p>Joe Taylor K1JT, Steve Franke K9AN, Bill Somerville G4WJS, Uwe Risse DG2YCB " + t("et les contributeurs.") + "</p>",
                t("Commandes UDP ajoutées par F4NJU pour les réponses, la période TX, la fréquence et l’atténuation. Modifications du 3 septembre 2026."),
                "<p>" + link(source, "Sources AP1 (ZIP)") + " · " + link(f"{web}/docs/THIRD_PARTY.md", "Crédits et licences") + "</p>",
            ])
        if local_source.is_file():
            parts.append("<p>" + t("CQ unique, accord facultatif et réponses directes · F4NJU, 26 décembre 2026.") + "</p>")
        self.browser.setHtml("".join(parts))
