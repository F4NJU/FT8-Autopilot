"""Per-session UI language. Radio settings and received data remain independent."""

from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import QObject, QSettings, QSignalBlocker, Signal
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractSpinBox,
    QComboBox,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QStatusBar,
    QTableWidget,
    QTabWidget,
    QWidget,
)

from .catalog import ENGLISH

_FRENCH = {en: fr for fr, en in ENGLISH.items()}
_ALIASES = {
    "Reply envoyé": "Réponse envoyée",
    "Reply refusé par WSJT-X": "Réponse refusée par WSJT-X",
    "Échec d'envoi Reply": "Échec d’envoi de la réponse",
    "Aucune cible Hunt n'utilise une bande FT8 autorisée et disponible":
        "Aucune cible de chasse ne se trouve sur une bande FT8 disponible et autorisée",
}


class Language(QObject):
    changed = Signal()
    save_failed = Signal()

    def __init__(self, path: Path | None = None):
        super().__init__()
        self.store = QSettings(str(path), QSettings.Format.IniFormat) if path else None
        self.code = "en" if self.store and self.store.value("language") == "en" else "fr"

    def choose(self, code: str):
        if code not in ("fr", "en") or code == self.code:
            return
        self.code = code
        self.changed.emit()
        if self.store:
            self.store.setValue("language", code)
            self.store.sync()
            if self.store.status() != QSettings.Status.NoError:
                self.save_failed.emit()

    def __call__(self, source: str, *values) -> str:
        source = _ALIASES.get(source, source)
        table = ENGLISH if self.code == "en" else _FRENCH
        result = table.get(source, source)
        return result.format(*values) if values else result

    def reason(self, reason: str) -> str:
        # Keep identifiers, callsigns and measurements exactly as received.
        if match := re.fullmatch(r"(worked previously|worked today) band=(\S+)", reason):
            return self(match[1]) + " · " + match[2]
        if match := re.fullmatch(r"working (\S+)( before Reply)?", reason):
            return self("en QSO avec {} avant la réponse" if match[2] else "en QSO avec {}", match[1])
        if match := re.fullmatch(r"directed CQ target=(\S+) local=(\S+)", reason):
            return self("CQ destiné à {} · station locale {}", match[1], self(match[2]))
        if reason.startswith("unknown directed CQ target="):
            return self("destination CQ inconnue · {}", reason.split("=", 1)[1])
        if reason.startswith("ignored until "):
            return self("ignoré jusqu’à {}", reason.removeprefix("ignored until "))
        if reason.startswith("SNR below minimum "):
            return self("SNR sous le seuil {}", reason.removeprefix("SNR below minimum "))
        if reason.endswith(" activity ignored"):
            return self("activité {} ignorée", reason.removesuffix(" activity ignored"))
        return self(reason)

    def score(self, detail: str) -> str:
        labels = {
            "DIRECT_CALL": "Appel direct",
            "SPECIAL_CALL": "Indicatif spécial",
            "NEW_LOTW_DXCC": "Nouveau DXCC LoTW",
            "FAVORABLE_PATH": "Chemin favorable",
            "SIGNAL": "Signal",
            "base": "Score de base",
        }
        parts = []
        for component in detail.split(", "):
            key, space, points = component.partition(" ")
            if key.startswith("PREFERRED_"):
                label = self("Priorité {}", key.removeprefix("PREFERRED_").replace("_", " "))
            else:
                label = self(labels.get(key, key))
            parts.append(label + space + points)
        return ", ".join(parts)

    def message(self, source: str) -> str:
        """Localize known lines or diagnostic prefixes, keeping technical details intact."""
        if source.startswith("SWR SAFETY FINAL - "):
            detail = source.removeprefix("SWR SAFETY FINAL - ").removesuffix(" - AutoPilot disarmed")
            return " — ".join((self("Arrêt SWR définitif"), self.message(detail), self("AutoPilot désarmé")))
        if match := re.fullmatch(r"confirmation de la bande (\S+) expirée", source):
            return self("confirmation de la bande {} expirée", match[1])
        if match := re.fullmatch(r"reprise sur (\S+) non confirmée", source):
            return self("reprise sur {} non confirmée", match[1])
        if match := re.fullmatch(r"changement vers (\S+) impossible", source):
            return self("changement vers {} impossible", match[1])
        if source in ENGLISH or source in _FRENCH or source in _ALIASES:
            return self(source)
        if "\n" in source:
            return "\n".join(self.message(line) for line in source.split("\n"))
        prefix, separator, detail = source.partition(" : ")
        if separator and (prefix in ENGLISH or prefix in _ALIASES):
            if prefix == "Écartée, déjà occupée" and detail.endswith(")"):
                station, _, reason = detail.partition(" (")
                detail = f"{station} ({self.reason(reason[:-1])})" if reason else detail
            return self(prefix) + (": " if self.code == "en" else separator) + self(detail)
        return source

    def apply(self, window: QWidget):
        """Switch static captions in place. Never touch field values, rows or editable combo text."""
        window.setWindowTitle(self(window.windowTitle()))
        for w in window.findChildren(QWidget):
            if w.window() is not window or w.objectName() in ("callsign", "logPath", "radioDetail", "mode"):
                continue
            if isinstance(w, (QLabel, QAbstractButton)):
                original = w.text()
                translated = self(original)
                if original != translated:
                    w.setText(translated)
            if isinstance(w, (QLineEdit, QPlainTextEdit)) and w.placeholderText():
                w.setPlaceholderText(self(w.placeholderText()))
            if isinstance(w, QAbstractSpinBox):
                if w.specialValueText() and w.specialValueText() != self(w.specialValueText()):
                    w.setSpecialValueText(self(w.specialValueText()))
                if hasattr(w, "suffix") and w.suffix() != self(w.suffix()):
                    w.setSuffix(self(w.suffix()))
            if isinstance(w, QComboBox) and not w.isEditable():
                with QSignalBlocker(w):
                    for i in range(w.count()):
                        w.setItemText(i, self(w.itemText(i)))
            if isinstance(w, QTabWidget):
                for i in range(w.count()):
                    w.setTabText(i, self(w.tabText(i)))
            if isinstance(w, QTableWidget):
                for i in range(w.columnCount()):
                    if item := w.horizontalHeaderItem(i):
                        item.setText(self(item.text()))
            if w.toolTip():
                w.setToolTip(self(w.toolTip()))
            if w.accessibleName():
                w.setAccessibleName(self(w.accessibleName()))


class StationStatusBar(QStatusBar):
    def __init__(self, language: Language):
        super().__init__()
        self.language = language
        self._source = ""
        self._temporary = False
        self._candidate = None
        language.changed.connect(self._refresh)

    def showMessage(self, message: str, timeout: int = 0):
        self._candidate = None
        self._source = message
        self._temporary = bool(timeout)
        super().showMessage(self.language.message(message), timeout)

    def show_candidate(self, station: str, kind: str):
        self._candidate = (station, kind)
        label = self.language("Appel direct prioritaire") if kind == "DIRECT_CALLER" else kind
        super().showMessage(self.language("Station candidate · {} ({}) · En attente du prochain décodage", station, label))

    def _refresh(self):
        if self._candidate:
            self.show_candidate(*self._candidate)
        elif self._temporary:
            self.clearMessage()
        elif self._source:
            self.showMessage(self._source)
