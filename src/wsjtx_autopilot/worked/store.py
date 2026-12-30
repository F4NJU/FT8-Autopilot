import sqlite3
from collections.abc import Iterable
from datetime import date, datetime, time, timezone
from itertools import batched
from pathlib import Path

SCHEMA_VERSION = 1
WorkedRow = tuple[date, str, str, str, int, datetime | None, str]


def normalize_callsign(callsign: str) -> str:
    return callsign.strip().upper()


class WorkedQsoStore:
    """SQLite persistence for one Worked Today record per date/call/band."""

    def __init__(self, path: Path | str) -> None:
        self.path = path
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(path)
        self._connection.execute(
            """
            CREATE TABLE IF NOT EXISTS worked_qso (
                qso_date_utc TEXT NOT NULL,
                callsign TEXT NOT NULL,
                band TEXT NOT NULL,
                mode TEXT NOT NULL,
                frequency_hz INTEGER NOT NULL,
                logged_at_utc TEXT NOT NULL,
                source TEXT NOT NULL,
                UNIQUE (qso_date_utc, callsign, band)
            )
            """
        )
        self._connection.execute(
            "CREATE INDEX IF NOT EXISTS worked_qso_date_idx ON worked_qso (qso_date_utc)"
        )
        self._connection.execute(
            "CREATE INDEX IF NOT EXISTS worked_qso_callsign_idx ON worked_qso (callsign)"
        )
        self._connection.commit()

    def record(
        self,
        qso_date_utc: date,
        callsign: str,
        band: str,
        mode: str,
        frequency_hz: int,
        logged_at_utc: datetime,
        source: str,
    ) -> bool:
        row = (qso_date_utc, callsign, band, mode, frequency_hz, logged_at_utc, source)
        return self.record_many([row]) == 1

    def record_many(self, rows: Iterable[WorkedRow]) -> int:
        """Parse outside the SQLite write lock. Single live contacts still commit immediately."""
        added = 0
        for batch in batched(rows, 512):
            with self._connection as db:
                for day, call, band, mode, hz, stamp, source in batch:
                    normalized = normalize_callsign(call)
                    if not normalized:
                        raise ValueError("callsign must not be empty")
                    logged = _as_utc(stamp or datetime.combine(day, time())).isoformat()
                    key = day.isoformat(), normalized, band
                    details = mode.strip().upper(), int(hz), logged, source
                    cursor = db.execute("""
                        INSERT OR IGNORE INTO worked_qso
                            (qso_date_utc, callsign, band, mode, frequency_hz, logged_at_utc, source)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                    """, (*key, *details))
                    if cursor.rowcount:
                        added += 1
                    elif stamp is not None:
                        # A reverse-ordered log can reveal an earlier contact.
                        # Keep its provenance, without counting another day/call/band.
                        db.execute("""
                            UPDATE worked_qso SET mode=?, frequency_hz=?, logged_at_utc=?, source=?
                            WHERE qso_date_utc=? AND callsign=? AND band=? AND logged_at_utc>?
                        """, (*details, *key, logged))
        return added

    def keys_for_date(self, qso_date_utc: date) -> set[tuple[str, str]]:
        rows = self._connection.execute(
            "SELECT callsign, band FROM worked_qso WHERE qso_date_utc = ?",
            (qso_date_utc.isoformat(),),
        )
        return {(str(callsign), str(band)) for callsign, band in rows}

    def callsigns(self) -> set[str]:
        """Return callsigns present in the persistent WSJT-X/AutoPilot history."""
        rows = self._connection.execute("SELECT DISTINCT callsign FROM worked_qso")
        return {str(callsign) for (callsign,) in rows}

    def count_for_date(self, qso_date_utc: date) -> int:
        row = self._connection.execute(
            "SELECT COUNT(*) FROM worked_qso WHERE qso_date_utc = ?",
            (qso_date_utc.isoformat(),),
        ).fetchone()
        return int(row[0]) if row is not None else 0

    def source_for(self, qso_date_utc: date, callsign: str, band: str) -> str | None:
        row = self._connection.execute(
            "SELECT source FROM worked_qso WHERE qso_date_utc = ? AND callsign = ? AND band = ?",
            (qso_date_utc.isoformat(), normalize_callsign(callsign), band),
        ).fetchone()
        return str(row[0]) if row is not None else None

    def close(self) -> None:
        self._connection.close()

    def __enter__(self) -> "WorkedQsoStore":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
