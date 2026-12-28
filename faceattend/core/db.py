"""SQLite database (WAL + synchronous=FULL for power-loss safety, NFR-04)."""
from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT, mac TEXT);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL, mac TEXT);
CREATE TABLE IF NOT EXISTS groups (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, type TEXT DEFAULT 'department',
    description TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS persons (
    id INTEGER PRIMARY KEY, full_name TEXT NOT NULL, code TEXT NOT NULL UNIQUE,
    group_id INTEGER REFERENCES groups(id) ON DELETE SET NULL,
    phone TEXT DEFAULT '', email TEXT DEFAULT '', photo_path TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',           -- active|disabled|pending_approval|departed
    enrollment_method TEXT DEFAULT 'camera',          -- camera|uploaded|none(opt-out)
    biometric_opt_out INTEGER NOT NULL DEFAULT 0,
    enrolled_by INTEGER, approved_by INTEGER, approved_at TEXT,
    consent_at TEXT, consent_version TEXT, is_minor INTEGER NOT NULL DEFAULT 0,
    guardian_name TEXT DEFAULT '', departed_at TEXT,
    created_at TEXT NOT NULL, updated_at TEXT);
CREATE TABLE IF NOT EXISTS face_encodings (
    id INTEGER PRIMARY KEY, person_id INTEGER NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
    encoding BLOB NOT NULL, model_version TEXT NOT NULL, quality_score REAL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS schedules (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, group_id INTEGER REFERENCES groups(id) ON DELETE CASCADE,
    weekday INTEGER NOT NULL, start_time TEXT NOT NULL, end_time TEXT NOT NULL,
    grace_minutes INTEGER NOT NULL DEFAULT 15, valid_from TEXT, valid_to TEXT, active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, group_id INTEGER REFERENCES groups(id) ON DELETE SET NULL,
    start_at TEXT NOT NULL, end_at TEXT NOT NULL,          -- UTC ISO-8601 (DST safe)
    grace_minutes INTEGER NOT NULL DEFAULT 15, schedule_id INTEGER, local_date TEXT,
    closed INTEGER NOT NULL DEFAULT 0, auto INTEGER NOT NULL DEFAULT 0,
    UNIQUE(schedule_id, local_date));
CREATE TABLE IF NOT EXISTS stations (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, camera_id TEXT, camera_fingerprint TEXT,
    is_active INTEGER DEFAULT 1, locked_until TEXT);
CREATE TABLE IF NOT EXISTS attendance (
    id INTEGER PRIMARY KEY, person_id INTEGER NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
    session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    station_id INTEGER, check_in TEXT, check_out TEXT, last_seen TEXT,
    status TEXT NOT NULL,                       -- present|late|absent|excused|leave
    method TEXT NOT NULL DEFAULT 'auto',        -- auto|manual
    confidence REAL, liveness_score REAL, pad_result TEXT, note TEXT DEFAULT '',
    UNIQUE(person_id, session_id));
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE, password_hash TEXT NOT NULL,
    role TEXT NOT NULL, person_id INTEGER REFERENCES persons(id) ON DELETE SET NULL,
    is_active INTEGER NOT NULL DEFAULT 1, failed_attempts INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT, must_change_password INTEGER DEFAULT 0, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY, user_id INTEGER, action TEXT NOT NULL, details TEXT,
    timestamp TEXT NOT NULL, prev_hash TEXT NOT NULL, entry_hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS security_events (
    id INTEGER PRIMARY KEY, timestamp TEXT NOT NULL, station_id INTEGER, attack_type TEXT NOT NULL,
    pad_score REAL, suspected_person_id INTEGER REFERENCES persons(id) ON DELETE SET NULL,
    snapshot_path TEXT, severity TEXT NOT NULL, details TEXT DEFAULT '',
    handled_by INTEGER, handled_at TEXT, notes TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS license_usage (key TEXT PRIMARY KEY, value INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS ix_att_session ON attendance(session_id);
CREATE INDEX IF NOT EXISTS ix_att_person ON attendance(person_id);
CREATE INDEX IF NOT EXISTS ix_sess_time ON sessions(start_at, end_at);
CREATE INDEX IF NOT EXISTS ix_sec_time ON security_events(timestamp);
"""


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.astimezone()  # naive -> local tz
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def parse(s: str | None) -> datetime | None:
    if not s:
        return None
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def to_local(s: str | None) -> datetime | None:
    dt = parse(s)
    return dt.astimezone() if dt else None


def fmt_local(s: str | None, fmt: str = "%Y-%m-%d %H:%M") -> str:
    dt = to_local(s)
    return dt.strftime(fmt) if dt else ""


class Database:
    """One connection per thread; all writes inside transactions."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._local = threading.local()
        self._write_lock = threading.RLock()
        c = self.conn()
        c.executescript(SCHEMA)
        c.execute("INSERT OR IGNORE INTO meta(key,value) VALUES('schema_version',?)", (str(SCHEMA_VERSION),))

    def conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "c", None)
        if c is None:
            c = sqlite3.connect(str(self.path), timeout=30, isolation_level=None)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA synchronous=FULL")
            c.execute("PRAGMA foreign_keys=ON")
            self._local.c = c
        return c

    def close(self) -> None:
        c = getattr(self._local, "c", None)
        if c is not None:
            c.close()
            self._local.c = None

    class _Tx:
        def __init__(self, db: "Database"):
            self.db = db

        def __enter__(self):
            self.db._write_lock.acquire()
            self.c = self.db.conn()
            self.c.execute("BEGIN IMMEDIATE")
            return self.c

        def __exit__(self, et, ev, tb):
            try:
                self.c.execute("COMMIT" if et is None else "ROLLBACK")
            finally:
                self.db._write_lock.release()
            return False

    def tx(self) -> "_Tx":
        return Database._Tx(self)

    def q(self, sql: str, args=()) -> list[sqlite3.Row]:
        return self.conn().execute(sql, args).fetchall()

    def one(self, sql: str, args=()):
        return self.conn().execute(sql, args).fetchone()

    def scalar(self, sql: str, args=(), default=None):
        r = self.conn().execute(sql, args).fetchone()
        return default if r is None or r[0] is None else r[0]
