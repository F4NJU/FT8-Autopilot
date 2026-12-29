"""Exercise the actual runtime and UDP adapter, using only fake CAT and an in-memory transport."""
import time
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from wsjtx_autopilot.config import AppConfig, UserSettings
from wsjtx_autopilot.control.wsjtx_udp import WsjtxUdpControl
from wsjtx_autopilot.ftx1 import FTX1BandDriveController
from wsjtx_autopilot.gui.ap1_version import EXPECTED_REVISION
from wsjtx_autopilot.gui.mobile_panel import band_plan
from wsjtx_autopilot.gui.mobile_radio import MobileRadio
from wsjtx_autopilot.gui.worker import BackendWorker
from wsjtx_autopilot.hamlib import HamlibFtx1Controller
from wsjtx_autopilot.mobile import Lease
from wsjtx_autopilot.runtime import AutopilotRuntime
from wsjtx_autopilot.wsjtx.models import HeartbeatPacket, PacketHeader, StatusPacket, TuneStatePacket
from wsjtx_autopilot.wsjtx.protocol import serialize_set_dial_frequency, serialize_set_tune

ENDPOINT = ("127.0.0.1", 2237)
DIAL = 14_074_000


def packet(freq=DIAL, tx=False):
    return StatusPacket(PacketHeader(3, 1, "AP"), freq, "FT8", "", "", "FT8", False, tx, False,
                        1000, 1000, "", "", "", False, "", False, 0, 0xFFFFFFFF, 15, "Default", "")


@pytest.fixture
def rig(tmp_path):
    transport = Mock()
    sent = []

    def send(data, address):
        assert address == ENDPOINT
        sent.append(data)
        return len(data)

    transport.sendto.side_effect = send
    kill = tmp_path / "DISARM_AUTOPILOT"
    control = WsjtxUdpControl(transport, 15, armed=False, kill_switch_file=kill)
    cat = Mock(is_ftx1=True, is_ready=True, detected_radio_model="Yaesu FTX-1")
    cat.read_ptt.return_value = False
    cat.read_frequency.return_value = DIAL
    cat.read_swr.return_value = 1.4
    cat.read_power.return_value = 4.0
    cat.read_requested_power_watts.return_value = 5.0
    cat.swr_protection_capability.return_value = "numeric"
    cat.read_rf_power_fraction.return_value = 0.6

    def power(fraction):
        cat.read_rf_power_fraction.return_value = fraction
        return True

    cat.set_rf_power_fraction.side_effect = power
    rt = AutopilotRuntime(AppConfig(ftx1_hamlib_enabled=True, ftx1_swr_protection_enabled=True),
                          control=control, ftx1_band_drive=FTX1BandDriveController(cat))
    stamp = datetime.now(timezone.utc)
    rt.handle(HeartbeatPacket(PacketHeader(3, 0, "AP"), 3, "3.2.0", EXPECTED_REVISION), stamp, ENDPOINT)
    rt.handle(packet(), stamp, ENDPOINT)
    sent.clear()
    link = Lease()
    link.until = time.monotonic() + 8
    ops = MobileRadio()

    def start(action="swrTest", value="5W", ttl=1.5):
        ops.start(rt, link, action, value, "14.074000 MHz", time.monotonic() + ttl)

    def poll(item):
        rt.handle(item, datetime.now(timezone.utc), ENDPOINT)
        ops.poll(item)

    with patch("wsjtx_autopilot.gui.mobile_radio.threading.Timer") as timer:
        yield SimpleNamespace(rt=rt, ops=ops, cat=cat, sent=sent, kill=kill, lease=link, start=start,
                              poll=poll, timer=timer)
        ops.cancel()
        assert not control.armed


def tune(active):
    return TuneStatePacket(PacketHeader(3, 25, "AP"), active)


def test_qsy_uses_cat_with_matching_status_and_never_arms(rig):
    rig.start("qsy", "15m")
    rig.cat.set_frequency.assert_called_once_with(21_074_000)
    assert rig.ops.active == "qsy"
    rig.poll(packet(21_074_000))
    assert rig.ops.active == "qsy"
    rig.cat.read_frequency.return_value = 21_074_000
    rig.poll(packet(21_074_000))
    assert rig.ops.result["code"] == "onBand"
    assert not rig.sent
    rig.cat.start_tune.assert_not_called()


def test_qsy_without_cat_only_uses_primary_ft8_and_exclusions(rig):
    rig.rt.ftx1_band_drive = None
    rig.rt._swr_excluded_bands.add("40m")
    rig.start("qsy", "40m")
    rig.start("qsy", "14090000")
    assert not rig.sent
    rig.start("qsy", "15m")
    assert rig.sent == [serialize_set_dial_frequency(3, "AP", 21_074_000)]
    rig.ops.until = 0
    rig.ops.poll()
    assert rig.ops.result["code"] == "unconfirmed"
    assert not rig.rt.control.set_dial_frequency("AP", DIAL)
    assert not rig.rt.control.set_tune("AP", True)


@pytest.mark.parametrize("reason", ["kill", "tx", "tx_enabled", "lease", "ptt", "power", "cat", "revision",
                                    "excluded", "no_meter", "timeout", "wrong_rig", "pending"])
def test_probe_refuses_unsafe_or_stale_state(rig, reason):
    if reason == "kill":
        rig.kill.touch()
    elif reason == "tx":
        rig.rt.status.transmitting = True
    elif reason == "tx_enabled":
        rig.rt.status.tx_enabled = True
    elif reason == "lease":
        rig.lease.revoked = True
    elif reason == "ptt":
        rig.cat.read_ptt.return_value = None
    elif reason == "power":
        rig.cat.read_requested_power_watts.return_value = 50
    elif reason == "cat":
        rig.cat.read_frequency.return_value = 7_074_000
    elif reason == "revision":
        rig.rt._display_revisions.clear()
    elif reason == "excluded":
        rig.rt._swr_excluded_bands.add("20m")
    elif reason == "no_meter":
        rig.cat.swr_protection_capability.return_value = "uncertain"
    elif reason == "wrong_rig":
        rig.cat.is_ftx1 = False
    elif reason == "pending":
        rig.rt._pending_watchdog_halt = object()
    rig.start(ttl=-1 if reason == "timeout" else 1.5)
    assert not rig.ops.active and not rig.rt.manual_swr_active
    assert rig.cat.read_rf_power_fraction() == 0.6
    assert serialize_set_tune(3, "AP", True) not in rig.sent


@pytest.mark.parametrize("swr,code", [(1.35, "measured"), (2.5, "high"), (None, "noReading")])
def test_probe_reads_under_carrier_stops_then_restores_only_after_rx(rig, swr, code):
    rig.start()
    assert rig.sent == [serialize_set_tune(3, "AP", True)]
    assert rig.rt.manual_swr_active and not rig.rt.arm_control()
    assert rig.cat.read_rf_power_fraction() == 0.05
    assert rig.timer.call_args.args[0] == 2
    rig.timer.return_value.start.assert_called_once()
    rig.cat.read_swr.return_value = swr
    rig.cat.read_ptt.return_value = True
    rig.poll(tune(True))
    rig.poll(packet(tx=True))
    for _ in range(2 if code == "measured" else 1):
        rig.ops.next_sample = 0
        rig.ops.poll()
    assert rig.ops.active == "stopping"
    assert serialize_set_tune(3, "AP", False) in rig.sent
    rig.cat.stop_transmit.assert_called()
    assert rig.cat.read_rf_power_fraction() == 0.05
    rig.poll(tune(False))
    rig.cat.read_ptt.return_value = False
    rig.poll(packet())
    assert rig.cat.read_rf_power_fraction() == 0.6
    assert rig.ops.result["code"] == code
    assert not rig.rt.manual_swr_active
    assert ("20m" in rig.rt._swr_excluded_bands) == (code == "high")
    rig.cat.start_tune.assert_not_called()
    if code == "high":
        rig.start("swrReset", "reset")
        assert not rig.rt._swr_excluded_bands and rig.ops.result["code"] == "cleared"


@pytest.mark.parametrize("power,reason", [
    (5.51, "over_5.5W"), (None, "invalid_power"), (float("nan"), "invalid_power"),
])
def test_rejected_first_sample_is_logged_only_after_stop(rig, caplog, power, reason):
    caplog.set_level("INFO", logger=MobileRadio.__module__)
    rig.start()
    rig.cat.read_power.return_value = power
    rig.cat.read_swr.return_value = 3.2
    rig.cat.read_ptt.return_value = True
    rig.poll(tune(True))
    rig.poll(packet(tx=True))
    rig.ops.next_sample = 0
    rig.ops.poll()
    assert rig.ops.active == "stopping"
    assert serialize_set_tune(3, "AP", False) in rig.sent
    assert "[SWR_TEST]" not in caplog.text
    rig.poll(tune(False))
    rig.cat.read_ptt.return_value = False
    rig.poll(packet())
    assert rig.ops.result["code"] == "power"
    assert not rig.ops.samples and "swr" not in rig.ops.result
    assert not rig.rt._swr_excluded_bands
    assert rig.cat.read_rf_power_fraction() == 0.6
    assert caplog.text.count("[SWR_TEST] elapsed_ms=") == 1
    assert f"power_w={power} swr_raw=3.2 sample={reason}" in caplog.text


def test_probe_log_keeps_each_reading_separate_from_peak_swr(rig, caplog):
    caplog.set_level("INFO", logger=MobileRadio.__module__)
    rig.start()
    rig.cat.read_ptt.return_value = True
    rig.poll(tune(True))
    rig.poll(packet(tx=True))
    for power, swr in [(0.0, 1.0), (5.5, 1.4), (4.8, 1.2)]:
        rig.cat.last_power_rm5 = {0.0: 0, 5.5: 52, 4.8: 48}[power]
        rig.cat.read_power.return_value = power
        rig.cat.read_swr.return_value = swr
        rig.ops.next_sample = 0
        rig.ops.poll()
    rig.poll(tune(False))
    rig.cat.read_ptt.return_value = False
    rig.poll(packet())
    assert rig.ops.result["code"] == "measured" and rig.ops.result["swr"] == 1.4
    assert rig.ops.samples == [1.4, 1.2]
    assert "power_w=0.0 swr_raw=1.0 sample=insufficient_rf_or_ptt" in caplog.text
    assert "power_w=5.5 swr_raw=1.4 sample=accepted rm5=52" in caplog.text
    assert "power_w=4.8 swr_raw=1.2 sample=accepted rm5=48" in caplog.text


@pytest.mark.parametrize("raw,expected,code", [(47, 4.7, "measured"), (52, 5.5, "measured"), (53, 5.75, "power")])
def test_spa1_probe_with_calibrated_meter_and_unchanged_cutoff(rig, raw, expected, code, caplog):
    caplog.set_level("INFO", logger=MobileRadio.__module__)
    meter = HamlibFtx1Controller("unused", 4800, .25)
    replies = {"f": "14074000", "\\get_info": "ID0840", "\\send_raw ; AC;": "AC101;",
               "\\hamlib_version": "rigctl(d), Hamlib 4.7.2", "\\send_raw ; PC;": "PC2065;",
               "\\send_raw ; RM5;": f"RM5{raw:03d};"}
    meter._command = Mock(side_effect=replies.__getitem__)

    def read():
        watts = meter.read_power()
        rig.cat.last_power_rm5 = meter.last_power_rm5
        return watts

    rig.cat.read_power.side_effect = read
    rig.cat.read_swr.return_value = 1.0
    rig.start()
    rig.cat.read_ptt.return_value = True
    rig.poll(tune(True))
    rig.poll(packet(tx=True))
    for _ in range(2 if code == "measured" else 1):
        rig.ops.next_sample = 0
        rig.ops.poll()
    assert rig.ops.active == "stopping"
    rig.poll(tune(False))
    rig.cat.read_ptt.return_value = False
    rig.poll(packet())
    assert rig.ops.result["code"] == code
    assert rig.ops.samples == ([1.0, 1.0] if code == "measured" else [])
    assert f"power_w={expected}" in caplog.text and f"rm5={raw}" in caplog.text
    assert rig.cat.read_rf_power_fraction() == 0.6


def test_lost_lease_and_unconfirmed_stop_never_restore_power(rig):
    rig.start()
    rig.lease.revoked = True
    rig.ops.poll()
    assert rig.ops.active == "stopping"
    rig.ops.until = 0
    rig.ops.poll()
    assert rig.rt.ptt_unconfirmed and rig.ops.result["code"] == "checkRX"
    assert rig.cat.read_rf_power_fraction() == 0.05
    assert rig.sent.count(serialize_set_tune(3, "AP", True)) == 1


def test_independent_cutoff_sends_off_even_with_kill_file(rig):
    rig.start()
    rig.kill.touch()
    _, stop, args = rig.timer.call_args.args
    stop(*args)
    assert serialize_set_tune(3, "AP", False) in rig.sent
    assert not rig.rt.control.manual_carrier("AP", DIAL, True)


def test_live_rotation_keeps_order_windows_and_swr_exclusions(rig):
    bands = ["20m", "15m", "40m"]
    settings = UserSettings(forced_band_hop_bands=["40m"], rotation_windows={"40m": "21:00-03:00"})
    for bad in ("both|5||40m", "both|0|20m|40m", "manual|5||", "auto|5|11m|40m",
                "both|5|20m,20m|40m", "auto|nan|20m|40m", "bad|5|20m|40m", "auto|1|20m"):
        assert band_plan(settings, bad, bands) is None
    valid = band_plan(settings, "both|12.5|15m,20m|40m,20m", bands)
    rig.rt._swr_excluded_bands.add("40m")
    worker = SimpleNamespace(_settings=settings, _runtime=rig.rt)
    BackendWorker.rotation_from_phone(worker, valid)
    assert rig.rt.config.allowed_auto_hop_bands == ("15m", "20m")
    assert rig.rt.config.forced_band_hop_interval_minutes == 12.5
    assert rig.rt.config.rotation_windows == {"40m": "21:00-03:00"}
    assert rig.rt._swr_excluded_bands == {"40m"}
