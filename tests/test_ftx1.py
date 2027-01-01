from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from wsjtx_autopilot.config import AppConfig
from wsjtx_autopilot.control.wsjtx_udp import WsjtxUdpControl
from wsjtx_autopilot.ftx1 import FTX1BandDriveController
from wsjtx_autopilot.hamlib import HamlibFtx1Controller, list_supported_radios
from wsjtx_autopilot.runtime import AutopilotRuntime, PendingDialFrequency
from wsjtx_autopilot.wsjtx.models import (
    DecodePacket,
    HeartbeatPacket,
    PacketHeader,
    StatusPacket,
    TuneStatePacket,
    TxAudioAttenuationStatePacket,
)
from wsjtx_autopilot.wsjtx.protocol import parse_datagram

NOW = datetime(2026, 8, 30, 12, 0, tzinfo=timezone.utc)
ENDPOINT = ("127.0.0.1", 2237)


class FakeCat:
    def __init__(self, gain: int | None = 35, *, alc: float = 0.05, swr: float = 1.2, power: float = 20.0) -> None:
        self.gain = gain
        self.alc = alc
        self.swr = swr
        self.power = power
        self.gains: list[int] = []
        self.alc_reads = 0
        self.power_reads = 0
        self.is_ready = True
        self.rf_power_fraction = 0.5
        self.tuner_enabled = False
        self.tune_started = False
        self.tune_start_count = 0
        self.restored_power: list[float] = []

    def set_usb_mod_gain(self, gain: int) -> bool:
        self.gain = gain
        self.gains.append(gain)
        return True

    def read_usb_mod_gain(self) -> int | None:
        return self.gain

    def read_alc(self) -> float:
        self.alc_reads += 1
        return self.alc

    def read_swr(self) -> float:
        return self.swr

    def read_power(self) -> float:
        self.power_reads += 1
        return self.power

    def read_rf_power_fraction(self) -> float:
        return self.rf_power_fraction

    def read_requested_power_watts(self, frequency_hz: int, mode: str = "USB") -> float:
        return self.rf_power_fraction * 100.0

    def set_rf_power_fraction(self, value: float) -> bool:
        self.rf_power_fraction = value
        self.restored_power.append(value)
        return True

    def set_tuner_enabled(self, enabled: bool) -> bool:
        self.tuner_enabled = enabled
        return True

    def start_tune(self) -> bool:
        self.tune_started = True
        self.tune_start_count += 1
        return True

    def close(self) -> None:
        pass


class FakeHamlibCat(FakeCat):
    def __init__(self) -> None:
        super().__init__()
        self.frequency = 14_074_000
        self.frequency_requests: list[int] = []
        self.ptt_stops = 0

    def set_frequency(self, frequency_hz: int) -> bool:
        self.frequency = frequency_hz
        self.frequency_requests.append(frequency_hz)
        return True

    def read_frequency(self) -> int:
        return self.frequency

    def stop_transmit(self) -> bool:
        self.ptt_stops += 1
        return True

    def read_ptt(self) -> bool:
        return False


def test_hamlib_swr_capability_uses_only_advertised_numeric_level() -> None:
    controller = HamlibFtx1Controller("COM4", 38_400, 0.1)
    controller._identified = True
    commands: list[str] = []

    def command(value: str) -> str | None:
        commands.append(value)
        return "ALC RFPOWER" if value == "l ?" else None

    controller._command = command  # type: ignore[method-assign]

    assert controller.swr_protection_capability() == "uncertain"
    assert controller.read_swr() is None
    assert commands == ["l ?"]


def test_hamlib_swr_capability_reads_numeric_swr_when_advertised() -> None:
    controller = HamlibFtx1Controller("COM4", 38_400, 0.1)
    controller._identified = True

    def command(value: str) -> str | None:
        return "SWR ALC" if value == "l ?" else "1.4"

    controller._command = command  # type: ignore[method-assign]

    assert controller.swr_protection_capability() == "numeric"
    assert controller.read_swr() == 1.4


class FakeTransport:
    def __init__(self) -> None:
        self.sent: list[tuple[bytes, tuple[str, int]]] = []

    def sendto(self, data: bytes, endpoint: tuple[str, int]) -> int:
        self.sent.append((data, endpoint))
        return len(data)


def heartbeat() -> HeartbeatPacket:
    return HeartbeatPacket(PacketHeader(3, 1, "WSJT-X"), 3, "3.2.0", "260818-AP1")


def status(frequency: int, *, transmitting: bool = False) -> StatusPacket:
    return StatusPacket(PacketHeader(3, 1, "WSJT-X"), frequency, "FT8", "", "", "FT8", False, transmitting, False, 1000, 1000, "", "", "", False, "", False, 0, 0xFFFFFFFF, 15, "Default", "")


def test_band_profiles_never_touch_usb_mod_gain() -> None:
    cat = FakeCat(35)
    controller = FTX1BandDriveController(cat, set_tx_audio_attenuation=lambda _value: True)

    assert controller.save_current_profile("20m", 118)
    assert controller.apply_profile("20m", 0)
    assert cat.gains == []


def test_band_change_uses_hamlib_frequency_instead_of_wsjtx_ap1() -> None:
    cat = FakeHamlibCat()
    transport = FakeTransport()
    runtime = AutopilotRuntime(
        AppConfig(),
        control=WsjtxUdpControl(transport, 15, armed=True),
        ftx1_band_drive=FTX1BandDriveController(cat),
    )
    runtime.handle(heartbeat(), NOW, ENDPOINT)
    runtime.handle(status(14_074_000), NOW, ENDPOINT)
    transport.sent.clear()

    assert runtime._request_band_change("40m", 7_074_000, NOW, "adaptive")
    assert cat.frequency_requests == [7_074_000]
    assert transport.sent == []


def test_atu100_tune_is_bounded_after_a_confirmed_band_change() -> None:
    transport = FakeTransport()
    runtime = AutopilotRuntime(
        AppConfig(atu100_tune_on_band_change=True),
        control=WsjtxUdpControl(transport, 15, armed=True),
    )
    runtime.handle(heartbeat(), NOW, ENDPOINT)
    runtime.handle(status(7_074_000), NOW, ENDPOINT)
    transport.sent.clear()
    pending = PendingDialFrequency("WSJT-X", 7_074_000, "40m", NOW, "20m")

    runtime._finish_band_change(pending, 15, NOW)

    assert parse_datagram(transport.sent[-1][0]).header.packet_type == 24
    runtime.handle(TuneStatePacket(PacketHeader(3, 25, "WSJT-X"), True), NOW, ENDPOINT)
    runtime._run_pending_atu100_tune(NOW + timedelta(seconds=5))

    assert parse_datagram(transport.sent[-1][0]).header.packet_type == 24
    assert transport.sent[-1][0][-1] == 0
    assert runtime._pending_atu100_tune.stop_requested
    runtime.handle(TuneStatePacket(PacketHeader(3, 25, "WSJT-X"), False), NOW + timedelta(seconds=6), ENDPOINT)
    assert runtime._pending_atu100_tune is None
    assert runtime.control.armed


def test_atu100_tune_missing_start_or_stop_confirmation_forces_rx() -> None:
    for confirmed in (False, True):
        transport = FakeTransport()
        rt = AutopilotRuntime(AppConfig(atu100_tune_on_band_change=True),
                              control=WsjtxUdpControl(transport, 15, armed=True))
        rt.handle(heartbeat(), NOW, ENDPOINT)
        rt.handle(status(7_074_000), NOW, ENDPOINT)
        rt._finish_band_change(PendingDialFrequency("WSJT-X", 7_074_000, "40m", NOW, "20m"), 15, NOW)
        if confirmed:
            active = TuneStatePacket(PacketHeader(3, 25, "WSJT-X"), True)
            rt._observe_atu100_tune_state(active, NOW)
            rt._observe_atu100_tune_state(active, NOW + timedelta(seconds=4))
            rt._run_pending_atu100_tune(NOW + timedelta(seconds=5))
            assert rt._pending_atu100_tune.stop_requested
        transport.sent.clear()
        rt._run_pending_atu100_tune(NOW + timedelta(seconds=8))
        assert not rt.control.armed and rt._pending_atu100_tune is None
        assert rt.stop_wait_instance == "WSJT-X"
        assert any(parse_datagram(data).header.packet_type == 24 and data[-1] == 0 for data, _ in transport.sent)


def test_atu100_tune_stays_disabled_by_default() -> None:
    transport = FakeTransport()
    runtime = AutopilotRuntime(
        AppConfig(),
        control=WsjtxUdpControl(transport, 15, armed=True),
    )
    runtime.handle(heartbeat(), NOW, ENDPOINT)
    runtime.handle(status(7_074_000), NOW, ENDPOINT)
    transport.sent.clear()
    pending = PendingDialFrequency("WSJT-X", 7_074_000, "40m", NOW, "20m")

    runtime._finish_band_change(pending, 15, NOW)

    assert runtime._pending_atu100_tune is None
    assert not any(parse_datagram(data).header.packet_type == 24 for data, _endpoint in transport.sent)


def test_adaptive_and_forced_hop_safety_guards_are_independent() -> None:
    runtime = AutopilotRuntime(
        AppConfig(adaptive_operation_enabled=False),
        control=WsjtxUdpControl(FakeTransport(), 15, armed=True),
    )
    runtime.handle(heartbeat(), NOW, ENDPOINT)
    runtime.handle(status(14_074_000), NOW, ENDPOINT)

    assert runtime._forced_band_hop_safe()
    assert not runtime._adaptive_safe(NOW)


def test_halt_tx_drops_hamlib_ptt_before_cancelling_wsjtx() -> None:
    cat = FakeHamlibCat()
    transport = FakeTransport()
    runtime = AutopilotRuntime(
        AppConfig(),
        control=WsjtxUdpControl(transport, 15, armed=True),
        ftx1_band_drive=FTX1BandDriveController(cat),
    )
    runtime.handle(heartbeat(), NOW, ENDPOINT)
    transport.sent.clear()

    assert runtime._halt_tx("WSJT-X", "test")
    assert cat.ptt_stops == 1
    assert parse_datagram(transport.sent[-1][0]).header.packet_type == 8


def test_save_current_profile_captures_actual_usb_gain_and_attenuation() -> None:
    saved: list[dict[str, dict[str, int]]] = []
    controller = FTX1BandDriveController(FakeCat(35), changed=saved.append)

    assert controller.save_current_profile("20m", 118)
    assert controller.profiles["20m"].usb_mod_gain == 0
    assert controller.profiles["20m"].tx_audio_attenuation == 118
    assert saved[-1] == {"20m": {"tx_audio_attenuation": 118}}


def test_alc_learning_creates_a_profile_without_usb_gain_in_settings() -> None:
    saved: list[dict[str, dict[str, int]]] = []
    controller = FTX1BandDriveController(FakeCat(None), changed=saved.append)

    controller.update_profile_attenuation("20m", 118)

    assert controller.profiles["20m"].tx_audio_attenuation == 118
    assert saved[-1] == {"20m": {"tx_audio_attenuation": 118}}


def test_save_without_attenuation_queries_ap1_then_saves_type_23_value() -> None:
    cat = FakeCat(35)
    controller = FTX1BandDriveController(cat)
    transport = FakeTransport()
    runtime = AutopilotRuntime(AppConfig(), control=WsjtxUdpControl(transport, 15, armed=True), ftx1_band_drive=controller)
    runtime.handle(heartbeat(), NOW, ENDPOINT)
    runtime.handle(status(14_074_000), NOW, ENDPOINT)
    transport.sent.clear()

    assert runtime.save_ftx1_current_band_profile()
    assert parse_datagram(transport.sent[-1][0]).header.packet_type == 22
    runtime.handle(TxAudioAttenuationStatePacket(PacketHeader(3, 1, "WSJT-X"), 118), NOW, ENDPOINT)

    assert controller.profiles["20m"].usb_mod_gain == 0
    assert controller.profiles["20m"].tx_audio_attenuation == 118


def test_profile_update_preserves_legacy_usb_value_without_reading_radio() -> None:
    controller = FTX1BandDriveController(FakeCat(None), {"20m": {"usb_mod_gain": 35, "tx_audio_attenuation": 118}})

    assert controller.save_current_profile("20m", 120)
    assert controller.profiles["20m"].usb_mod_gain == 35
    assert controller.profiles["20m"].tx_audio_attenuation == 120


def test_profiles_are_separate_by_band_and_can_be_deleted_or_reset() -> None:
    controller = FTX1BandDriveController(FakeCat())
    controller.save_profile("20m", 35, 118)
    controller.save_profile("40m", 32, 145)

    assert controller.profiles["20m"].usb_mod_gain == 35
    assert controller.profiles["40m"].tx_audio_attenuation == 145
    assert controller.delete_profile("20m")
    assert "20m" not in controller.profiles
    controller.reset_profiles()
    assert controller.profiles == {}


def test_band_hop_applies_saved_profile_only_when_auto_apply_is_on() -> None:
    cat = FakeCat(35)
    transport = FakeTransport()
    controller = FTX1BandDriveController(cat)
    runtime = AutopilotRuntime(
        AppConfig(ftx1_auto_apply_band_profiles=True),
        control=WsjtxUdpControl(transport, 15, armed=True),
        ftx1_band_drive=controller,
    )
    controller.save_profile("40m", 32, 145)
    runtime.current_tx_audio_attenuation = 118
    runtime.handle(heartbeat(), NOW, ENDPOINT)
    runtime._pending_dial_frequency = PendingDialFrequency("WSJT-X", 7_074_000, "40m", NOW + timedelta(seconds=5), "20m")

    runtime.handle(status(7_074_000), NOW, ENDPOINT)

    assert cat.gains == []
    assert parse_datagram(transport.sent[-1][0]).header.packet_type == 21


def test_band_hop_keeps_settings_without_profile_or_with_auto_apply_off() -> None:
    for auto_apply, profiles in ((True, {}), (False, {"40m": {"usb_mod_gain": 32, "tx_audio_attenuation": 145}})):
        cat = FakeCat(35)
        transport = FakeTransport()
        runtime = AutopilotRuntime(
            AppConfig(ftx1_auto_apply_band_profiles=auto_apply),
            control=WsjtxUdpControl(transport, 15, armed=True),
            ftx1_band_drive=FTX1BandDriveController(cat, profiles),
        )
        runtime.current_tx_audio_attenuation = 118
        runtime.handle(heartbeat(), NOW, ENDPOINT)
        runtime._pending_dial_frequency = PendingDialFrequency("WSJT-X", 7_074_000, "40m", NOW + timedelta(seconds=5), "20m")
        runtime.handle(status(7_074_000), NOW, ENDPOINT)

        assert cat.gains == []
        assert not any(parse_datagram(data).header.packet_type == 21 for data, _ in transport.sent)


def test_profile_never_writes_during_tx_and_ap1_confirmation_is_tracked() -> None:
    cat = FakeCat()
    transmitting = True
    controller = FTX1BandDriveController(cat, {"40m": {"usb_mod_gain": 32, "tx_audio_attenuation": 145}}, is_transmitting=lambda: transmitting)

    assert not controller.apply_profile("40m", 118)
    assert cat.gains == []

    transport = FakeTransport()
    runtime = AutopilotRuntime(AppConfig(), control=WsjtxUdpControl(transport, 15, armed=True))
    runtime.handle(heartbeat(), NOW, ENDPOINT)
    runtime.handle(status(14_074_000), NOW, ENDPOINT)
    assert runtime.set_tx_audio_attenuation_confirmed(145)
    runtime.handle(TxAudioAttenuationStatePacket(PacketHeader(3, 1, "WSJT-X"), 145), NOW, ENDPOINT)
    assert runtime.pending_tx_audio_attenuation is None


def test_manual_attenuation_and_rm_diagnostics_never_trigger_correction() -> None:
    cat = FakeCat(35)
    controller = FTX1BandDriveController(cat, {"20m": {"usb_mod_gain": 32, "tx_audio_attenuation": 145}})
    runtime = AutopilotRuntime(AppConfig(), ftx1_band_drive=controller)
    runtime.current_tx_audio_attenuation = 118
    runtime._observe_tx_audio_attenuation(120, NOW)
    runtime.handle(status(14_074_000, transmitting=True), NOW, ENDPOINT)
    runtime.handle(status(14_074_000), NOW + timedelta(seconds=2), ENDPOINT)

    assert cat.gains == []
    assert cat.alc_reads == 0
    assert cat.power_reads == 0


def test_hamlib_alc_regulation_increases_and_decreases_drive_after_tx() -> None:
    for measured_alc, measured_power, expected in (
        (0.35, 20.0, 103),
        (0.0, 20.0, 97),
    ):
        cat = FakeCat(35, alc=measured_alc, swr=1.2, power=measured_power)
        transport = FakeTransport()
        controller = FTX1BandDriveController(cat, {"20m": {"usb_mod_gain": 35, "tx_audio_attenuation": 100}})
        runtime = AutopilotRuntime(
            AppConfig(
                ftx1_hamlib_enabled=True,
                ftx1_meter_poll_seconds=0.2,
                ftx1_alc_minimum=0.02,
                ftx1_alc_maximum=0.08,
                ftx1_alc_attenuation_step=3,
            ),
            control=WsjtxUdpControl(transport, 15, armed=True),
            ftx1_band_drive=controller,
        )
        runtime.current_tx_audio_attenuation = 100
        periods = 3 if expected < 100 else 1
        for period in range(periods):
            start = NOW + timedelta(seconds=30 * period)
            runtime.handle(heartbeat(), start, ENDPOINT)
            runtime.handle(status(14_074_000, transmitting=True), start, ENDPOINT)
            runtime.handle(None, start + timedelta(seconds=2), ENDPOINT)
            runtime.handle(None, start + timedelta(seconds=2.3), ENDPOINT)
            runtime.handle(status(14_074_000, transmitting=False), start + timedelta(seconds=3), ENDPOINT)
            if period + 1 < periods:
                assert runtime.pending_tx_audio_attenuation is None

        packets = [data for data, _ in transport.sent if parse_datagram(data).header.packet_type == 21]
        assert [int.from_bytes(data[-2:], "big") for data in packets] == [expected]
        runtime.handle(TxAudioAttenuationStatePacket(PacketHeader(3, 1, "WSJT-X"), expected), start + timedelta(seconds=3.1), ENDPOINT)
        assert runtime.current_tx_audio_attenuation == expected
        assert controller.profiles["20m"].tx_audio_attenuation == max(100, expected)


def _drive_station(*, armed=True, enabled=True):
    cat = FakeHamlibCat()
    cat.frequency = 7_074_000
    transport = FakeTransport()
    drive = FTX1BandDriveController(cat, {"40m": {"usb_mod_gain": 35, "tx_audio_attenuation": 42}})
    runtime = AutopilotRuntime(
        AppConfig(
            ftx1_hamlib_enabled=True, ftx1_meter_poll_seconds=0.2, ftx1_alc_control_enabled=enabled,
            ftx1_alc_minimum=0.23, ftx1_alc_maximum=0.30, ftx1_alc_attenuation_step=3,
        ),
        control=WsjtxUdpControl(transport, 15, armed=armed),
        ftx1_band_drive=drive,
    )
    runtime.current_tx_audio_attenuation = 42
    return runtime, cat, transport


def _drive_period(runtime, cat, readings, *, start=NOW, rx_dial=7_074_000):
    runtime.handle(heartbeat(), start, ENDPOINT)
    runtime.handle(status(7_074_000, transmitting=True), start, ENDPOINT)
    for i, (cat.power, cat.alc) in enumerate(readings):
        runtime.handle(None, start + timedelta(seconds=1.6 + i * 0.5), ENDPOINT)
    runtime.handle(status(rx_dial), start + timedelta(seconds=2 + len(readings) * 0.5), ENDPOINT)


def test_zero_watts_replay_stops_once_and_never_raises_drive():
    from wsjtx_autopilot.station_checks import radio_checks

    runtime, cat, transport = _drive_station()
    cat.swr = 1.0
    runtime.last_tx_measurement = (NOW, 7_074_000, 1.0, 1.1, 45.0)
    for i in range(3):
        _drive_period(runtime, cat, [(0.0, 0.234375)] * 23, start=NOW + timedelta(seconds=i * 30))
        assert not runtime.control.armed
        assert runtime.pending_tx_audio_attenuation is None
        assert runtime._pending_alc_profile_band is None
        assert runtime.current_tx_audio_attenuation == 42
        assert runtime.ftx1_band_drive.profiles["40m"].tx_audio_attenuation == 42
        assert runtime.last_tx_measurement is None
        assert runtime.adaptive_snapshot()["ftx1"]["zero_watts"]
    assert cat.power_reads == 69
    assert cat.ptt_stops == 1 and not cat.tune_started
    packets = [parse_datagram(data).header.packet_type for data, _ in transport.sent]
    assert packets.count(8) == 1 and 21 not in packets
    check = radio_checks(runtime, True)["LastTX"]
    assert check.level == "warn" and "0 W" in check.message
    runtime.wsjtx_disconnected()
    assert not runtime.last_tx_zero_watts


@pytest.mark.parametrize("readings", [
    [(0, 0)], [(0, 0.15)] * 2, [(0.5, 0.1)] * 3, [(None, 0.1)] * 4,
    [(float("nan"), 0.0)] * 3, [(float("inf"), 0.1)] * 3, [(-1, 0.1)] * 3,
    [(20, float("nan"))] * 3, [(20, -1)] * 3, [(20, None), (None, 0.1)] * 2,
    [(0, 0.1), (20, 0.1)] * 2, [(20, 0.1), (20, 1.0), (20, 0.1)],
])
def test_unreliable_measurements_do_not_increase_drive_or_learn_a_profile(readings):
    runtime, cat, _ = _drive_station()
    runtime.current_tx_audio_attenuation = 53
    _drive_period(runtime, cat, readings)
    assert runtime.control.armed and not runtime.last_tx_zero_watts
    assert runtime.pending_tx_audio_attenuation is None
    assert runtime.ftx1_band_drive.profiles["40m"].tx_audio_attenuation == 42


@pytest.mark.parametrize("armed,enabled", [(False, True), (True, False)])
def test_passive_monitor_never_halts_or_learns(armed, enabled):
    runtime, cat, transport = _drive_station(armed=armed, enabled=enabled)
    runtime.current_tx_audio_attenuation = 53
    _drive_period(runtime, cat, [(0.0, 0.1)] * 3)
    assert runtime.last_tx_zero_watts
    _drive_period(runtime, cat, [(46, 0.25)] * 3, start=NOW + timedelta(seconds=30))
    assert not runtime.last_tx_zero_watts and runtime.last_tx_measurement[-1] == 46
    assert runtime.control.armed == armed and cat.ptt_stops == 0
    assert runtime.ftx1_band_drive.profiles["40m"].tx_audio_attenuation == 42
    assert not any(parse_datagram(data).header.packet_type in (8, 21) for data, _ in transport.sent)


def test_isolated_zero_at_ptt_release_allows_normal_correction():
    runtime, cat, _ = _drive_station()
    for i in range(3):
        _drive_period(runtime, cat, [(20, 0.1)] * 3 + [(0, 0)], start=NOW + timedelta(seconds=i * 30))
        if i < 2:
            assert runtime.pending_tx_audio_attenuation is None
    assert runtime.control.armed and runtime.pending_tx_audio_attenuation == 39
    assert runtime.last_tx_measurement[-1] == 20
    assert not runtime.last_tx_zero_watts


def test_rx_dial_change_discards_previous_band_samples():
    runtime, cat, _ = _drive_station()
    _drive_period(runtime, cat, [(20, 0.1)] * 3, rx_dial=14_074_000)
    assert runtime.pending_tx_audio_attenuation is None
    assert runtime.last_tx_measurement is None
    assert "20m" not in runtime.ftx1_band_drive.profiles


def test_disarm_before_attenuation_ack_preserves_profile():
    runtime, cat, _ = _drive_station()
    _drive_period(runtime, cat, [(20, 0.6)] * 3)
    assert runtime.pending_tx_audio_attenuation == 45
    assert runtime._pending_alc_profile_band == "40m"
    runtime.control.disarm("operator")
    runtime.handle(TxAudioAttenuationStatePacket(PacketHeader(3, 1, "WSJT-X"), 45), NOW + timedelta(seconds=4), ENDPOINT)
    assert runtime.current_tx_audio_attenuation == 45
    assert runtime._pending_alc_profile_band is None
    assert runtime.ftx1_band_drive.profiles["40m"].tx_audio_attenuation == 42


def test_hamlib_drive_keeps_current_setting_when_po_matches_requested_power() -> None:
    cat = FakeCat(35, alc=0.266, swr=1.0, power=46.5)
    transport = FakeTransport()
    controller = FTX1BandDriveController(cat)
    runtime = AutopilotRuntime(
        AppConfig(ftx1_hamlib_enabled=True, ftx1_alc_minimum=0.23, ftx1_alc_maximum=0.30),
        control=WsjtxUdpControl(transport, 15, armed=True),
        ftx1_band_drive=controller,
    )
    runtime.current_tx_audio_attenuation = 32
    runtime.status.dial_frequency = 14_074_000
    runtime._tx_dial = runtime.status.dial_frequency
    runtime._hamlib_drive_samples[:] = [(46.2, 0.266), (46.5, 0.266), (46.7, 0.281)]
    runtime.last_hamlib_requested_power_watts = 50.0

    runtime._finish_hamlib_alc_period()

    assert transport.sent == []
    assert controller.profiles["20m"].tx_audio_attenuation == 32


def test_hamlib_converts_requested_power_fraction_to_watts(monkeypatch) -> None:
    controller = HamlibFtx1Controller("COM5", 38_400, 0.25)
    commands = []
    monkeypatch.setattr(controller, "read_rf_power_fraction", lambda: 0.5)
    monkeypatch.setattr(controller, "_command", lambda command: commands.append(command) or "50000")

    assert controller.read_requested_power_watts(14_074_000, "FT8") == 50.0
    assert commands == ["2 0.500000 14074000 USB"]


def test_hamlib_radio_catalogue_is_parsed_from_installed_backend(monkeypatch) -> None:
    executable = Path("rigctld.exe")
    output = """ Rig #  Mfg                    Model                   Version         Status      Macro
  1051  Yaesu                  FTX-1                   20251224.0      Beta        RIG_MODEL_FTX1
  3073  Icom                   IC-7300                 20250517.14     Stable      RIG_MODEL_IC7300
     1  Hamlib                 Dummy                   20240709.0      Stable      RIG_MODEL_DUMMY
"""
    monkeypatch.setattr("wsjtx_autopilot.hamlib.discover_rigctld", lambda configured_path="": executable)
    monkeypatch.setattr(
        "wsjtx_autopilot.hamlib.subprocess.run",
        lambda *args, **kwargs: type("Result", (), {"stdout": output})(),
    )

    assert list_supported_radios() == [
        (3073, "Icom", "IC-7300"),
        (1051, "Yaesu", "FTX-1"),
    ]


def test_ftx1_tuner_uses_documented_raw_cat_commands_through_hamlib(monkeypatch) -> None:
    controller = HamlibFtx1Controller("COM5", 38_400, 0.25, rig_model=1051)
    controller._identified = True
    controller.detected_radio_model = "Yaesu FTX-1"
    controller._ftx1_tuner_prefix = "10"
    commands = []
    monkeypatch.setattr(controller, "_command", lambda command: commands.append(command) or "No answer")

    assert controller.set_tuner_enabled(True)
    assert controller.start_tune()
    assert controller.set_tuner_enabled(False)
    assert commands == ["\\send_raw 0 AC101;", "\\send_raw 0 AC103;", "\\send_raw 0 AC100;"]


def test_ftx1_tuner_state_reports_active_and_ready(monkeypatch) -> None:
    controller = HamlibFtx1Controller("COM5", 38_400, 0.25, rig_model=1051)
    controller._identified = True
    controller.detected_radio_model = "Yaesu FTX-1"
    responses = iter(["AC103;", "AC101;"])
    monkeypatch.setattr(controller, "_command", lambda _command: next(responses))

    assert controller.tuner_reports_active_state
    assert controller.read_tuner_state() == 3
    assert controller.read_tuner_state() == 1
    assert controller._ftx1_tuner_prefix == "10"


def test_hamlib_reuses_existing_daemon_without_starting_a_duplicate(monkeypatch) -> None:
    class ExistingSocket:
        def __init__(self, responses: list[bytes]) -> None:
            self.responses = responses
            self.commands: list[bytes] = []
            self.closed = False

        def settimeout(self, _timeout: float) -> None:
            pass

        def sendall(self, data: bytes) -> None:
            self.commands.append(data)

        def recv(self, _size: int) -> bytes:
            return self.responses.pop(0)

        def close(self) -> None:
            self.closed = True

    existing = ExistingSocket([b"COM5\n", b"38400\n"])
    monkeypatch.setattr("wsjtx_autopilot.hamlib.socket.create_connection", lambda *_args, **_kwargs: existing)

    def duplicate_process(*_args, **_kwargs):
        raise AssertionError("a second rigctld must not be started")

    controller = HamlibFtx1Controller("COM5", 38_400, 0.25, process_factory=duplicate_process)
    assert controller.start()
    assert controller._process is None
    assert existing.commands == [b"\\get_conf rig_pathname\n", b"\\get_conf serial_speed\n"]
    controller._identified = True
    assert controller.is_ready
    controller.close()
    assert existing.closed


def test_hamlib_reuses_daemon_with_hamlib_472_key_value_config_replies(monkeypatch) -> None:
    class ExistingSocket:
        def __init__(self) -> None:
            self.responses = [b"rig_pathname=COM6\n", b"serial_speed=4800\n"]
            self.closed = False

        def settimeout(self, _timeout: float) -> None:
            pass

        def sendall(self, _data: bytes) -> None:
            pass

        def recv(self, _size: int) -> bytes:
            return self.responses.pop(0)

        def close(self) -> None:
            self.closed = True

    existing = ExistingSocket()
    monkeypatch.setattr("wsjtx_autopilot.hamlib.socket.create_connection", lambda *_args, **_kwargs: existing)

    controller = HamlibFtx1Controller("COM6", 4800, 0.25)

    assert controller.start()
    controller.close()
    assert existing.closed


def test_hamlib_refuses_existing_daemon_for_another_cat_port(monkeypatch) -> None:
    class ExistingSocket:
        def __init__(self) -> None:
            self.responses = [b"COM7\n", b"38400\n"]
            self.closed = False

        def settimeout(self, _timeout: float) -> None:
            pass

        def sendall(self, _data: bytes) -> None:
            pass

        def recv(self, _size: int) -> bytes:
            return self.responses.pop(0)

        def close(self) -> None:
            self.closed = True

    existing = ExistingSocket()
    monkeypatch.setattr("wsjtx_autopilot.hamlib.socket.create_connection", lambda *_args, **_kwargs: existing)

    controller = HamlibFtx1Controller("COM5", 38_400, 0.25)

    assert not controller.start()
    assert controller._socket is None
    assert existing.closed


def test_hamlib_detects_ftx1_from_real_cat_identity_before_vendor_commands(monkeypatch) -> None:
    controller = HamlibFtx1Controller("COM5", 38_400, 0.25, rig_model=1051)
    responses = {"f": "14074000", "\\get_info": "ID0840", "\\send_raw ; AC;": "AC001;",
                 "\\hamlib_version": "rigctl(d), Hamlib 4.7.2", "\\send_raw ; PC;": "PC2065;"}
    monkeypatch.setattr(controller, "_command", lambda command: responses[command])

    assert controller.identify()
    assert controller.detected_radio_model == "Yaesu FTX-1"
    assert controller.detected_cat_id == "ID0840"
    assert controller._ftx1_tuner_prefix == "00"

    commands = []
    monkeypatch.setattr(controller, "_command", lambda command: commands.append(command) or "No answer")
    assert controller.start_tune()
    assert commands == ["\\send_raw 0 AC003;"]


def test_hamlib_unknown_cat_identity_uses_only_generic_commands(monkeypatch) -> None:
    controller = HamlibFtx1Controller("COM5", 38_400, 0.25, rig_model=1051)
    responses = {"f": "14074000", "\\get_info": "ID9999"}
    monkeypatch.setattr(controller, "_command", lambda command: responses[command])

    assert controller.identify()
    assert controller.detected_radio_model == "Hamlib generic"
    assert not controller.is_ftx1

    commands = []
    monkeypatch.setattr(controller, "_command_ok", lambda command: commands.append(command) or True)
    assert controller.set_tuner_enabled(True)
    assert controller.start_tune()
    assert commands == ["U TUNER 1", "G TUNE"]


def test_hamlib_swr_trip_halts_tx_and_disarms_when_automatic_tune_is_disabled(monkeypatch) -> None:
    monkeypatch.setattr("wsjtx_autopilot.runtime._SWR_AUTOMATIC_RECOVERY_ENABLED", False)
    cat = FakeCat(35, alc=0.05, swr=2.5, power=20.0)
    transport = FakeTransport()
    control = WsjtxUdpControl(transport, 15, armed=True)
    runtime = AutopilotRuntime(
        AppConfig(
            ftx1_hamlib_enabled=True,
            ftx1_meter_poll_seconds=0.2,
            ftx1_swr_limit=2.0,
            ftx1_swr_trip_samples=2,
        ),
        control=control,
        ftx1_band_drive=FTX1BandDriveController(cat),
    )
    runtime.current_tx_audio_attenuation = 100
    runtime.handle(heartbeat(), NOW, ENDPOINT)
    runtime.handle(status(14_074_000, transmitting=True), NOW, ENDPOINT)
    transport.sent.clear()

    runtime.handle(None, NOW + timedelta(seconds=2), ENDPOINT)
    runtime.handle(None, NOW + timedelta(seconds=2.3), ENDPOINT)

    assert not control.armed
    assert runtime._hamlib_swr_fault_latched
    assert runtime._swr_recovery is None
    assert runtime.antenna_safety_level == "fault"
    assert "automatic tune disabled" in runtime.last_qso_notice
    assert "accord automatique désactivé" in "\n".join(runtime.antenna_safety_events)
    assert any(parse_datagram(data).header.packet_type == 8 for data, _ in transport.sent)


def test_hamlib_ptt_timeout_requires_radio_confirmation_even_if_wsjtx_is_in_rx() -> None:
    cat = FakeHamlibCat()
    cat.stop_transmit = lambda: False  # type: ignore[method-assign]
    cat.read_ptt = lambda: None  # type: ignore[method-assign]
    transport = FakeTransport()
    control = WsjtxUdpControl(transport, 15, armed=True)
    runtime = AutopilotRuntime(
        AppConfig(),
        control=control,
        ftx1_band_drive=FTX1BandDriveController(cat),
    )
    runtime.handle(heartbeat(), NOW, ENDPOINT)
    runtime.handle(status(14_074_000, transmitting=False), NOW, ENDPOINT)
    transport.sent.clear()

    assert not runtime._halt_tx("WSJT-X", "remote engaged another station")
    assert runtime.ptt_unconfirmed
    control.disarm("operator")
    assert not runtime.arm_control()
    cat.read_ptt = lambda: False
    assert runtime.arm_control()
    assert not runtime.ptt_unconfirmed
    assert parse_datagram(transport.sent[-1][0]).header.packet_type == 8


def test_hamlib_identification_timeout_blocks_arm_when_swr_protection_is_enabled() -> None:
    cat = FakeHamlibCat()
    cat.identify = lambda: False  # type: ignore[attr-defined]
    transport = FakeTransport()
    control = WsjtxUdpControl(transport, 15, armed=False)
    runtime = AutopilotRuntime(
        AppConfig(
            ftx1_cat2_enabled=True,
            ftx1_hamlib_enabled=True,
            ftx1_alc_control_enabled=True,
            ftx1_swr_protection_enabled=True,
        ),
        control=control,
        ftx1_band_drive=FTX1BandDriveController(cat),
    )

    assert not runtime.arm_control()
    assert not control.armed
    assert runtime.antenna_safety_level == "fault"
    assert runtime.last_qso_notice.startswith("SWR SAFETY UNAVAILABLE")


def test_uncertain_swr_capability_blocks_arm_when_swr_protection_is_enabled() -> None:
    cat = FakeHamlibCat()
    cat.identify = lambda: True  # type: ignore[attr-defined]
    cat.swr_protection_capability = lambda: "uncertain"  # type: ignore[attr-defined]
    transport = FakeTransport()
    control = WsjtxUdpControl(transport, 15, armed=False)
    runtime = AutopilotRuntime(
        AppConfig(
            ftx1_cat2_enabled=True,
            ftx1_hamlib_enabled=True,
            ftx1_swr_protection_enabled=True,
        ),
        control=control,
        ftx1_band_drive=FTX1BandDriveController(cat),
    )

    assert not runtime.arm_control()
    assert not control.armed
    assert runtime.antenna_safety_level == "fault"
    assert "numeric SWR measurement unavailable" in runtime.last_qso_notice


def test_numeric_swr_capability_allows_arm_when_swr_protection_is_enabled() -> None:
    cat = FakeHamlibCat()
    cat.identify = lambda: True  # type: ignore[attr-defined]
    cat.swr_protection_capability = lambda: "numeric"  # type: ignore[attr-defined]
    transport = FakeTransport()
    control = WsjtxUdpControl(transport, 15, armed=False)
    runtime = AutopilotRuntime(
        AppConfig(
            ftx1_cat2_enabled=True,
            ftx1_hamlib_enabled=True,
            ftx1_swr_protection_enabled=True,
        ),
        control=control,
        ftx1_band_drive=FTX1BandDriveController(cat),
    )

    assert runtime.arm_control()
    assert control.armed
    assert runtime.antenna_safety_level == "ok"


def test_low_power_swr_sample_does_not_trip_protection() -> None:
    cat = FakeCat(35, alc=0.05, swr=9.9, power=0.0)
    transport = FakeTransport()
    control = WsjtxUdpControl(transport, 15, armed=True)
    runtime = AutopilotRuntime(
        AppConfig(
            ftx1_hamlib_enabled=True,
            ftx1_meter_poll_seconds=0.2,
            ftx1_swr_limit=2.0,
            ftx1_swr_trip_samples=1,
        ),
        control=control,
        ftx1_band_drive=FTX1BandDriveController(cat),
    )
    runtime.handle(heartbeat(), NOW, ENDPOINT)
    runtime.handle(status(14_074_000, transmitting=True), NOW, ENDPOINT)
    transport.sent.clear()

    runtime.handle(None, NOW + timedelta(seconds=2), ENDPOINT)

    assert control.armed
    assert not runtime._hamlib_swr_fault_latched
    assert runtime._swr_recovery is None
    assert runtime._hamlib_high_swr_samples == 0
    assert not any(parse_datagram(data).header.packet_type == 8 for data, _ in transport.sent)


class FakeTuneCat(FakeCat):
    def __init__(self, powers: list[float], swrs: list[float]) -> None:
        super().__init__(35, alc=0.05, swr=swrs[0], power=powers[0])
        self._tune_powers = list(powers)
        self._tune_swrs = list(swrs)

    def read_power(self) -> float:
        self.power_reads += 1
        if self.tune_started and self._tune_powers:
            self.power = self._tune_powers.pop(0)
        return self.power

    def read_swr(self) -> float:
        if self.tune_started and self._tune_swrs:
            self.swr = self._tune_swrs.pop(0)
        return self.swr


class FakeFtx1TuneCat(FakeTuneCat):
    tuner_reports_active_state = True

    def __init__(self, powers: list[float], swrs: list[float], states: list[int]) -> None:
        super().__init__(powers, swrs)
        self._tuner_states = list(states)
        self._last_tuner_state = 1

    def read_ptt(self) -> bool:
        return False

    def read_tuner_state(self) -> int:
        if self._tuner_states:
            self._last_tuner_state = self._tuner_states.pop(0)
        return self._last_tuner_state

    def read_rf_power_fraction(self) -> float:
        return 0.05 if self._last_tuner_state == 3 else self.rf_power_fraction


class FailingPttOffTuneCat(FakeTuneCat):
    def stop_transmit(self) -> bool:
        return False

    def read_ptt(self) -> bool | None:
        return None


def test_swr_recovery_waits_for_both_wsjtx_and_hardware_rx_after_ptt_timeout(monkeypatch) -> None:
    monkeypatch.setattr("wsjtx_autopilot.runtime._SWR_AUTOMATIC_RECOVERY_ENABLED", True)
    cat = FailingPttOffTuneCat([5.0, 5.0, 0.0], [1.5, 1.4, 1.4])
    transport = FakeTransport()
    control = WsjtxUdpControl(transport, 15, armed=True)
    runtime = AutopilotRuntime(
        AppConfig(ftx1_hamlib_enabled=True, ftx1_swr_limit=2.0),
        control=control,
        ftx1_band_drive=FTX1BandDriveController(cat),
    )
    runtime.handle(heartbeat(), NOW, ENDPOINT)
    runtime.handle(status(14_074_000, transmitting=True), NOW, ENDPOINT)

    runtime._trip_hamlib_swr(2.5, NOW)

    assert runtime._swr_recovery is not None
    assert runtime._swr_recovery.phase == "wait_rx"
    assert control.armed
    runtime.handle(status(14_074_000, transmitting=False), NOW + timedelta(seconds=1.3), ENDPOINT)
    assert not cat.tune_started and runtime.ptt_unconfirmed
    cat.read_ptt = lambda: False
    runtime.handle(None, NOW + timedelta(seconds=2.3), ENDPOINT)
    assert not runtime.ptt_unconfirmed
    assert cat.tune_started
    assert runtime._swr_recovery is not None
    assert runtime._swr_recovery.phase == "tuning"


def test_swr_tune_success_restores_power_and_keeps_control_armed(monkeypatch) -> None:
    monkeypatch.setattr("wsjtx_autopilot.runtime._SWR_AUTOMATIC_RECOVERY_ENABLED", True)
    cat = FakeTuneCat([5.0, 5.0, 0.0], [1.5, 1.4, 1.4])
    transport = FakeTransport()
    control = WsjtxUdpControl(transport, 15, armed=True)
    runtime = AutopilotRuntime(
        AppConfig(ftx1_hamlib_enabled=True, ftx1_swr_limit=2.0, ftx1_swr_trip_samples=1),
        control=control,
        ftx1_band_drive=FTX1BandDriveController(cat),
    )
    runtime.handle(heartbeat(), NOW, ENDPOINT)
    runtime.handle(status(14_074_000, transmitting=True), NOW, ENDPOINT)
    runtime._trip_hamlib_swr(2.5, NOW)
    runtime.handle(status(14_074_000), NOW + timedelta(seconds=1), ENDPOINT)
    runtime.handle(None, NOW + timedelta(seconds=1.3), ENDPOINT)
    runtime.handle(None, NOW + timedelta(seconds=1.9), ENDPOINT)
    runtime.handle(None, NOW + timedelta(seconds=2.5), ENDPOINT)
    runtime.handle(None, NOW + timedelta(seconds=3.1), ENDPOINT)

    assert cat.tune_started
    assert cat.restored_power == [0.5]
    assert runtime._swr_recovery is None
    assert not runtime._hamlib_swr_fault_latched
    assert control.armed
    assert runtime.antenna_safety_level == "warning"
    assert "Accord réussi" in "\n".join(runtime.antenna_safety_events)


def test_ftx1_swr_tune_uses_ac_state_and_never_writes_temporary_five_watts(monkeypatch) -> None:
    monkeypatch.setattr("wsjtx_autopilot.runtime._SWR_AUTOMATIC_RECOVERY_ENABLED", True)
    cat = FakeFtx1TuneCat(
        [1.2, 3.0, 4.0, 0.0],
        [5.0, 1.49, 1.56, 1.0],
        [3, 3, 3, 1],
    )
    control = WsjtxUdpControl(FakeTransport(), 15, armed=True)
    runtime = AutopilotRuntime(
        AppConfig(ftx1_hamlib_enabled=True, ftx1_swr_limit=2.0, ftx1_swr_trip_samples=1),
        control=control,
        ftx1_band_drive=FTX1BandDriveController(cat),
    )
    runtime.handle(heartbeat(), NOW, ENDPOINT)
    runtime.handle(status(21_074_000, transmitting=True), NOW, ENDPOINT)
    runtime._trip_hamlib_swr(2.5, NOW)
    runtime.handle(status(21_074_000), NOW + timedelta(seconds=1), ENDPOINT)
    for seconds in (2.2, 2.5, 2.8, 3.1, 3.7):
        runtime.handle(None, NOW + timedelta(seconds=seconds), ENDPOINT)

    assert runtime._swr_recovery is None
    assert runtime._swr_excluded_bands == set()
    assert control.armed
    assert cat.restored_power == []
    assert "restaurée automatiquement à 50 W" in "\n".join(runtime.antenna_safety_events)


def test_ftx1_ignores_early_stale_tuner_completion_until_rf_is_observed(monkeypatch) -> None:
    monkeypatch.setattr("wsjtx_autopilot.runtime._SWR_AUTOMATIC_RECOVERY_ENABLED", True)
    cat = FakeFtx1TuneCat(
        [0.0, 0.0, 1.2, 3.0, 0.0],
        [5.0, 5.0, 1.60, 1.50, 1.0],
        [3, 1, 3, 3, 1],
    )
    control = WsjtxUdpControl(FakeTransport(), 15, armed=True)
    runtime = AutopilotRuntime(
        AppConfig(ftx1_hamlib_enabled=True, ftx1_swr_limit=2.0, ftx1_swr_trip_samples=1),
        control=control,
        ftx1_band_drive=FTX1BandDriveController(cat),
    )
    runtime.handle(heartbeat(), NOW, ENDPOINT)
    runtime.handle(status(21_074_000, transmitting=True), NOW, ENDPOINT)
    runtime._trip_hamlib_swr(2.5, NOW)
    runtime.handle(status(21_074_000), NOW + timedelta(seconds=1), ENDPOINT)

    runtime.handle(None, NOW + timedelta(seconds=1.3), ENDPOINT)
    runtime.handle(None, NOW + timedelta(seconds=1.9), ENDPOINT)

    assert runtime._swr_recovery is not None
    assert runtime._swr_recovery.phase == "tuning"
    assert control.armed

    for seconds in (2.5, 2.8, 3.1, 3.7):
        runtime.handle(None, NOW + timedelta(seconds=seconds), ENDPOINT)

    assert runtime._swr_recovery is None
    assert runtime._swr_excluded_bands == set()
    assert control.armed


@pytest.mark.parametrize("samples", [
    [5.0, 1.03889], [1.48846, 5.0], [1.625, 5.0],  # 15, 20 and 40 m, 2026-12-26
    [1.2], [None, 5.0], [5.0, 1.2, None],
])
def test_ftx1_inconclusive_tune_preserves_band_and_stays_disarmed(samples):
    cat = FakeFtx1TuneCat([10.5] * len(samples) + [0.0], samples + [1.0], [3] * len(samples) + [1])
    runtime = _recovery_runtime(cat)
    runtime._swr_excluded_bands.add("30m")
    runtime.handle(status(14_074_000), NOW + timedelta(seconds=1), ENDPOINT)
    for seconds in (2.2, 2.5, 2.8, 3.1, 3.7, 4.3):
        runtime.handle(None, NOW + timedelta(seconds=seconds), ENDPOINT)
    assert runtime._swr_excluded_bands == {"30m"}
    assert runtime._pending_dial_frequency is None and runtime._swr_recovery is None
    assert runtime._hamlib_swr_fault_latched and not runtime.control.armed
    assert cat.tune_start_count == 1 and cat.tuner_enabled
    assert "bande conservée" in runtime.last_qso_notice
    if len(samples) == 2 and None not in samples:
        assert "contradictoires" in runtime.last_qso_notice


def test_ftx1_confirmed_high_swr_waits_for_stable_rx_then_excludes_and_moves():
    cat = FakeFtx1TuneCat([5.0, 5.0, 5.0, 0.0], [1.5, 2.0, 2.7, 1.0], [3, 3, 3, 1])
    runtime = _recovery_runtime(cat, bands=("20m", "15m"))
    runtime.handle(status(14_074_000), NOW + timedelta(seconds=1), ENDPOINT)
    for seconds in (2.2, 2.5, 2.8, 3.1):
        runtime.handle(None, NOW + timedelta(seconds=seconds), ENDPOINT)
    assert not runtime._swr_excluded_bands and runtime._pending_dial_frequency is None
    assert runtime._swr_recovery.phase == "tuning"
    runtime.handle(None, NOW + timedelta(seconds=3.7), ENDPOINT)
    assert runtime._swr_excluded_bands == {"20m"}
    assert runtime._pending_dial_frequency.band == "15m"
    assert runtime._swr_recovery.phase == "changing_band" and runtime.control.armed
    assert cat.tune_start_count == 1


def test_ftx1_transient_ready_during_sweep_does_not_exclude_or_mix_samples():
    cat = FakeFtx1TuneCat(
        [5.0, 5.0, 5.0, 0.0, 5.0, 5.0, 0.0],
        [5.0, 5.0, 5.0, 1.0, 1.3, 1.2, 1.0],
        [3, 3, 3, 1, 3, 3, 1],
    )
    runtime = _recovery_runtime(cat)
    runtime.handle(status(14_074_000), NOW + timedelta(seconds=1), ENDPOINT)
    for seconds in (2.2, 2.5, 2.8, 3.1, 3.4, 3.7, 4.0, 4.6):
        runtime.handle(None, NOW + timedelta(seconds=seconds), ENDPOINT)
    assert runtime._swr_recovery is None and not runtime._swr_excluded_bands
    assert runtime.control.armed and not runtime._hamlib_swr_fault_latched
    assert cat.tune_start_count == 1 and cat.tuner_enabled


@pytest.mark.parametrize("ptt", [True, None])
def test_ftx1_no_swr_decision_until_hardware_ptt_confirms_rx(monkeypatch, ptt):
    cat = FakeFtx1TuneCat([5.0, 5.0, 5.0, 0.0], [1.4, 1.3, 1.2, 1.0], [3, 3, 3, 1])
    runtime = _recovery_runtime(cat)
    runtime.handle(status(14_074_000), NOW + timedelta(seconds=1), ENDPOINT)
    monkeypatch.setattr(cat, "read_ptt", lambda: ptt)
    for seconds in (2.2, 2.5, 2.8, 3.1, 3.7):
        runtime.handle(None, NOW + timedelta(seconds=seconds), ENDPOINT)
    assert runtime._swr_recovery.phase == "tuning" and runtime._hamlib_swr_fault_latched
    runtime.handle(None, NOW + timedelta(seconds=16.5), ENDPOINT)
    assert not runtime.control.armed and not runtime._swr_excluded_bands
    assert runtime._pending_dial_frequency is None and not cat.tuner_enabled


@pytest.mark.parametrize("gap", [0.0, None, float("nan"), float("inf")])
def test_ftx1_no_confirmation_across_a_carrier_gap(gap):
    cat = FakeFtx1TuneCat([5.0, gap, 5.0, 0.0], [1.4, 1.2, 1.3, 1.0], [3, 3, 3, 1])
    runtime = _recovery_runtime(cat)
    runtime.handle(status(14_074_000), NOW + timedelta(seconds=1), ENDPOINT)
    for seconds in (2.2, 2.5, 2.8, 3.1, 3.7):
        runtime.handle(None, NOW + timedelta(seconds=seconds), ENDPOINT)
    assert not runtime.control.armed and not runtime._swr_excluded_bands
    assert "insuffisantes" in runtime.last_qso_notice


@pytest.mark.parametrize("final_pair,expected", [
    ((1.45962, 1.03889), "resume"),
    ((3.2549, 5.0), "exclude"),
    ((5.0, 1.03889), "hold"),
])
def test_ftx1_carrier_drops_before_tuner_reports_ready(final_pair, expected):
    # FTX-1 on 15 m, 2026-12-26. AC still indicated tuning on the first zero-watt poll.
    cat = FakeFtx1TuneCat(
        [10.52, 10.52, 10.88, 0.0, 0.0, 0.0, 0.0],
        [1.46538, *final_pair, 1.0, 1.0, 1.0, 1.0], [3, 3, 3, 3, 1, 1, 1],
    )
    runtime = _recovery_runtime(cat, bands=("20m", "10m"))
    runtime.handle(status(14_074_000), NOW + timedelta(seconds=1), ENDPOINT)
    for elapsed in (5.68, 5.94, 6.25, 6.56, 6.87, 7.12):
        runtime.handle(None, NOW + timedelta(seconds=1 + elapsed), ENDPOINT)
        assert runtime._swr_recovery.phase == "tuning" and not runtime._swr_excluded_bands
    runtime.handle(None, NOW + timedelta(seconds=8.38), ENDPOINT)
    assert cat.tune_start_count == 1
    if expected == "resume":
        assert runtime.control.armed and runtime._swr_recovery is None
        assert "1.46 → 1.04" in runtime.last_qso_notice
        assert not runtime._swr_excluded_bands and runtime._band_resume_at > NOW + timedelta(seconds=8.38)
    elif expected == "exclude":
        assert runtime._swr_excluded_bands == {"20m"} and runtime._pending_dial_frequency.band == "10m"
    else:
        assert not runtime.control.armed and not runtime._swr_excluded_bands
        assert "contradictoires" in runtime.last_qso_notice


@pytest.mark.parametrize("state,delay", [(3, 1.1), (None, 0.6), (0, 0.6), (2, 0.6)])
def test_ftx1_stale_or_unknown_tuner_transition_invalidates_rf_pair(state, delay):
    cat = FakeFtx1TuneCat([5.0, 5.0, 0.0, 0.0], [1.3, 1.4, 1.0, 1.0], [3, 3, state, 1])
    runtime = _recovery_runtime(cat)
    runtime.handle(status(14_074_000), NOW + timedelta(seconds=1), ENDPOINT)
    for seconds in (2.1, 2.4, 2.7, 2.4 + delay, 3.0 + delay):
        runtime.handle(None, NOW + timedelta(seconds=seconds), ENDPOINT)
    assert not runtime.control.armed and not runtime._swr_excluded_bands
    assert "insuffisantes" in runtime.last_qso_notice


def test_ftx1_fast_poll_captures_two_good_readings_at_end_of_sweep():
    cat = FakeFtx1TuneCat([5.0, 5.0, 5.0, 0.0], [5.0, 1.3, 1.2, 1.0], [3, 3, 3, 1])
    runtime = _recovery_runtime(cat)
    runtime.handle(status(14_074_000), NOW + timedelta(seconds=1), ENDPOINT)
    for seconds in (2.2, 2.45, 2.7, 3.0, 3.25):
        runtime.handle(None, NOW + timedelta(seconds=seconds), ENDPOINT)
    assert runtime._swr_recovery.phase == "tuning"
    runtime.handle(None, NOW + timedelta(seconds=3.5), ENDPOINT)
    assert runtime.control.armed and runtime._swr_recovery is None
    assert "1.30 → 1.20" in runtime.last_qso_notice


def test_swr_tune_accepts_low_final_sample_after_high_sweep(monkeypatch) -> None:
    monkeypatch.setattr("wsjtx_autopilot.runtime._SWR_AUTOMATIC_RECOVERY_ENABLED", True)
    cat = FakeTuneCat([5.0, 5.0, 5.0, 5.0, 0.0], [5.0, 5.0, 1.2, 1.2, 1.2])
    control = WsjtxUdpControl(FakeTransport(), 15, armed=True)
    runtime = AutopilotRuntime(
        AppConfig(ftx1_hamlib_enabled=True, ftx1_swr_limit=2.0, ftx1_swr_trip_samples=1),
        control=control,
        ftx1_band_drive=FTX1BandDriveController(cat),
    )
    runtime.handle(heartbeat(), NOW, ENDPOINT)
    runtime.handle(status(14_074_000, transmitting=True), NOW, ENDPOINT)
    runtime._trip_hamlib_swr(2.5, NOW)
    runtime.handle(status(14_074_000), NOW + timedelta(seconds=1), ENDPOINT)
    for seconds in (1.3, 1.9, 2.5, 3.1, 3.7):
        runtime.handle(None, NOW + timedelta(seconds=seconds), ENDPOINT)

    assert runtime._swr_recovery is None
    assert runtime._swr_excluded_bands == set()
    assert cat.tune_start_count == 1
    assert control.armed


def test_swr_tune_does_not_accept_one_isolated_low_sample(monkeypatch) -> None:
    monkeypatch.setattr("wsjtx_autopilot.runtime._SWR_AUTOMATIC_RECOVERY_ENABLED", True)
    cat = FakeTuneCat(
        [5.0, 5.0, 5.0, 0.0, 5.0, 5.0, 0.0],
        [5.0, 5.0, 5.0, 5.0, 1.3, 1.2, 1.2],
    )
    control = WsjtxUdpControl(FakeTransport(), 15, armed=True)
    runtime = AutopilotRuntime(
        AppConfig(ftx1_hamlib_enabled=True, ftx1_swr_limit=2.0, ftx1_swr_trip_samples=1),
        control=control,
        ftx1_band_drive=FTX1BandDriveController(cat),
    )
    runtime.handle(heartbeat(), NOW, ENDPOINT)
    runtime.handle(status(14_074_000, transmitting=True), NOW, ENDPOINT)
    runtime._trip_hamlib_swr(2.5, NOW)
    runtime.handle(status(14_074_000), NOW + timedelta(seconds=1), ENDPOINT)
    for seconds in (1.3, 1.9, 2.5, 3.1, 3.4, 4.0, 4.6):
        runtime.handle(None, NOW + timedelta(seconds=seconds), ENDPOINT)

    assert runtime._swr_recovery is None
    assert runtime._swr_excluded_bands == {"20m"}
    assert cat.tune_start_count == 1
    assert not control.armed


def test_tune_that_never_produces_rf_stops_without_excluding_band(monkeypatch) -> None:
    monkeypatch.setattr("wsjtx_autopilot.runtime._SWR_AUTOMATIC_RECOVERY_ENABLED", True)
    cat = FakeTuneCat([0.0, 0.0, 0.0], [1.0, 1.0, 1.0])
    transport = FakeTransport()
    control = WsjtxUdpControl(transport, 15, armed=True)
    runtime = AutopilotRuntime(
        AppConfig(
            ftx1_hamlib_enabled=True,
            ftx1_swr_limit=2.0,
            allowed_auto_hop_bands=("20m", "15m"),
        ),
        control=control,
        ftx1_band_drive=FTX1BandDriveController(cat),
    )
    runtime.handle(heartbeat(), NOW, ENDPOINT)
    runtime.handle(status(14_074_000, transmitting=True), NOW, ENDPOINT)
    runtime._trip_hamlib_swr(2.5, NOW)
    runtime.handle(status(14_074_000), NOW + timedelta(seconds=1), ENDPOINT)
    runtime.handle(None, NOW + timedelta(seconds=1.3), ENDPOINT)
    runtime.handle(None, NOW + timedelta(seconds=4.2), ENDPOINT)

    assert runtime._swr_recovery is None
    assert runtime._swr_excluded_bands == set()
    assert not control.armed
    assert "accord automatique non démarré" in runtime.last_qso_notice


def test_failed_swr_tune_excludes_band_and_resumes_on_next_band_without_retune(monkeypatch) -> None:
    monkeypatch.setattr("wsjtx_autopilot.runtime._SWR_AUTOMATIC_RECOVERY_ENABLED", True)
    cat = FakeTuneCat(
        [5.0, 5.0, 0.0, 5.0, 5.0, 0.0],
        [2.6, 2.4, 2.4, 1.5, 1.4, 1.4],
    )
    transport = FakeTransport()
    control = WsjtxUdpControl(transport, 15, armed=True)
    runtime = AutopilotRuntime(
        AppConfig(
            ftx1_hamlib_enabled=True,
            ftx1_swr_limit=2.0,
            allowed_auto_hop_bands=("20m", "15m"),
        ),
        control=control,
        ftx1_band_drive=FTX1BandDriveController(cat),
    )
    runtime.handle(heartbeat(), NOW, ENDPOINT)
    runtime.handle(status(14_074_000, transmitting=True), NOW, ENDPOINT)
    runtime._trip_hamlib_swr(2.5, NOW)
    runtime.handle(status(14_074_000), NOW + timedelta(seconds=1), ENDPOINT)
    for seconds in (1.3, 1.9, 2.5, 2.8, 3.4, 4.0):
        runtime.handle(None, NOW + timedelta(seconds=seconds), ENDPOINT)

    assert "20m" in runtime._swr_excluded_bands
    assert runtime._pending_dial_frequency is not None
    assert runtime._pending_dial_frequency.band == "15m"

    runtime.handle(status(21_074_000), NOW + timedelta(seconds=4.3), ENDPOINT)

    assert runtime._swr_recovery is None
    assert cat.tune_start_count == 1
    assert control.armed
    assert runtime.antenna_safety_level == "warning"
    events = "\n".join(runtime.antenna_safety_events)
    assert "Bande 20m exclue" in events
    assert "Bande 15m confirmée, reprise sans nouvel accord automatique" in events


def test_unrecoverable_swr_disarms_and_sets_red_fault(monkeypatch) -> None:
    monkeypatch.setattr("wsjtx_autopilot.runtime._SWR_AUTOMATIC_RECOVERY_ENABLED", True)
    cat = FakeTuneCat(
        [5.0, 5.0, 0.0, 5.0, 5.0, 0.0],
        [2.8, 2.7, 2.7, 2.8, 2.7, 2.7],
    )
    transport = FakeTransport()
    control = WsjtxUdpControl(transport, 15, armed=True)
    runtime = AutopilotRuntime(
        AppConfig(
            ftx1_hamlib_enabled=True,
            ftx1_swr_limit=2.0,
            allowed_auto_hop_bands=("20m",),
        ),
        control=control,
        ftx1_band_drive=FTX1BandDriveController(cat),
    )
    runtime.handle(heartbeat(), NOW, ENDPOINT)
    runtime.handle(status(14_074_000, transmitting=True), NOW, ENDPOINT)
    runtime._trip_hamlib_swr(2.5, NOW)
    runtime.handle(status(14_074_000), NOW + timedelta(seconds=1), ENDPOINT)
    for seconds in (1.3, 1.9, 2.5, 2.8, 3.4, 4.0):
        runtime.handle(None, NOW + timedelta(seconds=seconds), ENDPOINT)

    assert runtime._swr_recovery is None
    assert not control.armed
    assert runtime.antenna_safety_level == "fault"
    assert runtime.last_qso_notice.startswith("SWR SAFETY FINAL")
    assert "ARRÊT DÉFINITIF" in "\n".join(runtime.antenna_safety_events)


def test_operator_swr_reset_clears_session_fault_and_rearms_without_tune() -> None:
    cat = FakeCat()
    control = WsjtxUdpControl(FakeTransport(), 15, armed=False)
    runtime = AutopilotRuntime(
        AppConfig(ftx1_hamlib_enabled=True, allowed_auto_hop_bands=("80m", "40m", "20m", "15m")),
        control=control,
        ftx1_band_drive=FTX1BandDriveController(cat),
    )
    runtime.handle(status(14_074_000), NOW, ENDPOINT)
    runtime._swr_excluded_bands.update({"80m", "40m", "20m", "15m"})
    runtime._hamlib_swr_fault_latched = True
    runtime._hamlib_high_swr_samples = 2
    runtime.antenna_safety_level = "fault"
    runtime.antenna_safety_events.append("12:00:00  ARRÊT DÉFINITIF")
    runtime.last_qso_notice = "SWR SAFETY FINAL - aucune bande autorisée utilisable - AutoPilot disarmed"

    assert runtime.reset_swr_safety_and_rearm()

    assert control.armed
    assert runtime._swr_excluded_bands == set()
    assert not runtime._hamlib_swr_fault_latched
    assert runtime._hamlib_high_swr_samples == 0
    assert runtime._swr_recovery is None
    assert runtime.antenna_safety_level == "ok"
    assert runtime.antenna_safety_events == []
    assert runtime.last_qso_notice == ""
    assert cat.tune_start_count == 0


def test_operator_swr_reset_is_refused_while_transmitting() -> None:
    control = WsjtxUdpControl(FakeTransport(), 15, armed=False)
    runtime = AutopilotRuntime(AppConfig(), control=control)
    runtime.handle(status(14_074_000, transmitting=True), NOW, ENDPOINT)
    runtime._swr_excluded_bands.add("20m")
    runtime._hamlib_swr_fault_latched = True
    runtime.antenna_safety_level = "fault"

    assert not runtime.reset_swr_safety_and_rearm()

    assert not control.armed
    assert runtime._swr_excluded_bands == {"20m"}
    assert runtime._hamlib_swr_fault_latched
    assert runtime.antenna_safety_level == "fault"
    assert runtime.last_qso_notice == "SWR RESET REFUSED - transmission active"


def test_non_ftx1_runtime_is_unchanged() -> None:
    runtime = AutopilotRuntime(AppConfig())
    assert runtime.ftx1_band_drive is None
    assert not runtime.save_ftx1_current_band_profile()


def test_save_current_band_updates_confirmed_band_profile_only() -> None:
    cat = FakeCat(30)
    controller = FTX1BandDriveController(cat)
    runtime = AutopilotRuntime(AppConfig(), ftx1_band_drive=controller)
    runtime.current_tx_audio_attenuation = 24
    runtime.handle(status(14_074_000), NOW, ENDPOINT)

    assert runtime.save_ftx1_current_band_profile()

    assert controller.profiles["20m"].usb_mod_gain == 0
    assert controller.profiles["20m"].tx_audio_attenuation == 24
    assert "40m" not in controller.profiles


def test_save_current_band_refuses_pending_band_or_attenuation_changes() -> None:
    controller = FTX1BandDriveController(FakeCat(30))
    runtime = AutopilotRuntime(AppConfig(), ftx1_band_drive=controller)
    runtime.current_tx_audio_attenuation = 24
    runtime.handle(status(14_074_000), NOW, ENDPOINT)
    runtime._pending_dial_frequency = PendingDialFrequency("WSJT-X", 7_074_000, "40m", NOW + timedelta(seconds=5), "20m")

    assert not runtime.save_ftx1_current_band_profile()
    assert controller.profiles == {}

    runtime._pending_dial_frequency = None
    runtime.pending_tx_audio_attenuation = 25
    assert not runtime.save_ftx1_current_band_profile()
    assert controller.profiles == {}


def test_forced_hop_restores_destination_profile_and_waits_for_attenuation_confirmation() -> None:
    cat = FakeCat(35)
    transport = FakeTransport()
    controller = FTX1BandDriveController(cat, {
        "20m": {"usb_mod_gain": 35, "tx_audio_attenuation": 118},
        "40m": {"usb_mod_gain": 32, "tx_audio_attenuation": 145},
    })
    runtime = AutopilotRuntime(
        AppConfig(
            candidate_collection_seconds=0,
            ftx1_auto_apply_band_profiles=True,
            forced_band_hopping_enabled=True,
            forced_band_hop_bands=("20m", "40m"),
            forced_band_hop_interval_minutes=10,
            forced_band_hop_settle_seconds=5,
        ),
        control=WsjtxUdpControl(transport, 15, armed=True),
        ftx1_band_drive=controller,
    )
    runtime.current_tx_audio_attenuation = 118
    runtime.handle(heartbeat(), NOW, ENDPOINT)
    runtime.handle(status(14_074_000), NOW, ENDPOINT)
    transport.sent.clear()

    runtime.handle(None, NOW + timedelta(minutes=10), ENDPOINT)
    assert parse_datagram(transport.sent[-1][0]).header.packet_type == 20
    runtime.handle(status(7_074_000), NOW + timedelta(minutes=10, seconds=1), ENDPOINT)

    assert cat.gains == []
    assert parse_datagram(transport.sent[-1][0]).header.packet_type == 21
    assert runtime.pending_tx_audio_attenuation == 145
    assert runtime._band_resume_at is None

    runtime.handle(TxAudioAttenuationStatePacket(PacketHeader(3, 1, "WSJT-X"), 144), NOW + timedelta(minutes=10, seconds=2), ENDPOINT)
    assert runtime.pending_tx_audio_attenuation == 145
    assert runtime._band_resume_at is None
    cq = DecodePacket(PacketHeader(3, 2, "WSJT-X"), True, NOW.time(), -8, 0.2, 900, "~", "CQ OH2ZZ KP20", False, False)
    assert runtime.handle(cq, NOW + timedelta(minutes=10, seconds=2), ENDPOINT) is None

    runtime.handle(TxAudioAttenuationStatePacket(PacketHeader(3, 1, "WSJT-X"), 145), NOW + timedelta(minutes=10, seconds=3), ENDPOINT)
    assert runtime.pending_tx_audio_attenuation is None
    ready_at = NOW + timedelta(minutes=10, seconds=3)
    assert runtime._band_resume_at == ready_at + timedelta(seconds=5)
    assert runtime.handle(None, ready_at + timedelta(seconds=1), ENDPOINT) is None
    assert runtime.handle(None, ready_at + timedelta(seconds=5), ENDPOINT) is not None


def test_forced_hop_blocks_calls_when_destination_profile_is_missing() -> None:
    cat = FakeCat(35)
    transport = FakeTransport()
    controller = FTX1BandDriveController(cat, {"20m": {"usb_mod_gain": 35, "tx_audio_attenuation": 118}})
    runtime = AutopilotRuntime(
        AppConfig(
            candidate_collection_seconds=0,
            ftx1_auto_apply_band_profiles=True,
            forced_band_hopping_enabled=True,
            forced_band_hop_bands=("20m", "40m"),
            forced_band_hop_interval_minutes=10,
        ),
        control=WsjtxUdpControl(transport, 15, armed=True),
        ftx1_band_drive=controller,
    )
    runtime.current_tx_audio_attenuation = 118
    runtime.handle(heartbeat(), NOW, ENDPOINT)
    runtime.handle(status(14_074_000), NOW, ENDPOINT)
    transport.sent.clear()
    runtime.handle(None, NOW + timedelta(minutes=10), ENDPOINT)
    runtime.handle(status(7_074_000), NOW + timedelta(minutes=10, seconds=1), ENDPOINT)
    cq = DecodePacket(PacketHeader(3, 2, "WSJT-X"), True, NOW.time(), -8, 0.2, 900, "~", "CQ OH2ZZ KP20", False, False)

    assert runtime._blocked_band_drive_change is not None
    assert runtime.handle(cq, NOW + timedelta(minutes=10, seconds=2), ENDPOINT) is None
    assert not any(parse_datagram(data).header.packet_type == 0 for data, _ in transport.sent)

    runtime.control.disarm("operator retry", source="test")
    assert runtime.arm_control()
    assert runtime._blocked_band_drive_change is None


def test_failed_hamlib_band_change_preserves_current_candidates() -> None:
    cat = FakeHamlibCat()
    cat.set_frequency = lambda _frequency: False  # type: ignore[method-assign]
    runtime = AutopilotRuntime(
        AppConfig(candidate_collection_seconds=10),
        control=WsjtxUdpControl(FakeTransport(), 15, armed=True),
        ftx1_band_drive=FTX1BandDriveController(cat),
    )
    runtime.handle(heartbeat(), NOW, ENDPOINT)
    runtime.handle(status(14_074_000), NOW, ENDPOINT)
    runtime.handle(
        DecodePacket(
            PacketHeader(3, 2, "WSJT-X"),
            True,
            NOW.time(),
            -8,
            0.2,
            900,
            "~",
            "CQ OH2ZZ KP20",
            False,
            False,
        ),
        NOW,
        ENDPOINT,
    )
    assert "OH2ZZ" in runtime.engine._candidates

    assert not runtime._request_band_change("40m", 7_074_000, NOW, "adaptive")

    assert "OH2ZZ" in runtime.engine._candidates


def test_manual_change_blocks_tx_if_profile_request_is_refused(monkeypatch):
    app, _ = _arm_profile_station()
    assert app.arm_control()
    app.handle(TxAudioAttenuationStatePacket(PacketHeader(3, 1, "WSJT-X"), 57), NOW, ENDPOINT)
    monkeypatch.setattr(app.ftx1_band_drive, "_set_tx_audio_attenuation", lambda value: False)
    app.handle(status(21_074_000), NOW + timedelta(seconds=1), ENDPOINT)
    assert app._blocked_band_drive_change is not None
    assert app._blocked_band_drive_change.band == "15m"
    assert app._band_transition_pending() and app._band_resume_at is None


def test_manual_band_change_restores_saved_profile_once() -> None:
    cat = FakeCat(35)
    transport = FakeTransport()
    controller = FTX1BandDriveController(cat, {
        "20m": {"usb_mod_gain": 35, "tx_audio_attenuation": 118},
        "40m": {"usb_mod_gain": 32, "tx_audio_attenuation": 145},
    })
    runtime = AutopilotRuntime(
        AppConfig(ftx1_auto_apply_band_profiles=True),
        control=WsjtxUdpControl(transport, 15, armed=True),
        ftx1_band_drive=controller,
    )
    runtime.current_tx_audio_attenuation = 118
    runtime.handle(heartbeat(), NOW, ENDPOINT)
    runtime.handle(status(14_074_000), NOW, ENDPOINT)
    transport.sent.clear()

    runtime.handle(status(7_074_000), NOW + timedelta(seconds=1), ENDPOINT)
    runtime.handle(status(7_074_000), NOW + timedelta(seconds=2), ENDPOINT)

    assert cat.gains == []
    assert sum(parse_datagram(data).header.packet_type == 21 for data, _ in transport.sent) == 1


@pytest.mark.parametrize("source", ["forced", "manual", "adaptive", "dx"])
def test_profile_attenuation_timeout_blocks_automatic_tx(source) -> None:
    cat = FakeCat(35)
    transport = FakeTransport()
    controller = FTX1BandDriveController(cat, {
        "20m": {"usb_mod_gain": 35, "tx_audio_attenuation": 118},
        "40m": {"usb_mod_gain": 32, "tx_audio_attenuation": 145},
    })
    runtime = AutopilotRuntime(
        AppConfig(
            ftx1_auto_apply_band_profiles=True,
            forced_band_hopping_enabled=True,
            forced_band_hop_bands=("20m", "40m"),
            forced_band_hop_interval_minutes=10,
        ),
        control=WsjtxUdpControl(transport, 15, armed=True),
        ftx1_band_drive=controller,
    )
    runtime.current_tx_audio_attenuation = 118
    runtime.handle(heartbeat(), NOW, ENDPOINT)
    runtime.handle(status(14_074_000), NOW, ENDPOINT)
    runtime.handle(None, NOW + timedelta(minutes=10), ENDPOINT)
    runtime.handle(status(7_074_000), NOW + timedelta(minutes=10, seconds=1), ENDPOINT)
    runtime._pending_ftx1_profile_apply.source = source
    runtime._tx_audio_attenuation_deadline = NOW + timedelta(minutes=10, seconds=2)

    runtime.handle(None, NOW + timedelta(minutes=10, seconds=3), ENDPOINT)

    assert runtime._blocked_band_drive_change is not None
    assert runtime._band_resume_at is None


class NoAntennaCat(FakeCat):
    def read_hf_antenna(self) -> int:
        raise AssertionError("Unexpected antenna query")

    def select_hf_antenna(self, antenna: int) -> bool:
        raise AssertionError("Unexpected antenna switch")


def test_forced_hop_needs_only_drive_confirmation_without_antenna_access() -> None:
    cat = NoAntennaCat()
    controller = FTX1BandDriveController(cat, {
        "20m": {"usb_mod_gain": 35, "tx_audio_attenuation": 118},
        "40m": {"usb_mod_gain": 32, "tx_audio_attenuation": 145},
    })
    runtime = AutopilotRuntime(
        AppConfig(
            candidate_collection_seconds=0,
            ftx1_auto_apply_band_profiles=True,
            forced_band_hopping_enabled=True,
            forced_band_hop_bands=("20m", "40m"),
            forced_band_hop_interval_minutes=10,
            forced_band_hop_settle_seconds=5,
        ),
        control=WsjtxUdpControl(FakeTransport(), 15, armed=True),
        ftx1_band_drive=controller,
    )
    runtime.current_tx_audio_attenuation = 118
    runtime.handle(heartbeat(), NOW, ENDPOINT)
    runtime.handle(status(14_074_000), NOW, ENDPOINT)
    runtime.handle(None, NOW + timedelta(minutes=10), ENDPOINT)
    runtime.handle(status(7_074_000), NOW + timedelta(minutes=10, seconds=1), ENDPOINT)

    assert runtime._pending_ftx1_profile_apply is not None

    runtime.handle(
        TxAudioAttenuationStatePacket(PacketHeader(3, 1, "WSJT-X"), 145),
        NOW + timedelta(minutes=10, seconds=2),
        ENDPOINT,
    )

    assert runtime._blocked_band_drive_change is None
    assert runtime._band_resume_at is not None


def test_manual_change_without_profile_does_not_wait_for_antenna() -> None:
    runtime = AutopilotRuntime(
        AppConfig(ftx1_auto_apply_band_profiles=True),
        control=WsjtxUdpControl(FakeTransport(), 15, armed=True),
        ftx1_band_drive=FTX1BandDriveController(NoAntennaCat()),
    )
    runtime.handle(heartbeat(), NOW, ENDPOINT)
    runtime.handle(status(14_074_000), NOW, ENDPOINT)
    runtime.handle(status(7_074_000), NOW + timedelta(seconds=1), ENDPOINT)
    assert runtime._pending_ftx1_band_change is None
    assert runtime._blocked_band_drive_change is None
    assert runtime._pending_atu100_tune is None


def _recovery_runtime(cat, path="auto", bands=("20m",), *, dial=14_074_000):
    control = WsjtxUdpControl(FakeTransport(), 15, armed=True)
    runtime = AutopilotRuntime(
        AppConfig(ftx1_hamlib_enabled=True, ftx1_tuner_path=path, ftx1_swr_limit=2.0,
                  allowed_auto_hop_bands=bands),
        control=control, ftx1_band_drive=FTX1BandDriveController(cat),
    )
    runtime.handle(heartbeat(), NOW, ENDPOINT)
    runtime.handle(status(dial, transmitting=True), NOW, ENDPOINT)
    runtime._trip_hamlib_swr(2.5, NOW)
    return runtime


def _optima_replay(monkeypatch, states, *, ptt="0", path="00"):
    cat = HamlibFtx1Controller("COM5", 38_400, 0.25)
    cat._identified = True
    cat.detected_radio_model = "Yaesu FTX-1"
    cat._ftx1_tuner_prefix = "10"
    commands = []
    replies = iter(states)

    def reply(command):
        commands.append(command)
        if command == "\\send_raw ; AC;":
            return next(replies)
        if command.startswith("\\send_raw 0 AC"):
            return "No answer"
        return {"T 0": "RPRT 0", "t": ptt, "l RFPOWER": "0.5", "l ?": "SWR RFPOWER",
                "l RFPOWER_METER_WATTS": "5", "l SWR": "1.5"}.get(command)

    monkeypatch.setattr(cat, "_command", reply)
    monkeypatch.setattr(cat, "read_requested_power_watts", lambda *_: 50)
    runtime = _recovery_runtime(cat, path)
    runtime.handle(status(14_074_000), NOW + timedelta(seconds=1), ENDPOINT)
    return runtime, commands


def test_optima_conflicting_terminal_swr_keeps_internal_tuner_on(monkeypatch):
    runtime, commands = _optima_replay(monkeypatch, ["AC001;", "AC003;", "AC003;", "AC001;", "AC001;"])
    cat = runtime.ftx1_band_drive.cat
    powers = iter([10.52, 10.52, 0.0, 0.0])
    swrs = iter([5.0, 1.03889, 1.0, 1.0])
    monkeypatch.setattr(cat, "read_power", lambda: next(powers))
    monkeypatch.setattr(cat, "read_swr", lambda: next(swrs))
    for seconds in (2.7, 3.0, 3.3, 3.9):
        runtime.handle(None, NOW + timedelta(seconds=seconds), ENDPOINT)
    assert commands[-2:] == ["t", "l RFPOWER"]
    assert [c for c in commands if c.startswith("\\send_raw 0")] == ["\\send_raw 0 AC003;"]
    assert not runtime.control.armed and "contradictoires" in runtime.last_qso_notice
    assert not runtime._swr_excluded_bands and runtime._pending_dial_frequency is None


def test_optima_external_report_requires_internal_readback_before_carrier(monkeypatch):
    runtime, commands = _optima_replay(monkeypatch, ["AC101;", "AC001;", "AC000;"])
    assert [c for c in commands if "AC" in c] == [
        "\\send_raw ; AC;", "\\send_raw 0 AC001;", "\\send_raw ; AC;", "\\send_raw 0 AC003;",
    ]
    assert runtime._swr_recovery.phase == "tuning"
    runtime._disarm_control("user_request", "test")
    assert commands[-2:] == ["\\send_raw 0 AC000;", "\\send_raw ; AC;"]
    assert runtime._swr_recovery is None and not runtime.control.armed


@pytest.mark.parametrize("states", [
    ["AC101;", "AC101;"], ["AC101;", None], ["AC000;", "AC000;"],
    ["AC021;"], ["AC120;"], ["AC103;"], ["AC002;"], [None],
])
def test_optima_unsafe_or_unconfirmed_path_never_starts_or_excludes(monkeypatch, states):
    runtime, commands = _optima_replay(monkeypatch, states)
    writes = [c for c in commands if c.startswith("\\send_raw 0")]
    assert writes == (["\\send_raw 0 AC001;"] if len(states) == 2 else [])
    assert not runtime.control.armed and runtime._swr_recovery is None
    assert not runtime._swr_excluded_bands and runtime._pending_dial_frequency is None


def test_optima_auto_refreshes_stale_prefix_and_refuses_atas_on_abort(monkeypatch):
    runtime, commands = _optima_replay(monkeypatch, ["AC001;", "AC121;"], path="auto")
    assert commands[-1] == "\\send_raw 0 AC003;"
    runtime.handle(None, NOW + timedelta(seconds=1.5), ENDPOINT)
    assert not runtime.control.armed
    assert commands[-1] == "T 0"
    assert not any("AC12" in c or "AC10" in c for c in commands)


@pytest.mark.parametrize("ptt", ["1", None])
def test_optima_does_not_tune_without_radio_rx_confirmation(monkeypatch, ptt):
    runtime, commands = _optima_replay(monkeypatch, [], ptt=ptt)
    runtime.handle(None, NOW + timedelta(seconds=5.1), ENDPOINT)
    assert not runtime.control.armed and not runtime._swr_excluded_bands
    assert not any("AC" in c for c in commands)


def test_disarm_during_rx_wait_preserves_exclusions_and_prevents_tune():
    cat = FakeTuneCat([5.0], [1.4])
    runtime = _recovery_runtime(cat)
    runtime._swr_excluded_bands.add("40m")
    runtime.control.disarm("kill switch")
    runtime.handle(status(14_074_000), NOW + timedelta(seconds=1), ENDPOINT)
    assert runtime._swr_recovery is None and not cat.tune_started
    assert runtime._swr_excluded_bands == {"40m"}


def test_band_changed_while_waiting_for_rx_never_tunes_new_band():
    cat = FakeTuneCat([5.0], [1.4])
    runtime = _recovery_runtime(cat)
    runtime.handle(status(7_074_000), NOW + timedelta(seconds=1), ENDPOINT)
    assert not runtime.control.armed and not cat.tune_started
    assert not runtime._swr_excluded_bands


def test_rejected_tune_command_does_not_exclude_or_change_band(monkeypatch):
    cat = FakeTuneCat([5.0], [1.4])
    monkeypatch.setattr(cat, "start_tune", lambda: False)
    runtime = _recovery_runtime(cat)
    runtime.handle(status(14_074_000), NOW + timedelta(seconds=1), ENDPOINT)
    assert not runtime.control.armed and not cat.tuner_enabled
    assert not runtime._swr_excluded_bands and runtime._pending_dial_frequency is None


@pytest.mark.parametrize("power", [None, 5.0])
def test_tuner_ready_with_unknown_or_active_rf_never_resumes_or_excludes(power):
    cat = FakeFtx1TuneCat([5.0, 5.0, power], [1.4, 1.4, 1.4], [3, 3, 1])
    runtime = _recovery_runtime(cat)
    runtime.handle(status(14_074_000), NOW + timedelta(seconds=1), ENDPOINT)
    for seconds in (2.6, 2.9, 3.2):
        runtime.handle(None, NOW + timedelta(seconds=seconds), ENDPOINT)
    assert runtime._swr_recovery.phase == "tuning"
    runtime.handle(None, NOW + timedelta(seconds=16.5), ENDPOINT)
    assert not runtime.control.armed and not cat.tuner_enabled
    assert not runtime._swr_excluded_bands and runtime._pending_dial_frequency is None


def test_optima_unconfirmed_stop_drops_ptt_and_does_not_resume(monkeypatch):
    runtime, commands = _optima_replay(monkeypatch, ["AC001;", "AC003;"])
    runtime._disarm_control("user_request", "test")
    assert commands[-1] == "T 0"
    assert "impossible à arrêter" in runtime.last_qso_notice
    assert runtime._swr_recovery is None and not runtime.control.armed
    assert runtime._band_resume_at is None and not runtime._swr_excluded_bands


def test_invalid_last_swr_sample_cannot_confirm_a_match():
    cat = FakeFtx1TuneCat([5.0, 5.0, 5.0, 0.0], [1.4, 1.4, None, 1.0], [3, 3, 3, 1])
    runtime = _recovery_runtime(cat)
    runtime.handle(status(14_074_000), NOW + timedelta(seconds=1), ENDPOINT)
    for seconds in (2.3, 2.6, 2.9, 3.2, 3.8):
        runtime.handle(None, NOW + timedelta(seconds=seconds), ENDPOINT)
    assert not runtime.control.armed and not runtime._swr_excluded_bands
    assert "insuffisantes" in runtime.last_qso_notice


def test_station_diagnostic_uses_complete_tx_window_and_keeps_original_dial():
    from wsjtx_autopilot.station_checks import radio_checks

    cat = FakeCat(power=45)
    app = AutopilotRuntime(
        AppConfig(ftx1_hamlib_enabled=True, ftx1_meter_poll_seconds=0.2, ftx1_alc_control_enabled=False),
        control=WsjtxUdpControl(FakeTransport(), 15, armed=True),
        ftx1_band_drive=FTX1BandDriveController(cat),
    )
    app.handle(heartbeat(), NOW, ENDPOINT)
    app.handle(status(7_074_000, transmitting=True), NOW, ENDPOINT)
    for t, ratio, power in [(2, 1.49, 45), (3, 9.9, 0), (4, 1.04, 44), (5, 1.51, 46)]:
        cat.swr, cat.power = ratio, power
        app.handle(None, NOW + timedelta(seconds=t), ENDPOINT)
    assert app.last_tx_measurement is None
    app.handle(status(7_074_000), NOW + timedelta(seconds=6), ENDPOINT)
    app.handle(status(14_074_000), NOW + timedelta(seconds=7), ENDPOINT)
    count = cat.power_reads
    check = radio_checks(app, True)["LastTX"]
    assert check.value.startswith("1.49 / 1.51") and "7.074000 MHz · 45.0 W" in check.value
    assert cat.power_reads == count and cat.tune_start_count == 0
    app.control.disarm("wsjtx_offline")
    app.wsjtx_disconnected()
    assert app.last_tx_measurement is None


@pytest.mark.parametrize("ptt,fragment", [(False, "inactif"), (True, "actif,"), (None, "non confirmé")])
def test_last_tx_explains_zero_output_and_only_samples_ptt_during_tx(ptt, fragment):
    from wsjtx_autopilot.station_checks import radio_checks

    runtime, cat, transport = _drive_station(armed=False)
    probes = []

    def read_ptt():
        probes.append(runtime.status.transmitting)
        return ptt

    cat.read_ptt = read_ptt
    _drive_period(runtime, cat, [(0, 0.234375)] * 23)
    diagnosis = radio_checks(runtime, True)["TxDiagnosis"]
    assert diagnosis.level == "warn" and fragment in diagnosis.message
    assert "PO 0.0/50 W" in diagnosis.value and "ALC max. 0.23" in diagnosis.value
    assert probes == [True] * 3 and not transport.sent and not cat.ptt_stops
    runtime.wsjtx_disconnected()
    assert runtime.last_tx_diagnosis is None


def test_inconsistent_ptt_prevents_auto_drive_and_profile_learning():
    runtime, cat, _ = _drive_station()
    _drive_period(runtime, cat, [(22.0, 0.18)] * 12)
    assert runtime.last_tx_diagnosis.contradictory
    assert runtime.pending_tx_audio_attenuation is None
    assert runtime.ftx1_band_drive.profiles["40m"].validated_attenuation is None


def test_validated_level_survives_correction_restart_and_individual_restore(tmp_path):
    from wsjtx_autopilot.config import SettingsStore, UserSettings

    runtime, cat, transport = _drive_station()
    cat.read_ptt = lambda: True
    drive = runtime.ftx1_band_drive
    drive.save_profile("20m", 0, 87)
    store = SettingsStore(tmp_path / "settings.json")
    drive._changed = lambda profiles: store.save(UserSettings(ftx1_band_profiles=profiles))
    _drive_period(runtime, cat, [(47, 0.25)] * 10)
    assert drive.profiles["40m"].validated_attenuation == 42
    _drive_period(runtime, cat, [(22, 0.55)] * 10, start=NOW + timedelta(seconds=30))
    assert runtime.pending_tx_audio_attenuation == 45
    runtime.handle(TxAudioAttenuationStatePacket(PacketHeader(3, 1, "WSJT-X"), 45), NOW + timedelta(seconds=38), ENDPOINT)
    data = store.load().ftx1_band_profiles
    assert data["40m"] == {"tx_audio_attenuation": 45, "validated_attenuation": 42}
    runtime.ftx1_band_drive = FTX1BandDriveController(cat, data)
    transport.sent.clear()
    assert not runtime.restore_ftx1_profile("40m", 42)
    runtime.control.disarm("operator")
    runtime.status.transmitting = True
    assert not runtime.restore_ftx1_profile("40m", 42)
    runtime.status.transmitting = False
    assert not runtime.restore_ftx1_profile("20m", 87)
    assert not runtime.restore_ftx1_profile("40m", 38)
    assert runtime.restore_ftx1_profile("40m", 42)
    assert runtime.ftx1_band_drive.profiles["40m"].tx_audio_attenuation == 42
    assert runtime.ftx1_band_drive.profiles["20m"].tx_audio_attenuation == 87
    assert not transport.sent and runtime.current_tx_audio_attenuation == 45


def test_legacy_or_corrupt_reference_cannot_be_restored():
    from wsjtx_autopilot.config import UserSettings

    for ref in (False, None, -1, 451, "12"):
        settings = UserSettings(ftx1_band_profiles={"40m": {"tx_audio_attenuation": 12, "validated_attenuation": ref}})
        settings.normalize()
        assert settings.ftx1_band_profiles["40m"] == {"tx_audio_attenuation": 12}
        drive = FTX1BandDriveController(FakeCat(), settings.ftx1_band_profiles)
        assert not drive.restore_validated("40m", 12)


def test_drift_limit_blocks_drive_increase_but_allows_protective_reduction():
    runtime, cat, _ = _drive_station()
    cat.read_ptt = lambda: True
    drive = runtime.ftx1_band_drive
    drive.update_profile_attenuation("40m", 42, validated=True)
    runtime.current_tx_audio_attenuation = 33
    _drive_period(runtime, cat, [(20, 0.1)] * 10)
    assert runtime.pending_tx_audio_attenuation is None
    assert runtime.adaptive_snapshot()["ftx1"]["increase_blocked"]
    runtime.current_tx_audio_attenuation = 12
    _drive_period(runtime, cat, [(46, 0.25)] * 10, start=NOW + timedelta(seconds=30))
    assert runtime.adaptive_snapshot()["ftx1"]["profile_warning"]
    assert drive.profiles["40m"].tx_audio_attenuation == 42
    _drive_period(runtime, cat, [(47, 1)] * 10, start=NOW + timedelta(seconds=60))
    assert runtime.pending_tx_audio_attenuation == 24
    runtime._observe_tx_audio_attenuation(24, NOW + timedelta(seconds=68))
    assert drive.profiles["40m"].tx_audio_attenuation == 42
    assert drive.profiles["40m"].validated_attenuation == 42


def test_ptt_exception_and_missing_meter_do_not_create_reference():
    runtime, cat, _ = _drive_station()

    def fail():
        raise TimeoutError()

    cat.read_ptt = fail
    _drive_period(runtime, cat, [(None, 0.24)] * 10)
    assert "illisible" in runtime.last_tx_diagnosis.message
    assert runtime.last_tx_diagnosis.warning
    assert runtime.control.armed and runtime.pending_tx_audio_attenuation is None
    assert runtime.ftx1_band_drive.profiles["40m"].validated_attenuation is None


def test_reference_accepts_normal_peak_but_rejects_saturation_and_swr_spikes():
    runtime, cat, _ = _drive_station()
    cat.read_ptt = lambda: True
    _drive_period(runtime, cat, [(46, 0.23), (46, 0.3125), (45, 0.24)])
    drive = runtime.ftx1_band_drive
    assert drive.profiles["40m"].validated_attenuation == 42
    runtime.current_tx_audio_attenuation = 41
    _drive_period(runtime, cat, [(46, 0.23), (46, 1.0), (45, 0.24)], start=NOW + timedelta(seconds=30))
    assert drive.profiles["40m"].validated_attenuation == 42
    swr = iter([1.2, 4.0, 1.2])
    cat.read_swr = lambda: next(swr)
    _drive_period(runtime, cat, [(46, 0.23)] * 3, start=NOW + timedelta(seconds=60))
    assert drive.profiles["40m"].validated_attenuation == 42


def test_untrusted_saved_profile_never_sent_to_ap1():
    sent = []
    drive = FTX1BandDriveController(
        FakeCat(), {"40m": {"tx_audio_attenuation": 12, "validated_attenuation": 42}},
        set_tx_audio_attenuation=lambda value: sent.append(value) or True,
    )
    assert not drive.apply_profile("40m", 55, force_attenuation=True)
    assert not sent
    assert drive.restore_validated("40m", 42)
    assert drive.apply_profile("40m", 55)
    assert sent == [42]


def _arm_profile_station():
    transport = FakeTransport()
    drive = FTX1BandDriveController(FakeCat(), {
        "20m": {"tx_audio_attenuation": 57},
        "15m": {"tx_audio_attenuation": 85},
    })
    control = WsjtxUdpControl(transport, 15, armed=False)
    app = AutopilotRuntime(AppConfig(ftx1_auto_apply_band_profiles=True), control=control, ftx1_band_drive=drive)
    app.current_tx_audio_attenuation = 12
    app.handle(heartbeat(), NOW, ENDPOINT)
    app.handle(status(21_074_000), NOW, ENDPOINT)
    app.handle(status(14_074_000), NOW, ENDPOINT)
    assert not transport.sent and app.current_tx_audio_attenuation == 12
    return app, transport


def test_protected_start_requires_new_ack_even_at_same_attenuation():
    from dataclasses import replace

    app, wire = _arm_profile_station()
    profiles = app.ftx1_band_drive.profiles
    profiles["20m"] = replace(profiles["20m"], validated_attenuation=57, protective_attenuation=81)
    app.current_tx_audio_attenuation = 81
    assert app.arm_control()
    assert app.control.profile_pending and app.pending_tx_audio_attenuation == 81
    assert app._alc_recovery is None
    ack = TxAudioAttenuationStatePacket(PacketHeader(3, 1, "WSJT-X"), 81)
    app.handle(ack, NOW, ("127.0.0.1", 42))
    assert app.control.profile_pending and app._alc_recovery is None
    app.handle(ack, NOW, ENDPOINT)
    assert not app.control.profile_pending and app._alc_recovery.confirmed
    assert app._alc_recovery.expected == 81 and app._alc_recovery.reference == 57
    assert [parse_datagram(data).header.packet_type for data, _ in wire.sent] == [21]


def test_disarmed_dial_change_restores_final_band_only_after_arm():
    app, transport = _arm_profile_station()
    assert app.arm_control()
    assert app.control.profile_pending and app.pending_tx_audio_attenuation == 57
    assert not app.control.set_tx_period("WSJT-X", True)
    assert app.control._validate(None, NOW) == "waiting for TX profile confirmation"
    for value, instance, endpoint in [(85, "WSJT-X", ENDPOINT), (57, "Other", ENDPOINT), (57, "WSJT-X", ("127.0.0.1", 42))]:
        app.handle(TxAudioAttenuationStatePacket(PacketHeader(3, 1, instance), value), NOW, endpoint)
        assert app.control.profile_pending
    app.handle(TxAudioAttenuationStatePacket(PacketHeader(3, 1, "WSJT-X"), 57), NOW, ENDPOINT)
    assert app.control.armed and not app.control.profile_pending and not app._band_transition_pending()
    assert app.current_tx_audio_attenuation == 57
    assert [parse_datagram(data).header.packet_type for data, _ in transport.sent] == [21]


@pytest.mark.parametrize("event", ["timeout", "new_band", "tx", "operator", "missing_ap1"])
def test_profile_arm_is_cancelled_and_late_ack_does_not_rearm(event):
    app, transport = _arm_profile_station()
    if event == "missing_ap1":
        app.ap1_controls_available = False
        assert not app.arm_control()
    else:
        assert app.arm_control()
        if event == "operator":
            app.control.disarm("operator")
        packet = {"new_band": status(21_074_000), "tx": status(14_074_000, transmitting=True)}.get(event)
        app.handle(packet, NOW + timedelta(seconds=2 if event == "timeout" else 1), ENDPOINT)
    app.handle(TxAudioAttenuationStatePacket(PacketHeader(3, 1, "WSJT-X"), 57), NOW + timedelta(seconds=3), ENDPOINT)
    assert not app.control.armed and not app.control.profile_pending
    assert app.profile_arm_error == (event != "operator")
    if event == "tx":
        assert any(parse_datagram(data).header.packet_type == 8 for data, _ in transport.sent)


@pytest.mark.parametrize("values,expected", [
    ([1.0, 1.0, 1.0], 24), ([0.9, 0.9, 0.9], 24), ([1.0, 0.23, 0.23], None),
    ([0.35, 0.35, 0.35], 13), ([1.0, 1.0], 15),
])
def test_saturation_accelerates_reduction_only_for_sustained_high_alc(values, expected):
    app, cat, _ = _drive_station()
    app.current_tx_audio_attenuation = 12
    _drive_period(app, cat, [(48.4, value) for value in values])
    assert app.pending_tx_audio_attenuation == expected


def test_failed_stop_checks_radio_without_replaying_ptt_command():
    app, cat, transport = _drive_station()
    app.handle(heartbeat(), NOW, ENDPOINT)
    calls = []
    ptt = iter([True, False])
    cat.stop_transmit = lambda: calls.append("stop") or False
    cat.read_ptt = lambda: next(ptt)
    result = app._request_halt_tx("WSJT-X", "test")
    assert result.radio_ok and result.wsjtx_ok and result.observed_ptt is False
    assert calls == ["stop"] and not app.ptt_unconfirmed
    assert parse_datagram(transport.sent[-1][0]).header.packet_type == 8


@pytest.mark.parametrize("command", ["f", "T 0", "F 7074000", "G TUNE"])
def test_hamlib_reconnect_verifies_daemon_and_never_replays_writes(monkeypatch, command):
    class Link:
        def __init__(self, replies):
            self.sent = []
            self.replies = iter(replies)

        def sendall(self, data):
            self.sent.append(data.decode().strip())

        def recv(self, size):
            if (value := next(self.replies)) is None:
                raise TimeoutError()
            return value

        def settimeout(self, seconds):
            pass

        def close(self):
            pass

    first = Link([None])
    second = Link([b"COM5\n", b"38400\n", b"14074000\n"])
    controller = HamlibFtx1Controller("COM5", 38_400, 0.25)
    controller._socket = first
    controller._identified = True
    monkeypatch.setattr("wsjtx_autopilot.hamlib.socket.create_connection", lambda *a, **k: second)
    response = controller._command(command)
    assert first.sent == [command]
    if command != "f":
        assert response is None and not second.sent
        response = controller._command("f")
    assert response == "14074000"
    assert second.sent == [r"\get_conf rig_pathname", r"\get_conf serial_speed", "f"]


def test_initial_qsy_applies_only_destination_profile_after_status():
    app, transport = _arm_profile_station()
    assert app.arm_control("15m")
    assert app.pending_tx_audio_attenuation is None and app.control.profile_pending
    app.handle(status(21_074_000), NOW, ENDPOINT)
    assert app.pending_tx_audio_attenuation == 85 and app.control.profile_pending
    app.handle(TxAudioAttenuationStatePacket(PacketHeader(3, 23, "WSJT-X"), 85), NOW, ENDPOINT)
    assert app.control.armed and not app.control.profile_pending and not app._band_transition_pending()
    assert [parse_datagram(data).header.packet_type for data, _ in transport.sent] == [20, 21]


@pytest.mark.parametrize("ptt", [False, True, None])
def test_initial_qsy_checks_hardware_even_if_wsjtx_already_shows_target(ptt):
    app, transport = _arm_profile_station()
    cat = FakeHamlibCat()
    cat.frequency = 14_250_000
    cat.read_ptt = lambda: ptt
    app.ftx1_band_drive.cat = cat
    assert app.arm_control("20m") == (ptt is False)
    assert cat.frequency_requests == ([14_074_000] if ptt is False else [])
    assert not transport.sent and app.pending_tx_audio_attenuation is None
    if ptt is False:
        app.handle(status(14_074_000), NOW, ENDPOINT)
        assert app.control.profile_pending and app.pending_tx_audio_attenuation == 57
    else:
        assert not app.control.armed


@pytest.mark.parametrize("watts,expected", [
    (42.5, None), (42.8, None), (43, None), (51.5, None), (51.51, 43), (56, 45),
])
def test_power_window_and_fine_reductions(watts, expected):
    runtime, cat, _ = _drive_station()
    cat.read_ptt = lambda: True
    _drive_period(runtime, cat, [(watts, 0.266)] * 8)
    assert runtime.pending_tx_audio_attenuation == expected
    assert runtime.last_tx_diagnosis.warning == (expected is not None)
    if expected is None:
        assert runtime.ftx1_band_drive.profiles["40m"].validated_attenuation == 42


@pytest.mark.parametrize("bad", [None, float("nan"), 0.0, .9, float("inf")])
def test_missing_swr_during_rf_breaks_low_run_and_blocks_profile_validation(bad):
    app, cat, _ = _drive_station()
    cat.read_ptt = lambda: True
    for i in range(3):
        readings = iter([1.1, bad if i == 2 else 1.1, 1.1, 1.1])
        cat.read_swr = lambda: next(readings)
        _drive_period(app, cat, [(36, .22)] * 4, start=NOW + timedelta(seconds=i * 30))
    assert app._alc_low_run == (None, 0)
    assert app.pending_tx_audio_attenuation is None
    assert app.last_tx_diagnosis.warning and "ROS" in app.last_tx_diagnosis.message
    readings = iter([1.1, bad, 1.1, 1.1])
    _drive_period(app, cat, [(47, .24)] * 4, start=NOW + timedelta(seconds=90))
    assert app.ftx1_band_drive.profiles["40m"].validated_attenuation is None
    cat.read_swr = lambda: 1.1
    _drive_period(app, cat, [(36, .22)] * 4, start=NOW + timedelta(seconds=120))
    assert app._alc_low_run[1] == 1


def test_bad_swr_does_not_prevent_alc_protective_cut():
    app, cat, _ = _drive_station()
    cat.read_ptt = lambda: True
    cat.read_swr = lambda: None
    _drive_period(app, cat, [(37, 1.)] * 8)
    assert app.pending_tx_audio_attenuation == 54


def test_missing_swr_at_ptt_release_is_ignored():
    app, cat, _ = _drive_station()
    cat.read_ptt = lambda: True
    for i in range(3):
        values = iter([1.1] * 4 + [None])
        cat.read_swr = lambda: next(values)
        _drive_period(app, cat, [(36, .22)] * 4 + [(0, 0)], start=NOW + timedelta(seconds=i * 30))
    assert app.pending_tx_audio_attenuation == 39


def test_three_low_periods_and_validate_trial_before_saving_per_band():
    app, cat, transport = _drive_station()
    cat.read_ptt = lambda: True
    drive = app.ftx1_band_drive
    drive.update_profile_attenuation("20m", 59, validated=True)
    drive.update_profile_attenuation("40m", 42, validated=True)
    for i in range(3):
        _drive_period(app, cat, [(42.24, 0.266)] * 22, start=NOW + timedelta(seconds=i * 30))
        if i < 2:
            assert f"{i + 1}/3" in app.last_tx_diagnosis.message
            assert not app.last_tx_diagnosis.warning
            assert app.pending_tx_audio_attenuation is None
    assert app.pending_tx_audio_attenuation == 41
    assert sum(parse_datagram(data).header.packet_type == 21 for data, _ in transport.sent) == 1
    app._observe_tx_audio_attenuation(41, NOW + timedelta(seconds=74))
    assert drive.profiles["40m"].tx_audio_attenuation == drive.profiles["40m"].validated_attenuation == 42
    _drive_period(app, cat, [(42.8, 0.266)] * 16 + [(42.24, 0.266)] * 6 + [(0, 0)], start=NOW + timedelta(seconds=90))
    assert app.pending_tx_audio_attenuation is None
    assert drive.profiles["40m"].tx_audio_attenuation == drive.profiles["40m"].validated_attenuation == 41
    assert drive.profiles["20m"].validated_attenuation == 59
    assert not cat.gains and not cat.tune_started


@pytest.mark.parametrize("interruption", ["ok", "spike", "missing", "power", "band", "manual", "disarm", "swr"])
def test_only_consecutive_comparable_periods_allow_more_drive(interruption):
    app, cat, _ = _drive_station()
    cat.read_ptt = lambda: True
    low = [(41, 0.25)] * 8
    for i in range(2):
        _drive_period(app, cat, low, start=NOW + timedelta(seconds=30 * i))
    t = NOW + timedelta(seconds=60)
    if interruption == "ok":
        _drive_period(app, cat, [(45, 0.25)] * 8, start=t)
    elif interruption == "spike":
        _drive_period(app, cat, low + [(41, 0.6)], start=t)
    elif interruption == "missing":
        _drive_period(app, cat, [(None, 0.25)] * 5, start=t)
    elif interruption == "power":
        cat.rf_power_fraction = 0.55
    elif interruption == "band":
        app.handle(status(14_074_000), t, ENDPOINT)
        app.handle(status(7_074_000), t + timedelta(seconds=4), ENDPOINT)
    elif interruption == "manual":
        app._observe_tx_audio_attenuation(46, t)
        app._observe_tx_audio_attenuation(42, t + timedelta(seconds=1))
    elif interruption == "disarm":
        app.control.disarm("operator")
        assert app.arm_control()
    else:
        values = iter([1.2, 4.0, 1.2])
        cat.read_swr = lambda: next(values)
        _drive_period(app, cat, low[:3], start=t)
        cat.read_swr = lambda: 1.2
    _drive_period(app, cat, low, start=NOW + timedelta(seconds=90))
    assert app.pending_tx_audio_attenuation is None
    assert "1/3" in app.last_tx_diagnosis.message


@pytest.mark.parametrize("levels,caption,warning,expected", [
    ([0.266, 1.0], "isolé", False, None),
    ([0.266] * 21 + [0.344], "isolé", False, None),
    ([0.266] * 17 + [0.531] * 6, "intermittents", True, None),
    ([0.34] * 14 + [0.266] * 8, "sur la durée", True, 43),
    ([1.0] * 22, "Saturation", True, 54),
])
def test_alc_alerts_distinguish_peaks_from_saturation(levels, caption, warning, expected):
    from wsjtx_autopilot.gui.language import Language

    app, cat, _ = _drive_station()
    cat.read_ptt = lambda: True
    _drive_period(app, cat, [(45.6, alc) for alc in levels])
    tx = app.last_tx_diagnosis
    assert caption in tx.message and tx.warning is warning
    assert app.pending_tx_audio_attenuation == expected
    assert app.ftx1_band_drive.profiles["40m"].validated_attenuation is None
    lang = Language()
    lang.choose("en")
    assert lang(tx.message) != tx.message


def test_neighbouring_unsafe_level_is_not_retried_after_three_low_transmissions():
    app, cat, _ = _drive_station()
    cat.read_ptt = lambda: True
    app.current_tx_audio_attenuation = 39
    _drive_period(app, cat, [(45, 0.37)] * 12)
    assert app.pending_tx_audio_attenuation == 40
    app._observe_tx_audio_attenuation(40, NOW + timedelta(seconds=9))
    for i in range(1, 8):
        _drive_period(app, cat, [(41, 0.266)] * 12, start=NOW + timedelta(seconds=i * 30))
        assert app.pending_tx_audio_attenuation is None
        assert "Niveau maintenu" in app.last_tx_diagnosis.message
    # A different power setting has a different operating point.
    cat.rf_power_fraction = 0.52
    for i in range(8, 11):
        _drive_period(app, cat, [(41, 0.266)] * 12, start=NOW + timedelta(seconds=i * 30))
    assert app.pending_tx_audio_attenuation == 39


def test_missing_setpoint_also_requires_three_low_alc_periods():
    app, cat, _ = _drive_station()
    cat.read_ptt = lambda: True
    cat.read_requested_power_watts = lambda *_: None
    for i in range(3):
        _drive_period(app, cat, [(18, 0.1)] * 8, start=NOW + timedelta(seconds=30 * i))
        assert app.pending_tx_audio_attenuation == (39 if i == 2 else None)
        assert "inconnue" in app.last_tx_diagnosis.message
    assert app.ftx1_band_drive.profiles["40m"].validated_attenuation is None


def test_saturation_cancels_the_low_streak_and_never_waits_for_a_third_period():
    app, cat, _ = _drive_station()
    cat.read_ptt = lambda: True
    _drive_period(app, cat, [(40, 0.26)] * 8)
    _drive_period(app, cat, [(40, 0.26)] * 8, start=NOW + timedelta(seconds=30))
    _drive_period(app, cat, [(40, 1.0)] * 8, start=NOW + timedelta(seconds=60))
    assert app.pending_tx_audio_attenuation == 54
    assert app.last_tx_diagnosis.warning
    assert app._alc_low_run == (None, 0)


def test_closed_loop_from_overdrive_to_stable_power():
    # Simulated RF readings by attenuation, not a calibration of a specific rig.
    app, cat, transport = _drive_station()
    cat.read_ptt = lambda: True
    app.current_tx_audio_attenuation = 36
    for i in range(33):
        att = app.current_tx_audio_attenuation
        power, alc = (47.84, 1) if att == 36 else (42.8 - 0.45 * (att-42), 0.266)
        start = NOW + timedelta(seconds=i * 30)
        _drive_period(app, cat, [(power, alc)] * 22, start=start)
        if app.pending_tx_audio_attenuation is not None:
            app._observe_tx_audio_attenuation(app.pending_tx_audio_attenuation, start + timedelta(seconds=14))
    steps = [int.from_bytes(data[-2:], "big") for data, _ in transport.sent if parse_datagram(data).header.packet_type == 21]
    assert steps == [48, 47, 46, 45, 44, 43, 42]
    assert app.ftx1_band_drive.profiles["40m"].validated_attenuation == 42
    assert app.control.armed and not cat.tune_started and not cat.gains


def _rotation_after_tx(source="forced"):
    from dataclasses import replace

    app, cat, transport = _drive_station()
    app.config = replace(app.config, forced_band_hopping_enabled=source == "forced",
                         forced_band_hop_bands=("40m", "20m"), forced_band_hop_interval_minutes=20,
                         ftx1_auto_apply_band_profiles=True, ftx1_alc_control_enabled=False)
    cat.frequency = 7_074_000
    for band in ("20m", "15m"):
        app.ftx1_band_drive.update_profile_attenuation(band, 59, validated=True)
    app.handle(heartbeat(), NOW, ENDPOINT)
    app.handle(status(7_074_000), NOW, ENDPOINT)
    rx = NOW + timedelta(minutes=20, seconds=1)
    app.handle(heartbeat(), rx - timedelta(seconds=3), ENDPOINT)
    app.handle(status(7_074_000, transmitting=True), rx - timedelta(seconds=1), ENDPOINT)
    app.handle(status(7_074_000), rx, ENDPOINT)
    transport.sent.clear()
    target = 14_074_000 if source == "forced" else 21_074_000
    for ms in (120, 124, 1999, 2000):
        now = rx + timedelta(milliseconds=ms)
        app.handle(None, now, ENDPOINT)
        if source == "adaptive":
            assert app._request_band_change("15m", target, now, source) == (ms == 2000)
        if ms < 2000:
            assert not cat.frequency_requests
    assert cat.frequency_requests == [target]
    assert app._pending_dial_frequency.verify_cat
    return app, cat, transport, now, target


def _dial_retries(transport):
    return [int.from_bytes(data[-8:], "big") for data, _ in transport.sent if parse_datagram(data).header.packet_type == 20]


@pytest.mark.parametrize("source", ["forced", "adaptive"])
@pytest.mark.parametrize("observed", ["old_status", "cat_returned", "both_returned"])
def test_rotation_recovers_once_after_tx_and_requires_both_dials(source, observed):
    app, cat, transport, start, target = _rotation_after_tx(source)
    if observed != "old_status":
        cat.frequency = 7_074_000
    app.handle(status(target if observed == "cat_returned" else 7_074_000), start + timedelta(milliseconds=61), ENDPOINT)
    assert app._pending_dial_frequency and app.pending_tx_audio_attenuation is None
    app.handle(None, start + timedelta(seconds=5.1), ENDPOINT)
    assert _dial_retries(transport) == [target]
    assert app._pending_dial_frequency.retried and app.control.armed
    assert app.pending_tx_audio_attenuation is None
    app.handle(status(target), start + timedelta(seconds=5.2), ("127.0.0.1", 2222))
    assert app._pending_dial_frequency is not None
    cat.frequency = target
    app.handle(status(target), start + timedelta(seconds=5.3), ENDPOINT)
    assert app._pending_dial_frequency is None and app.control.armed
    assert app.pending_tx_audio_attenuation == 59
    app.handle(TxAudioAttenuationStatePacket(PacketHeader(3, 1, "WSJT-X"), 59), start + timedelta(seconds=6), ENDPOINT)
    assert not app._band_transition_pending() and app.control.armed
    assert cat.frequency_requests == [target] and not cat.tune_started and not cat.gains
    assert _dial_retries(transport) == [target]


def test_rotation_mismatch_after_retry_disarms_without_profile_or_more_writes():
    app, cat, transport, start, target = _rotation_after_tx()
    app.handle(None, start + timedelta(seconds=5.1), ENDPOINT)
    cat.frequency = 7_074_000
    app.handle(status(target), start + timedelta(seconds=6), ENDPOINT)
    assert app.control.armed and app.pending_tx_audio_attenuation is None
    for seconds in (10.2, 15, 60):
        app.handle(None, start + timedelta(seconds=seconds), ENDPOINT)
        assert not app.control.armed and app._pending_dial_frequency is None
        assert _dial_retries(transport) == [target]
        assert cat.frequency_requests == [target] and app.pending_tx_audio_attenuation is None


@pytest.mark.parametrize("block", ["ptt", "unknown", "swr", "disarmed", "stale", "suspend", "cat_manual",
                                   "wsjtx_manual", "no_cat", "tx", "tx_enabled", "mode", "no_ap1"])
def test_unsafe_rotation_is_never_retried(block):
    from dataclasses import replace

    app, cat, transport, start, target = _rotation_after_tx()
    if block in ("ptt", "unknown"):
        cat.read_ptt = lambda: True if block == "ptt" else None
    elif block == "swr":
        app._swr_excluded_bands.add("20m")
    elif block == "disarmed":
        app.control.disarm("operator")
    elif block == "stale":
        app._last_heartbeat_at = start - timedelta(seconds=45)
    elif block == "cat_manual":
        cat.frequency = 18_100_000
    elif block == "no_cat":
        cat.read_frequency = lambda: None
    elif block == "no_ap1":
        app.handle(replace(heartbeat(), revision="stock"), start + timedelta(seconds=1), ENDPOINT)
    elif block in ("tx", "tx_enabled", "mode", "wsjtx_manual"):
        packet = status(18_100_000 if block == "wsjtx_manual" else target, transmitting=block == "tx")
        app.handle(replace(packet, tx_enabled=block == "tx_enabled", mode="FT4" if block == "mode" else "FT8"),
                   start + timedelta(seconds=1), ENDPOINT)
    app.handle(None, start + timedelta(seconds=40 if block == "suspend" else 5.2), ENDPOINT)
    assert not app.control.armed and not _dial_retries(transport)
    assert app.pending_tx_audio_attenuation is None and cat.frequency_requests == [target]
    assert not cat.tune_started and not cat.gains


@pytest.mark.parametrize("ptt", [False, True, None])
def test_first_matching_status_requires_rx_and_live_cat_without_retry(ptt):
    app, cat, transport, start, target = _rotation_after_tx()
    cat.read_ptt = lambda: ptt
    app.handle(status(target), start + timedelta(seconds=1), ENDPOINT)
    assert app.control.armed == (ptt is False)
    assert app.pending_tx_audio_attenuation == (59 if ptt is False else None)
    assert app._pending_dial_frequency is None and not _dial_retries(transport)


def test_disarm_and_rearm_cancel_pending_retry_even_between_ticks():
    app, cat, transport, start, target = _rotation_after_tx()
    app.control.disarm("operator")
    assert app.arm_control()
    app.handle(None, start + timedelta(seconds=5.1), ENDPOINT)
    assert not _dial_retries(transport) and app._pending_dial_frequency is None
    assert cat.frequency_requests == [target]
