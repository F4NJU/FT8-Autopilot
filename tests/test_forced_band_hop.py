from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from wsjtx_autopilot.config import AppConfig
from wsjtx_autopilot.control.wsjtx_udp import WsjtxUdpControl
from wsjtx_autopilot.engine.adaptive import AdaptiveState
from wsjtx_autopilot.engine.state import QsoState
from wsjtx_autopilot.runtime import AutopilotRuntime
from wsjtx_autopilot.wsjtx.models import (
    HeartbeatPacket,
    PacketHeader,
    SetDialFrequencyPacket,
    StatusPacket,
)
from wsjtx_autopilot.wsjtx.protocol import parse_datagram, serialize_query_tx_audio_attenuation

NOW = datetime(2026, 8, 24, 12, 0, tzinfo=timezone.utc)
ENDPOINT = ("127.0.0.1", 2237)


class FakeTransport:
    def __init__(self) -> None:
        self.sent: list[tuple[bytes, tuple[str, int]]] = []

    def sendto(self, data: bytes, endpoint: tuple[str, int]) -> int:
        self.sent.append((data, endpoint))
        return len(data)


def heartbeat() -> HeartbeatPacket:
    return HeartbeatPacket(PacketHeader(3, 0, "WSJT-X"), 3, "3.2.0", "260818-AP1")


def status(frequency: int, *, transmitting: bool = False) -> StatusPacket:
    return StatusPacket(
        PacketHeader(3, 1, "WSJT-X"),
        frequency,
        "FT8",
        "",
        "",
        "FT8",
        False,
        transmitting,
        False,
        900,
        900,
        "F4NJU",
        "JN18",
        "",
        False,
        "",
        False,
        0,
        0xFFFFFFFF,
        15,
        "Default",
        "",
    )


def runtime(
    transport: FakeTransport,
    *,
    bands: tuple[str, ...] = ("20m", "30m", "40m"),
    enabled: bool = True,
    interval_minutes: float = 10,
    settle_seconds: float = 30,
    frequency: int = 14_074_000,
) -> AutopilotRuntime:
    config = replace(
        AppConfig(),
        candidate_collection_seconds=0,
        qso_timeout_seconds=3_600,
        forced_band_hopping_enabled=enabled,
        forced_band_hop_bands=bands,
        forced_band_hop_interval_minutes=interval_minutes,
        forced_band_hop_settle_seconds=settle_seconds,
        allowed_auto_hop_bands=bands,
    )
    app = AutopilotRuntime(config, control=WsjtxUdpControl(transport, 15, armed=True))
    app.handle(heartbeat(), NOW, ENDPOINT)
    app.handle(status(frequency), NOW, ENDPOINT)
    transport.sent.clear()
    return app


def dial_command(transport: FakeTransport) -> SetDialFrequencyPacket:
    command = parse_datagram(transport.sent[-1][0])
    assert isinstance(command, SetDialFrequencyPacket)
    return command


def sent_packets(transport: FakeTransport) -> list[object]:
    return [parse_datagram(data) for data, _ in transport.sent]


def test_forced_hop_requests_20m_to_30m_when_dwell_expires() -> None:
    transport = FakeTransport()
    app = runtime(transport)

    app.handle(None, NOW + timedelta(minutes=10), ENDPOINT)

    assert dial_command(transport).frequency_hz == 10_136_000


def test_forced_hop_wraps_40m_to_20m() -> None:
    transport = FakeTransport()
    app = runtime(transport, frequency=7_074_000)

    app.handle(None, NOW + timedelta(minutes=10), ENDPOINT)

    assert dial_command(transport).frequency_hz == 14_074_000


def test_forced_hop_does_not_request_before_dwell_expires() -> None:
    transport = FakeTransport()
    app = runtime(transport)

    app.handle(None, NOW + timedelta(minutes=9, seconds=59), ENDPOINT)

    assert not any(isinstance(packet, SetDialFrequencyPacket) for packet in sent_packets(transport))


def test_adaptive_band_hop_forces_change_after_maximum_dwell() -> None:
    transport = FakeTransport()
    config = replace(
        AppConfig(),
        candidate_collection_seconds=0,
        adaptive_operation_enabled=False,
        automatic_band_hopping_enabled=True,
        allowed_auto_hop_bands=("20m", "30m", "40m"),
        maximum_band_dwell_minutes=30,
        forced_band_hopping_enabled=False,
    )
    app = AutopilotRuntime(config, control=WsjtxUdpControl(transport, 15, armed=True))
    app.handle(heartbeat(), NOW, ENDPOINT)
    app.handle(status(14_074_000), NOW, ENDPOINT)
    transport.sent.clear()

    app.handle(None, NOW + timedelta(minutes=29, seconds=59), ENDPOINT)
    assert not any(isinstance(packet, SetDialFrequencyPacket) for packet in sent_packets(transport))

    app.handle(None, NOW + timedelta(minutes=30), ENDPOINT)
    assert dial_command(transport).frequency_hz == 10_136_000


def test_maximum_dwell_never_selects_swr_excluded_band() -> None:
    transport = FakeTransport()
    config = replace(
        AppConfig(),
        candidate_collection_seconds=0,
        automatic_band_hopping_enabled=True,
        allowed_auto_hop_bands=("20m", "30m", "40m"),
        maximum_band_dwell_minutes=30,
        forced_band_hopping_enabled=False,
    )
    app = AutopilotRuntime(config, control=WsjtxUdpControl(transport, 15, armed=True))
    app.handle(heartbeat(), NOW, ENDPOINT)
    app.handle(status(14_074_000), NOW, ENDPOINT)
    app._swr_excluded_bands.add("30m")
    transport.sent.clear()

    app.handle(None, NOW + timedelta(minutes=30), ENDPOINT)

    assert dial_command(transport).frequency_hz == 7_074_000


def test_expired_forced_dwell_requests_immediately_while_idle() -> None:
    transport = FakeTransport()
    app = runtime(transport)

    app.handle(None, NOW + timedelta(minutes=10), ENDPOINT)

    assert app.adaptive_state is AdaptiveState.BAND_CHANGING
    assert app._pending_dial_frequency is not None


def test_expired_forced_dwell_defers_during_active_qso() -> None:
    transport = FakeTransport()
    app = runtime(transport)
    app.engine.state.session.state = QsoState.QSO_ACTIVE
    app.engine.state.session.last_activity = NOW

    app.handle(None, NOW + timedelta(minutes=10), ENDPOINT)

    assert not any(isinstance(packet, SetDialFrequencyPacket) for packet in sent_packets(transport))
    assert app._forced_band_hop_pending_band == "30m"


def test_deferred_forced_hop_executes_after_qso_returns_idle() -> None:
    transport = FakeTransport()
    app = runtime(transport)
    app.engine.state.session.state = QsoState.QSO_ACTIVE
    app.engine.state.session.last_activity = NOW
    app.handle(None, NOW + timedelta(minutes=10), ENDPOINT)
    app.engine.state.reset()

    app.handle(None, NOW + timedelta(minutes=10, seconds=1), ENDPOINT)

    assert dial_command(transport).frequency_hz == 10_136_000


def test_set_dial_frequency_is_not_forced_hop_confirmation() -> None:
    transport = FakeTransport()
    app = runtime(transport)
    app.handle(None, NOW + timedelta(minutes=10), ENDPOINT)

    app.handle(status(14_074_000), NOW + timedelta(minutes=10, seconds=1), ENDPOINT)

    assert app._pending_dial_frequency is not None
    assert app._band_resume_at is None


def test_status_frequency_without_destination_drive_profile_blocks_forced_hop() -> None:
    transport = FakeTransport()
    app = runtime(transport, settle_seconds=30)
    app.handle(None, NOW + timedelta(minutes=10), ENDPOINT)

    app.handle(status(10_136_000), NOW + timedelta(minutes=10, seconds=1), ENDPOINT)

    assert app._pending_dial_frequency is None
    assert app._forced_band_hop_dwell_band == "30m"
    assert app._blocked_band_drive_change is not None
    assert app._band_resume_at is None


def test_disabled_forced_hopping_leaves_existing_behavior_unchanged() -> None:
    transport = FakeTransport()
    app = runtime(transport, enabled=False)

    app.handle(None, NOW + timedelta(minutes=11), ENDPOINT)

    assert not any(isinstance(packet, SetDialFrequencyPacket) for packet in sent_packets(transport))


def test_empty_forced_band_configuration_fails_safely(caplog: pytest.LogCaptureFixture) -> None:
    transport = FakeTransport()
    app = runtime(transport, bands=())

    app.handle(None, NOW + timedelta(minutes=11), ENDPOINT)

    assert not any(isinstance(packet, SetDialFrequencyPacket) for packet in sent_packets(transport))
    assert "Forced hopping is enabled but no configured bands are available" in caplog.text


def test_invalid_forced_band_configuration_fails_safely(caplog: pytest.LogCaptureFixture) -> None:
    transport = FakeTransport()
    app = runtime(transport, bands=("not-a-band",))

    app.handle(None, NOW + timedelta(minutes=11), ENDPOINT)

    assert not any(isinstance(packet, SetDialFrequencyPacket) for packet in sent_packets(transport))
    assert "Forced hopping is enabled but no configured bands are available" in caplog.text


@pytest.mark.parametrize("forced", [False, True])
def test_manual_40m_outside_rotation_does_not_bounce_to_80m(forced: bool) -> None:
    transport = FakeTransport()
    app = runtime(transport, bands=("80m", "20m"), enabled=forced, interval_minutes=30)
    app.config = replace(
        app.config, automatic_band_hopping_enabled=True,
        maximum_band_dwell_minutes=30, propagation_band_filter_enabled=False,
    )
    selected = NOW + timedelta(minutes=5)
    app.handle(status(7_074_000), selected, ENDPOINT)
    app.handle(status(7_074_000), selected + timedelta(seconds=1), ENDPOINT)
    app.handle(None, selected + timedelta(minutes=29, seconds=59), ENDPOINT)
    assert not any(isinstance(p, SetDialFrequencyPacket) for p in sent_packets(transport))
    app.handle(None, selected + timedelta(minutes=30), ENDPOINT)
    assert dial_command(transport).frequency_hz == 3_573_000


def test_manual_selection_cancels_queued_hop_and_keeps_swr_exclusions() -> None:
    transport = FakeTransport()
    app = runtime(transport, bands=("80m", "20m"))
    app._forced_band_hop_pending_band = "80m"
    app._swr_excluded_bands.add("80m")
    selected = NOW + timedelta(minutes=3)
    app.handle(status(7_074_000), selected, ENDPOINT)
    assert app._forced_band_hop_pending_band is None
    assert not any(isinstance(p, SetDialFrequencyPacket) for p in sent_packets(transport))
    app.handle(None, selected + timedelta(minutes=10), ENDPOINT)
    assert dial_command(transport).frequency_hz == 14_074_000
    assert app._swr_excluded_bands == {"80m"}


def test_manual_selection_returns_to_normal_rotation_when_back_on_list() -> None:
    transport = FakeTransport()
    app = runtime(transport, bands=("80m", "20m"))
    app.handle(status(7_074_000), NOW + timedelta(minutes=1), ENDPOINT)
    app.handle(status(3_573_000), NOW + timedelta(minutes=2), ENDPOINT)
    app.handle(None, NOW + timedelta(minutes=11), ENDPOINT)
    assert not any(isinstance(p, SetDialFrequencyPacket) for p in sent_packets(transport))
    app.handle(None, NOW + timedelta(minutes=12), ENDPOINT)
    assert dial_command(transport).frequency_hz == 14_074_000


def test_disarmed_evening_on_secondary_channel_starts_fresh_at_arm():
    transport = FakeTransport()
    app = runtime(transport, bands=("15m", "10m", "40m"), interval_minutes=20, frequency=21_091_000)
    app.control.disarm("operator")
    app.handle(status(21_091_000), NOW, ENDPOINT)
    armed_at = NOW + timedelta(hours=2, minutes=27)
    app.handle(None, armed_at, ENDPOINT)
    assert app._forced_band_hop_pending_band is None and app._forced_band_hop_dwell_started_at is None
    assert app.adaptive_snapshot()["rotation"][0] == "Rotation en pause · désarmé"
    assert app.arm_control()
    app.handle(None, armed_at, ENDPOINT)
    snapshot = app.adaptive_snapshot()
    assert snapshot["next_band"] == "10m" and snapshot["next_frequency_hz"] == 28_074_000
    assert snapshot["rotation"] == ("Rotation dans {}", "20:00")
    app.handle(None, armed_at + timedelta(minutes=19, seconds=59), ENDPOINT)
    assert not any(isinstance(p, SetDialFrequencyPacket) for p in sent_packets(transport))
    app.handle(None, armed_at + timedelta(minutes=20), ENDPOINT)
    assert dial_command(transport).frequency_hz == 28_074_000


def test_rearm_clears_deferred_target_and_preserves_swr_exclusions():
    transport = FakeTransport()
    app = runtime(transport)
    app._swr_excluded_bands.add("40m")
    app.engine.state.session.state = QsoState.QSO_ACTIVE
    app.engine.state.session.last_activity = NOW
    app.handle(None, NOW + timedelta(minutes=11), ENDPOINT)
    assert app._forced_band_hop_pending_band == "30m"
    app.engine.state.reset()
    app.control.disarm("operator")
    assert app.arm_control()
    app.handle(None, NOW + timedelta(hours=2), ENDPOINT)
    assert app._forced_band_hop_pending_band is None
    assert app._swr_excluded_bands == {"40m"}
    assert app._pending_dial_frequency is None


def test_deferred_destination_rechecked_after_swr_exclusion():
    transport = FakeTransport()
    app = runtime(transport)
    app.handle(status(14_074_000, transmitting=True), NOW + timedelta(minutes=10), ENDPOINT)
    assert app._forced_band_hop_pending_band == "30m"
    app._swr_excluded_bands.add("30m")
    app.handle(status(14_074_000), NOW + timedelta(minutes=11), ENDPOINT)
    assert not any(isinstance(p, SetDialFrequencyPacket) for p in sent_packets(transport))
    app.handle(None, NOW + timedelta(minutes=11, seconds=2), ENDPOINT)
    assert dial_command(transport).frequency_hz == 7_074_000


def test_scheduled_order_ignores_propagation_ranking(monkeypatch):
    transport = FakeTransport()
    app = runtime(transport)
    monkeypatch.setattr(app, "_split_bands_by_propagation", lambda bands: (("20m", "40m"), ("30m",)))
    assert app._forced_band_hop_bands() == ("20m", "30m", "40m")
    assert app.adaptive_snapshot()["next_band"] == "30m"
    app.handle(None, NOW + timedelta(minutes=10), ENDPOINT)
    assert dial_command(transport).frequency_hz == 10_136_000


def test_wait_for_tx_enable_and_settling_before_hop():
    transport = FakeTransport()
    app = runtime(transport)
    due = NOW + timedelta(minutes=10)
    app.handle(replace(status(14_074_000), tx_enabled=True), due, ENDPOINT)
    assert app.adaptive_snapshot()["rotation"][0] == "En attente de la fin du TX"
    app._band_resume_at = due + timedelta(seconds=20)
    app.handle(status(14_074_000), due + timedelta(seconds=2), ENDPOINT)
    assert app._pending_dial_frequency is None
    assert app.adaptive_snapshot()["rotation"] == ("Stabilisation · {} s", "18")
    app.handle(None, due + timedelta(seconds=20), ENDPOINT)
    assert dial_command(transport).frequency_hz == 10_136_000


def test_missing_status_confirmation_disarms_once_and_reports_frequency():
    transport = FakeTransport()
    app = runtime(transport)
    due = NOW + timedelta(minutes=10)
    app.handle(None, due, ENDPOINT)
    app.handle(None, due + timedelta(seconds=6), ENDPOINT)
    app.handle(None, due + timedelta(minutes=15), ENDPOINT)
    assert not app.control.armed
    assert app.adaptive_snapshot()["rotation"] == ("Fréquence non confirmée · {}", "WSJT-X · 10.136000 MHz")
    assert len([p for p in sent_packets(transport) if isinstance(p, SetDialFrequencyPacket)]) == 1


@pytest.mark.parametrize("frequency,mode", [(0, "FT8"), (14_074_000, "USB"), (14_074_000, "FT4")])
def test_no_blind_hop_without_supported_frequency(frequency, mode):
    transport = FakeTransport()
    app = runtime(transport)
    app.handle(replace(status(frequency), mode=mode), NOW + timedelta(minutes=10), ENDPOINT)
    app.handle(None, NOW + timedelta(hours=1), ENDPOINT)
    assert not any(isinstance(p, SetDialFrequencyPacket) for p in sent_packets(transport))
    assert app.control.armed


def test_zero_interval_cannot_start_continuous_rotation():
    transport = FakeTransport()
    app = runtime(transport, interval_minutes=0)
    app.handle(None, NOW + timedelta(minutes=1), ENDPOINT)
    assert app._pending_dial_frequency is None and app.control.armed


def test_confirmed_hop_blocked_on_missing_profile_is_explained():
    transport = FakeTransport()
    app = runtime(transport)
    app.handle(None, NOW + timedelta(minutes=10), ENDPOINT)
    app.handle(status(10_136_000), NOW + timedelta(minutes=10, seconds=1), ENDPOINT)
    snapshot = app.adaptive_snapshot()
    assert snapshot["rotation"] == ("Profil TX à vérifier · {}", "30m")
    assert snapshot["next_frequency_hz"] is None


def test_invalid_cross_band_override_is_skipped_before_tuning():
    transport = FakeTransport()
    app = runtime(transport)
    app.config = replace(app.config, auto_hop_band_frequencies={"30m": {"FT8": 3_573_000}})
    assert app.adaptive_snapshot()["next_band"] == "40m"
    app.handle(None, NOW + timedelta(minutes=10), ENDPOINT)
    assert dial_command(transport).frequency_hz == 7_074_000


@pytest.mark.parametrize("state", [AdaptiveState.PARITY_CHANGE_PENDING, AdaptiveState.BAND_HOP_PENDING])
def test_rearm_discards_old_adaptive_requests(state):
    transport = FakeTransport()
    app = runtime(transport, enabled=False)
    app.config = replace(app.config, automatic_band_hopping_enabled=True, minimum_band_dwell_minutes=0)
    app.control.disarm("operator")
    app.adaptive_state = state
    assert app.arm_control()
    app.handle(None, NOW + timedelta(hours=2), ENDPOINT)
    assert app.adaptive_state is AdaptiveState.NORMAL
    assert all(packet == serialize_query_tx_audio_attenuation(3, "WSJT-X") for packet, _ in transport.sent)


def test_hamlib_readback_failure_cannot_cause_repeated_retunes():
    from types import SimpleNamespace

    transport = FakeTransport()
    app = runtime(transport)
    writes = []
    cat = SimpleNamespace(set_frequency=lambda frequency: writes.append(frequency) or True,
                          read_frequency=lambda: 14_074_000)
    app.ftx1_band_drive = SimpleNamespace(cat=cat)
    due = NOW + timedelta(minutes=10)
    for n in range(20):
        app.handle(None, due + timedelta(milliseconds=50*n), ENDPOINT)
    assert writes == [10_136_000]
    assert not app.control.armed
    assert app.rotation_status(due)[1][1] == "Hamlib · 10.136000 MHz"


@pytest.mark.parametrize("enabled", [True, False])
def test_initial_qsy_before_dwell_even_outside_rotation(enabled):
    transport = FakeTransport()
    app = runtime(transport, frequency=14_250_000, enabled=enabled)
    app.control.disarm("operator")
    assert app.arm_control("15m")
    assert dial_command(transport).frequency_hz == 21_074_000
    assert app.control.profile_pending and not app.control.set_tx_period("WSJT-X", True)
    app.handle(status(14_250_000), NOW, ENDPOINT)
    app.handle(status(21_074_000), NOW, ("127.0.0.1", 42))
    app.handle(replace(status(21_074_000), header=PacketHeader(3, 1, "Other")), NOW, ENDPOINT)
    assert app._forced_band_hop_dwell_started_at is None and app.control.profile_pending
    confirmed = NOW + timedelta(seconds=1)
    app.handle(status(21_074_000), confirmed, ENDPOINT)
    assert app.control.armed and not app.control.profile_pending
    assert app.config.forced_band_hop_bands == ("20m", "30m", "40m")
    assert app.last_band_change_at == confirmed
    assert app._forced_band_hop_dwell_started_at == (confirmed if enabled else None)
    app.handle(None, confirmed + timedelta(minutes=10) - timedelta(seconds=1))
    assert [p for p in sent_packets(transport) if isinstance(p, SetDialFrequencyPacket)] == [sent_packets(transport)[0]]
    app.handle(None, confirmed + timedelta(minutes=10))
    if enabled:
        assert dial_command(transport).frequency_hz == 14_074_000
    else:
        assert all(p.header.packet_type in (20, 22) for p in sent_packets(transport))
        assert sum(isinstance(p, SetDialFrequencyPacket) for p in sent_packets(transport)) == 1


@pytest.mark.parametrize("event", ["tx", "mode", "timeout", "cancel", "lost_ap1"])
def test_initial_qsy_fails_closed(event):
    transport = FakeTransport()
    app = runtime(transport, frequency=7_135_000)
    app.control.disarm("operator")
    assert app.arm_control("40m")
    assert dial_command(transport).frequency_hz == 7_074_000
    if event == "cancel":
        app.control.disarm("operator")
    packet = {
        "tx": status(7_074_000, transmitting=True),
        "mode": replace(status(7_074_000), mode="FT4"),
        "lost_ap1": replace(heartbeat(), revision="standard"),
    }.get(event, status(7_074_000))
    now = NOW + timedelta(seconds=60 if event == "timeout" else 1)
    app.handle(packet, now, ENDPOINT)
    app.handle(status(7_074_000), now, ENDPOINT)
    assert not app.control.armed and not app.control.profile_pending
    assert not app._band_transition_pending()
    # Periodic read-only attenuation queries (22) can run even when disarmed.
    commands = [p.header.packet_type for p in sent_packets(transport) if p.header.packet_type != 22]
    assert commands == ([20, 8] if event == "tx" else [20])


def test_initial_band_guards_and_no_redundant_dial():
    transport = FakeTransport()
    app = runtime(transport)
    app.control.disarm("operator")
    app._swr_excluded_bands.add("40m")
    assert not app.arm_control("40m") and not app.arm_control("invalid")
    for packet in [status(14_074_000, transmitting=True), replace(status(14_074_000), tx_enabled=True),
                   replace(status(14_074_000), mode="FT4")]:
        app.handle(packet, NOW, ENDPOINT)
        assert not app.arm_control("15m") and not app.control.armed
    app.handle(status(14_074_000), NOW, ENDPOINT)
    assert app.arm_control("20m") and not app.control.profile_pending
    assert not transport.sent and app._swr_excluded_bands == {"40m"}
