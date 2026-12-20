from unittest.mock import patch

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from wsjtx_autopilot.gui.main_window import MainWindow, SettingsDialog
from wsjtx_autopilot.gui.session_map import SessionQsoMapDialog
from wsjtx_autopilot.gui.window_frame import Prompt, WindowBar


def test_window_buttons_and_double_click():
    app = QApplication.instance() or QApplication([])
    window = MainWindow(preview=True)
    window.show()
    app.processEvents()
    bar = window.title_bar
    assert window.windowFlags() & Qt.WindowType.FramelessWindowHint
    assert bar.border.isVisible()
    normal = window.size()
    QTest.mouseDClick(bar, Qt.MouseButton.LeftButton, pos=QPoint(435, 23))
    app.processEvents()
    assert window.isMaximized() and bar.border.isHidden()
    assert bar.maximize.accessibleName() == "Restaurer"
    bar.maximize.click()
    app.processEvents()
    assert not window.isMaximized() and window.size() == normal
    assert bar.border.isVisible()
    bar.minimize.click()
    app.processEvents()
    assert window.isMinimized()
    window.showNormal()
    bar.close_button.click()
    assert not window.isVisible()


def test_title_drag_and_all_eight_resize_zones_use_system_operations():
    app = QApplication.instance() or QApplication([])
    window = MainWindow(preview=True)
    window.show()
    app.processEvents()
    try:
        border = window.title_bar.border
        w, h = window.width(), window.height()
        edge = Qt.Edge
        assert window.childAt(w // 2, h // 2) is not border
        with patch.object(window.windowHandle(), "startSystemResize", return_value=True) as resize:
            for x, side in ((1, edge.LeftEdge), (w // 2, edge(0)), (w - 2, edge.RightEdge)):
                for y, end in ((1, edge.TopEdge), (h // 2, edge(0)), (h - 2, edge.BottomEdge)):
                    if not (side | end):
                        continue
                    assert window.childAt(x, y) is border
                    QTest.mouseClick(border, Qt.MouseButton.LeftButton, pos=QPoint(x, y))
                    resize.assert_called_with(side | end)
            assert resize.call_count == 8
        bar = window.title_bar
        with patch.object(window.windowHandle(), "startSystemMove", return_value=True) as move:
            QTest.mousePress(bar, Qt.MouseButton.LeftButton, pos=QPoint(440, 22))
            QTest.mouseMove(bar, QPoint(441, 22))
            move.assert_not_called()
            QTest.mouseMove(bar, QPoint(480, 22))
            QTest.mouseRelease(bar, Qt.MouseButton.LeftButton, pos=QPoint(480, 22))
            move.assert_called_once()
    finally:
        window.close()


def test_dialog_close_discards_edits_and_map_reopens():
    app = QApplication.instance() or QApplication([])
    window = MainWindow(preview=True)
    dialog = SettingsDialog(window._settings, window)
    applied = []
    dialog.settings_applied.connect(applied.append)
    dialog.show()
    app.processEvents()
    dialog.title_bar.close_button.click()
    assert dialog.result() == QDialog.DialogCode.Rejected and not applied
    chart = SessionQsoMapDialog(window)
    for _ in range(2):
        chart.show()
        app.processEvents()
        assert chart.windowFlags() & Qt.WindowType.FramelessWindowHint
        assert chart.title_bar.isVisible()
        chart.title_bar.close_button.click()
        assert not chart.isVisible()
    window.close()


def test_close_confirmation_does_not_authorize_transmission():
    app = QApplication.instance() or QApplication([])
    owner = MainWindow(preview=True)
    btn = QMessageBox.StandardButton
    seen = []

    def dismiss():
        box = app.activeModalWidget()
        bar = box.findChild(WindowBar)
        seen.append((box.standardButton(box.defaultButton()), bar is not None, box.isWindow()))
        if bar:
            bar.close_button.click()
        else:
            box.reject()

    QTimer.singleShot(0, dismiss)
    result = Prompt.warning(owner, "Armer AutoPilot ?", "Confirmation", btn.Yes | btn.Cancel, btn.Cancel)
    assert seen == [(btn.Cancel, True, True)]
    assert result == btn.Cancel
    owner.close()
