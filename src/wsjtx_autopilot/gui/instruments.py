"""Lightweight instruments driven exclusively by the GUI's WSJT-X events."""

from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
from math import ceil
from time import monotonic

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QLabel, QWidget

from wsjtx_autopilot.wsjtx.models import valid_audio_df

from .viewmodels import ActivityRow

LIME = "#ccf866"
ICE = "#82cbff"
MINT = "#57e4c3"


def snr_color(snr: int) -> str:
    return LIME if snr >= 0 else MINT if snr >= -10 else ICE


def station_mark(size: int = 40) -> QPixmap:
    """Eight slanted tone bars, with a split peak like the letter A."""
    image = QPixmap(size * 2, size * 2)
    image.setDevicePixelRatio(2)
    image.fill(Qt.GlobalColor.transparent)
    with QPainter(image) as p:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(size / 40, size / 40)
        p.shear(-0.18, 0)
        p.setPen(QPen(QColor(LIME), 3.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for index, height in enumerate((5, 13, 23, 31, 19, 11, 17, 5)):
            x = 9 + index * 4.12
            p.drawLine(QPointF(x, 20 - height / 2), QPointF(x, 20 + height / 2))
    return image


def symbol(name: str) -> QIcon:
    # Single-stroke symbols use the same grid in the toolbar and preferences.
    paths = {
        "mobile": "M7 2h10q1 0 1 1v18q0 1-1 1H7q-1 0-1-1V3q0-1 1-1M10 5h4M11 19h2",
        "globe": "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M2 12h20M12 2C6 7 6 17 12 22M12 2c6 5 6 15 0 20",
        "minimize": "M5 12h14",
        "maximize": "M5 5h14v14H5z",
        "restore": "M4 8h12v12H4zM8 8V4h12v12h-4",
        "closeWindow": "M5 5l14 14M19 5 5 19",
        "settings": "M3 7h4m4 0h10M3 17h10m4 0h4M7 5h4v4H7zM13 15h4v4h-4z",
        "station": "M12 9v12m-5 0 5-9 5 9M8 5a6 6 0 0 0 0 8M16 5a6 6 0 0 1 0 8M5 2a10 10 0 0 0 0 14M19 2a10 10 0 0 1 0 14",
        "reply": "M10 5 3 12l7 7v-5q7 0 11 5Q21 9 10 9z",
        "bands": "M3 11v2m4-6v10m5-14v18m5-14v10m4-6v2",
        "radio": "M3 8h18v13H3zM4 8l14-6M6 12h5m-5 4h3M19 15a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
        "journal": "M5 3h15v18H5zM3 7h4M3 12h4M3 17h4M10 8h6m-6 4h6",
        "map": "M2 5l7-2 6 2 7-2v16l-7 2-6-2-7 2zM9 3v16m6-14v16",
        "hunt": "M20 12a8 8 0 1 1-16 0 8 8 0 1 1 16 0M12 1v6m0 10v6M1 12h6m10 0h6",
        "update": "M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5",
        "feedback": "M3 4h18v13H9l-6 4zM8 9h8m-8 4h5",
    }
    icon = QIcon()
    for mode, color in ((QIcon.Mode.Normal, "#bdcadb"), (QIcon.Mode.Selected, LIME)):
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="48" height="48" viewBox="0 0 24 24">'
               f'<path fill="none" stroke="{color}" stroke-width="1.8" stroke-linejoin="round" '
               f'stroke-linecap="round" d="{paths[name]}"/></svg>')
        pixmap = QPixmap()
        pixmap.loadFromData(svg.encode(), "SVG")
        icon.addPixmap(pixmap, mode)
    return icon


class UtcClock(QLabel):
    def __init__(self):
        super().__init__()
        self.setObjectName("utc")
        self.setAccessibleName("Heure UTC")
        timer = QTimer(self)
        timer.timeout.connect(self._tick)
        timer.start(250)
        self._tick()

    def _tick(self) -> None:
        self.setText(datetime.now(timezone.utc).strftime("%H:%M:%S"))


class DecodeScale(QWidget):
    """Plot recent decoded offsets only. This is not a sampled RF spectrum."""

    WINDOW_SECONDS = 30

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumSize(125, 62)
        self.setAccessibleName("Décodages par fréquence audio sur 30 secondes")
        self.setToolTip("Décodages des 30 dernières secondes · La hauteur indique le SNR en dB.")
        self.points: deque[tuple[float, int, int]] = deque(maxlen=250)
        self.expiry = QTimer(self)
        self.expiry.timeout.connect(self.expire)
        self.expiry.setSingleShot(True)

    def add(self, row: ActivityRow) -> None:
        # A missing DF encoded as UINT32_MAX would draw over 42 million ticks.
        if not valid_audio_df(row.delta_frequency):
            return
        self.points.append((monotonic(), row.delta_frequency, row.snr))
        if not self.expiry.isActive():
            self.expiry.start(self.WINDOW_SECONDS * 1000)
        self.update()

    def expire(self) -> None:
        cutoff = monotonic() - self.WINDOW_SECONDS
        before = len(self.points)
        while self.points and self.points[0][0] <= cutoff:
            self.points.popleft()
        if self.points:
            # Group nearby expiries at the original 1 s resolution. A burst
            # can also evict the previous oldest point before this timer fires.
            self.expiry.start(max(1000, ceil((self.points[0][0] - cutoff) * 1000)))
        else:
            self.expiry.stop()
        if len(self.points) != before:
            self.update()

    def clear(self) -> None:
        self.expiry.stop()
        self.points.clear()
        self.update()

    def paintEvent(self, event) -> None:
        left, right, base = 5, self.width() - 8, self.height() - 19
        width = right - left
        span = max(3000, max(((df + 999) // 1000 * 1000 for _, df, _ in self.points), default=0))
        with QPainter(self) as p:
            font = QFont("Consolas")
            font.setPixelSize(11)
            p.setFont(font)
            p.setPen(QColor("#a3b2c7"))
            p.drawText(left, 10, "DF  ·  30 s")
            p.setPen(QColor("#34404f"))
            p.drawLine(left, base, right, base)
            ticks = span // 100
            for i in range(ticks + 1):
                x = left + round(width * i / ticks)
                p.drawLine(x, base, x, base - (6 if i % 5 == 0 else 3))
            p.setPen(QColor("#a3b2c7"))
            p.drawText(left, base + 15, "0")
            for i in range(1, span // 1000):
                if width / (span / 1000) > 62:
                    p.drawText(left + round(width * i * 1000 / span) - 12, base + 15, str(i * 1000))
            p.drawText(right - 45, base + 15, f"{span} Hz")
            if not self.points:
                p.drawText(self.rect().adjusted(0, 10, 0, -20), Qt.AlignmentFlag.AlignCenter, self.window().language("Aucun décodage"))
            colors = {color: QColor(color) for color in (LIME, MINT, ICE)}
            for _, df, snr in self.points:
                if df < 0:
                    continue
                x = left + width * df / span
                height = 5 + (base - 19) * max(0, min(1, (snr + 25) / 40))
                p.fillRect(QRectF(x - 1.5, base - height, 3, height), colors[snr_color(snr)])
