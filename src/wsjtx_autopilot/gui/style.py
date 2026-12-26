"""Central dark theme for the main window.

Kept separate from widget construction so the stylesheet can be reviewed and
tested without instantiating Qt widgets.
"""

from __future__ import annotations

from typing import Iterable

MAIN_WINDOW_STYLE = """
QMainWindow, QDialog, QWidget { background: #10141c; color: #e7edf5; font: 13px "Segoe UI"; }
QLabel, QFrame#panel, QFrame#console, QFrame#qsoPanel, QFrame#telemetry { background: transparent; }
QFrame#console, QFrame#panel, QFrame#qsoPanel { background: #181f2b; border: 1px solid #2c3646; border-radius: 8px; }
QFrame#console { background: #1b2330; border-color: #364255; }
#callsign { font: bold 15px "Consolas"; color: #c3d0e4; padding-left: 9px; border-left: 1px solid #3b4658; }
#frequency { font: bold 29px "Consolas"; color: #ccf866; }
#utc { font: bold 22px "Consolas"; color: #f7f9ff; }
#mode, #metric { font: bold 15px "Consolas"; }
#metric { font-size: 18px; color: #ccf866; }
#panelTitle { color: #bccce0; font-size: 11px; font-weight: 700; letter-spacing: 1.3px; }
#statusPill, #antennaSafety, #txState { background: #2a3344; color: #bdc9dc; border-radius: 4px; padding: 4px 9px; font-weight: 650; }
#statusPill[online='true'], #txState[state='RX'] { background: #163c37; color: #66e7c7; }
#antennaSafety[level='ok'] { background: #233750; color: #9bd2ff; }
#antennaSafety[level='warning'], #txState[state='TX ENABLED'] {
    background: #513916; color: #ffd58a; border-color: #9d722c;
}
#antennaSafety[level='fault'], #txState[state='TX'] { background: #c33946; color: white; }
#txState { font: bold 15px "Consolas"; min-width: 62px; }
#adaptiveAvailable { color: #57e4c3; }
#ap1Warning { color: #ffcd84; background: #503516; font-weight: 650; border-radius: 4px; }
#adaptiveUnavailable, #warningText, #excluded { color: #ffcd84; }
#opportunityStatus { color: #9bd2ff; font-weight: 600; }
#infoText, #radioDetail, #rareSummary, QStatusBar { color: #acbbcf; font-size: 12px; }
#rareSummary { padding: 0 10px 6px; }
#qsoState { font-weight: 650; color: #e3ecf9; font-size: 14px; }
#cqHint { color: #c3d0e4; font-size: 13px; }
#cqStatus { color: #9bd2ff; font-size: 15px; font-weight: 650; }
QPushButton#cqChoice { padding: 9px 5px; border-radius: 6px; }
QPushButton#cqChoice:checked { color: #ccf866; border-color: #9abc53; background: #293729; }
QPushButton#cqChoice:checked:disabled { color: #b1c294; border-color: #617443; background: #222c26; }
QPushButton#cqApply:enabled { color: #131c0f; background: #ccf866; border-color: #ccf866; }
QPushButton#cqApply:hover:enabled { background: #dfff9c; }
QCheckBox#cqAutomatic { font-weight: 650; }
CqPanel QCheckBox { background: transparent; spacing: 8px; }
CqPanel QCheckBox:disabled { color: #8998ae; }
CqPanel QCheckBox::indicator { width: 14px; height: 14px; border: 1px solid #637c8d; border-radius: 4px; background: #0c151c; }
CqPanel QCheckBox::indicator:hover { border-color: #9cebd4; }
CqPanel QCheckBox::indicator:checked { background: #ccf866; border-color: #ccf866; }
CqPanel QCheckBox::indicator:disabled { border-color: #495c68; }
CqPanel QCheckBox::indicator:checked:disabled { background: #597b78; }
QPushButton { background: #222b3b; border: 1px solid #364257; border-radius: 5px; padding: 6px 11px; font-weight: 600; }
QPushButton:hover { background: #303e52; border-color: #5d7087; }
QPushButton:focus, QComboBox:focus, QLineEdit:focus { border-color: #ccf866; }
QPushButton:pressed, QPushButton:checked { background: #394755; color: #ccf866; }
QPushButton:disabled { color: #8795ab; background: #1e2532; border-color: #293444; }
QComboBox#startBand { padding: 1px 3px; min-width: 70px; color: #ccf866; }
QComboBox#startBand:disabled { color: #8795ab; }
QPushButton#armButton { background: #ccf866; color: #141d0a; border-color: #ccf866; min-width: 94px;
    padding: 9px 10px; font-size: 14px; font-weight: 750; letter-spacing: 0.6px; }
QPushButton#armButton:hover { background: #e1ffa1; }
QPushButton#armButton[armed='true'] { background: #d33749; border-color: #ff7786; color: white; }
QPushButton#armButton[armed='true']:hover { background: #bb2536; }
QPushButton#armButton:disabled { color: #c2d398; background: #35422a; border-color: #60704e; }
QFrame#telemetry QPushButton { font-size: 12px; padding: 3px 9px; }
QTabWidget::pane { border: 0; border-top: 1px solid #344155; padding-top: 9px; }
QTabBar::tab { background: transparent; color: #acbbcf; padding: 8px 16px; border-bottom: 3px solid transparent; font-weight: 650; }
QTabBar::tab:selected { color: #ccf866; border-color: #ccf866; }
QTabBar::tab:hover { background: #202936; }
QTableWidget { background: #151c27; alternate-background-color: #1b2330; border: 0; font: 14px "Consolas";
    selection-background-color: #324c65; selection-color: white; }
QTableWidget::item { padding: 2px 8px; }
QTableWidget#huntTable { font: 13px "Consolas"; }
QTableWidget#huntTable::item { padding: 2px 4px; }
QTableWidget#huntTable QHeaderView::section { padding: 6px 5px; }
QScrollBar:horizontal { height: 10px; background: #121823; }
QScrollBar::handle:horizontal { background: #44546b; min-width: 28px; border-radius: 4px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QHeaderView::section { background: #232e3f; color: #b6c7dd; border: 0; padding: 6px 10px; font: bold 11px "Segoe UI"; }
QTableCornerButton::section { background: #232e3f; border: 0; }
QPlainTextEdit, QLineEdit, QComboBox, QSpinBox { background: #111721; border: 1px solid #364257; border-radius: 4px; padding: 5px; }
QPlainTextEdit { color: #bdcde0; font: 12px "Consolas"; padding: 1px; }
QScrollBar:vertical { width: 10px; background: #121823; }
QScrollBar::handle:vertical { background: #44546b; min-height: 28px; border-radius: 4px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QSplitter::handle { background: #10141c; width: 9px; }
QToolTip { color: #e7edf5; background: #263345; padding: 5px; border: 1px solid #52647a; }
QStatusBar::item { border: 0; }
"""


def apply_main_window_style(window) -> None:
    window.setStyleSheet(MAIN_WINDOW_STYLE)
    for table in (window.activity, window.rare_worked, window.hunt_panel.table):
        table.setShowGrid(False)
        table.setAlternatingRowColors(True)
        table.verticalHeader().setDefaultSectionSize(26)


def fit_control_buttons(buttons: Iterable) -> None:
    for button in buttons:
        button.setMinimumWidth(button.sizeHint().width())
