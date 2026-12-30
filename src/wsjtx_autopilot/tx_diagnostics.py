"""One completed WSJT-X TX period, kept in memory only."""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from statistics import median

POWER_LOW = 0.85
POWER_HIGH = 1.03


def sustained_high_alc(samples, ceiling):
    # With just two readings one isolated peak can skew the median.
    return sum(value > ceiling for value in samples) * 2 > len(samples)


def sustained_saturation(samples):
    return len(samples) >= 3 and median(samples) >= 0.90


def valid_pairs(readings):
    return [(power, alc) for power, alc in readings
            if power is not None and isfinite(power) and power >= 1
            and alc is not None and isfinite(alc) and alc >= 0]


@dataclass(frozen=True)
class TxDiagnosis:
    message: str
    details: str
    warning: bool
    contradictory: bool = False


def diagnose_tx(dial, readings, ptt, requested, ceiling):
    """Distinguish a missing meter from a measured zero. PTT OFF needs corroboration."""
    watts = [p for p, _ in readings if p is not None and isfinite(p) and p >= 0]
    levels = [a for _, a in readings if a is not None and isfinite(a) and a >= 0]
    positive = [p for p in watts if p >= 1]
    valid = valid_pairs(readings)
    usable = len(valid) >= max(2, len(readings) // 2 + 1)
    if usable:
        # Show the same samples as the regulator, excluding the PTT release edge.
        positive, levels = zip(*valid)
    measured = median(positive or watts) if watts else None
    target = requested if requested is not None and isfinite(requested) and requested > 0 else None
    active = True in ptt
    off = not active and ptt.count(False) >= 2
    state = "ON" if active else "OFF" if off else "—"
    po = f"{measured:.1f}" if measured is not None else "—"
    goal = f"{target:g}" if target is not None else "—"
    alc = f"{max(levels):.2f}" if levels else "—"
    details = f"{dial / 1e6:.6f} MHz · PTT {state} · PO {po}/{goal} W · ALC max. {alc}"
    # Compare robust edges only on a continuous series. A final zero when PTT
    # drops is normal and must not suggest a power loss. Display only.
    active_count = len(readings) - int(bool(readings) and readings[-1][0] == 0)
    if active and False not in ptt and len(valid) == active_count >= 9 and max(levels) <= 1:
        details += f" · {median(positive[:3]):.1f} → {median(positive[-3:]):.1f} W"
    if len(readings) >= 3 and all(p == 0 for p, _ in readings):
        if off:
            return TxDiagnosis("0 W · WSJT-X en TX, PTT lu inactif · {}", details, True)
        if active:
            return TxDiagnosis("0 W · PTT actif, vérifier la modulation et le wattmètre · {}", details, True)
        return TxDiagnosis("0 W · PTT non confirmé · {}", details, True)
    if off and positive:
        return TxDiagnosis("PTT inactif malgré la puissance mesurée · {}", details, True, True)
    if not watts:
        return TxDiagnosis("Puissance illisible · {}", details, True)
    if not usable:
        return TxDiagnosis("Mesures de puissance ou d’ALC insuffisantes · {}", details, True)
    if sustained_high_alc(levels, ceiling):
        if sustained_saturation(levels):
            return TxDiagnosis("Saturation ALC prolongée · {}", details, True)
        return TxDiagnosis("ALC trop élevée sur la durée · {}", details, True)
    if target and measured / target > POWER_HIGH:
        return TxDiagnosis("Puissance au-dessus de la consigne · {}", details, True)
    peaks = sum(level > ceiling for level in levels)
    if peaks == 1:
        return TxDiagnosis("Pic d’ALC isolé · {}", details, False)
    if peaks:
        return TxDiagnosis("Pics d’ALC intermittents · {}", details, True)
    if not target:
        return TxDiagnosis("Consigne de puissance inconnue · {}", details, True)
    if measured / target < POWER_LOW:
        return TxDiagnosis("Puissance sous la consigne · {}", details, True)
    return TxDiagnosis("Puissance dans la cible · {}", details, False)
