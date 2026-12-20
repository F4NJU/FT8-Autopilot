"""Small pure widgets shared by the settings dialog."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QComboBox, QFileDialog, QHBoxLayout, QLineEdit, QPushButton, QWidget

from wsjtx_autopilot.config import ActivityPolicy


def _csv_set(value: str) -> set[str]:
    return {item.strip().upper() for item in value.split(",") if item.strip()}


def _activity_policy_combo(selected: ActivityPolicy) -> QComboBox:
    combo = QComboBox()
    combo.addItem("Normal", ActivityPolicy.NORMAL)
    combo.addItem("Priorité", ActivityPolicy.PRIORITY)
    combo.addItem("Ignorer", ActivityPolicy.IGNORE)
    combo.setCurrentIndex(max(0, combo.findData(selected)))
    return combo


def _path_picker(parent: QWidget, line_edit: QLineEdit, file_filter: str, save: bool = False) -> QWidget:
    widget = QWidget()
    layout = QHBoxLayout(widget)
    layout.setContentsMargins(0, 0, 0, 0)
    button = QPushButton("Parcourir…")

    def browse() -> None:
        start = str(Path(line_edit.text()).parent) if line_edit.text() else ""
        language = parent.language
        filters = ";;".join(language(entry) for entry in file_filter.split(";;"))
        if save:
            selected, _ = QFileDialog.getSaveFileName(parent, language("Choisir un fichier"), start, filters)
        else:
            selected, _ = QFileDialog.getOpenFileName(parent, language("Choisir un fichier"), start, filters)
        if selected:
            line_edit.setText(selected)

    button.clicked.connect(browse)
    layout.addWidget(line_edit, 1)
    layout.addWidget(button)
    return widget
