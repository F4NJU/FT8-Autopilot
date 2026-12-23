import logging
import sys

from PySide6.QtWidgets import QApplication

from wsjtx_autopilot import APP_NAME
from wsjtx_autopilot.config import AppPaths, SettingsStore
from wsjtx_autopilot.logging_setup import configure_logging

from .main_window import MainWindow
from .settings_dialog import SettingsDialog


def run_gui() -> int:
    application = QApplication.instance() or QApplication(sys.argv)
    application.setApplicationName(APP_NAME)
    application.setOrganizationName(APP_NAME)
    if "--preview-ui" in sys.argv:
        window = MainWindow(preview=True)
        window.show()
        return application.exec()
    if "--preview-settings" in sys.argv:
        dialog = SettingsDialog(SettingsStore().load(), ap1_available=False)
        dialog.preview()
        dialog.exec()
        return 0
    paths = AppPaths.from_environment().ensure_directories()
    settings_store = SettingsStore(paths.settings_path)
    settings = settings_store.load()
    if not settings_store.path.exists():
        from .first_run import first_setup

        if not first_setup(settings_store, settings):
            return 0
    level = logging.DEBUG if settings.logging_level == "debug" else logging.INFO
    configure_logging(paths, level)
    window = MainWindow(settings_store)
    window.show()
    return application.exec()


def main() -> None:
    raise SystemExit(run_gui())


if __name__ == "__main__":
    main()
