"""Offline notes for the installed version, shared by the updater and About."""

import re
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QPushButton, QTextBrowser

from wsjtx_autopilot import __version__

from .station_tools import ToolDialog


def version_notes(markdown: str, version: str) -> str:
    """Prefer a published section. Only use pending notes for the matching build."""
    pending = ""
    for section in re.split(r"(?m)^## ", markdown)[1:]:
        title, _, body = section.partition("\n")
        if title.startswith(f"[v{version}]") or title.strip() == f"v{version}":
            return body.strip()
        if title.strip() in {"À paraître", "Unreleased"} and re.search(
            rf"(?m)^### .+ · v{re.escape(version)}$", body
        ):
            pending = body.strip()
    return pending


def installed_notes(language: str) -> str:
    folder = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[3]))
    path = folder / ("CHANGELOG.en.md" if language == "en" else "CHANGELOG.md")
    try:
        return version_notes(path.read_text(encoding="utf-8"), __version__)
    except (OSError, UnicodeError):
        return ""


class ChangelogDialog(ToolDialog):
    def __init__(self, parent):
        super().__init__(parent, "Nouveautés", (510, 198))
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.heading = QLabel()
        self.heading.setStyleSheet("font-size: 17px; font-weight: 600; color: #ccf866;")
        self.body.addWidget(self.heading)
        self.question = QLabel("Voulez-vous consulter le journal des modifications ?")
        self.question.setWordWrap(True)
        self.body.addWidget(self.question)
        self.notes = QTextBrowser()
        self.notes.setOpenLinks(False)
        self.notes.setStyleSheet(
            "QTextBrowser { background: #141c28; color: #e7edf5; border: 0; padding: 10px; }"
        )
        self.notes.hide()
        self.body.addWidget(self.notes, 1)
        self.read_button = QPushButton("Voir les nouveautés")
        self.read_button.setObjectName("save")
        self.read_button.clicked.connect(self.read_notes)
        self.footer().insertWidget(0, self.read_button)
        self.language.changed.connect(self.render)
        self.render()

    def read_notes(self):
        if not self.notes.isHidden():
            return
        self.question.hide()
        self.read_button.hide()
        self.notes.show()
        self.render()
        available = self.screen().availableGeometry()
        if not self.isMaximized():
            center = self.geometry().center()
            self.resize(min(750, available.width()), min(610, available.height()))
            if self.isVisible():
                rect = self.geometry()
                rect.moveCenter(center)
                self.move(
                    max(available.left(), min(rect.left(), available.right() - self.width() + 1)),
                    max(available.top(), min(rect.top(), available.bottom() - self.height() + 1)),
                )
        self.notes.setFocus()

    def render(self):
        self.language.apply(self)
        self.heading.setText(self.language("FT8 AutoPilot v{} est installé.", __version__))
        if not self.notes.isHidden():
            notes = installed_notes(self.language.code)
            self.notes.setMarkdown(notes or self.language("Les notes de cette version sont indisponibles."))
