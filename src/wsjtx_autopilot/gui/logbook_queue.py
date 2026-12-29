"""Persist contacts before dispatch. A slow logbook must never delay the radio worker."""

from __future__ import annotations

import logging
import sqlite3
import time
from collections import deque
from contextlib import closing, contextmanager
from dataclasses import dataclass, field, replace
from ipaddress import ip_address
from pathlib import Path

from PySide6.QtCore import QObject, QThread, QTimer, Signal

from wsjtx_autopilot import logbooks
from wsjtx_autopilot.config import UserSettings

LOGGER = logging.getLogger(__name__)
RESULTS = {
    "ok": "enregistré",
    "sent": "envoyé en UDP, sans confirmation",
    "duplicate": "déjà enregistré",
    "skipped": "doublon ou date hors certificat",
    "auth": "vérifie la clé et les autorisations",
    "rejected": "refusé par le carnet, vérifie les doublons",
    "offline": "envoi non confirmé, vérifie le carnet",
    "invalid": "réponse du carnet illisible",
    "tqsl": "vérifie la station et le certificat TQSL",
    "error": "échec de l’envoi",
}
SUCCESS = {"ok", "sent", "duplicate"}


@dataclass(frozen=True)
class HistoryEntry:
    target: str
    contact: str
    kind: str
    state: str
    result: str
    retryable: bool


@dataclass(frozen=True)
class DeliveryJob:
    target: str
    key: str
    attempt: int
    adif: str = field(repr=False)


class Outbox:
    def __init__(self, path: Path):
        self.path = path
        self._ready = False

    @contextmanager
    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=0.25)) as db, db:
            if not self._ready:
                db.execute("BEGIN IMMEDIATE")
                db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                    target TEXT, contact TEXT, adif TEXT, state TEXT DEFAULT 'pending', updated INTEGER DEFAULT 0,
                    kind TEXT DEFAULT '', result TEXT DEFAULT '', attempt INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (target, contact))""")
                columns = {row[1] for row in db.execute("PRAGMA table_info(jobs)")}
                for name in ("kind", "result"):
                    if name not in columns:
                        db.execute(f"ALTER TABLE jobs ADD COLUMN {name} TEXT DEFAULT ''")
                if "attempt" not in columns:
                    db.execute("ALTER TABLE jobs ADD COLUMN attempt INTEGER NOT NULL DEFAULT 0")
                db.execute("CREATE INDEX IF NOT EXISTS dispatch ON jobs(target, state)")
                db.commit()
                self._ready = True
            yield db

    def enqueue(self, targets, key, adif):
        with self.connect() as db:
            db.executemany("INSERT OR IGNORE INTO jobs(target,contact,adif,kind) VALUES (?,?,?,?)",
                           [(target, key, adif, targets[target].kind if isinstance(targets, dict) else "")
                            for target in targets])

    def history(self, targets, station, *, failed=False, offset=0, limit=50):
        # The contact key is station|call|UTC|band|mode. No ADIF or credential is returned.
        if not station or not self.path.is_file():
            return []
        rows = []
        cutoff = int(time.time()) - 120
        query = """SELECT target,contact,kind,state,result,updated FROM jobs
                   WHERE substr(contact,1,instr(contact,'|')-1)=?"""
        args = [station]
        if failed:
            query += " AND (state IN ('failed','manual') OR (state='sending' AND updated<?))"
            args.append(cutoff)
        query += " ORDER BY rowid DESC LIMIT ? OFFSET ?"
        with self.connect() as db:
            for target, key, kind, state, result, updated in db.execute(query, (*args, limit, offset)):
                if target in targets:
                    kind = targets[target].kind
                if state == "sending" and updated < cutoff:
                    state = "interrupted"
                rows.append(HistoryEntry(target, key, kind, state, result,
                                         target in targets and state in ("interrupted", "failed")))
        return rows

    def reserve_wave(self, target, contacts):
        """Reserve only selected entries. A concurrent live upload always wins."""
        queued = {}
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            for item in contacts:
                if item.key in queued:
                    continue
                row = db.execute("""INSERT INTO jobs(target,contact,adif,kind,state,attempt)
                    VALUES(?,?,?,'wave','manual',1)
                    ON CONFLICT(target,contact) DO UPDATE SET state='manual',adif=excluded.adif,
                        result='',kind='wave',attempt=jobs.attempt+1
                    WHERE state IN ('failed','manual') OR (state='sending' AND updated<?)
                    RETURNING attempt""", (target, item.key, item.adif, int(time.time()) - 120)).fetchone()
                if row:
                    queued[item.key] = row[0]
        return queued

    def take_wave(self, target, key, attempt):
        with self.connect() as db:
            row = db.execute("""UPDATE jobs SET state='sending', updated=?
                WHERE target=? AND contact=? AND attempt=? AND state='manual' RETURNING adif""",
                (int(time.time()), target, key, attempt)).fetchone()
            return DeliveryJob(target, key, attempt, row[0]) if row else None

    def retry_one(self, target, key):
        with self.connect() as db:
            return db.execute("""UPDATE jobs SET state='pending', result=''
                                 WHERE target=? AND contact=? AND adif IS NOT NULL
                                 AND (state='failed' OR (state='sending' AND updated<?))""",
                              (target, key, int(time.time()) - 120)).rowcount == 1

    def take(self, targets):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            for target in targets:
                row = db.execute("""UPDATE jobs SET state='sending', updated=?, attempt=attempt+1
                    WHERE rowid=(SELECT rowid FROM jobs WHERE target=? AND state='pending' ORDER BY rowid LIMIT 1)
                    RETURNING contact,attempt,adif""", (int(time.time()), target)).fetchone()
                if row:
                    return DeliveryJob(target, *row)
        return None

    def finish(self, job: DeliveryJob, result: str) -> bool:
        """A late worker must not settle a newer attempt or discard its ADIF."""
        with self.connect() as db:
            # Successful jobs only retain the identity needed to suppress a replay.
            state = "done" if result in SUCCESS else "failed"
            return db.execute("""UPDATE jobs SET state=?, result=?, updated=?,
                       adif=CASE WHEN ?='done' THEN NULL ELSE adif END
                       WHERE target=? AND contact=? AND attempt=? AND state='sending'""",
                       (state, result, int(time.time()), state, job.target, job.key, job.attempt)).rowcount == 1

    def failures(self, targets, retry=False):
        count = 0
        with self.connect() as db:
            for target in targets:
                where = "WHERE target=? AND (state='failed' OR (state='sending' AND updated<?))"
                params = (target, int(time.time()) - 120)
                if retry:
                    count += db.execute("UPDATE jobs SET state='pending' " + where, params).rowcount
                else:
                    count += db.execute("SELECT count(*) FROM jobs " + where, params).fetchone()[0]
        return count


class Delivery(QThread):
    def __init__(self, destination, adif):
        super().__init__()
        self.destination = destination
        self.adif = adif
        self.result = "error"

    def run(self):
        try:
            self.result = logbooks.deliver(self.destination, self.adif)
        except Exception:
            # Some HTTP client exceptions include request headers.
            LOGGER.warning("[LOGBOOK] %s request failed", self.destination.kind)


class LogbookQueue(QObject):
    changed = Signal()
    notice = Signal(str)
    stopped = Signal()

    def __init__(self, path, language, parent=None):
        super().__init__(parent)
        self.outbox = Outbox(path)
        self.language = language
        self.targets = {}
        self.station = ""
        self.active = None
        self.manual = deque()
        self.closing = False
        self.close_when_done = False
        self.last = {}
        self.failure_count = 0
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.pump)
        self.recheck = QTimer(self)
        self.recheck.setSingleShot(True)
        self.recheck.timeout.connect(self.pump)

    def configure(self, settings: UserSettings):
        self.manual.clear()
        self.station = settings.local_callsign.strip().upper()
        self.targets = {}
        self.last.clear()
        self.failure_count = 0
        # A missing TQSL installation must not disable unrelated logbooks.
        disabled = {"autolog_" + kind: False for kind in logbooks.LABELS}
        for name in disabled:
            if not getattr(settings, name):
                continue
            one = replace(settings, **(disabled | {name: True}))
            try:
                if problem := logbooks.validate(one):
                    self.notice.emit(self.language(problem[1]))
                    continue
                target, = logbooks.destinations(one)
                self.targets[target.identity(self.station)] = target
            except (OSError, ValueError, RuntimeError):
                self.notice.emit(self.language("Vérifie les paramètres des carnets."))
        if self.targets:
            self.timer.start(0)
            # Interrupted sends become eligible for manual review after their lease expires.
            self.recheck.start(125000)
        self.changed.emit()

    def received(self, packet, host):
        if not self.targets:
            return
        try:
            if not ip_address(host).is_loopback:
                raise ValueError("host")
            key, adif = logbooks.record(packet, self.station)
        except ValueError:
            self.notice.emit(self.language("QSO non exporté. Vérifie l’indicatif, la bande et la source WSJT-X locale."))
            return
        try:
            self.outbox.enqueue(self.targets, key, adif)
        except (sqlite3.Error, OSError):
            self.storage_error()
            return
        self.pump()

    def storage_error(self):
        self.notice.emit(self.language("File des carnets inaccessible. Vérifie le disque et le journal WSJT-X."))
        LOGGER.warning("[LOGBOOK] cannot access local queue")

    def retry_one(self, entry):
        if self.closing or self.active or entry.target not in self.targets or not entry.retryable:
            return False
        try:
            changed = self.outbox.retry_one(entry.target, entry.contact)
        except sqlite3.Error:
            self.storage_error()
            return False
        self.pump()
        return changed

    def retry(self):
        if self.active or not self.targets:
            return
        try:
            self.outbox.failures(self.targets, retry=True)
        except (sqlite3.Error, OSError):
            self.storage_error()
            return
        self.pump()

    def recover_wave(self, destination, contacts):
        if self.closing or destination.kind != "wave" or not self.station:
            return 0
        target = destination.identity(self.station)
        contacts = list(contacts)
        if any(c.packet.my_call != self.station for c in contacts):
            return 0
        queued = {key for owner, key, _, _ in self.manual if owner == target}
        if self.active and self.job.target == target:
            queued.add(self.job.key)
        contacts = [c for c in contacts if c.key not in queued]
        if not contacts:
            return 0
        try:
            keys = self.outbox.reserve_wave(target, contacts)
        except (sqlite3.Error, OSError):
            self.storage_error()
            return 0
        self.manual.extend((target, key, attempt, destination) for key, attempt in keys.items())
        self.pump()
        return len(keys)

    def pump(self):
        if self.closing or self.active or not (self.targets or self.manual):
            return
        try:
            self.failure_count = self.outbox.failures(self.targets)
            job = self.outbox.take(self.targets) if self.targets else None
            if job:
                destination = self.targets[job.target]
            while not job and self.manual:
                target, key, attempt, destination = self.manual[0]
                job = self.outbox.take_wave(target, key, attempt)
                self.manual.popleft()
        except (sqlite3.Error, OSError):
            self.storage_error()
            return
        if job:
            self.active = Delivery(destination, job.adif)
            self.active.finished.connect(self.finished)
            self.job = job
            self.active.start()
        self.changed.emit()

    def finished(self):
        if self.active is None:
            return
        worker, self.active = self.active, None
        job, self.job = self.job, None
        target, key = job.target, job.key
        kind, result = worker.destination.kind, worker.result
        worker.deleteLater()
        if self.close_when_done:
            self.stopped.emit()
        try:
            current = self.outbox.finish(job, result)
        except (sqlite3.Error, OSError):
            self.storage_error()
            return
        if not current:
            LOGGER.info("[LOGBOOK] superseded attempt ignored destination=%s", kind)
            self.changed.emit()
            self.pump()
            return
        LOGGER.info("[LOGBOOK] destination=%s result=%s", kind, result)
        if target in self.targets or (kind == "wave" and key.startswith(self.station + "|")):
            self.last[kind] = key.split("|")[1], result
            self.notice.emit(self.summary())
        self.changed.emit()
        self.pump()

    def summary(self):
        return "   ·   ".join(
            f"{logbooks.LABELS[kind]} {call} — {self.language(RESULTS[result])}"
            for kind, (call, result) in self.last.items()
        )

    def stop(self):
        self.closing = True
        self.timer.stop()
        self.recheck.stop()
        if self.active:
            if not self.active.wait(100):
                return False
            # The GUI loop is blocked in closeEvent and may not deliver finished in time.
            self.active.finished.disconnect(self.finished)
            self.finished()
        return True
