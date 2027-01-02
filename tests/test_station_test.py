from datetime import datetime, timezone
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from wsjtx_autopilot import station_test as st
from wsjtx_autopilot.config import UserSettings

NOW = datetime(2026, 12, 29, 16, 0, tzinfo=timezone.utc)
PLAN = st.Plan("20m", 65, 360, True)


def settings(**overrides):
    args = dict(forced_band_hopping_enabled=True, forced_band_hop_bands=["20m", "15m"],
                allowed_auto_hop_bands=["20m"], automatic_band_hopping_enabled=True, cq_mode="cq",
                ftx1_band_profiles={"20m": {"tx_audio_attenuation": 62}}, ftx1_cat2_enabled=True,
                ftx1_hamlib_enabled=True, ftx1_alc_control_enabled=True, ftx1_auto_apply_band_profiles=True,
                ftx1_swr_protection_enabled=True, local_callsign="TEST", atu100_tune_on_band_change=True)
    return UserSettings(**(args | overrides))


def worker():
    cat = Mock(is_ftx1=True)
    cat.read_ptt.return_value = False
    cat.read_frequency.return_value = PLAN.dial
    cat.read_requested_power_watts.return_value = 65
    cat.read_configured_power.return_value = 65
    cat.swr_protection_capability.return_value = "numeric"
    status = NS(mode="FT8", instance_id="ap1", dial_frequency=PLAN.dial, transmitting=False, tx_enabled=False)
    rt = NS(status=status, control=Mock(armed=False, manual_allowed=True), ftx1_band_drive=NS(cat=cat),
            _hamlib_swr_fault_latched=False, _swr_excluded_bands=set(), ptt_unconfirmed=False, _wsjtx_watchdog_active={},
            _swr_recovery=None, antenna_safety_level="ok", _display_revision=lambda now: st.EXPECTED_REVISION,
            _band_transition_pending=lambda: False, _qso_in_progress=lambda: False, _read_stop_ptt=cat.read_ptt,
            last_hamlib_requested_power_watts=65, last_hamlib_swr=1, config=settings(),
            _hamlib_drive_samples=[(48, 0.21)], stop_after_qso=False, stop_wait_instance="",
            operator_stop=Mock(), fail_safe_disarm=Mock())
    rt.operator_stop.side_effect = lambda *a: setattr(rt.control, "armed", False)
    return NS(_runtime=rt, _connected=True, _check_link=lambda: True, mobile=Mock(),
              arm=Mock(side_effect=lambda: setattr(rt.control, "armed", True)))


@pytest.mark.parametrize("value,ok", [(64.999, True), (65.0, True), (64.998, False), (65.001, False), (None, False)])
def test_hamlib_milliwatt_truncation(value, ok):
    assert st.matches_setting(value, 65) is ok


def test_supply_trace_is_opt_in_and_checked_before_arming():
    w = worker()
    cat = w._runtime.ftx1_band_drive.cat
    st.verify_station(w, PLAN, target=True)
    cat.read_supply_meter.assert_not_called()
    cat.read_supply_meter.side_effect = [209, None]
    with pytest.raises(st.Refused, match="supply meter"):
        st.run_session(st.Plan("20m", 65, 360, True, True), w, Mock(), None)
    w.arm.assert_not_called()


def test_trace_after_guard_once_per_sample_and_reset_in_rx():
    w = worker()
    rt = w._runtime
    rt.control.armed = rt.status.transmitting = True
    rt.status.tx_df = 404
    rt.current_tx_audio_attenuation = 62
    probe = rt.ftx1_band_drive.cat.read_supply_meter
    probe.side_effect = [202, 97, 203, None]
    guard = st.Guard(st.Plan("20m", 65, 360, True, True), None, "ap1")
    guard.check(rt, NOW, 1)
    guard.check(rt, NOW, 1.1)
    rt._hamlib_drive_samples.append((44, .23))
    guard.check(rt, NOW, 1.5)
    rt.status.transmitting = False
    guard.check(rt, NOW, 2)
    rt.status.transmitting = True
    rt._hamlib_drive_samples = [(42, .22)]
    guard.check(rt, NOW, 30)
    rt._hamlib_drive_samples.append((66, .22))
    with pytest.raises(st.Refused, match="power or SWR"):
        guard.check(rt, NOW, 30.5)
    assert [c.kwargs["voltage"] for c in probe.call_args_list] == [True, False, True]
    rt._hamlib_drive_samples[-1] = (42, .22)
    with pytest.raises(st.Refused, match="supply meter"):
        guard.check(rt, NOW, 30.6)


def test_temporary_limits():
    saved = settings()
    temp = PLAN.settings(saved, NOW)
    assert temp.cq_mode == "off" and not temp.atu100_tune_on_band_change
    assert not temp.automatic_band_hopping_enabled and not temp.forced_band_hopping_enabled
    assert temp.ftx1_swr_trip_samples == 1
    assert saved.cq_mode == "cq" and saved.forced_band_hopping_enabled and saved.atu100_tune_on_band_change


@pytest.mark.parametrize("changes", [
    {"allowed_auto_hop_bands": ["15m"]}, {"forced_band_hop_bands": ["15m"]},
    {"rotation_windows": {"20m": "08:00-10:00"}}, {"bind_address": "0.0.0.0"},
    {"ftx1_cat2_enabled": False}, {"ftx1_hamlib_enabled": False}, {"ftx1_alc_control_enabled": False},
    {"ftx1_swr_protection_enabled": False}, {"ftx1_band_profiles": {}},
])
def test_preconditions(changes):
    with pytest.raises(st.Refused):
        PLAN.settings(settings(**changes), NOW)


@pytest.mark.parametrize("watts,seconds", [(66, 360), (65, 601), (0, 360), (65, 0)])
def test_bad_limits(watts, seconds):
    with pytest.raises(st.Refused):
        st.Plan("20m", watts, seconds).settings(settings(), NOW)


def test_rx_default_never_arms_or_changes_band():
    w = worker()
    check = st.Plan("20m", 65, 360)
    st.run_session(check, w, Mock(), None)
    with pytest.raises(st.Refused):
        st.run_session(st.Plan("15m", 65, 360), w, Mock(), None)
    w.arm.assert_not_called()
    w.mobile.start.assert_not_called()
    w._runtime.operator_stop.assert_not_called()


def test_station_bench_requires_current_ap1_before_radio_checks():
    w = worker()
    w._runtime._display_revision = lambda now: "260818-AP1-CQ1-R1"
    with pytest.raises(st.Refused, match="AP1"):
        st.run_session(PLAN, w, Mock(), None)
    w._runtime.ftx1_band_drive.cat.read_ptt.assert_not_called()
    w.mobile.start.assert_not_called()
    w.arm.assert_not_called()


@pytest.mark.parametrize("reading,bad", [("read_frequency", 21074000), ("read_ptt", None),
                                         ("read_ptt", True), ("read_requested_power_watts", 66),
                                         ("read_configured_power", 80), ("swr_protection_capability", "unknown")])
def test_no_arm_on_bad_reading(reading, bad):
    w = worker()
    getattr(w._runtime.ftx1_band_drive.cat, reading).return_value = bad
    with pytest.raises(st.Refused):
        st.run_session(PLAN, w, Mock(), None)
    w.arm.assert_not_called()


@pytest.mark.parametrize("power,alc,swr", [(66, .2, 1), (50, .31, 1), (50, .23, 2), (50, None, 1),
                                            (None, .23, 1), (50, .23, float("nan"))])
def test_abnormal_samples_always_stop(power, alc, swr):
    w = worker()
    rt = w._runtime

    def pump(stopping=False):
        if rt.control.armed:
            rt.status.transmitting = True
            rt._hamlib_drive_samples = [(power, alc)]
            rt.last_hamlib_swr = swr
        elif stopping:
            rt.status.transmitting = False

    with pytest.raises(st.Refused):
        st.run_session(PLAN, w, pump, None)
    assert not rt.control.armed
    rt.operator_stop.assert_called_once()
    w.arm.assert_called_once()


def test_stuck_tx_and_dial_drift():
    rt = worker()._runtime
    rt.control.armed = rt.status.transmitting = True
    guard = st.Guard(PLAN, None, "ap1")
    guard.check(rt, NOW, 1)
    guard.check(rt, NOW, 14)
    with pytest.raises(st.Refused, match="period"):
        guard.check(rt, NOW, 16)
    rt.status.dial_frequency += 1000
    with pytest.raises(st.Refused, match="frequency"):
        guard.check(rt, NOW, 16)


@pytest.mark.parametrize("samples", [[], [(0, 0)]])
def test_missing_rf_and_window_expiry(samples):
    rt = worker()._runtime
    rt.control.armed = rt.status.transmitting = True
    rt._hamlib_drive_samples = samples
    guard = st.Guard(PLAN, "16:00-17:00", "ap1")
    guard.check(rt, NOW, 1)
    with pytest.raises(st.Refused, match="timeout"):
        guard.check(rt, NOW, 4)
    with pytest.raises(st.Refused, match="schedule"):
        guard.check(rt, NOW.replace(hour=17), 5)


def test_no_arm_after_interruption_in_preflight():
    w = worker()
    with pytest.raises(st.Refused, match="operator stop"):
        st.run_session(PLAN, w, Mock(side_effect=st.Refused("operator stop")), None)
    w.arm.assert_not_called()


def test_grace_period_stops_new_calls(monkeypatch):
    w = worker()
    rt = w._runtime
    rt.request_stop_after_qso = Mock(side_effect=lambda: setattr(rt, "stop_after_qso", True))
    clock = [0]
    monkeypatch.setattr(st, "time", NS(monotonic=lambda: clock[0]))

    def pump(stopping=False):
        if rt.control.armed:
            clock[0] += 15
        assert clock[0] <= 360

    st.run_session(PLAN, w, pump, None)
    rt.request_stop_after_qso.assert_called_once()
    assert clock[0] == 360
    assert not rt.control.armed
    rt.operator_stop.assert_called_once()


@pytest.mark.parametrize("reason,watchdog,immediate", [
    ("after_qso", False, False), ("after_qso", False, True),
    ("swr_trip", False, False), ("after_qso", True, False),
])
def test_planned_disarm_still_verifies_rx(monkeypatch, reason, watchdog, immediate):
    w = worker()
    rt = w._runtime
    clock = [0]
    monkeypatch.setattr(st, "time", NS(monotonic=lambda: clock[0]))

    def finish():
        rt.stop_after_qso = False
        rt.control.armed = False
        rt.control.last_disarm_reason = reason
        rt._wsjtx_watchdog_active["ap1"] = watchdog

    def pump(stopping=False):
        if rt.stop_after_qso:
            finish()
        clock[0] += 1

    rt.request_stop_after_qso = finish if immediate else lambda: setattr(rt, "stop_after_qso", True)
    if reason == "after_qso" and not watchdog:
        st.run_session(PLAN, w, pump, None)
    else:
        with pytest.raises(st.Refused, match="watchdog|disarmed"):
            st.run_session(PLAN, w, pump, None)
    rt.operator_stop.assert_called_once()
    rt._read_stop_ptt.assert_called()
    assert not rt.control.armed


def test_unconfirmed_stop_is_an_error(monkeypatch):
    w = worker()
    w._runtime.stop_wait_instance = "ap1"
    monkeypatch.setattr(st, "time", NS(monotonic=iter([0, 6]).__next__))
    with pytest.raises(st.Refused, match="NOT CONFIRMED"):
        st.stop_and_verify(w, Mock())
    w._runtime.fail_safe_disarm.assert_called_once()


@pytest.mark.parametrize("legacy", [True, False])
def test_stop_command_respects_existing_profile_and_never_arms(tmp_path, monkeypatch, legacy):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    if legacy:
        (tmp_path / "WSJTX-AutoPilot").mkdir()
    paths = st.AppPaths.from_environment()
    monkeypatch.setattr("sys.argv", ["station_test", "--stop"])
    monkeypatch.setattr(st, "run", Mock(side_effect=AssertionError))
    st.main()
    stop = paths.data_dir / "DISARM_AUTOPILOT"
    assert stop.is_file()
    stop.write_text("operator")
    st.main()
    assert stop.read_text() == "operator"
    assert tmp_path / "FT8-AutoPilot" / "DISARM_AUTOPILOT" in st.stop_files(paths)
    assert len(st.stop_files(paths)) == (2 if legacy else 1)


def test_background_watchdog_ends_session_even_when_already_receiving():
    w = worker()
    rt = w._runtime

    def pump(stopping=False):
        if rt.control.armed:
            rt._wsjtx_watchdog_active["ap1"] = True

    with pytest.raises(st.Refused, match="watchdog"):
        st.run_session(PLAN, w, pump, None)
    rt.operator_stop.assert_called_once()
    assert not rt.control.armed
    with pytest.raises(st.Refused):
        st.run_session(PLAN, w, pump, None)
    w.arm.assert_called_once()
