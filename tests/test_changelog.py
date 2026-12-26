"""Offline update handoff and release notes. No installer or radio is started."""

import sys
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton

from wsjtx_autopilot import __version__
from wsjtx_autopilot.gui import app, update_panel
from wsjtx_autopilot.gui.changelog import ChangelogDialog, installed_notes, version_notes
from wsjtx_autopilot.gui.main_window import MainWindow


def test_selects_installed_release_without_history_or_pending_changes():
    markdown = """## À paraître
### New · v1.2.4
pending
## [v1.2.30](url) — date
other
## [v1.2.3](url) — date
### Title
installed
## [v1.2.2](url) — date
old"""
    assert version_notes(markdown, "1.2.3") == "### Title\ninstalled"
    assert version_notes(markdown, "1.2.4") == "### New · v1.2.4\npending"
    assert not version_notes(markdown, "1.2.1")


def test_both_bundled_changelogs_cover_the_current_version(tmp_path, monkeypatch):
    fr, en = installed_notes("fr"), installed_notes("en")
    assert fr and en and fr != en
    assert fr.count("### ") == en.count("### ")
    spec = (Path(__file__).parents[1] / "packaging/ft8-autopilot.spec").read_text(encoding="utf-8")
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert installed_notes("fr") == ""
    for language, name in (("fr", "CHANGELOG.md"), ("en", "CHANGELOG.en.md")):
        assert name in spec
        (tmp_path / name).write_text(f"## [v{__version__}](url)\n{language}", encoding="utf-8")
        assert installed_notes(language) == language


@pytest.mark.parametrize("confirm", [True, False])
def test_installer_handoff_only_after_confirmation(monkeypatch, confirm):
    panel = Mock()
    monkeypatch.setattr(update_panel, "QProcess", process := Mock())
    monkeypatch.setattr(update_panel, "QTimer", timer := Mock())
    button = QMessageBox.StandardButton
    with patch.object(update_panel.Prompt, "question", return_value=button.Yes if confirm else button.Cancel):
        update_panel.UpdatePanelMixin._offer_verified_installer(panel, "setup.exe")
    if confirm:
        args = process.startDetached.call_args.args[1]
        assert "/VERYSILENT" in args and "/FT8UPDATE=1" in args
        timer.singleShot.assert_called_once_with(0, panel.close)
    else:
        process.startDetached.assert_not_called()
        timer.singleShot.assert_not_called()


@pytest.mark.parametrize("args,first_run,offer", [
    ([f"--updated-to={__version__}"], False, True),
    ([], False, False),
    (["--updated-to=0.0.1"], False, False),
    ([f"--updated-to={__version__}"], True, False),
    (["--preview-ui", f"--updated-to={__version__}"], False, False),
])
def test_only_installer_relaunch_offers_notes(tmp_path, monkeypatch, args, first_run, offer):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["FT8-AutoPilot.exe", *args])
    if not first_run:
        app.AppPaths.from_environment().ensure_directories().settings_path.write_text("{}", encoding="utf-8")
    with (
        patch.object(app, "QApplication") as qt,
        patch.object(app, "MainWindow") as window,
        patch.object(app, "configure_logging"),
        patch("wsjtx_autopilot.gui.first_run.first_setup", return_value=True),
    ):
        qt.instance.return_value.exec.return_value = 0
        assert app.run_gui() == 0
        if offer:
            window.return_value.show_changelog.assert_called_once_with(offer=True)
        else:
            window.return_value.show_changelog.assert_not_called()


def test_notes_open_in_place_switch_language_and_reopen_from_about(tmp_path, monkeypatch):
    qt = QApplication.instance() or QApplication([])
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    with patch("wsjtx_autopilot.gui.main_window.list_supported_radios", return_value=[]):
        window = MainWindow(preview=True)
    try:
        window.show_changelog(offer=True)
        dialog = window.findChild(ChangelogDialog)
        assert dialog.question.isVisible() and not dialog.notes.isVisible()
        assert not dialog.isModal()
        dialog.read_button.click()
        assert dialog.notes.isVisible() and not dialog.question.isVisible()
        assert installed_notes("fr").splitlines()[0][4:] in dialog.notes.toPlainText()
        window.language.choose("en")
        assert dialog.windowTitle() == "What’s new"
        assert installed_notes("en").splitlines()[0][4:] in dialog.notes.toPlainText()
        dialog.close()
        qt.processEvents()
        window._show_about()
        buttons = window._about_dialog.findChildren(QPushButton)
        next(b for b in buttons if b.text() == "See what’s new").click()
        assert window.findChild(ChangelogDialog).notes.isVisible()
    finally:
        window.close()
