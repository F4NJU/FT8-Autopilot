"""AutoPilot window chrome. Qt owns the actual move, resize and close operations."""

from __future__ import annotations

from functools import partial

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QRegion
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QMessageBox, QToolButton, QWidget

from .instruments import station_mark, symbol

_FRAME_STYLE = """
QFrame#pilotBar {
    background: #181f2b; border: 0; border-bottom: 1px solid #344155;
}
QFrame#pilotBar QLabel#brand, QFrame#pilotBar QLabel#caption, QFrame#pilotBar QLabel#logo { background: transparent; }
QFrame#pilotBar QLabel#brand { color: #f0f5ff; font: bold 20px "Segoe UI"; }
QFrame#pilotBar QLabel#caption { color: #c4d2e6; font: 600 14px "Segoe UI"; }
QFrame#pilotBar QLabel#divider { background: #374458; }
QFrame#pilotBar QToolButton {
    border: 1px solid transparent; border-radius: 5px; background: transparent;
    padding: 5px; color: #c2cfe1; font: 600 11px "Segoe UI";
}
QFrame#pilotBar QToolButton:hover { background: #304158; }
QFrame#pilotBar QToolButton:pressed { background: #44546b; }
QFrame#pilotBar QToolButton:focus { border-color: #ccf866; }
QFrame#pilotBar QToolButton#closeWindow:hover { background: #cb3549; }
QFrame#pilotBar QToolButton#closeWindow:pressed { background: #a42539; }
QFrame#pilotBar QToolButton#updateButton[available='true'] {
    background: #513916; color: #ffd58a; border-color: #9d722c;
}
"""


def _edges_at(pos, size):
    edge = Qt.Edge
    x, y = pos.x(), pos.y()
    edges = edge(0)
    if x < 11:
        edges |= edge.LeftEdge
    elif x >= size.width() - 11:
        edges |= edge.RightEdge
    if y < 11:
        edges |= edge.TopEdge
    elif y >= size.height() - 11:
        edges |= edge.BottomEdge
    return edges


class ResizeBorder(QWidget):
    """Only the outside five pixels intercept clicks, never the controls inside."""

    def __init__(self, owner: QWidget):
        super().__init__(owner)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def sync(self):
        owner = self.window()
        if owner.isMaximized() or owner.isFullScreen():
            self.hide()
            return
        self.setGeometry(owner.rect())
        self.setMask(QRegion(self.rect()) - QRegion(self.rect().adjusted(5, 5, -5, -5)))
        self.raise_()
        self.show()

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setPen(QColor("#46556b" if self.window().isActiveWindow() else "#303b4d"))
            painter.drawRect(self.rect().adjusted(0, 0, -1, -1))

    def mouseMoveEvent(self, event):
        edge = Qt.Edge
        edges = _edges_at(event.position(), self.size())
        if edges in (edge.TopEdge, edge.BottomEdge):
            cursor = Qt.CursorShape.SizeVerCursor
        elif edges in (edge.LeftEdge, edge.RightEdge):
            cursor = Qt.CursorShape.SizeHorCursor
        elif edges in (edge.TopEdge | edge.LeftEdge, edge.BottomEdge | edge.RightEdge):
            cursor = Qt.CursorShape.SizeFDiagCursor
        else:
            cursor = Qt.CursorShape.SizeBDiagCursor
        self.setCursor(cursor)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            edges = _edges_at(event.position(), self.size())
            if edges and self.window().windowHandle().startSystemResize(edges):
                event.accept()
                return
        super().mousePressEvent(event)


class _DragHandle(QWidget):
    """A small grip in the space left between the identity and the controls."""

    def __init__(self):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)

    def paintEvent(self, event):
        if self.width() < 42:
            return
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.translate(self.rect().center())
            painter.setPen(QPen(QColor("#53647b"), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            for x in range(-10, 11, 5):
                painter.drawLine(x - 1, 4, x + 1, -4)


class WindowBar(QFrame):
    def __init__(self, owner: QWidget, *, main=False, caption="", fixed=False):
        super().__init__(owner)
        owner.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        owner.setWindowIcon(QIcon(station_mark(64)))
        self.setObjectName("pilotBar")
        self.setStyleSheet(_FRAME_STYLE)
        self.setFixedHeight(50 if main else 44)
        self._press = None
        self.actions = QHBoxLayout()
        self.actions.setSpacing(4)
        self.identity = QHBoxLayout()
        self.identity.setSpacing(10)
        row = QHBoxLayout(self)
        row.setContentsMargins(13, 5, 7, 5)
        row.setSpacing(3)
        logo = QLabel()
        logo.setObjectName("logo")
        logo.setPixmap(station_mark(32 if main else 27))
        self.identity.addWidget(logo)
        if not fixed:
            brand = QLabel("FT8 <span style='color:#ccf866'>AutoPilot</span>")
            brand.setObjectName("brand")
            self.identity.addWidget(brand)
        if caption:
            if not fixed:
                self.identity.addWidget(self._divider())
            label = QLabel(caption)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setObjectName("caption")
            self.identity.addWidget(label)
        row.addLayout(self.identity)
        row.addWidget(_DragHandle(), 1)
        if main:
            row.addLayout(self.actions)
            row.addSpacing(6)
            row.addWidget(self._divider())
            row.addSpacing(4)
            self.minimize = self._button("minimize", "Réduire", owner.showMinimized)
            row.addWidget(self.minimize)
        self.maximize = None
        if not fixed:
            self.maximize = self._button("maximize", "Agrandir", self._toggle_maximized)
            row.addWidget(self.maximize)
            self.border = ResizeBorder(owner)
            owner.installEventFilter(self)
        self.close_button = self._button("closeWindow", "Fermer", owner.close)
        row.addWidget(self.close_button)

    @staticmethod
    def _divider():
        line = QLabel()
        line.setObjectName("divider")
        line.setFixedSize(1, 21)
        return line

    @staticmethod
    def _button(name, caption, callback):
        button = QToolButton()
        button.setObjectName(name)
        button.setIcon(symbol(name))
        button.setIconSize(QSize(18, 18))
        button.setAccessibleName(caption)
        button.setToolTip(caption)
        button.setFixedSize(38, 32)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.clicked.connect(callback)
        return button

    def eventFilter(self, owner, event):
        kind = event.type()
        if kind in (QEvent.Type.Show, QEvent.Type.WindowStateChange):
            maximized = owner.isMaximized()
            label = "Restaurer" if maximized else "Agrandir"
            self.maximize.setIcon(symbol("restore" if maximized else "maximize"))
            self.maximize.setToolTip(label)
            self.maximize.setAccessibleName(label)
        if kind in (QEvent.Type.Show, QEvent.Type.WindowStateChange, QEvent.Type.Resize):
            self.border.sync()
        elif kind == QEvent.Type.ActivationChange:
            self.border.update()
        return False

    def showEvent(self, event):
        super().showEvent(event)
        for label in self.findChildren(QLabel):
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        style = (Qt.ToolButtonStyle.ToolButtonIconOnly if self.width() < 990
                 else Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        for i in range(self.actions.count()):
            action = self.actions.itemAt(i).widget()
            if isinstance(action, QToolButton):
                action.setToolButtonStyle(style)

    def _toggle_maximized(self):
        owner = self.window()
        if owner.isMaximized():
            owner.showNormal()
        else:
            owner.showMaximized()

    def mouseDoubleClickEvent(self, event):
        if self.maximize is not None and event.button() == Qt.MouseButton.LeftButton:
            self._press = None
            self._toggle_maximized()
            event.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = event.globalPosition().toPoint()
            event.accept()

    def mouseReleaseEvent(self, event):
        self._press = None

    def mouseMoveEvent(self, event):
        if self._press is None or not event.buttons() & Qt.MouseButton.LeftButton:
            return
        point = event.globalPosition().toPoint()
        if (point - self._press).manhattanLength() < QApplication.startDragDistance():
            return
        self._press = None
        owner = self.window()
        if owner.isMaximized():
            # Restore under the pointer, even when the previous screen was a different size.
            fraction = event.position().x() / self.width()
            offset = int(event.position().y())
            owner.showNormal()
            owner.move(point.x() - round(owner.width() * fraction), point.y() - offset)
        owner.windowHandle().startSystemMove()


def _message(icon, parent, title, text, buttons=QMessageBox.StandardButton.Ok, default=None):
    """Preserve QMessageBox button roles, escape semantics and confirmation defaults."""
    box = QMessageBox(icon, title, text, buttons, parent)
    box.setOption(QMessageBox.Option.DontUseNativeDialog, True)
    box.setTextFormat(Qt.TextFormat.PlainText)
    for role, name in ((QMessageBox.StandardButton.Yes, "Oui"), (QMessageBox.StandardButton.Cancel, "Annuler"),
                       (QMessageBox.StandardButton.Open, "Ouvrir")):
        if button := box.button(role):
            button.setText(name)
    if default is not None:
        box.setDefaultButton(default)
    bar = WindowBar(box, caption=title, fixed=True)
    box.layout().setMenuBar(bar)
    box.setMinimumWidth(bar.minimumSizeHint().width())
    try:
        box.exec()
        return box.standardButton(box.clickedButton())
    finally:
        box.deleteLater()


class Prompt:
    warning = partial(_message, QMessageBox.Icon.Warning)
    critical = partial(_message, QMessageBox.Icon.Critical)
    question = partial(_message, QMessageBox.Icon.Question)
    information = partial(_message, QMessageBox.Icon.Information)
