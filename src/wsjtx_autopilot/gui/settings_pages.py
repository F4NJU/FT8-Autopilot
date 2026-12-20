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
QDialog#preferences, QWidget { background: #0c141b; color: #dde8ef; font: 10pt "Segoe UI"; }
QFrame#section { background: #121f29; border: 1px solid #293c49; border-radius: 8px; }
QFrame#section QWidget { background: transparent; }
QLabel#pageTitle { font-size: 21px; font-weight: 650; color: #f2f7fa; }
QLabel#groupTitle { color: #80dfc6; font-size: 14px; font-weight: 650; }
QLabel#hint, QLabel#logPath { color: #a4b9c9; font-size: 12px; }
QDialog#preferences QListWidget#navigation { border: 0px; outline: 0; background: transparent; }
QListWidget#navigation::item { padding: 11px 9px; margin-bottom: 4px; border-radius: 5px; color: #bfd0dc; }
QListWidget#navigation::item:hover { background: #172a35; }
QListWidget#navigation::item:selected { background: #183c3b; color: #8cebcf; }
QListWidget#navigation:focus::item:selected { border: 1px solid #50b89c; }
QDialog#preferences QLineEdit, QDialog#preferences QComboBox,
QDialog#preferences QSpinBox, QDialog#preferences QDoubleSpinBox {
    background: #0b151d; border: 1px solid #39505f; padding: 5px 7px; border-radius: 4px;
    selection-background-color: #21665d;
}
QDialog#preferences QComboBox QLineEdit, QDialog#preferences QAbstractSpinBox QLineEdit {
    border: 0; padding: 0; background: transparent;
}
QDialog#preferences QLineEdit:focus, QDialog#preferences QComboBox:focus,
QDialog#preferences QAbstractSpinBox:focus { border-color: #65cfb5; }
QDialog#preferences QAbstractSpinBox::up-button, QDialog#preferences QAbstractSpinBox::down-button {
    background: #39505f; width: 18px; border-radius: 2px;
}
QDialog#preferences QAbstractSpinBox::up-button:hover, QDialog#preferences QAbstractSpinBox::down-button:hover {
    background: #527386;
}
QDialog#preferences QComboBox QAbstractItemView { background: #12212b; selection-background-color: #245148; }
QDialog#preferences QCheckBox::indicator { width: 14px; height: 14px; border: 1px solid #637c8d; border-radius: 4px; background: #0c151c; }
QDialog#preferences QCheckBox::indicator:hover { border-color: #9cebd4; }
QDialog#preferences QCheckBox::indicator:checked { background: #64d2b2; border-color: #64d2b2; }
QDialog#preferences QCheckBox::indicator:disabled { border-color: #495c68; }
QDialog#preferences QCheckBox::indicator:checked:disabled { background: #597b78; }
QDialog#preferences QCheckBox { spacing: 8px; min-height: 22px; }
QDialog#preferences QPushButton { background: #1b2c37; border: 1px solid #354c5a; border-radius: 5px;
    padding: 6px 12px; font-weight: 600; }
QDialog#preferences QPushButton:hover { background: #263d4c; }
QDialog#preferences QPushButton#disclosure { text-align: left; padding: 1px; border: 0; background: transparent;
    color: #c4d9e8; }
QDialog#preferences QPushButton#disclosure:hover, QDialog#preferences QPushButton#disclosure:focus { color: #82e4c8; }
QDialog#preferences QPushButton#save { color: #0c261f; background: #7de0c3; border-color: #7de0c3; }
QDialog#preferences QPushButton#save:hover { background: #a1f0d9; }
QDialog#preferences QPushButton:focus { border-color: #80dfc6; }
QDialog#preferences QWidget:disabled { color: #8195a3; }
QDialog#preferences QScrollBar:vertical { width: 10px; background: #0c141b; }
QDialog#preferences QScrollBar::handle:vertical { background: #405764; min-height: 32px; border-radius: 4px; }
QDialog#preferences QScrollBar::add-line:vertical, QDialog#preferences QScrollBar::sub-line:vertical { height: 0; }
"""
