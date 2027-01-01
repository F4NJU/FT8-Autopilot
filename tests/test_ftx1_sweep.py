"""Replay FTX-1 telemetry with the CAT and WSJT-X transports stubbed."""

from datetime import timedelta

import pytest
from test_ftx1 import ENDPOINT, NOW, _optima_replay

# 20 m, 2026-12-28. Elapsed milliseconds at the end of each meter read.
# Replaying by time rather than popping a queue exposes skipped observations.
_RF_TIMES = (
    444, 693, 943, 1194, 1446, 1696, 1948, 2196, 2508, 2694, 2944, 3192, 3442,
    3692, 3942, 4191, 4440, 4691, 4940, 5189, 5440, 5689, 5953, 6201, 6453,
)
_POWER = {693: 11.24, 1194: 10.52, 1446: 10.16, 1948: 11.24, 2944: 11.24, 6201: 11.24}
_SWR = {1948: 2.45098, 6201: 1.0, 6453: 1.0}
_CAPTURE = [(ms, 3, _POWER.get(ms, 10.88), _SWR.get(ms, 5.0)) for ms in _RF_TIMES]
_RX = [(ms, 1, 0.0, 1.0) for ms in (6703, 6952, 7201, 7513)]


def replay(monkeypatch, rows, *, latency_ms=None, exclude_origin=False):
    clock = 0.0
    monkeypatch.setattr("wsjtx_autopilot.runtime_support.swr.monotonic", lambda: clock)
    runtime, commands = _optima_replay(monkeypatch, ["AC101;"], path="auto")
    runtime._swr_excluded_bands.add("30m")
    cat = runtime.ftx1_band_drive.cat
    polls = []

    def read_state():
        if commands[-1].endswith("AC100;"):
            return 0
        polls.append(ms)
        return state

    def read_swr():
        nonlocal clock
        clock += (latency_ms or {}).get(ms, 0) / 1000
        return swr

    monkeypatch.setattr(cat, "read_tuner_state", read_state)
    monkeypatch.setattr(cat, "read_power", lambda: power)
    monkeypatch.setattr(cat, "read_swr", read_swr)
    for ms, state, power, swr in rows:
        index = len(commands)
        runtime.handle(None, NOW + timedelta(seconds=1, milliseconds=ms), ENDPOINT)
        if state == 3 or power:
            assert "t" not in commands[index:]
        if runtime._swr_recovery is None:
            break

    assert runtime._swr_recovery is None
    assert runtime._pending_dial_frequency is None
    assert runtime._swr_excluded_bands == ({"20m", "30m"} if exclude_origin else {"30m"})
    assert [cmd for cmd in commands if cmd.startswith("\\send_raw 0")] == ["\\send_raw 0 AC103;"]
    return runtime, polls


def test_measured_sweep_keeps_both_final_readings(monkeypatch):
    runtime, polls = replay(monkeypatch, _CAPTURE + _RX)
    # 2694 ms is only 186 ms from the preceding read. The two terminal
    # readings, including the one following a 248 ms interval, must survive.
    assert 2694 not in polls
    assert polls[-7:] == [5953, 6201, 6453, 6703, 6952, 7201, 7513]
    assert runtime.control.armed and runtime._band_resume_at
    assert "1.00 → 1.00" in runtime.last_qso_notice


@pytest.mark.parametrize("ratio", [5.0, 1.0])
def test_short_carrier_with_no_destination_never_uses_idle_swr(monkeypatch, caplog, ratio):
    # Replay the short 10 m timing on a station restricted to 20 m.
    from wsjtx_autopilot.gui.language import Language

    rows = [(430, 3, 6.5, ratio), (670, 3, 0.0, 1.0)]
    rows.extend((ms, 1, 0.0, 1.0) for ms in (940, 1180, 1430, 1680, 1930, 2180))
    with caplog.at_level("INFO", logger="wsjtx_autopilot.runtime_support.swr"):
        runtime, polls = replay(monkeypatch, rows, exclude_origin=ratio >= 2.0)
    assert polls == [row[0] for row in rows]
    assert "since_command_ms=" in caplog.text
    assert not runtime.control.armed and not runtime._band_resume_at
    assert runtime._hamlib_swr_fault_latched
    if ratio >= 2.0:
        assert "aucune bande autorisée" in runtime.last_qso_notice
        assert any("exclusion préventive" in event for event in runtime.antenna_safety_events)
        return
    language = Language()
    assert "1 sur 2 sous porteuse" in language.message(runtime.last_qso_notice)
    language.choose("en")
    assert "1 of 2 required SWR readings" in language.message(runtime.last_qso_notice)


@pytest.mark.parametrize("missing", [{6201}, {6453}, {6201, 6453}])
def test_missing_terminal_samples_never_exclude_or_resume(monkeypatch, missing):
    runtime, _ = replay(monkeypatch, [r for r in _CAPTURE if r[0] not in missing] + _RX)
    assert not runtime.control.armed and not runtime._band_resume_at
    assert runtime._hamlib_swr_fault_latched and "bande conservée" in runtime.last_qso_notice


@pytest.mark.parametrize("ratio", [1.2, 5.0])
@pytest.mark.parametrize("first,second", [(5700, 5900), (5800, 6453)])
def test_stale_pair_or_stale_last_rf_read_never_decides(monkeypatch, first, second, ratio):
    rows = [(first, 3, 10.5, ratio), (second, 3, 10.5, ratio)]
    runtime, _ = replay(monkeypatch, rows + _RX)
    assert not runtime.control.armed and not runtime._band_resume_at
    assert "insuffisantes" in runtime.last_qso_notice


def test_serial_poll_floor_and_delayed_ready(monkeypatch):
    rows = [(6150, 3, 10.0, 1.4), (6349, 3, 10.0, 5.0), (6350, 3, 10.0, 1.3),
            (6600, 3, 0.0, 1.0), (6900, 3, 0.0, 1.0), (7200, 1, 0.0, 1.0),
            (7450, 1, 0.0, 1.0), (7700, 1, 0.0, 1.0)]
    runtime, polls = replay(monkeypatch, rows)
    assert polls == [6150, 6350, 6600, 6900, 7200, 7450, 7700]
    assert runtime.control.armed and "1.40 → 1.30" in runtime.last_qso_notice


@pytest.mark.parametrize("delay", [0, 199, 200, 201])
def test_first_idle_read_includes_cat_latency(monkeypatch, delay):
    rows = [(6250, 3, 10.5, 1.4), (6503, 3, 10.5, 1.3)]
    runtime, _ = replay(monkeypatch, rows + _RX, latency_ms={6703: delay})
    assert runtime.control.armed == (delay <= 200)
    assert bool(runtime._band_resume_at) == (delay <= 200)


def test_no_stale_success_when_meter_calls_span_most_of_a_second(monkeypatch):
    rows = [(5600, 3, 10.5, 1.4), (6453, 3, 10.5, 1.3)]
    runtime, _ = replay(monkeypatch, rows + _RX, latency_ms={5600: 700})
    assert not runtime.control.armed and "insuffisantes" in runtime.last_qso_notice


@pytest.mark.parametrize("ratio", [1.0, 2.0, 5.0])
def test_slow_cadence_cannot_confirm_or_exclude(monkeypatch, ratio):
    rows = [(ms, 3, 10.5, ratio) for ms in (4903, 5503, 6103)]
    runtime, _ = replay(monkeypatch, rows + _RX)
    assert not runtime.control.armed and runtime._hamlib_swr_fault_latched
    assert "insuffisantes" in runtime.last_qso_notice
