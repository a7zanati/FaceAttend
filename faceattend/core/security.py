"""Security events (SRS 6.3): encrypted evidence, escalation/lock-out, retention."""
from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import cv2
import numpy as np

from . import crypto
from .db import Database, iso, parse, utcnow


class SecurityService:
    def __init__(self, db: Database, keys: crypto.KeyStore, audit, settings, data_dir: Path):
        self.db, self.audit, self.s, self.data_dir = db, audit, settings, data_dir
        self.key = keys.subkey("snapshots")

    def ensure_station(self, name: str, camera_id: str, fingerprint: str) -> int:
        r = self.db.one("SELECT id FROM stations WHERE name=?", (name,))
        with self.db.tx() as c:
            if r:
                c.execute("UPDATE stations SET camera_id=?, camera_fingerprint=? WHERE id=?", (camera_id, fingerprint, r[0]))
                return r[0]
            return c.execute("INSERT INTO stations(name,camera_id,camera_fingerprint) VALUES(?,?,?)",
                             (name, camera_id, fingerprint)).lastrowid

    def record(self, station_id, attack_type: str, severity: str, pad_score=None, suspected_id=None,
               evidence: list | None = None, details: dict | None = None, save_snapshot=True) -> int:
        snap = None
        if evidence and save_snapshot:
            imgs = [e for e in evidence if isinstance(e, np.ndarray) and e.size]
            if imgs:
                h = max(i.shape[0] for i in imgs)
                row = np.hstack([cv2.copyMakeBorder(i, 0, h - i.shape[0], 0, 4, cv2.BORDER_CONSTANT) for i in imgs])
                ok, buf = cv2.imencode(".jpg", row, [cv2.IMWRITE_JPEG_QUALITY, 80])
                if ok:
                    name = f"evt_{utcnow().strftime('%Y%m%d%H%M%S%f')}.enc"
                    (self.data_dir / "snapshots" / name).write_bytes(crypto.encrypt(self.key, buf.tobytes(), aad=name.encode()))
                    snap = name
        with self.db.tx() as c:
            eid = c.execute("""INSERT INTO security_events(timestamp,station_id,attack_type,pad_score,suspected_person_id,
                               snapshot_path,severity,details) VALUES(?,?,?,?,?,?,?,?)""",
                            (iso(utcnow()), station_id, attack_type, pad_score, suspected_id, snap, severity,
                             json.dumps(details or {}, ensure_ascii=False))).lastrowid
        self.audit.log(None, "security_event", event=eid, type=attack_type, severity=severity, station=station_id)
        return eid

    def snapshot(self, event_id) -> np.ndarray | None:
        r = self.db.one("SELECT snapshot_path FROM security_events WHERE id=?", (event_id,))
        if not r or not r[0]:
            return None
        p = self.data_dir / "snapshots" / r[0]
        if not p.exists():
            return None
        raw = crypto.decrypt(self.key, p.read_bytes(), aad=r[0].encode())
        return cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)

    def escalate_if_needed(self, station_id) -> str | None:
        """3 attempts in 10 min from the same station -> lock for 5 min (configurable)."""
        window = utcnow() - timedelta(minutes=self.s.f("lockout_window_minutes"))
        n = self.db.scalar("""SELECT COUNT(*) FROM security_events WHERE station_id IS ? AND timestamp >= ?
                              AND attack_type NOT IN ('clock_rollback','settings_tampered','integrity_failure','station_locked','unknown_face','camera_rejected')""",
                           (station_id, iso(window)), 0)
        if n >= self.s.i("lockout_attempts"):
            until = iso(utcnow() + timedelta(minutes=self.s.f("lockout_duration_minutes")))
            with self.db.tx() as c:
                c.execute("UPDATE stations SET locked_until=? WHERE id=?", (until, station_id))
            self.record(station_id, "station_locked", "high", details={"attempts": n}, save_snapshot=False)
            return until
        return None

    def station_locked_until(self, station_id):
        r = self.db.one("SELECT locked_until FROM stations WHERE id=?", (station_id,))
        lu = parse(r[0]) if r and r[0] else None
        return lu if lu and lu > utcnow() else None

    def unlock_station(self, actor, station_id) -> None:
        with self.db.tx() as c:
            c.execute("UPDATE stations SET locked_until=NULL WHERE id=?", (station_id,))
        self.audit.log(actor, "station_unlocked", station=station_id)

    def handle(self, actor, event_id, notes: str) -> None:
        with self.db.tx() as c:
            c.execute("UPDATE security_events SET handled_by=?, handled_at=?, notes=? WHERE id=?",
                      (actor, iso(utcnow()), notes, event_id))
        self.audit.log(actor, "security_event_handled", event=event_id)

    def delete(self, actor, event_id, reason: str) -> None:
        if not reason.strip():
            raise ValueError("reason_required")
        r = self.db.one("SELECT snapshot_path FROM security_events WHERE id=?", (event_id,))
        with self.db.tx() as c:
            c.execute("DELETE FROM security_events WHERE id=?", (event_id,))
        if r and r[0]:
            (self.data_dir / "snapshots" / r[0]).unlink(missing_ok=True)
        self.audit.log(actor, "security_event_deleted", event=event_id, reason=reason)

    def purge_snapshots(self) -> int:
        """Retention: evidence IMAGES are deleted after N days; event METADATA stays until an admin
        deletes it (resolves the 'auto-delete vs admin-only delete' conflict in SRS 1.1)."""
        days = self.s.i("retention_snapshot_days")
        if days <= 0:
            return 0
        cutoff = iso(utcnow() - timedelta(days=days))
        rows = self.db.q("SELECT id, snapshot_path FROM security_events WHERE snapshot_path IS NOT NULL AND timestamp < ?", (cutoff,))
        with self.db.tx() as c:
            for r in rows:
                c.execute("UPDATE security_events SET snapshot_path=NULL WHERE id=?", (r[0],))
        for r in rows:
            (self.data_dir / "snapshots" / r[1]).unlink(missing_ok=True)
        if rows:
            self.audit.log(None, "snapshots_purged", count=len(rows))
        return len(rows)

    def list(self, start_utc=None, end_utc=None, unhandled_only=False):
        sql = """SELECT e.*, p.full_name AS suspected_name, s.name AS station_name FROM security_events e
                 LEFT JOIN persons p ON p.id=e.suspected_person_id LEFT JOIN stations s ON s.id=e.station_id WHERE 1=1"""
        a = []
        if start_utc:
            sql += " AND e.timestamp >= ?"
            a.append(iso(start_utc))
        if end_utc:
            sql += " AND e.timestamp < ?"
            a.append(iso(end_utc))
        if unhandled_only:
            sql += " AND e.handled_at IS NULL"
        return self.db.q(sql + " ORDER BY e.timestamp DESC LIMIT 2000", a)
