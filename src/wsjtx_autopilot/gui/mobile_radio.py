"""Manual Android operations. Only the worker touches CAT. Never arm for a measurement or QSY."""
from __future__ import annotations

import logging
import math
import threading
import time
from datetime import datetime, timezone

from wsjtx_autopilot.engine.adaptive import PRIMARY_FT8_DIALS
from wsjtx_autopilot.engine.state import QsoState
from wsjtx_autopilot.worked.bands import BandResolver
from wsjtx_autopilot.wsjtx.models import StatusPacket, TuneStatePacket

from .ap1_version import EXPECTED_REVISION
from .viewmodels import StatusView

LOG = logging.getLogger(__name__)


class MobileRadio:
    def __init__(self):
        self.active = ""
        self.result = {}
        self.timer = None
        self.original = None
        self.runtime = None

    def _report(self, code):
        self.result = dict(self.result, code=code, busy=bool(self.active))
        LOG.info("[ANDROID] station action=%s result=%s", self.result.get("action"), code)

    def start(self, rt, lease, action, value, frequency, deadline):
        if self.active:
            return
        self.result = {"code": "refused", "busy": False, "action": action, "frequency": frequency,
                       "utc": datetime.now(timezone.utc).strftime("%H:%M:%S")}
        if not rt or not lease.valid() or time.monotonic() >= deadline:
            return
        s = rt.status
        now = datetime.now(timezone.utc)
        if (not s.instance_id or not s.dial_frequency or s.transmitting or s.tx_enabled or rt.ptt_unconfirmed
                or rt.control.armed or not rt.control.manual_allowed or rt._display_revision(now) != EXPECTED_REVISION
                or StatusView.from_status(s).frequency != frequency or rt._swr_recovery or rt._pending_watchdog_halt
                or rt._band_transition_pending() or rt.pending_tx_audio_attenuation is not None
                or rt.engine.state.session.state != QsoState.IDLE or rt.finalization.active
                or rt.engine.pending_direct_snapshot(now)):
            return
        cat = getattr(rt.ftx1_band_drive, "cat", None)
        if callable(getattr(cat, "read_ptt", None)) and rt._read_stop_ptt() is not False:
            return
        if not lease.valid() or time.monotonic() >= deadline:
            return
        if action == "swrReset":
            if value == "reset" and (rt._swr_excluded_bands or rt._hamlib_swr_fault_latched) and rt.reset_swr_safety():
                self._report("cleared")
            return
        if s.mode != "FT8" or rt.antenna_safety_level == "fault" or rt._hamlib_swr_fault_latched:
            return
        self.instance = s.instance_id
        self.runtime, self.lease = rt, lease
        self.dial = s.dial_frequency
        if action == "qsy":
            target = PRIMARY_FT8_DIALS.get(value)
            if not target or value in rt._swr_excluded_bands:
                return
            self.result.update(target=value)
            if target == self.dial:
                self._report("onBand")
            else:
                via_cat = callable(getattr(cat, "set_frequency", None)) and callable(getattr(cat, "read_frequency", None))
                if via_cat:
                    if rt._read_stop_ptt() is not False or not lease.valid() or time.monotonic() >= deadline:
                        return
                    if not cat.set_frequency(target):
                        return
                elif not rt.control.manual_qsy(self.instance, target):
                    return
                rt.engine.clear_candidates()
                rt.engine.invalidate_pending_context(self.instance, value, "FT8")
                self.target = target
                self.until = time.monotonic() + 8
                self.active = "qsy"
                self._report("changing")
            return
        self.band = BandResolver().resolve(self.dial)
        if (action != "swrTest" or value != "5W" or not cat or self.band in rt._swr_excluded_bands
                or PRIMARY_FT8_DIALS.get(self.band) != self.dial or not rt.config.ftx1_swr_protection_enabled
                or not rt.config.ftx1_hamlib_enabled or not cat.is_ftx1 or rt._read_stop_ptt() is not False
                or cat.swr_protection_capability() != "numeric" or cat.read_frequency() != self.dial):
            return
        self.cat = cat
        original = cat.read_rf_power_fraction()
        if original is None or not 0.05 <= original <= 1:
            return
        self.original = None
        self.samples = []
        self.raw_samples = []
        self.ack = self.off = False
        self.started = False
        self.active = "probe"
        rt.manual_swr_active = True
        try:
            if not lease.valid() or time.monotonic() >= deadline:
                return self.cancel("refused")
            if original > 0.05:
                self.original = original
                if not cat.set_rf_power_fraction(0.05):
                    return self.cancel("power")
            watts = cat.read_requested_power_watts(self.dial, "FT8")
            fraction = cat.read_rf_power_fraction()
            if (not watts or not 0 < watts <= 5 or fraction is None or not 0 < fraction <= 0.051
                    or cat.read_frequency() != self.dial or rt._read_stop_ptt() is not False):
                return self.cancel("power")
            if not lease.valid() or time.monotonic() >= deadline:
                return self.cancel("refused")
            # Independent of the Qt event loop and potentially blocking CAT reads.
            self.probe_start = time.monotonic()
            self.until = self.probe_start + 2.0
            self.next_sample = self.until - 1.6
            self.timer = threading.Timer(2.0, self._halt_udp, (rt.control, self.instance, self.dial))
            self.timer.daemon = True
            self.started = True
            self.timer.start()
            if time.monotonic() >= min(self.until, deadline) or not lease.valid():
                self.started = False
                return self.cancel("refused")
            if not rt.control.manual_carrier(self.instance, self.dial, True):
                return self.cancel("refused")
            self._report("measuring")
        except Exception:
            self.cancel("failed")
            raise

    @staticmethod
    def _halt_udp(control, instance, dial):
        try:
            control.manual_carrier(instance, dial, False)
        finally:
            control.halt_tx(instance, "android_swr_stop")

    def poll(self, packet=None):
        if not self.active:
            return
        now = time.monotonic()
        rt = self.runtime
        s = rt.status
        own = packet is not None and packet.header.instance_id == self.instance
        if self.active == "qsy":
            if not self.lease.valid() or now >= self.until or s.transmitting or s.tx_enabled:
                return self.cancel("unconfirmed")
            if own and isinstance(packet, StatusPacket) and s.dial_frequency == self.target and s.mode == "FT8":
                cat = getattr(rt.ftx1_band_drive, "cat", None)
                if callable(getattr(cat, "read_frequency", None)):
                    observed = cat.read_frequency()
                    if not observed or abs(observed - self.target) > 5:
                        return
                self.active = ""
                self._report("onBand")
            return
        if own and isinstance(packet, TuneStatePacket):
            if packet.active:
                self.ack = True
            else:
                self.off = True
        if self.active == "stopping":
            if self.off and not s.transmitting and not s.tx_enabled and rt._read_stop_ptt() is False:
                self._finish(self.outcome)
            elif now >= self.until:
                self.cancel("checkRX")
            return
        if (not self.lease.valid() or not rt.control.manual_allowed or s.instance_id != self.instance
                or rt._display_revision(datetime.now(timezone.utc)) != EXPECTED_REVISION
                or s.dial_frequency != self.dial or s.mode != "FT8" or self.off or s.tx_enabled):
            return self._stop("interrupted")
        if now >= self.until or (not self.ack and now >= self.until - 1):
            return self._stop("noReading")
        if not self.ack or now < self.next_sample:
            return
        self.next_sample = now + 0.2
        if rt._read_stop_ptt() is not True:
            return
        power = self.cat.read_power()
        rm5 = getattr(self.cat, "last_power_rm5", None)
        swr = self.cat.read_swr()
        # Keep rejected readings separate from validated SWR. Defer log I/O until shutdown.
        sample = (round((time.monotonic() - self.probe_start) * 1000), power, swr)
        raw = rm5 if isinstance(rm5, int) else None
        if power is None or not math.isfinite(power):
            self.raw_samples.append((*sample, "invalid_power", raw))
            return self._stop("power")
        if power > 5.5:
            self.raw_samples.append((*sample, "over_5.5W", raw))
            return self._stop("power")
        if time.monotonic() >= self.until or not self.lease.valid():
            self.raw_samples.append((*sample, "expired", raw))
            return self._stop("noReading")
        if power < 0.25 or rt._read_stop_ptt() is not True:
            self.raw_samples.append((*sample, "insufficient_rf_or_ptt", raw))
            return
        if swr is None or not math.isfinite(swr) or swr < 1:
            self.raw_samples.append((*sample, "invalid_swr", raw))
            return self._stop("noReading")
        self.raw_samples.append((*sample, "accepted", raw))
        self.samples.append(swr)
        self.result.update(swr=max(self.samples), watts=power)
        if swr >= rt.config.ftx1_swr_limit:
            rt._swr_excluded_bands.add(self.band)
            rt.antenna_safety_level = "fault"
            rt._hamlib_swr_fault_latched = True
            rt._antenna_event(datetime.now(timezone.utc), f"ROS {swr:.2f} · {self.band} · Android")
            self._stop("high")
        elif len(self.samples) >= 2:
            self._stop("measured")

    def _stop(self, code):
        self.active = "stopping"
        self.outcome = code
        self.until = time.monotonic() + 2
        self._report("stopping")
        try:
            self._halt_udp(self.runtime.control, self.instance, self.dial)
        finally:
            self.cat.stop_transmit()

    def cancel(self, code="interrupted"):
        if not self.active:
            return
        if self.active == "qsy":
            self.active = ""
            self._report("unconfirmed")
            return
        if self.started:
            try:
                self._stop(code)
            except Exception:
                LOG.exception("[ANDROID] stop failed")
            if not self.off:
                code = "checkRX"
        self._finish(code)

    def _finish(self, code):
        if self.timer:
            self.timer.cancel()
            if self.timer.is_alive():
                self.timer.join(timeout=0.25)
            self.timer = None
        rt = self.runtime
        try:
            if (rt._read_stop_ptt() is not False or rt.status.transmitting or rt.status.tx_enabled
                    or (self.started and not self.off)):
                rt.ptt_unconfirmed = True
                code = "checkRX"
            elif self.original is not None:
                if (self.cat.read_frequency() != self.dial or not self.cat.set_rf_power_fraction(self.original)
                        or not math.isclose(self.cat.read_rf_power_fraction() or 0, self.original, abs_tol=0.005)):
                    code = "restore"
        except Exception:
            LOG.exception("[ANDROID] RX/power verification failed")
            code = "restore"
        finally:
            self.active = ""
            rt.manual_swr_active = False
            if code in ("restore", "checkRX"):
                rt.antenna_safety_level = "fault"
                rt._hamlib_swr_fault_latched = True
            self._report(code)
            for sample in self.raw_samples:
                LOG.info("[SWR_TEST] elapsed_ms=%d power_w=%s swr_raw=%s sample=%s rm5=%s", *sample)
