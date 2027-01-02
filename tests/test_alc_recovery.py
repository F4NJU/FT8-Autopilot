"""FTX-1 protective cuts. All radio, metering and UDP traffic is simulated."""

from datetime import timedelta

import pytest
from test_ftx1 import ENDPOINT, NOW, _drive_station, heartbeat, status

from wsjtx_autopilot.wsjtx.models import PacketHeader, TxAudioAttenuationStatePacket


class Station:
    def __init__(self, band="20m"):
        self.app, self.cat, self.transport = _drive_station()
        self.drive = self.app.ftx1_band_drive
        self.band = band
        self.cat.frequency, self.reference = {"15m": (21074000, 56), "20m": (14074000, 38)}[band]
        self.cat.read_ptt = lambda: True
        self.cat.rf_power_fraction = 0.65
        self.drive.update_profile_attenuation(band, self.reference, validated=True)
        self.app.current_tx_audio_attenuation = self.reference
        self.now = NOW

    @property
    def saved(self):
        return self.drive.profiles[self.band]

    def tx(self, watts=55.52, alc=0.266, *, readings=None):
        rows = readings or [(watts, alc, self.cat.swr)] * 12
        self.app.handle(heartbeat(), self.now, ENDPOINT)
        self.app.handle(status(self.cat.frequency, transmitting=True), self.now, ENDPOINT)
        for i, (self.cat.power, self.cat.alc, self.cat.swr) in enumerate(rows):
            self.app.handle(None, self.now + timedelta(seconds=1.6 + i * 0.5), ENDPOINT)
        self.end = self.now + timedelta(seconds=2 + len(rows) * 0.5)
        self.app.handle(status(self.cat.frequency), self.end, ENDPOINT)
        self.now += timedelta(seconds=30)
        return self.app.pending_tx_audio_attenuation

    def ack(self, value, *, endpoint=ENDPOINT, delay=0.1):
        pkt = TxAudioAttenuationStatePacket(PacketHeader(3, 23, "WSJT-X"), value)
        self.app.handle(pkt, self.end + timedelta(seconds=delay), endpoint)

    def cut(self):
        expected = self.reference + 12
        assert self.tx(56.28, 1.0) == expected
        self.ack(expected)
        assert self.app.current_tx_audio_attenuation == expected
        assert self.saved.validated_attenuation == self.reference
        assert self.app.adaptive_snapshot()["ftx1"]["relearning"] == 0


def test_relearn_20m_after_decaying_onset_and_multiple_cuts():
    station = Station()
    changes = []
    station.drive._changed = changes.append
    station.cut()
    for alc, att in ((0.5, 53), (0.477, 54)):
        assert station.tx(56.28, alc) == att
        station.ack(att)
    initial = len(station.transport.sent)
    for count, peaks in enumerate(((0.453, 0.359, 0.328), (0.422, 0.359), (0.375, 0.328)), 1):
        rows = [(56.28, a, 1.0) for a in peaks] + [(55.52, 0.266, 1.0)] * 14 + [(54.76, 0.25, 1.0)] * 5
        assert station.tx(readings=rows) is None
        assert station.app.last_tx_diagnosis.warning
        if count < 3:
            assert station.app.adaptive_snapshot()["ftx1"]["relearning"] == count
            assert station.saved.validated_attenuation == 38 and not changes
    assert len(station.transport.sent) == initial
    assert station.saved.validated_attenuation == station.saved.tx_audio_attenuation == 54
    assert len(changes) == 1 and changes[0]["20m"]["validated_attenuation"] == 54
    assert not station.app.adaptive_snapshot()["ftx1"]["profile_warning"]
    assert station.app.adaptive_snapshot()["ftx1"]["relearning"] is None
    assert station.drive.apply_profile("20m", 38)
    assert station.app.pending_tx_audio_attenuation == 54


def test_15m_low_power_recovers_one_step_only_after_three_comparable_periods():
    s = Station("15m")
    s.cut()
    for watts in (49.24, 48.96):
        assert s.tx(watts) is None
    assert s.tx(49.52) == 67
    assert not s.app.adaptive_snapshot()["ftx1"]["increase_blocked"]
    s.ack(67)
    assert s.saved.validated_attenuation == 56
    for i in range(3):
        assert s.tx() is None
        assert s.saved.validated_attenuation == (67 if i == 2 else 56)
    assert s.saved.tx_audio_attenuation == 67


@pytest.mark.parametrize("case", ["missing_ptt", "missing_swr", "swr_spike", "late_peak", "saturation_peak",
                                  "rising_peaks", "short", "missing_power", "low"])
def test_failed_period_resets_validation(case):
    s = Station()
    s.cut()
    s.tx()
    s.tx()
    rows = [(55.52, 0.266, 1.0)] * 15
    if case == "missing_ptt":
        s.cat.read_ptt = lambda: None
    elif case == "missing_swr":
        rows[1] = (55.52, 0.266, None)
    elif case == "swr_spike":
        rows[1] = (55.52, 0.266, 5.0)
    elif case == "late_peak":
        rows[-1] = (55.52, 0.4, 1.0)
    elif case == "saturation_peak":
        rows[0] = (55.52, 1.0, 1.0)
    elif case == "rising_peaks":
        rows[:2] = [(55.52, 0.35, 1.0), (55.52, 0.42, 1.0)]
    elif case == "short":
        rows = rows[:2]
    elif case == "missing_power":
        rows[0] = (None, 0.266, 1.0)
    else:
        rows = [(48.96, 0.266, 1.0)] * 12
    assert s.tx(readings=rows) is None
    assert s.app.adaptive_snapshot()["ftx1"]["relearning"] == 0
    s.cat.read_ptt = lambda: True
    s.tx()
    assert s.saved.validated_attenuation == 38


@pytest.mark.parametrize("case", ["manual", "delayed", "foreign", "power", "disarm", "qsy"])
def test_untrusted_or_changed_context_cannot_rebase(case):
    s = Station()
    if case == "manual":
        s.app.current_tx_audio_attenuation = 50
    elif case in ("delayed", "foreign"):
        assert s.tx(56.28, 1.0) == 50
        if case == "delayed":
            s.ack(50, delay=3)
        else:
            s.ack(50, endpoint=("127.0.0.1", 9900))
            assert s.app.pending_tx_audio_attenuation == 50
            s.app.handle(None, s.end + timedelta(seconds=3))
            s.ack(50, delay=4)
    else:
        s.cut()
        s.tx()
        if case == "power":
            s.cat.rf_power_fraction = 0.62
        elif case == "disarm":
            s.app.control.disarm("operator")
            s.app.handle(None, s.end + timedelta(seconds=1))
            s.app.control.arm()
        else:
            s.app.handle(status(7074000), s.end + timedelta(seconds=1), ENDPOINT)
            s.app.handle(status(14074000), s.end + timedelta(seconds=2), ENDPOINT)
    for _ in range(3):
        s.tx()
    assert s.saved.validated_attenuation == s.saved.tx_audio_attenuation == 38
    assert not s.app._alc_recovery


def test_manual_change_out_and_back_discards_proof():
    s = Station()
    s.cut()
    s.tx()
    s.tx()
    s.ack(51)
    s.ack(50, delay=0.2)
    assert not s.app._alc_recovery
    for _ in range(3):
        assert s.tx() is None
    assert s.saved.validated_attenuation == 38
    assert s.tx(49) is None
    assert s.app.adaptive_snapshot()["ftx1"]["increase_blocked"]


def test_recovery_is_cancelled_by_swr_trip():
    s = Station()
    s.cut()
    s.cat.swr = 5
    s.tx()
    assert not s.app._alc_recovery
    assert s.saved.validated_attenuation == 38


def test_no_retry_into_overload_and_no_gain_on_peaks():
    s = Station()
    s.cut()
    assert s.tx(56.28, 0.4) == 51
    s.ack(51)
    for _ in range(4):
        assert s.tx(48.96) is None
    assert s.saved.validated_attenuation == 38
    assert s.tx(57, 1.0) == 63
    s.ack(63)
    for _ in range(4):
        assert s.tx(readings=[(49, 0.4, 1.0)] + [(49, 0.265, 1.0)] * 14) is None
    assert s.saved.validated_attenuation == 38


def test_double_saturation_then_80_percent_saves_only_a_conservative_restart(tmp_path):
    from wsjtx_autopilot.config import SettingsStore, UserSettings
    from wsjtx_autopilot.ftx1 import FTX1BandDriveController

    s = Station()
    changes = []
    s.drive._changed = changes.append
    s.cut()
    assert s.drive.start_attenuation("20m") == 50
    assert s.tx(57.8, 1.0) == 62
    s.ack(62)
    assert s.drive.start_attenuation("20m") == 62
    assert not changes
    for count, watts in enumerate((52.88, 52.60), 1):
        assert s.tx(watts, 0.234375) is None
        assert s.app.adaptive_snapshot()["ftx1"]["protective_progress"] == count
    # A reading just above and one just below 80% give a median of 52.04 W.
    readings = [(52.32, 0.234375, 1.04)] * 11 + [(51.76, 0.234375, 1.04)] * 11
    assert s.tx(readings=readings + [(0, 0, 1.0)]) is None
    assert len(changes) == 1
    assert s.saved.tx_audio_attenuation == s.saved.validated_attenuation == 38
    assert s.saved.protective_attenuation == 62
    store = SettingsStore(tmp_path / "settings.json")
    store.save(UserSettings(ftx1_band_profiles=changes[-1]))
    applied = []
    drive = FTX1BandDriveController(s.cat, store.load().ftx1_band_profiles,
                                   set_tx_audio_attenuation=lambda att: applied.append(att) or True)
    assert drive.apply_profile("20m", 56)
    assert applied == [62]
    assert drive.profiles["20m"].validated_attenuation == 38
    assert drive.confirm_protective_cut("20m", 38, 61)
    assert drive.start_attenuation("20m") == 61
    assert drive.profiles["20m"].protective_attenuation is None


def test_rejected_cut_cannot_change_restart_and_bad_telemetry_breaks_run():
    s = Station()
    assert s.tx(57.8, 1.0) == 50
    s.ack(50, endpoint=("127.0.0.1", 9900))
    assert s.drive.start_attenuation("20m") == 38
    s.ack(50)
    for _ in range(2):
        s.tx(52.88, 0.234375)
    s.cat.read_ptt = lambda: None
    s.tx(52.88, 0.234375)
    s.cat.read_ptt = lambda: True
    s.tx(52.88, 0.234375)
    assert s.saved.protective_attenuation is None
    assert s.drive.start_attenuation("20m") == 50
    s.drive.reset_profiles()
    s.drive.update_profile_attenuation("20m", 38, validated=True)
    assert s.drive.start_attenuation("20m") == 38


def restored_station():
    from dataclasses import replace

    s = Station()
    s.app.config = replace(s.app.config, ftx1_auto_apply_band_profiles=True)
    s.drive.remember_cut(s.band, 62, persist=True)
    s.app.control.disarm("start")
    s.app.handle(heartbeat(), s.now, ENDPOINT)
    s.app.handle(status(s.cat.frequency), s.now, ENDPOINT)
    assert s.app.arm_control()
    assert s.app.pending_tx_audio_attenuation == 62
    s.end = s.now
    s.ack(62)
    s.now += timedelta(seconds=5)
    assert s.app._alc_recovery.restored
    return s


def low_frame(watts=47):
    return [(watts, 0.234375, 1.01)] * 22 + [(0, 0.234375, 1.0)]


def test_low_power_observations_are_separate_from_profile_validation():
    s = restored_station()
    s.cat.rf_power_fraction = 0.50

    def snapshot():
        return s.app.adaptive_snapshot()["ftx1"]

    assert snapshot()["alc_target_min_watts"] is None
    for count, watts in enumerate((26.0, 25.3), 1):
        assert s.tx(readings=[(watts, 0.265625, 1.0)] * 22) is None
        view = snapshot()
        assert (view["low_progress"], view["low_required"]) == (count, 3)
        assert view["relearning"] == view["protective_progress"] == 0
        assert view["alc_target_min_watts"] == pytest.approx(42.5)
    assert s.tx(25.3) == 61
    assert snapshot()["low_progress"] == 0
    s.ack(61)
    assert s.tx(25.3) is None
    assert snapshot()["low_progress"] == 1
    assert s.tx(43.0) is None
    assert snapshot()["relearning"] == 1
    assert snapshot()["low_progress"] == 0
    assert s.saved.validated_attenuation == 38


def test_same_band_rx_shift_cancels_progress_until_protected_profile_is_rearmed():
    s = restored_station()
    s.cat.rf_power_fraction = 0.50
    for watts in (26.7, 26.0):
        assert s.tx(watts) is None
    assert s.tx(25.3) == 61
    s.ack(61)
    for watts in (26.0, 25.3):
        assert s.tx(watts) is None
    assert s.app.adaptive_snapshot()["ftx1"]["low_progress"] == 2
    for freq in (14_073_500, 14_074_000):
        s.cat.frequency = freq
        s.app.handle(status(freq), s.end + timedelta(seconds=3), ENDPOINT)
        assert s.tx(24.7) is None
        view = s.app.adaptive_snapshot()["ftx1"]
        assert view["relearning"] is None and view["low_progress"] == 0
        assert view["increase_blocked"]
    s.app.control.disarm("operator")
    s.app.handle(None, s.end + timedelta(seconds=1))
    s.app.handle(heartbeat(), s.now, ENDPOINT)
    s.app.handle(status(s.cat.frequency), s.now, ENDPOINT)
    assert s.app.arm_control()
    assert s.app.pending_tx_audio_attenuation == 62
    s.end = s.now
    s.ack(62)
    s.now += timedelta(seconds=5)
    assert s.tx(24.7) is None
    assert s.app.adaptive_snapshot()["ftx1"]["low_progress"] == 1
    assert not s.app.adaptive_snapshot()["ftx1"]["increase_blocked"]
    assert s.saved.validated_attenuation == 38


def test_two_clean_frames_allow_one_bounded_correction_only_at_protected_restart():
    s = restored_station()
    assert s.tx(readings=low_frame()) is None
    assert "Départ protégé" in s.app.last_tx_diagnosis.message
    view = s.app.adaptive_snapshot()["ftx1"]
    assert (view["low_progress"], view["low_required"]) == (1, 2)
    assert s.tx(readings=low_frame(46)) == 60
    assert s.app.current_tx_audio_attenuation == 62
    s.ack(60)
    assert s.tx(readings=low_frame(45)) is None
    assert s.tx(readings=low_frame(45)) is None
    assert s.tx(readings=low_frame(45)) == 59
    s.ack(59)
    assert s.saved.validated_attenuation == 38
    assert s.drive.start_attenuation("20m") == 62
    assert not s.cat.gains


@pytest.mark.parametrize("case", ["missing", "dropout", "high_swr", "alc", "peak", "ptt", "short",
                                  "near", "unstable", "gap", "floor", "very_low", "power", "step"])
def test_restart_requires_two_comparable_periods_with_headroom(case):
    s = restored_station()
    first = low_frame()
    if case == "missing":
        first[3] = (47, 0.23, None)
    if case == "dropout":
        first[6] = (0, 0.22, 1.01)
    if case == "high_swr":
        first[5] = (47, 0.23, 1.6)
    if case == "alc":
        first[5] = (47, 0.27, 1.1)
    if case == "peak":
        first[5] = (53, 0.22, 1.1)
    if case == "ptt":
        s.cat.read_ptt = lambda: None
    if case == "short":
        first = first[:15]
    if case == "near":
        first = low_frame(52)  # 80% of 65 W ends the accelerated ramp.
    if case == "very_low":
        first = low_frame(35)
    if case == "step":
        from dataclasses import replace
        s.app.config = replace(s.app.config, ftx1_alc_attenuation_step=1)
    assert s.tx(readings=first) is None
    s.cat.read_ptt = lambda: True
    if case == "gap":
        s.now += timedelta(seconds=30)
    if case == "floor":
        s.app._alc_floor[("20m", "FT8", 65.0)] = 61
    if case == "power":
        s.cat.rf_power_fraction = 0.60
    pending = s.tx(readings=low_frame(42 if case == "unstable" else 47))
    assert pending == (61 if case in {"floor", "step"} else None)
    assert s.drive.start_attenuation("20m") == 62


def test_no_acceleration_after_actual_overload():
    s = Station()
    s.cut()
    for _ in range(2):
        assert s.tx(readings=low_frame()) is None
    assert s.tx(readings=low_frame()) == 49
