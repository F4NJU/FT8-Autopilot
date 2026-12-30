"""One supervised, time-limited FT8 reply session using the desktop backend, without a window."""

from __future__ import annotations

import argparse
import logging
import math
import signal
import threading
import time
from dataclasses import dataclass, replace
from datetime import datetime, timezone

from .config import AppPaths, SettingsStore, UserSettings
from .config.windows import in_window
from .engine.adaptive import PRIMARY_FT8_DIALS
from .gui.ap1_version import EXPECTED_REVISION
from .logging_setup import configure_logging
from .wsjtx.models import StatusPacket

LOG = logging.getLogger(__name__)


class Refused(RuntimeError):
    """A session cannot start or cannot continue safely."""


def stop_files(paths: AppPaths):
    # Upgrades may keep their database in WSJTX-AutoPilot and write logs in
    # FT8-AutoPilot. Honour an operator stop in either location.
    return tuple(root / "DISARM_AUTOPILOT" for root in dict.fromkeys((paths.data_dir, paths.log_dir.parent)))


def request_stop(paths: AppPaths):
    path = stop_files(paths)[0]
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.touch(exist_ok=False)
    except FileExistsError:
        pass
    return path


def matches_setting(reading, expected):
    # Hamlib power2mW truncates decimal fractions, e.g. 64999 mW for 65 W.
    return reading is not None and expected - 0.001 <= reading <= expected


@dataclass(frozen=True)
class Plan:
    band: str
    watts: int
    seconds: int
    live: bool = False
    power_trace: bool = False

    @property
    def dial(self):
        return PRIMARY_FT8_DIALS[self.band]

    def settings(self, saved: UserSettings, now: datetime) -> UserSettings:
        if self.band not in PRIMARY_FT8_DIALS or not 1 <= self.watts <= 65 or not 90 <= self.seconds <= 600:
            raise Refused("invalid test limits")
        if not saved.forced_band_hopping_enabled or self.band not in saved.forced_band_hop_bands:
            raise Refused("band outside rotation")
        if saved.allowed_auto_hop_bands and self.band not in saved.allowed_auto_hop_bands:
            raise Refused("band not allowed")
        window = saved.rotation_windows.get(self.band)
        if window is not None and not in_window(window, now):
            raise Refused("outside UTC window")
        if not (saved.local_callsign and saved.bind_address == "127.0.0.1" and saved.udp_port
                and saved.ftx1_cat2_enabled and saved.ftx1_hamlib_enabled and saved.ftx1_swr_protection_enabled
                and saved.ftx1_alc_control_enabled and saved.ftx1_auto_apply_band_profiles
                and self.band in saved.ftx1_band_profiles and saved.ftx1_meter_poll_seconds <= 1):
            raise Refused("local WSJT-X, band profile, CAT, ALC and SWR protection required")
        return replace(saved, cq_mode="off", adaptive_operation_enabled=False, automatic_band_hopping_enabled=False,
                       forced_band_hopping_enabled=False, atu100_tune_on_band_change=False,
                       discord_presence_enabled=False, ftx1_swr_limit=min(2.0, saved.ftx1_swr_limit),
                       ftx1_swr_trip_samples=1)


@dataclass
class Guard:
    plan: Plan
    window: str | None
    instance: str
    tx_since: float | None = None
    periods: int = 0
    traced_samples: int = 0

    def check(self, rt, now: datetime, tick: float):
        s = rt.status
        if rt._wsjtx_watchdog_active.get(self.instance):
            raise Refused("WSJT-X watchdog")
        if not rt.control.armed or rt.ptt_unconfirmed or rt._swr_recovery or rt.antenna_safety_level == "fault":
            raise Refused("disarmed or station fault")
        if (s.instance_id != self.instance or s.mode != "FT8" or s.dial_frequency != self.plan.dial
                or rt._display_revision(now) != EXPECTED_REVISION
                or (rt._band_transition_pending() and not rt.control.profile_pending)
                or (self.window is not None and not in_window(self.window, now))):
            raise Refused("unexpected station, mode, frequency or schedule")
        if not s.transmitting:
            self.tx_since = None
            self.traced_samples = 0
            return
        if self.tx_since is None:
            self.tx_since = tick
            self.periods += 1
        elapsed = tick - self.tx_since
        if elapsed >= 15:
            raise Refused("TX exceeded FT8 period")
        if not matches_setting(rt.last_hamlib_requested_power_watts, self.plan.watts):
            raise Refused("power setting changed")
        if elapsed >= 3 and not any(w and w >= 1 for w, _ in rt._hamlib_drive_samples):
            raise Refused("TX meter timeout")
        if not rt._hamlib_drive_samples:
            return
        power, alc = rt._hamlib_drive_samples[-1]
        swr = rt.last_hamlib_swr
        if not all(v is not None and math.isfinite(v) and v >= 0 for v in (power, swr, alc)):
            raise Refused("invalid TX meters")
        if power > self.plan.watts or (power >= 1 and not 1 <= swr < rt.config.ftx1_swr_limit):
            raise Refused("power or SWR limit")
        if alc > rt.config.ftx1_alc_maximum:
            raise Refused("ALC limit")
        # Only after the safety checks. Alternate meters to keep each poll
        # to one extra read. Never use these raw values for drive control.
        n = len(rt._hamlib_drive_samples)
        if self.plan.power_trace and n > self.traced_samples and power >= 1:
            self.traced_samples = n
            voltage = n % 2 == 1
            raw = rt.ftx1_band_drive.cat.read_supply_meter(voltage=voltage)
            if raw is None:
                raise Refused("supply meter unavailable")
            LOG.info("[POWER-TRACE] frame=%d t=%.2f df=%s att=%s W=%.2f ALC=%.4f SWR=%.2f %s=%d",
                     self.periods, elapsed, s.tx_df, rt.current_tx_audio_attenuation, power, alc, swr,
                     "VDD_raw" if voltage else "IDD_raw", raw)


def verify_station(worker, plan, *, target):
    rt = worker._runtime
    s = rt.status
    cat = getattr(rt.ftx1_band_drive, "cat", None)
    if (not worker._check_link() or not cat or not cat.is_ftx1 or not rt.control.manual_allowed
            or rt.ptt_unconfirmed or rt._swr_recovery or rt._hamlib_swr_fault_latched
            or rt._wsjtx_watchdog_active.get(s.instance_id)
            or rt.antenna_safety_level == "fault" or plan.band in rt._swr_excluded_bands
            or rt._qso_in_progress() or s.transmitting or s.tx_enabled or s.mode != "FT8"
            or rt._display_revision(datetime.now(timezone.utc)) != EXPECTED_REVISION
            or cat.read_ptt() is not False or cat.read_frequency() != s.dial_frequency
            or cat.swr_protection_capability() != "numeric"):
        from .station_checks import unlisted_cat_port

        problem = getattr(cat, "last_config_error", "")
        if not getattr(cat, "is_ready", False) and (port := unlisted_cat_port(cat)):
            problem = f"{port} not listed by Windows"
        raise Refused("CAT / AP1 / RX preflight failed" + (f": {problem}" if problem else ""))
    if target:
        if s.dial_frequency != plan.dial:
            raise Refused(f"expected {plan.dial} Hz, got {s.dial_frequency} Hz")
        requested = cat.read_requested_power_watts(plan.dial, "FT8")
        configured = cat.read_configured_power()
        LOG.info("[TEST] RX power readback Hamlib=%s W CAT=%s W", requested, configured)
        if not matches_setting(requested, plan.watts) or configured != plan.watts:
            raise Refused(f"expected {plan.watts} W, Hamlib={requested} W, CAT={configured} W")
        if plan.power_trace:
            voltage = cat.read_supply_meter(voltage=True)
            current = cat.read_supply_meter(voltage=False)
            LOG.info("[POWER-TRACE] RX VDD_raw=%s IDD_raw=%s", voltage, current)
            if voltage is None or current is None or cat.read_ptt() is not False:
                raise Refused("supply meter or RX unavailable")


def prepare(worker, plan, pump):
    from .gui.viewmodels import StatusView
    from .mobile import Lease

    rt = worker._runtime
    deadline = time.monotonic() + 40
    while not (worker._connected and rt.status.dial_frequency and rt._display_revision(datetime.now(timezone.utc))):
        if time.monotonic() >= deadline:
            raise Refused("no fresh AP1 status")
        pump()
    verify_station(worker, plan, target=False)
    if rt.status.dial_frequency != plan.dial and plan.live:
        # Same disarmed, PTT-checked RX transaction as the desktop's remote panel.
        lease = Lease()
        lease.until = time.monotonic() + 10
        worker.mobile.start(rt, lease, "qsy", plan.band, StatusView.from_status(rt.status).frequency, lease.until)
        while worker.mobile.active and lease.valid():
            pump()
        if worker.mobile.result.get("code") != "onBand":
            raise Refused("unconfirmed RX band change")
    pump()
    verify_station(worker, plan, target=True)
    LOG.info("[TEST] RX verified band=%s dial=%d setting=%d W", plan.band, plan.dial, plan.watts)


def stop_and_verify(worker, pump):
    rt = worker._runtime
    rt.operator_stop("station_test_end", "station_test")
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        pump(stopping=True)
        if (not rt.control.armed and not rt.stop_wait_instance and not rt.status.tx_enabled
                and not rt.status.transmitting and rt._read_stop_ptt() is False):
            LOG.info("[TEST] RX confirmed, PTT off, disarmed")
            return
    rt.fail_safe_disarm("station_test_unconfirmed", "station_test")
    raise Refused("RX NOT CONFIRMED - check radio immediately")


def run_session(plan, worker, pump, window):
    prepare(worker, plan, pump)
    if not plan.live:
        return
    rt = worker._runtime
    guard = Guard(plan, window, rt.status.instance_id)
    if window is not None and not in_window(window, datetime.now(timezone.utc)):
        raise Refused("outside UTC window")
    deadline = time.monotonic() + plan.seconds
    # Request a WSJT-X halt even if a CAT read stalls the polling loop.
    timer = threading.Timer(plan.seconds, rt.control.halt_tx, (guard.instance, "test_deadline"))
    timer.daemon = True
    timer.start()
    try:
        worker.arm()
        if not rt.control.armed:
            raise Refused("arming refused")
        LOG.info("[TEST] replies only, hard limit %d s, no rearm", plan.seconds)
        finishing = False
        while True:
            tick = time.monotonic()
            if tick >= deadline:
                LOG.warning("[TEST] hard time limit")
                break
            # Runtime clears stop_after_qso when disarming. Check the actual
            # transition, then still require independent RX/PTT confirmation.
            if (finishing and not rt.control.armed and rt.control.last_disarm_reason == "after_qso"
                    and not rt._wsjtx_watchdog_active.get(guard.instance)
                    and not rt.ptt_unconfirmed and not rt._swr_recovery and rt.antenna_safety_level != "fault"):
                LOG.info("[TEST] planned stop after contact")
                break
            guard.check(rt, datetime.now(timezone.utc), tick)
            if deadline - tick <= 60 and not finishing:
                LOG.info("[TEST] finishing current contact")
                finishing = True
                rt.request_stop_after_qso()
                if not rt.control.armed:
                    continue
            pump()
    finally:
        try:
            stop_and_verify(worker, pump)
        finally:
            timer.cancel()
            timer.join()
            LOG.info("[TEST] TX periods started=%d", guard.periods)


def run(plan: Plan, paths: AppPaths):
    from PySide6.QtCore import QCoreApplication

    from .gui.logbook_queue import LogbookQueue
    from .gui.worker import BackendWorker
    from .wavelog import WavelogLotwCatalog

    store = SettingsStore(paths.settings_path)
    if not store.path.is_file():
        raise Refused("configure the station first")
    settings = plan.settings(store.load(), datetime.now(timezone.utc))
    stops = stop_files(paths)
    LOG.info("[TEST] stop files=%s", [str(path) for path in stops])
    interrupted = threading.Event()
    errors = []

    class StationWorker(BackendWorker):
        def _observe_link(self, received, now):
            super()._observe_link(received, now)
            packet = received.packet
            if isinstance(packet, StatusPacket) and packet.de_call.upper() != settings.local_callsign.upper():
                errors.append("WSJT-X callsign mismatch")

    app = QCoreApplication.instance() or QCoreApplication([])
    worker = StationWorker(settings)
    worker.error.connect(errors.append)
    queue = LogbookQueue(paths.data_dir / "logbook-queue.sqlite3", lambda message: message)
    queue.notice.connect(lambda message: LOG.info("[TEST] logbook %s", message))

    def check_stop():
        if errors:
            raise Refused(errors[0])
        if interrupted.is_set() or any(path.exists() for path in stops):
            raise Refused("operator stop")

    def pump(*, stopping=False):
        if not stopping:
            check_stop()
        worker._poll()
        app.processEvents()
        if not stopping:
            check_stop()
        time.sleep(0.04)

    previous = signal.signal(signal.SIGINT, lambda *_: interrupted.set())
    try:
        check_stop()
        worker._open_backend(exclusive=True)
        worker._runtime.allow_swr_recovery = False
        check_stop()
        if plan.live:
            if settings.wavelog_unconfirmed_dxcc_only:
                catalog = WavelogLotwCatalog(paths.data_dir / "wavelog_lotw_confirmations.json")
                worker.update_wavelog_lotw_calls(catalog.load_cache())
            queue.configure(settings)
            worker.logbook_qso.connect(queue.received)
        run_session(plan, worker, pump, settings.rotation_windows.get(plan.band))
    finally:
        signal.signal(signal.SIGINT, previous)
        worker.stop()
        while not queue.stop():
            app.processEvents()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stop", action="store_true", help="Request a local stop. The file also blocks future arming.")
    parser.add_argument("--band", choices=PRIMARY_FT8_DIALS)
    parser.add_argument("--watts", type=int, help="Expected setting, never written (1-65 W)")
    parser.add_argument("--seconds", default=360, type=int, help="Hard limit including 60 s to finish the QSO (90-600)")
    parser.add_argument("--live", action="store_true", help="Allow supervised QSY and FT8 replies. Default checks RX only.")
    parser.add_argument("--power-trace", action="store_true", help="Trace raw FTX-1 VDD and IDD readings in the log.")
    args = parser.parse_args()
    paths = AppPaths.from_environment()
    if args.stop:
        print(request_stop(paths))
        return
    if args.band is None or args.watts is None:
        parser.error("--band and --watts are required for an RX check or supervised test")
    paths.ensure_directories()
    session = configure_logging(paths)
    print(session.path, flush=True)
    try:
        run(Plan(args.band, args.watts, args.seconds, args.live, args.power_trace), paths)
    except (Refused, OSError) as exc:
        LOG.error("[TEST] %s", exc)
        raise SystemExit(str(exc)) from exc


if __name__ == "__main__":
    main()
