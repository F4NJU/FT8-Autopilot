"""Fixed navigation and searchable groups for the preferences window."""

from __future__ import annotations

import unicodedata

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QFrame,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)


def normalized(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))


def hint(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("hint")
    label.setWordWrap(True)
    label.setTextFormat(Qt.TextFormat.PlainText)
    return label


class Section(QFrame):
    def __init__(self, title: str, keywords: str, folded: bool):
        super().__init__()
        self.setObjectName("section")
        self.title = title
        self.keywords = keywords
        self.toggle = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, 8 if folded else 11, 15, 8 if folded else 11)
        layout.setSpacing(9)
        self.body = QWidget()
        self.form = QFormLayout(self.body)
        self.form.setContentsMargins(0, 0, 0, 2)
        self.form.setHorizontalSpacing(16)
        self.form.setVerticalSpacing(9)
        self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        if folded:
            self.search_title = QLabel(title)
            self.search_title.setObjectName("groupTitle")
            self.search_title.hide()
            layout.addWidget(self.search_title)
            self.toggle = QPushButton()
            self.toggle.setObjectName("disclosure")
            self.toggle.setCheckable(True)
            self.toggle.setAutoDefault(False)
            self.toggle.setAccessibleName(title)
            self.toggle.toggled.connect(self._expand)
            layout.addWidget(self.toggle)
            self._expand(False)
        else:
            label = QLabel(title)
            label.setObjectName("groupTitle")
            layout.addWidget(label)
        layout.addWidget(self.body)

    def _expand(self, opened: bool) -> None:
        self.toggle.setText(("−   " if opened else "+   ") + self.title)
        self.body.setVisible(opened)

    def build_index(self) -> None:
        # Index captions only. User input can include private keys and paths.
        words = [self.title, self.keywords]
        for kind in (QLabel, QCheckBox, QPushButton):
            words.extend(w.text() for w in self.body.findChildren(kind) if w.objectName() not in ("hint", "logPath"))
        self.index = normalized(" ".join(words))

    def filter(self, terms: list[str], page: str) -> bool:
        matches = all(word in self.index or word in page for word in terms)
        self.setVisible(matches)
        if self.toggle:
            self.toggle.setVisible(not terms)
            self.body.setVisible(bool(terms) or self.toggle.isChecked())
            self.search_title.setVisible(bool(terms))
        return matches


class SettingsPage(QScrollArea):
    def __init__(self, name: str, title: str):
        super().__init__()
        self.name = name
        self.title = title
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.column = QVBoxLayout(content)
        self.column.setContentsMargins(1, 0, 10, 4)
        self.column.setSpacing(10)
        self.column.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.setWidget(content)
        self.sections: list[Section] = []

    def group(self, title: str, keywords: str = "", *, folded: bool = False) -> QFormLayout:
        section = Section(title, keywords, folded)
        self.column.addWidget(section)
        self.sections.append(section)
        return section.form


PREFERENCES_STYLE = """
QDialog#preferences, QWidget { background: #10141c; color: #e7edf5; font: 10pt "Segoe UI"; }
QFrame#section { background: #181f2b; border: 1px solid #2c3646; border-radius: 8px; }
QFrame#section QWidget { background: transparent; }
QLabel#identity { font-size: 17px; font-weight: 750; }
QLabel#pageTitle { font-size: 21px; font-weight: 650; color: #f2f7fa; }
QLabel#groupTitle { color: #ccf866; font-size: 14px; font-weight: 650; }
QLabel#hint, QLabel#logPath { color: #acbbcf; font-size: 12px; }
QDialog#preferences QListWidget#navigation { border: 0px; outline: 0; background: transparent; }
QListWidget#navigation::item { padding: 11px 5px; margin-bottom: 4px; border-radius: 5px; color: #bfd0dc; }
QListWidget#navigation::item:hover { background: #232e3f; }
QListWidget#navigation::item:selected { background: #303d28; color: #ccf866; }
QListWidget#navigation:focus::item:selected { border: 1px solid #ccf866; }
QDialog#preferences QLineEdit, QDialog#preferences QComboBox,
QDialog#preferences QSpinBox, QDialog#preferences QDoubleSpinBox {
    background: #111721; border: 1px solid #3e4c60; padding: 5px 7px; border-radius: 4px;
    selection-background-color: #324c65;
}
QDialog#preferences QComboBox QLineEdit, QDialog#preferences QAbstractSpinBox QLineEdit {
    border: 0; padding: 0; background: transparent;
}
QDialog#preferences QLineEdit:focus, QDialog#preferences QComboBox:focus,
QDialog#preferences QAbstractSpinBox:focus { border-color: #ccf866; }
QDialog#preferences QAbstractSpinBox::up-button, QDialog#preferences QAbstractSpinBox::down-button {
    background: #3e4c60; width: 18px; border-radius: 2px;
}
QDialog#preferences QAbstractSpinBox::up-button:hover, QDialog#preferences QAbstractSpinBox::down-button:hover {
    background: #527386;
}
QDialog#preferences QComboBox QAbstractItemView { background: #181f2b; selection-background-color: #324c65; }
QDialog#preferences QCheckBox::indicator { width: 14px; height: 14px; border: 1px solid #637c8d; border-radius: 4px; background: #0c151c; }
QDialog#preferences QCheckBox::indicator:hover { border-color: #9cebd4; }
QDialog#preferences QCheckBox::indicator:checked { background: #ccf866; border-color: #ccf866; }
QDialog#preferences QCheckBox::indicator:disabled { border-color: #495c68; }
QDialog#preferences QCheckBox::indicator:checked:disabled { background: #597b78; }
QDialog#preferences QCheckBox { spacing: 8px; min-height: 22px; }
QDialog#preferences QPushButton { background: #222b3b; border: 1px solid #364257; border-radius: 5px;
    padding: 6px 12px; font-weight: 600; }
QDialog#preferences QPushButton:hover { background: #303e52; }
QDialog#preferences QPushButton#disclosure { text-align: left; padding: 1px; border: 0; background: transparent;
    color: #c4d9e8; }
QDialog#preferences QPushButton#disclosure:hover, QDialog#preferences QPushButton#disclosure:focus { color: #ccf866; }
QDialog#preferences QPushButton#save { color: #141d0a; background: #ccf866; border-color: #ccf866; }
QDialog#preferences QPushButton#save:hover { background: #e1ffa1; }
QDialog#preferences QPushButton:focus { border-color: #ccf866; }
QDialog#preferences QWidget:disabled { color: #8195a3; }
QDialog#preferences QScrollBar:vertical { width: 10px; background: #10141c; }
QDialog#preferences QScrollBar::handle:vertical { background: #405764; min-height: 32px; border-radius: 4px; }
QDialog#preferences QScrollBar::add-line:vertical, QDialog#preferences QScrollBar::sub-line:vertical { height: 0; }
"""
