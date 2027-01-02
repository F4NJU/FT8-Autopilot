import socket
from datetime import datetime, time, timedelta, timezone
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from PySide6.QtCore import QSize
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QMainWindow, QMessageBox, QScrollArea

import wsjtx_autopilot.runtime as runtime_module
from wsjtx_autopilot.config import AppConfig, SettingsStore, UserSettings
from wsjtx_autopilot.control.wsjtx_udp import WsjtxUdpControl
from wsjtx_autopilot.engine.models import ActionKind, ActionOutcome, EngineEvent, EngineEventKind, IntendedAction, OriginalDecode
from wsjtx_autopilot.engine.state import QsoState
from wsjtx_autopilot.ftx1 import FTX1CatController
from wsjtx_autopilot.gui import main_window as main_window_module
from wsjtx_autopilot.gui.ap1_version import EXPECTED_REVISION, EXPECTED_VARIANT
from wsjtx_autopilot.gui.main_window import MainWindow, SettingsDialog
from wsjtx_autopilot.gui.window_frame import Prompt
from wsjtx_autopilot.gui.worker import BackendWorker
from wsjtx_autopilot.runtime import AutopilotRuntime, HaltTxResult
from wsjtx_autopilot.wsjtx.models import (
    DecodePacket,
    HeartbeatPacket,
    PacketHeader,
    ReplyPacket,
    StatusPacket,
    TxAudioAttenuationStatePacket,
)
from wsjtx_autopilot.wsjtx.protocol import parse_datagram

NOW = datetime(2026, 8, 24, 12, 0, tzinfo=timezone.utc)


def decode(message: str, *, schema: int = 2, sequence: int = 0) -> DecodePacket:
    return DecodePacket(
        PacketHeader(schema, 2, "WSJT-X"),
        True,
        time(12, 0, sequence),
        -8,
        0.2,
        1200 + sequence,
        "~",
        message,
        False,
        False,
    )


def worker(
    tmp_path,
    monkeypatch,
    *,
    direct_patched: bool = False,
) -> BackendWorker:
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    backend = BackendWorker(
        UserSettings(
            udp_port=0,
            allow_dupes=True,
            worked_store_path=str(tmp_path / "worked.sqlite3"),
            direct_reply_patched=direct_patched,
        ),
    )
    backend._open_backend()
    return backend


class FakeFtx1Serial:
    def __init__(self) -> None:
        self.writes: list[bytes] = []
        self.closed = False

    def write(self, data: bytes) -> int:
        self.writes.append(data)
        return len(data)

    def flush(self) -> None:
        pass

    def read_until(self, expected: bytes = b";") -> bytes:
        assert expected == b";"
        return b"ID0840;"

    def close(self) -> None:
        self.closed = True


def test_gui_worker_opens_identified_ftx1_cat2_from_persisted_settings(tmp_path, monkeypatch, caplog) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    store = SettingsStore(tmp_path / "settings.json")
    store.save(
        UserSettings(
            udp_port=0,
            worked_store_path=str(tmp_path / "worked.sqlite3"),
            ftx1_cat2_enabled=True,
            ftx1_cat2_confirmed_ftx1=True,
            ftx1_hamlib_enabled=False,
            ftx1_cat2_port="COM6",
            ftx1_cat2_baudrate=4_800,
        )
    )
    serial = FakeFtx1Serial()
    original_controller = FTX1CatController

    def create_controller(port: str, baudrate: int, timeout_seconds: float) -> FTX1CatController:
        assert (port, baudrate) == ("COM6", 4_800)
        return original_controller(port, baudrate, timeout_seconds, lambda: serial)

    monkeypatch.setattr(runtime_module, "FTX1CatController", create_controller)
    caplog.set_level("INFO")
    backend = BackendWorker(store.load())
    try:
        backend._open_backend()

        assert backend._runtime is not None
        assert backend._runtime.ftx1_band_drive is not None
        cat = backend._runtime.ftx1_band_drive.cat
        assert cat.is_ready
        assert backend._runtime.adaptive_snapshot()["ftx1"]["connected"] is True
        assert serial.writes == [b"ID;"]
        assert "CAT-2 config enabled=True port=COM6 baud=4800" in caplog.text
        assert "FTX-1 identified" in caplog.text
        assert "control ready source=direct FTX-1" in caplog.text
    finally:
        backend._close_backend()


def test_gui_arm_uses_same_configured_control_instance(tmp_path, monkeypatch) -> None:
    backend = worker(tmp_path, monkeypatch)
    try:
        assert backend._runtime is not None
        control = backend._runtime.control
        assert isinstance(control, WsjtxUdpControl)
        assert not control.armed

        backend.arm()

        assert backend._runtime.control is control
        assert control.armed
    finally:
        backend._close_backend()


def test_integrated_wsjtx_mode_requires_a_live_udp_connection_before_arm() -> None:
    class Transport:
        def sendto(self, data: bytes, endpoint: tuple[str, int]) -> int:
            return len(data)

    class Listener:
        @staticmethod
        def receive():
            return None

    control = WsjtxUdpControl(Transport(), 15, armed=False)
    backend = BackendWorker(UserSettings(launch_wsjtx_with_autopilot=True))
    backend._runtime = AutopilotRuntime(AppConfig(), control=control)
    backend._listener = Listener()
    errors: list[str] = []
    backend.error.connect(errors.append)

    backend.arm()

    assert not control.armed
    assert errors == ["WSJT-X est en cours de démarrage : attends sa connexion avant d’armer AutoPilot"]


def test_gui_worker_uses_prefix_fallback_for_candidate_and_working_metadata(tmp_path, monkeypatch) -> None:
    backend = worker(tmp_path, monkeypatch)
    try:
        assert backend._scorer is not None
        metadata = backend._scorer.dxcc_resolver.resolve("LZ1ZF")

        assert metadata.country_name == "Bulgaria"
        assert metadata.continent == "EU"
    finally:
        backend._close_backend()


def test_arm_request_reaches_runtime_and_stays_armed_across_wsjtx_packets(tmp_path, monkeypatch, caplog) -> None:
    backend = worker(tmp_path, monkeypatch)
    try:
        assert backend._runtime is not None
        control = backend._runtime.control
        assert isinstance(control, WsjtxUdpControl)
        caplog.set_level("INFO")

        backend.arm()
        for seconds in range(3):
            backend._runtime.handle(
                HeartbeatPacket(PacketHeader(3, 0, "WSJT-X"), 3, "3.2.0", "260818-AP1"),
                NOW + timedelta(seconds=seconds),
                ("127.0.0.1", 2237),
            )
            backend._runtime.handle(
                StatusPacket(PacketHeader(3, 1, "WSJT-X"), 14_074_000, "FT8", "", "", "FT8", False, False, False, 1000, 1000, "", "", "", False, "", False, 0, 0xFFFFFFFF, 15, "Default", ""),
                NOW + timedelta(seconds=seconds),
                ("127.0.0.1", 2237),
            )
            backend._runtime.handle(
                TxAudioAttenuationStatePacket(PacketHeader(3, 23, "WSJT-X"), 118),
                NOW + timedelta(seconds=seconds),
                ("127.0.0.1", 2237),
            )

        assert control.armed
        assert "[WORKER] ARM request received" in caplog.text
        assert "[RUNTIME] ARM request received" in caplog.text
        assert "[CONTROL] arm() called previous=False" in caplog.text
        assert "[CONTROL] ARMED implementation=WsjtxUdpControl" in caplog.text
    finally:
        backend._close_backend()


def test_gui_offline_disarm_logs_reason_and_source(tmp_path, monkeypatch, caplog) -> None:
    backend = worker(tmp_path, monkeypatch)
    try:
        backend.arm()
        backend._set_connected(True)

        backend._set_connected(False)

        assert backend._runtime is not None
        assert not backend._runtime.control.armed
        assert "DISARM reason=wsjtx_offline source=BackendWorker._set_connected" in caplog.text
    finally:
        backend._close_backend()


def test_gui_startup_auto_imports_standard_wsjtx_adif(tmp_path, monkeypatch) -> None:
    adif = tmp_path / "Local" / "WSJT-X" / "wsjtx_log.adi"
    adif.parent.mkdir(parents=True)
    adif.write_text(
        "<CALL:5>YO6LM<QSO_DATE:8>20260824<BAND:3>20M<MODE:3>FT8<EOR>",
        encoding="ascii",
    )

    backend = worker(tmp_path, monkeypatch)
    try:
        assert backend._store is not None
        assert backend._store.count_for_date(NOW.date()) == 1
        assert backend._store.source_for(NOW.date(), "YO6LM", "20m") == "WSJTX_ADIF"
    finally:
        backend._close_backend()


def test_gui_confirmation_emits_arm_request(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    application = QApplication.instance() or QApplication([])
    store = SettingsStore(tmp_path / "settings.json")
    store.save(UserSettings(udp_port=0, worked_store_path=str(tmp_path / "worked.sqlite3")))
    monkeypatch.setattr(Prompt, "warning", lambda *args, **kwargs: QMessageBox.StandardButton.Yes)
    window = MainWindow(store)
    requested = []
    window.arm_requested.connect(lambda: requested.append(True))
    application.processEvents()
    try:
        window._toggle_arm()

        assert requested == [True]
    finally:
        window.close()
        application.processEvents()


def test_gui_feedback_button_opens_prefilled_github_issue(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    application = QApplication.instance() or QApplication([])
    store = SettingsStore(tmp_path / "settings.json")
    store.save(UserSettings(udp_port=0, worked_store_path=str(tmp_path / "worked.sqlite3")))
    opened: list[str] = []
    monkeypatch.setattr(
        main_window_module.QDesktopServices,
        "openUrl",
        lambda url: opened.append(url.toString()) or True,
    )
    window = MainWindow(store)
    application.processEvents()
    try:
        assert window.feedback_button.text() == "SIGNALER"

        window.feedback_button.click()
        menu = window.findChildren(main_window_module.QMenu)[-1]
        assert not opened
        assert len(menu.actions()) == 2
        menu.actions()[1].trigger()
        menu.close()
        assert len(opened) == 1
        parts = urlparse(opened[0])
        assert f"{parts.netloc}{parts.path}" == "github.com/F4NJU/FT8-Autopilot/issues/new"
        body = parse_qs(parts.query)["body"][0]
        assert f"Version AutoPilot : {window._build_metadata['app_version']}" in body
        assert f"Système : {window._build_metadata['os']}" in body
        assert "Formulaire de signalement ouvert sur GitHub." in window.statusBar().currentMessage()
    finally:
        window.close()
        application.processEvents()


def test_gui_feedback_button_warns_when_browser_cannot_open(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    application = QApplication.instance() or QApplication([])
    store = SettingsStore(tmp_path / "settings.json")
    store.save(UserSettings(udp_port=0, worked_store_path=str(tmp_path / "worked.sqlite3")))
    monkeypatch.setattr(main_window_module.QDesktopServices, "openUrl", lambda url: False)
    warnings: list[tuple[object, ...]] = []
    monkeypatch.setattr(Prompt, "warning", lambda *args: warnings.append(args))
    window = MainWindow(store)
    application.processEvents()
    try:
        window._open_feedback_form()

        assert len(warnings) == 1
        assert warnings[0][1] == "Signalement impossible"
    finally:
        window.close()
        application.processEvents()


def test_gui_resynchronizes_armed_visual_state_from_backend_signal(tmp_path, monkeypatch, caplog) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    application = QApplication.instance() or QApplication([])
    store = SettingsStore(tmp_path / "settings.json")
    store.save(UserSettings(udp_port=0, worked_store_path=str(tmp_path / "worked.sqlite3")))
    window = MainWindow(store)
    application.processEvents()
    try:
        caplog.set_level("INFO")
        window._show_armed(True)
        assert window._armed
        window._show_armed(False)

        assert not window._armed
        assert window.arm_button.text() == "ARMER"
        assert "ARM state divergence backend_armed=False ui_armed=True; resynchronizing" in caplog.text
        assert "control state backend_armed=False ui_armed=False" in caplog.text
    finally:
        window.close()
        application.processEvents()


def test_gui_swr_fallback_is_not_shown_as_successful_tuning(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    application = QApplication.instance() or QApplication([])
    store = SettingsStore(tmp_path / "settings.json")
    store.save(UserSettings(udp_port=0, worked_store_path=str(tmp_path / "worked.sqlite3")))
    window = MainWindow(store)
    try:
        for language, changing, excluded in (("fr", "Repli en cours", "Exclusion ROS"),
                                             ("en", "Changing band", "SWR exclusion")):
            window.language.choose(language)
            for phase, label in (("changing_band", changing), (None, excluded)):
                window._show_adaptive({
                    "state": "NORMAL", "ap1_available": True,
                    "antenna_safety": {"level": "warning", "phase": phase,
                                       "recovering": bool(phase), "excluded_bands": ("10m",)},
                })
                assert window.antenna_indicator.text() == label
                assert "10m" in window.excluded_bands.text()
    finally:
        window.close()
        application.processEvents()


def test_gui_swr_reset_requires_confirmation_and_emits_request(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    application = QApplication.instance() or QApplication([])
    store = SettingsStore(tmp_path / "settings.json")
    store.save(UserSettings(udp_port=0, worked_store_path=str(tmp_path / "worked.sqlite3")))
    prompts = []
    monkeypatch.setattr(
        Prompt,
        "warning",
        lambda *args, **kwargs: prompts.append(args) or QMessageBox.StandardButton.Yes,
    )
    window = MainWindow(store)
    requested = []
    window.reset_swr_safety_requested.connect(lambda: requested.append(True))
    application.processEvents()
    try:
        window._antenna_reset_available = True
        window._update_swr_reset_button()
        assert window.reset_swr_safety_button.isEnabled()

        window._confirm_reset_swr_safety()

        assert requested == [True]
        assert prompts
        assert "Aucun accord ni test de bande" in prompts[0][2]
    finally:
        window.close()
        application.processEvents()


def test_gui_cq_sends_exact_reply_to_decode_source(tmp_path, monkeypatch) -> None:
    backend = worker(tmp_path, monkeypatch)
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind(("127.0.0.1", 0))
    receiver.settimeout(1)
    endpoint = receiver.getsockname()
    packet = decode("CQ DL1ABC JO40", schema=3)
    try:
        backend.arm()
        assert backend._runtime is not None
        action = backend._runtime.handle(packet, NOW, (str(endpoint[0]), int(endpoint[1])))
        assert action is None
        action = backend._runtime.handle(None, NOW + timedelta(seconds=1))
        data, source = receiver.recvfrom(65_535)
        reply = parse_datagram(data)

        assert action is not None
        assert action.original_decode is not None
        assert action.original_decode.message == packet.message
        assert isinstance(reply, ReplyPacket)
        assert reply.header.schema == 3
        assert reply.header.instance_id == "WSJT-X"
        assert reply.message == packet.message
        assert source[1] == backend._listener._socket.getsockname()[1]
        assert backend._runtime.engine.state.session.state is QsoState.CALLING_STATION
    finally:
        receiver.close()
        backend._close_backend()


def test_gui_direct_call_sends_exact_reply_to_decode_source(tmp_path, monkeypatch) -> None:
    backend = worker(tmp_path, monkeypatch, direct_patched=True)
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind(("127.0.0.1", 0))
    receiver.settimeout(1)
    endpoint = receiver.getsockname()
    packet = decode("F4NJU YO6LM KN25", schema=2)
    try:
        backend.arm()
        assert backend._runtime is not None
        assert backend._runtime.handle(packet, NOW, (str(endpoint[0]), int(endpoint[1]))) is None
        action = backend._runtime.handle(None, NOW + timedelta(milliseconds=250))
        data, _ = receiver.recvfrom(65_535)
        assert action is not None and action.kind is ActionKind.DIRECT_REPLY
        reply = parse_datagram(data)
        assert isinstance(reply, ReplyPacket)
        assert reply.header.schema == 2
        assert reply.header.instance_id == "WSJT-X"
        assert reply.message == "F4NJU YO6LM KN25"
        assert backend._runtime.engine.state.session.state is QsoState.DIRECT_REPLY_SENT
    finally:
        receiver.close()
        backend._close_backend()


def test_gui_control_stays_armed_after_many_replies(tmp_path, monkeypatch) -> None:
    backend = worker(tmp_path, monkeypatch)
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind(("127.0.0.1", 0))
    endpoint = (str(receiver.getsockname()[0]), int(receiver.getsockname()[1]))
    try:
        backend.arm()
        assert backend._runtime is not None
        control = backend._runtime.control
        assert isinstance(control, WsjtxUdpControl)
        for index in range(9):
            original = OriginalDecode(
                "WSJT-X",
                2,
                time(12, 0, index),
                -8,
                0.2,
                1200 + index,
                "~",
                f"CQ K{index}ABC FN31",
                False,
                True,
                endpoint,
            )
            control.observe(decode(original.message, sequence=index), endpoint)
            outcome = control.execute(
                IntendedAction(ActionKind.CQ_REPLY, f"K{index}ABC", "test", original, NOW),
                NOW,
            )
            assert outcome is ActionOutcome.SENT

        assert control.actions_used == 9
        assert control.armed
    finally:
        receiver.close()
        backend._close_backend()


def test_gui_control_stays_armed_after_first_reply(tmp_path, monkeypatch) -> None:
    backend = worker(tmp_path, monkeypatch)
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind(("127.0.0.1", 0))
    endpoint = (str(receiver.getsockname()[0]), int(receiver.getsockname()[1]))
    original = OriginalDecode(
        "WSJT-X",
        2,
        time(12, 0),
        -8,
        0.2,
        1200,
        "~",
        "CQ K0ABC FN31",
        False,
        True,
        endpoint,
    )
    try:
        backend.arm()
        assert backend._runtime is not None
        control = backend._runtime.control
        assert isinstance(control, WsjtxUdpControl)
        control.observe(decode(original.message), endpoint)
        assert (
            control.execute(
                IntendedAction(ActionKind.CQ_REPLY, "K0ABC", "test", original, NOW),
                NOW,
            )
            is ActionOutcome.SENT
        )
        assert control.actions_used == 1
        assert control.armed
    finally:
        receiver.close()
        backend._close_backend()


def test_backend_runtime_exception_requests_halt_and_disarms(monkeypatch) -> None:
    class Transport:
        def sendto(self, data: bytes, endpoint: tuple[str, int]) -> int:
            return len(data)

    class Listener:
        @staticmethod
        def receive():
            return None

    control = WsjtxUdpControl(Transport(), 15, armed=True)
    runtime = AutopilotRuntime(AppConfig(), control=control)
    halt_requests: list[str] = []

    def fail_handle(*_args, **_kwargs):
        raise RuntimeError("runtime failure")

    def record_halt(_instance_id: str | None, reason: str) -> HaltTxResult:
        halt_requests.append(reason)
        return HaltTxResult(True, True, False)

    monkeypatch.setattr(runtime, "handle", fail_handle)
    monkeypatch.setattr(runtime, "_request_halt_tx", record_halt)
    backend = BackendWorker(UserSettings())
    backend._runtime = runtime
    backend._listener = Listener()
    armed_states: list[bool] = []
    backend.armed_changed.connect(armed_states.append)

    backend._poll()

    assert halt_requests == ["backend_exception"]
    assert not control.armed
    assert armed_states[-1] is False


def test_backend_runtime_exception_still_disarms_when_halt_fails(monkeypatch) -> None:
    class Transport:
        def sendto(self, data: bytes, endpoint: tuple[str, int]) -> int:
            return len(data)

    class Listener:
        @staticmethod
        def receive():
            return None

    control = WsjtxUdpControl(Transport(), 15, armed=True)
    runtime = AutopilotRuntime(AppConfig(), control=control)

    def fail_handle(*_args, **_kwargs) -> None:
        raise RuntimeError("runtime failure")

    def fail_halt(*_args, **_kwargs) -> HaltTxResult:
        raise RuntimeError("halt failure")

    monkeypatch.setattr(runtime, "handle", fail_handle)
    monkeypatch.setattr(runtime, "_request_halt_tx", fail_halt)
    backend = BackendWorker(UserSettings())
    backend._runtime = runtime
    backend._listener = Listener()

    backend._poll()

    assert not control.armed


def test_backend_presentation_exception_does_not_halt_or_disarm(monkeypatch) -> None:
    class Transport:
        def sendto(self, data: bytes, endpoint: tuple[str, int]) -> int:
            return len(data)

    class Listener:
        @staticmethod
        def receive():
            return None

    class FailingDiscordPresence:
        @staticmethod
        def publish(*_args, **_kwargs) -> None:
            raise RuntimeError("discord failure")

    control = WsjtxUdpControl(Transport(), 15, armed=True)
    runtime = AutopilotRuntime(AppConfig(), control=control)
    halt_requests: list[str] = []

    def record_halt(_instance_id: str | None, reason: str) -> HaltTxResult:
        halt_requests.append(reason)
        return HaltTxResult(True, True, False)

    monkeypatch.setattr(runtime, "_request_halt_tx", record_halt)
    backend = BackendWorker(UserSettings())
    backend._runtime = runtime
    backend._listener = Listener()
    backend._discord_presence = FailingDiscordPresence()
    errors: list[str] = []
    adaptive_states: list[dict[str, object]] = []
    backend.error.connect(errors.append)
    backend.adaptive_changed.connect(adaptive_states.append)

    backend._poll()

    assert halt_requests == []
    assert control.armed
    assert errors == ["discord failure"]
    assert adaptive_states
    assert backend._discord_presence is None


def test_preferences_dialog_is_resizable_scrollable_and_keeps_buttons_visible() -> None:
    QApplication.instance() or QApplication([])
    dialog = SettingsDialog(UserSettings(), ap1_available=True)

    assert dialog.minimumWidth() == 650
    assert dialog.minimumHeight() == 450
    assert all(isinstance(page, QScrollArea) for page in dialog.pages.values())
    assert not dialog.stack.isAncestorOf(dialog.buttons)
    assert not dialog.stack.isAncestorOf(dialog.navigation)
    assert [page.name for page in dialog.pages.values()] == ["Station", "Réponses", "Bandes", "Radio", "Journal et outils"]
    assert dialog._size_for_available_geometry(QSize(1366, 768)) == QSize(860, 680)
    dialog.resize(650, 450)
    assert dialog.size() == QSize(650, 450)


def test_preferences_apply_ok_and_cancel_are_wired() -> None:
    QApplication.instance() or QApplication([])
    applied = []
    dialog = SettingsDialog(UserSettings(), ap1_available=True)
    dialog.settings_applied.connect(applied.append)

    dialog.buttons.button(QDialogButtonBox.StandardButton.Apply).click()
    assert len(applied) == 1
    dialog.buttons.button(QDialogButtonBox.StandardButton.Ok).click()
    assert len(applied) == 2
    assert dialog.result() == QDialog.DialogCode.Accepted

    cancelled = SettingsDialog(UserSettings(), ap1_available=True)
    cancelled.buttons.button(QDialogButtonBox.StandardButton.Cancel).click()
    assert cancelled.result() == QDialog.DialogCode.Rejected


def test_preferences_can_manage_wsjtx_as_a_background_companion() -> None:
    QApplication.instance() or QApplication([])
    dialog = SettingsDialog(
        UserSettings(
            launch_wsjtx_with_autopilot=True,
            wsjtx_executable_path=" C:/Radio/WSJT-X/bin/wsjtx.exe ",
        ),
        ap1_available=True,
    )

    assert dialog.manage_wsjtx.isChecked()
    assert dialog.wsjtx_executable_path.text().strip().endswith("wsjtx.exe")
    assert dialog.settings().launch_wsjtx_with_autopilot
    assert dialog.settings().wsjtx_executable_path == "C:/Radio/WSJT-X/bin/wsjtx.exe"


def test_preferences_can_prioritize_active_special_calls_in_reply() -> None:
    QApplication.instance() or QApplication([])
    dialog = SettingsDialog(
        UserSettings(prioritize_special_calls_in_reply=True),
        ap1_available=True,
    )

    assert dialog.special_call_priority.isChecked()
    assert dialog.settings().prioritize_special_calls_in_reply

    dialog.special_call_priority.setChecked(False)

    assert not dialog.settings().prioritize_special_calls_in_reply


def test_preferences_expose_all_reply_options() -> None:
    QApplication.instance() or QApplication([])
    dialog = SettingsDialog(
        UserSettings(
            rare_stations_only=True,
            pskreporter_mqtt_enabled=True,
            prioritize_favorable_path_in_reply=True,
            exclude_previously_worked_calls=True,
            wavelog_unconfirmed_dxcc_only=True,
        ),
        ap1_available=True,
    )

    assert dialog.rare_stations_only.isChecked()
    assert dialog.favorable_path_priority.isChecked()
    assert dialog.exclude_worked_history.isChecked()
    assert dialog.unconfirmed_dxcc_only.isChecked()

    saved = dialog.settings()

    assert saved.rare_stations_only
    assert saved.prioritize_favorable_path_in_reply
    assert saved.exclude_previously_worked_calls
    assert saved.wavelog_unconfirmed_dxcc_only
    # Rare tracking is required by both "rare only" and LoTW modes.
    assert saved.pskreporter_mqtt_enabled


def test_preferences_rare_tracking_flag_follows_the_reply_checkboxes() -> None:
    QApplication.instance() or QApplication([])
    dialog = SettingsDialog(UserSettings(), ap1_available=True)
    dialog.special_call_priority.setChecked(True)
    assert dialog.settings().pskreporter_mqtt_enabled
    assert dialog._apply()

    dialog.special_call_priority.setChecked(False)

    assert not dialog.settings().pskreporter_mqtt_enabled


def test_reply_shortcut_and_preferences_share_one_dialog_and_live_update_path(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    application = QApplication.instance() or QApplication([])
    store = SettingsStore(tmp_path / "settings.json")
    store.save(UserSettings(udp_port=0, worked_store_path=str(tmp_path / "worked.sqlite3")))
    window = MainWindow(store)
    monkeypatch.setattr(window, "_start_pskreporter_mqtt", lambda: None)
    monkeypatch.setattr(window, "_stop_pskreporter_mqtt", lambda: None)
    monkeypatch.setattr(window, "_refresh_space_weather", lambda: None)
    application.processEvents()
    restarts, toggles, tracking = [], [], []
    window.apply_settings_requested.connect(restarts.append)
    window.rare_stations_only_requested.connect(toggles.append)
    window.reply_rare_tracking_requested.connect(lambda enabled, score: tracking.append((enabled, score)))
    monkeypatch.setattr(window, "_refresh_wavelog_lotw", lambda: None)
    try:
        assert window.reply_options_button.menu() is None
        with patch.object(window, "_edit_settings") as edit:
            window.reply_options_button.click()
            edit.assert_called_once_with("reply")
        dialog = SettingsDialog(window._settings)
        dialog.settings_applied.connect(window._apply_settings)
        dialog.rare_stations_only.setChecked(True)
        dialog.favorable_path_priority.setChecked(True)
        dialog.exclude_worked_history.setChecked(True)
        dialog.unconfirmed_dxcc_only.setChecked(True)
        assert dialog._apply()
        assert dialog._apply()
        assert store.load().rare_stations_only
        assert "Rares uniquement" in window.reply_mode_summary.text()
        assert "DXCC LoTW" in window.reply_mode_summary.text()
        assert "Historique exclu" in window.reply_mode_summary.text()
        assert "Chemin favorable" in window.reply_mode_summary.text()
        assert toggles == [True]
        assert tracking == [(True, False)]
        assert not restarts
        dialog.udp_port.setValue(2345)
        assert dialog._apply()
        assert len(restarts) == 1
    finally:
        window.close()
        application.processEvents()


def test_adaptive_controls_require_ap1_and_preserve_band_order() -> None:
    QApplication.instance() or QApplication([])
    dialog = SettingsDialog(
        UserSettings(direct_reply_patched=True, allowed_auto_hop_bands=["40m", "20m"]),
        ap1_available=False,
    )

    assert list(dialog.auto_band_checkboxes) == ["160m", "80m", "40m", "30m", "20m", "17m", "15m", "12m", "10m", "6m"]
    assert dialog.auto_band_checkboxes["40m"].isChecked()
    assert dialog.band_mode.isEnabled()
    assert not dialog.adaptive_parity.isEnabled()
    assert dialog.settings().allowed_auto_hop_bands == ["40m", "20m"]


def test_radio_preferences_use_hamlib_and_preserve_learned_profiles(monkeypatch) -> None:
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(
        "wsjtx_autopilot.gui.main_window.list_supported_radios",
        lambda _path="": [(3073, "Icom", "IC-7300"), (1051, "Yaesu", "FTX-1")],
    )
    profiles = {"20m": {"tx_audio_attenuation": 118}}
    dialog = SettingsDialog(UserSettings(ftx1_band_profiles=profiles), ap1_available=True)

    assert not dialog.ftx1_cat2_port.isEnabled()
    assert dialog.hamlib_radio.currentData() == 1051
    dialog.hamlib_radio.setCurrentIndex(dialog.hamlib_radio.findData(3073))
    dialog.ftx1_cat2_enabled.setChecked(True)
    dialog.ftx1_cat2_port.setText("COM5")
    dialog.ftx1_cat2_baudrate.setValue(38_400)
    dialog.ftx1_alc_control.setChecked(True)
    dialog.ftx1_auto_apply_band_profiles.setChecked(True)
    saved = dialog.settings()

    assert saved.ftx1_cat2_enabled
    assert not saved.ftx1_cat2_confirmed_ftx1
    assert saved.ftx1_hamlib_enabled
    assert saved.hamlib_rig_model == 3073
    assert saved.ftx1_cat2_port == "COM5"
    assert saved.ftx1_auto_apply_band_profiles
    assert saved.ftx1_band_profiles == profiles


def test_profile_auto_apply_is_independent_from_alc_control() -> None:
    QApplication.instance() or QApplication([])
    dialog = SettingsDialog(UserSettings(), ap1_available=True)

    assert dialog.ftx1_alc_control.isChecked()
    assert not dialog.ftx1_auto_apply_band_profiles.isChecked()
    dialog.ftx1_alc_control.setChecked(False)
    assert not dialog.settings().ftx1_auto_apply_band_profiles

    dialog.ftx1_alc_control.setChecked(True)
    dialog.ftx1_auto_apply_band_profiles.setChecked(True)
    assert dialog.settings().ftx1_auto_apply_band_profiles

    dialog.ftx1_alc_control.setChecked(False)
    assert dialog.settings().ftx1_auto_apply_band_profiles


def test_manual_profile_table_is_hidden() -> None:
    QApplication.instance() or QApplication([])
    dialog = SettingsDialog(UserSettings(), ap1_available=True)
    assert not hasattr(dialog, "ftx1_profiles_table")


def test_propagation_remains_editable_without_antenna_controls() -> None:
    QApplication.instance() or QApplication([])
    dialog = SettingsDialog(UserSettings(), ap1_available=True)

    assert not hasattr(dialog, "ftx1_antenna_fields")
    assert not hasattr(dialog, "ftx1_antenna_switching")
    dialog.ftx1_propagation_filter.setChecked(False)
    saved = dialog.settings()

    assert not saved.propagation_band_filter_enabled


def test_worker_profile_persistence_and_main_window_model_refresh(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    profiles = {"20m": {"tx_audio_attenuation": 24}}
    backend = BackendWorker(UserSettings())
    emitted = []
    backend.ftx1_band_profiles_changed.connect(emitted.append)

    backend._persist_ftx1_band_profiles(profiles)

    assert SettingsStore().load().ftx1_band_profiles == profiles
    assert emitted == [profiles]

    application = QApplication.instance() or QApplication([])
    store = SettingsStore(tmp_path / "settings.json")
    store.save(UserSettings(udp_port=0))
    window = MainWindow(store)
    application.processEvents()
    try:
        window._update_ftx1_band_profiles(profiles)
        refreshed = SettingsDialog(window._settings, ap1_available=True)

        assert window._settings.ftx1_band_profiles == profiles
        assert store.load().ftx1_band_profiles == profiles
        assert refreshed.settings().ftx1_band_profiles == profiles
    finally:
        window.close()


def test_band_hop_requires_at_least_one_selected_band(monkeypatch) -> None:
    QApplication.instance() or QApplication([])
    dialog = SettingsDialog(UserSettings(), ap1_available=True)
    dialog.band_mode.setCurrentIndex(dialog.band_mode.findData("auto"))
    for checkbox in dialog.auto_band_checkboxes.values():
        checkbox.setChecked(False)
    messages = []
    monkeypatch.setattr(Prompt, "warning", lambda *args: messages.append(args))

    dialog.accept()

    assert messages
    assert "au moins une bande" in messages[0][2]
    assert dialog.stack.currentWidget() is dialog.pages["bands"]


def test_main_window_displays_adaptive_state_and_emits_reset(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    application = QApplication.instance() or QApplication([])
    store = SettingsStore(tmp_path / "settings.json")
    store.save(UserSettings(udp_port=0))
    # Keep the startup snapshot from racing the simulated AP1 state below.
    monkeypatch.setattr(BackendWorker, "start", lambda self: None)
    window = MainWindow(store)
    resets = []
    window.reset_adaptive_requested.connect(lambda: resets.append(True))
    application.processEvents()
    try:
        window._worker.adaptive_changed.emit(
            {
                "ap1_available": True,
                "wsjtx_revision": EXPECTED_REVISION,
                "state": "BAND_CHANGING",
                "current_tx_first": True,
                "requested_tx_period": False,
                "current_band": "20m",
                "next_band": "17m",
                "band_changing_to": "17m",
                "opportunities": {
                    "available": ["XQ3SK", "DL1ABC"],
                    "viable_count": 2,
                    "quiet_elapsed_seconds": 47,
                    "quiet_threshold_seconds": 180,
                    "quiet_remaining_seconds": 133,
                    "exhausted": False,
                },
            }
        )
        application.processEvents()
        assert window.ap1_status.text() == EXPECTED_VARIANT
        assert window.adaptive_status.text() == "20m → 17m"
        assert window.tx_period_status.text() == "Période TX  ·  2e (Auto)"
        assert window.band_status.text() == "20m"
        assert window.next_band_status.text() == "Bande suivante  ·  17m"
        assert window.opportunity_status.text() == (
            "Viables  2     ·     Sans nouvelle station  00:47 / 03:00     ·     Bascule  02:13"
        )
        window.language.choose("en")
        assert window.ap1_status.text() == EXPECTED_VARIANT
        assert window.next_band_status.text() == "Next band  ·  17m"
        assert window.adaptive_status.text() == "20m → 17m"
        window.language.choose("fr")
        next(button for button in window.findChildren(type(window.arm_button)) if button.text() == "Réinitialiser la stratégie").click()
        assert resets == [True]
    finally:
        window.close()
        application.processEvents()


def test_main_window_keeps_alerts_visible_with_radio_details_collapsed(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    monkeypatch.setattr(Prompt, "critical", lambda *args: None)
    application = QApplication.instance() or QApplication([])
    store = SettingsStore(tmp_path / "settings.json")
    store.save(UserSettings(udp_port=0, ftx1_cat2_enabled=True, ftx1_cat2_confirmed_ftx1=True))
    window = MainWindow(store)
    application.processEvents()
    try:
        window._show_adaptive(
            {
                "ap1_available": True,
                "state": "NORMAL",
                "current_tx_first": None,
                "requested_tx_period": None,
                "current_band": "20m",
                "next_band": None,
                "band_changing_to": None,
                "ftx1": {"connected": True, "current_usb_mod_gain": 35, "current_tx_audio_attenuation": 118, "saved_usb_mod_gain": 35, "saved_tx_audio_attenuation": 118},
            }
        )
        assert not window.ftx1_status.isHidden()
        normal = window._last_adaptive
        warning = {**normal, "ftx1": {**normal["ftx1"], "zero_watts": True}}
        window.language.choose("fr")
        window._show_adaptive(warning)
        assert "0 W mesuré sur toute la séquence" in window.radio_warning.text()
        window.language.choose("en")
        window._show_adaptive(warning)
        assert "0 W reported throughout" in window.radio_warning.text()
        window.language.choose("fr")
        window._show_adaptive(normal)
        assert window.radio_warning.isHidden()
        assert window.radio_details.isHidden()
        window.show_radio.click()
        assert not window.radio_details.isHidden()
        assert not window.profiles_button.isHidden()
        assert not hasattr(window, "reset_all_ftx1_band_profiles_button")
    finally:
        window.close()


def test_main_window_compact_layout_keeps_controls_and_working_status_readable(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    application = QApplication.instance() or QApplication([])
    store = SettingsStore(tmp_path / "settings.json")
    store.save(UserSettings(udp_port=0))
    window = MainWindow(store)
    application.processEvents()
    try:
        assert window.size() == QSize(1120, 700)
        window.resize(1100, 700)
        window.show()
        application.processEvents()

        assert window.minimumSize() == QSize(820, 540)
        assert [window.activity.horizontalHeaderItem(column).text() for column in range(window.activity.columnCount())] == ["UTC", "SNR", "DF", "MESSAGE"]
        assert [window.candidates.horizontalHeaderItem(column).text() for column in range(window.candidates.columnCount())] == ["CALL", "SNR", "DXCC", "CONT", "SCORE"]
        for label in (
            "Réinitialiser la stratégie",
            "Profils ALC",
        ):
            button = next(button for button in window.findChildren(type(window.arm_button)) if button.text() == label)
            assert button.minimumWidth() >= button.sizeHint().width()
        assert window.activity.width() > 0
        assert window.candidates.width() > 0

        window._show_qso("QSO_ACTIVE", "LZ1ZF", "Bulgaria / LZ / EU", "REPORT", 0, 10, 0, 2, "")
        assert window.working_status.text() == "QSO  ·  LZ1ZF Bulgarie"

        window._show_qso("QSO_ACTIVE", "IU4SQE", "Italy / I / EU / 742 km 128°", "REPORT", 0, 10, 0, 2, "")
        assert window.working_status.text() == "QSO  ·  IU4SQE Italie 742 km 128°"
        window._show_qso("QSO_ACTIVE", "ZZ9ZZ", "unknown / unknown / unknown", "REPORT", 0, 10, 0, 2, "")
        assert window.working_status.text() == "QSO  ·  ZZ9ZZ"
        window._show_qso("IDLE", "-", "-", "-", 0, 10, 0, 2, "")
        assert window.working_status.text() == "Aucun QSO en cours"
        window.showMaximized()
        application.processEvents()
        assert window.isMaximized()
    finally:
        window.close()
        application.processEvents()
        application.processEvents()


def test_dark_theme_has_no_tx_df_planner_controls(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    application = QApplication.instance() or QApplication([])
    store = SettingsStore(tmp_path / "settings.json")
    store.save(UserSettings(udp_port=0, direct_reply_patched=True))
    window = MainWindow(store)
    application.processEvents()
    try:
        style = window.styleSheet()
        assert "QRadioButton::indicator" not in style
        assert "Smart TX" not in style
    finally:
        window.close()
        application.processEvents()


def test_gui_displays_pending_direct_call_count(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    application = QApplication.instance() or QApplication([])
    store = SettingsStore(tmp_path / "settings.json")
    store.save(UserSettings(udp_port=0))
    window = MainWindow(store)
    application.processEvents()
    try:
        window._handle_engine_event(
            EngineEvent(EngineEventKind.PENDING_DIRECT_ADDED, "S51DD", "Waiting for current QSO to finish")
        )
        assert window.pending_direct_label.text() == "Appels directs en attente · 1  ·  Suivante S51DD"

        window._handle_engine_event(EngineEvent(EngineEventKind.PENDING_DIRECT_REMOVED, "S51DD", "selected"))
        assert window.pending_direct_label.text() == "Appels directs en attente · 0"
    finally:
        window.close()
        application.processEvents()


def _window_for_shutdown_test(tmp_path, monkeypatch) -> MainWindow:
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    store = SettingsStore(tmp_path / "settings.json")
    store.save(UserSettings(udp_port=0, worked_store_path=str(tmp_path / "worked.sqlite3")))
    return MainWindow(store)


def test_close_event_waits_for_backend_and_accepts(tmp_path, monkeypatch) -> None:
    application = QApplication.instance() or QApplication([])
    window = _window_for_shutdown_test(tmp_path, monkeypatch)
    application.processEvents()
    try:
        event = QCloseEvent()
        with patch.object(window._thread, "wait", return_value=True) as wait:
            window.closeEvent(event)
        wait.assert_called_once_with(8_000)
        assert event.isAccepted()
    finally:
        window.close()
        application.processEvents()


def test_close_event_keeps_window_open_when_backend_is_still_alive(tmp_path, monkeypatch) -> None:
    application = QApplication.instance() or QApplication([])
    window = _window_for_shutdown_test(tmp_path, monkeypatch)
    application.processEvents()
    try:
        event = QCloseEvent()
        with patch.object(window._thread, "wait", return_value=False):
            window.closeEvent(event)
        assert not event.isAccepted()
        assert "backend radio encore actif" in window.statusBar().currentMessage()
    finally:
        window.close()
        application.processEvents()


def test_swr_safety_disarm_shows_explicit_notification(monkeypatch) -> None:
    QApplication.instance() or QApplication([])
    window = QMainWindow()
    messages: list[tuple[object, ...]] = []
    monkeypatch.setattr(Prompt, "critical", lambda *args: messages.append(args))

    MainWindow._show_swr_safety_notification(window, "SWR SAFETY 2.50 - AutoPilot disarmed")

    assert len(messages) == 1
    assert messages[0][1] == "Protection SWR — AutoPilot désarmé"
    assert "arrêté l’émission" in messages[0][2]
    assert "SWR SAFETY 2.50" in messages[0][2]



def test_preferences_search_opens_groups_without_searching_private_values() -> None:
    app = QApplication.instance() or QApplication([])
    dialog = SettingsDialog(UserSettings(wavelog_api_token="sensitive-value"))
    dialog.show()
    try:
        for query, page_name, field in (
            ("SWR", "radio", dialog.ftx1_swr_limit),
            ("propagation", "bands", dialog.ftx1_propagation_filter),
            ("indicatifs speciaux", "reply", dialog.special_calls_api_key),
            ("wavelog", "journal", dialog.wavelog_api_token),
            ("adif", "journal", dialog.adif_path),
            ("udp", "station", dialog.udp_port),
        ):
            dialog.search.setText(query)
            app.processEvents()
            assert dialog.stack.currentWidget() is dialog.pages[page_name]
            assert field.isVisible()
        dialog.search.setText("sensitive-value")
        assert dialog.stack.currentWidget() is dialog.empty
        dialog.show_page("reply")
        assert not dialog.wavelog_api_token.isVisible()
        assert dialog.special_call_priority.isVisible()
    finally:
        dialog.close()


def test_band_modes_keep_independent_lists_and_hide_irrelevant_timers() -> None:
    app = QApplication.instance() or QApplication([])
    settings = UserSettings(
        allowed_auto_hop_bands=["20m", "80m", "40m"], forced_band_hop_bands=["40m", "15m"],
        forced_band_hop_interval_minutes=19.25, maximum_band_dwell_minutes=30.25,
        automatic_band_hopping_enabled=True, forced_band_hopping_enabled=True,
    )
    dialog = SettingsDialog(settings)
    dialog.show_page("bands")
    dialog.show()
    try:
        assert dialog.band_mode.currentData() == "both"
        for mode, auto, timed in (("manual", False, False), ("timed", False, True),
                                  ("auto", True, False), ("both", True, True)):
            dialog.band_mode.setCurrentIndex(dialog.band_mode.findData(mode))
            app.processEvents()
            result = dialog.settings()
            assert result.automatic_band_hopping_enabled is auto
            assert result.forced_band_hopping_enabled is timed
            assert dialog.band_dwell.isVisible() is auto
            assert dialog.maximum_band_dwell.isVisible() is (auto and not timed)
            assert dialog.forced_band_bands.isVisible() is timed
            assert result.allowed_auto_hop_bands == ["20m", "80m", "40m"]
            assert result.forced_band_hop_bands == ["40m", "15m"]
        assert dialog.settings() == settings
    finally:
        dialog.close()


def test_unrelated_edit_preserves_hidden_settings_and_learned_profiles() -> None:
    from dataclasses import replace
    QApplication.instance() or QApplication([])
    previous = UserSettings(
        direct_reply_patched=True, ftx1_hamlib_enabled=False, ftx1_cat2_confirmed_ftx1=True,
        ftx1_meter_poll_seconds=0.37, ftx1_swr_limit=2.15, stalled_qso_cooldown_seconds=132.8,
        ftx1_band_profiles={"20m": {"tx_audio_attenuation": 25}}, pskreporter_mqtt_enabled=True,
        allowed_auto_hop_bands=["20m", "40m", "60m"], max_final_retries=13,
    )
    dialog = SettingsDialog(previous)
    assert dialog.settings() == previous
    dialog.callsign.setText("F4ABC")
    assert dialog.settings() == replace(previous, local_callsign="F4ABC")


def test_preview_never_starts_the_station_or_writes_settings(tmp_path, monkeypatch) -> None:
    from wsjtx_autopilot.gui import app

    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    monkeypatch.setattr(app.sys, "argv", ["autopilot", "--preview-settings"])
    with patch.object(app, "MainWindow") as window, patch.object(SettingsStore, "save") as save:
        def inspect(dialog):
            assert dialog.stack.currentWidget() is dialog.pages["bands"]
            assert dialog.buttons.standardButtons() == QDialogButtonBox.StandardButton.Cancel
            assert not dialog.export_button.isEnabled()
            dialog.callsign.setText("TEST")
            dialog.reject()
        monkeypatch.setattr(SettingsDialog, "exec", inspect)
        assert app.run_gui() == 0
        window.assert_not_called()
        save.assert_not_called()
    assert QApplication.applicationName() == "FT8 AutoPilot"
    assert QApplication.organizationName() == "FT8 AutoPilot"
    assert not (tmp_path / "Roaming" / "FT8-AutoPilot" / "settings.json").exists()
    assert not (tmp_path / "Roaming" / "WSJTX-AutoPilot" / "settings.json").exists()


def test_enter_in_preferences_search_never_saves_or_closes() -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    app = QApplication.instance() or QApplication([])
    dialog = SettingsDialog(UserSettings())
    applied = []
    dialog.settings_applied.connect(applied.append)
    dialog.show()
    try:
        app.processEvents()
        dialog.search.setFocus()
        QTest.keyClicks(dialog.search, "LoTW")
        QTest.keyClick(dialog.search, Qt.Key.Key_Return)
        assert dialog.stack.currentWidget() is dialog.pages["reply"]
        assert dialog.isVisible()
        assert not applied
        dialog.search.setFocus()
        QTest.keyClick(dialog.search, Qt.Key.Key_Escape)
        assert not dialog.search.text()
        assert dialog.isVisible()
    finally:
        dialog.close()


def test_arm_button_ignores_keyboard_after_confirmation_and_disarms_on_one_click(monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    app = QApplication.instance() or QApplication([])
    window = MainWindow(preview=True)
    button = window.arm_button
    button.setEnabled(True)
    window.show()
    app.processEvents()
    requests = []
    window.arm_requested.connect(lambda: window._show_armed(True))
    window.disarm_requested.connect(requests.append)
    monkeypatch.setattr(Prompt, "warning", lambda *args: QMessageBox.StandardButton.Yes)
    try:
        assert button.focusPolicy() == Qt.FocusPolicy.NoFocus
        for key in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Select):
            QTest.keyClick(button, key)
        assert not window._armed
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        assert window._armed and not button.hasFocus()
        button.setFocus()
        for key in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Select):
            QTest.keyClick(button, key)
        assert not requests
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        assert requests == ["user_request"]
    finally:
        window.close()
        app.processEvents()


def test_ftx1_tuner_choice_roundtrips_only_for_ftx1(tmp_path, monkeypatch):
    from wsjtx_autopilot.config import SettingsStore

    QApplication.instance() or QApplication([])
    monkeypatch.setattr("wsjtx_autopilot.gui.main_window.list_supported_radios",
                        lambda *_: [(1051, "Yaesu", "FTX-1"), (3073, "Icom", "IC-7300")])
    dialog = SettingsDialog(UserSettings(ftx1_cat2_enabled=True, ftx1_swr_protection_enabled=True))
    try:
        choice = dialog.ftx1_tuner_path
        assert choice.isEnabled() and choice.currentData() == "auto"
        choice.setCurrentIndex(choice.findData("00"))
        dialog.language.choose("en")
        assert choice.currentText() == "Internal (Optima)" and choice.currentData() == "00"
        dialog.language.choose("fr")
        assert choice.currentText() == "Interne (Optima)" and choice.currentData() == "00"
        store = SettingsStore(tmp_path / "settings.json")
        store.save(dialog.settings())
        assert store.load().to_app_config(tmp_path / "worked.db").ftx1_tuner_path == "00"
        dialog.hamlib_radio.setCurrentIndex(dialog.hamlib_radio.findData(3073))
        assert not choice.isEnabled()
        assert dialog.settings().to_app_config(tmp_path / "worked.db").ftx1_tuner_path == "auto"
    finally:
        dialog.close()


def test_start_band_is_explicit_and_never_tunes_on_selection(monkeypatch):
    application = QApplication.instance() or QApplication([])
    window = MainWindow(preview=True)
    requests = []
    prompts = []
    window.arm_requested.connect(lambda band, *_: requests.append(band))
    try:
        assert window.start_band.currentData() == ""
        window.start_band.setCurrentIndex(window.start_band.findData("20m"))
        assert not requests
        monkeypatch.setattr(Prompt, "warning", lambda *args: prompts.append(args[2]) or QMessageBox.StandardButton.Cancel)
        window._toggle_arm()
        assert "20m" in prompts[0] and not requests
        monkeypatch.setattr(Prompt, "warning", lambda *args: QMessageBox.StandardButton.Yes)
        window._toggle_arm()
        assert requests == ["20m"]
        window._show_armed(True)
        assert not window.start_band.isEnabled()
        window._show_armed(False)
        assert window.start_band.isEnabled() and window.start_band.currentData() == "20m"
    finally:
        window.close()
        application.processEvents()


def test_initial_band_reaches_worker_and_about_switches_language(monkeypatch):
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices

    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", opened.append)
    application = QApplication.instance() or QApplication([])
    window = MainWindow(preview=True)
    backend = BackendWorker(UserSettings())
    backend._listener = object()
    backend._connected = True
    backend._runtime = AutopilotRuntime(AppConfig(), control=WsjtxUdpControl(backend._listener, 15, armed=False))
    requests = []
    monkeypatch.setattr(backend._runtime, "arm_control", lambda band: requests.append(band) or True)
    window.arm_requested.connect(backend.arm_for_tab)
    try:
        window.arm_requested.emit("40m", "off", False)
        assert requests == ["40m"]
        window.about_button.click()
        application.processEvents()
        dialog = window._about_dialog
        assert "Fork non officiel" in dialog.browser.toPlainText()
        assert not dialog.browser.openLinks()
        folder = QUrl.fromLocalFile("C:/Program Files/AutoPilot/_internal/licenses")
        dialog.browser.anchorClicked.emit(folder)
        assert opened == [folder]
        window.language.choose("en")
        assert "Unofficial fork" in dialog.browser.toPlainText()
        assert "WSJTX-AutoPilot-AP1-v1.0-source.zip" in dialog.browser.toHtml()
        assert window.start_band.itemText(0) == "Current"
        dialog.close()
    finally:
        window.close()
        application.processEvents()
