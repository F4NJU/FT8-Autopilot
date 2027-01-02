"""Named preferences use a read-only worker check, including when WSJT-X is offline."""

from unittest.mock import Mock

import pytest

from wsjtx_autopilot.config import AppConfig, AppPaths, UserSettings
from wsjtx_autopilot.control.wsjtx_udp import WsjtxUdpControl
from wsjtx_autopilot.engine.state import QsoState
from wsjtx_autopilot.gui.worker import BackendWorker
from wsjtx_autopilot.runtime import AutopilotRuntime, WsjtxStatus


@pytest.fixture
def worker(monkeypatch):
    monkeypatch.setattr(AppPaths, "from_environment", Mock())
    backend = BackendWorker(UserSettings())
    transport = Mock()
    control = WsjtxUdpControl(transport, 15, armed=False)
    rt = AutopilotRuntime(AppConfig(), control=control)
    rt.status = WsjtxStatus(instance_id="AP1", dial_frequency=14_074_000, mode="FT8")
    rt.ftx1_band_drive = Mock()
    backend._runtime = rt
    backend._connected = True
    yield backend
    assert not transport.mock_calls
    assert not rt.ftx1_band_drive.mock_calls


def ready(worker):
    answers = []
    worker.profile_ready.connect(answers.append)
    worker.check_profile_ready()
    worker.profile_ready.disconnect(answers.append)
    answer, = answers
    return answer


def test_profile_ready_offline_or_after_confirmed_rx(worker):
    rx = worker._runtime.status
    worker._runtime.status = WsjtxStatus()
    worker._connected = False
    worker._recovering = True
    assert ready(worker)
    worker._connected = True
    assert not ready(worker)
    worker._recovering = False
    assert not ready(worker)
    worker._runtime.status = rx
    # A previous successful tune can leave a warning, with no remaining exclusion.
    worker._runtime.antenna_safety_level = "warning"
    assert ready(worker)


def test_profile_ready_with_no_backend_only_when_fully_offline(worker):
    worker._runtime = None
    assert not ready(worker)
    worker._connected = False
    assert ready(worker)
    worker.mobile.active = "qsy"
    assert not ready(worker)


@pytest.mark.parametrize("reason", [
    "armed", "profile_pending", "stop_requested", "tx_enabled", "transmitting", "qso", "final", "cq",
    "mobile", "lease", "recovering",
])
def test_profile_switch_refused_during_operation(worker, reason):
    rt = worker._runtime
    if reason == "armed":
        rt.control.arm()
    elif reason in ("profile_pending", "stop_requested"):
        setattr(rt.control, reason, True)
    elif reason in ("tx_enabled", "transmitting"):
        setattr(rt.status, reason, True)
    elif reason == "qso":
        rt.engine.state.session.state = QsoState.QSO_ACTIVE
    elif reason == "final":
        rt.finalization = Mock(active=True)
    elif reason == "cq":
        rt.cq.pending_slot = 123
    elif reason == "mobile":
        worker.mobile.active = "probe"
    elif reason == "lease":
        worker._phone_lease = Mock()
    else:
        worker._recovering = True
    assert not ready(worker)
    assert rt.control.armed == (reason == "armed")


@pytest.mark.parametrize("field,value", [
    ("_swr_excluded_bands", {"10m"}), ("_hamlib_swr_fault_latched", True), ("antenna_safety_level", "fault"),
    ("_swr_recovery", object()), ("manual_swr_active", True), ("_hamlib_tx_active", True),
    ("ptt_unconfirmed", True), ("stop_wait_instance", "AP1"), ("_pending_watchdog_halt", object()),
    ("_watchdog_resume_at", object()), ("_watchdog_halt_failed", True), ("stop_after_qso", True),
    ("_pending_atu100_tune", object()), ("_pending_dial_frequency", object()),
    ("_pending_ftx1_profile_apply", object()), ("_pending_ftx1_band_change", object()),
    ("_blocked_band_drive_change", object()), ("pending_tx_audio_attenuation", 0),
    ("_pending_profile_save", object()), ("_pending_alc_profile_band", "20m"),
    ("_drive_trial", object()), ("_learning_skip_deadline", object()),
])
def test_disconnection_never_bypasses_a_busy_or_protected_state(worker, field, value):
    worker._connected = False
    rt = worker._runtime
    rt.status = WsjtxStatus()
    setattr(rt, field, value)
    assert not ready(worker)
    assert getattr(rt, field) == value
    assert not rt.control.armed
