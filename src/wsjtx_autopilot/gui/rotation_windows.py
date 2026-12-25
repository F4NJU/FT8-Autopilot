"""One optional daily interval for each band in the existing ordered list."""
from PySide6.QtCore import Qt, QTime
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from wsjtx_autopilot.config.windows import valid_window


class RotationWindows(QWidget):
    def __init__(self, order, windows, checkbox, band, start, end):
        super().__init__()
        self.windows = dict(windows)
        self.band = band
        self.band.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.limited = checkbox
        self.start = start
        self.end = end
        self.summary = QLabel()
        self.summary.setObjectName("hint")
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.start.setAccessibleName("Début UTC")
        self.end.setAccessibleName("Fin UTC")
        for field in (self.start, self.end):
            field.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            field.setButtonSymbols(field.ButtonSymbols.PlusMinus)
            field.setDisplayFormat("HH:mm")
            field.setKeyboardTracking(False)
        content = QVBoxLayout(self)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(4)
        header = QHBoxLayout()
        header.addWidget(QLabel("Créneaux UTC"))
        header.addSpacing(6)
        header.addWidget(self.summary, 1)
        content.addLayout(header)
        row = QHBoxLayout()
        row.setSpacing(5)
        for widget in (self.band, self.limited, self.start, QLabel("–"), self.end):
            widget.setMinimumHeight(31)
            row.addWidget(widget)
        row.addStretch()
        content.addLayout(row)
        self.setToolTip("Choisir une bande pour ajuster ses horaires. Sans limite, elle reste disponible toute la journée.")
        self.band.currentIndexChanged.connect(self._load)
        self.limited.toggled.connect(self._save)
        self.start.timeChanged.connect(self._save)
        self.end.timeChanged.connect(self._save)
        order.textChanged.connect(self._rebuild)
        self._rebuild(order.text())

    def _rebuild(self, text):
        current = self.band.currentText()
        bands = list(dict.fromkeys(b.strip().lower() for b in text.split(",") if b.strip()))
        self.band.blockSignals(True)
        self.band.clear()
        self.band.addItems(bands)
        if current in bands:
            self.band.setCurrentText(current)
        self.band.blockSignals(False)
        self.setEnabled(bool(bands))
        self._load()

    def _load(self):
        value = self.windows.get(self.band.currentText())
        start, end = ("08:00", "18:00") if value is None else (
            value.split("-") if valid_window(value) else ("00:00", "00:00")
        )
        self.loading = True
        self.start.setTime(QTime.fromString(start, "HH:mm"))
        self.end.setTime(QTime.fromString(end, "HH:mm"))
        self.limited.setChecked(value is not None)
        self.loading = False
        self._save()

    def _save(self):
        if self.loading:
            return
        band = self.band.currentText()
        enabled = self.limited.isChecked()
        self.start.setEnabled(enabled)
        self.end.setEnabled(enabled)
        if enabled and band:
            self.windows[band] = self.start.time().toString("HH:mm") + "-" + self.end.time().toString("HH:mm")
        else:
            self.windows.pop(band, None)
        summary = "   ·   ".join(f"{key}  {value}" for key, value in self.values().items())
        self.summary.setText(summary)
        self.summary.setVisible(bool(summary))
        self._fit_rows()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_rows()

    def _fit_rows(self):
        extra = self.summary.heightForWidth(max(230, self.width() - 115)) if self.summary.text() else 0
        self.setMinimumHeight(39 + max(20, extra))

    def values(self):
        bands = (self.band.itemText(i) for i in range(self.band.count()))
        return {key: self.windows[key] for key in bands if key in self.windows}
