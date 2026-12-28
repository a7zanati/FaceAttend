"""Wires all services together (one per process)."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from logging.handlers import RotatingFileHandler
from pathlib import Path

from ..config import data_dir
from . import backup as backup_mod
from .attendance import AttendanceService
from .audit import AuditLog
from .auth import UserService
from .biometrics import Gallery
from .crypto import KeyStore
from .db import Database, iso, parse, utcnow
from .integrity import verify_manifest
from .licensing import LicenseManager
from .persons import PersonService
from .reports import ReportService
from .security import SecurityService
from .settings_store import Settings

log = logging.getLogger("faceattend")


def setup_logging(d: Path) -> None:
    h = RotatingFileHandler(d / "logs" / "app.log", maxBytes=2_000_000, backupCount=5, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(h)


class AppContext:
    def __init__(self, base: Path | None = None):
        self.dir = base or data_dir()
        setup_logging(self.dir)
        self.keys = KeyStore(self.dir)
        self.db_path = self.dir / "faceattend.db"
        self.db = Database(self.db_path)
        self.audit = AuditLog(self.db, self.keys.subkey("audit"))
        self.settings = Settings(self.db, self.keys.subkey("settings"))
        self.users = UserService(self.db, self.audit)
        self.gallery = Gallery()
        self.persons = PersonService(self.db, self.keys, self.audit, self.settings, self.dir, self.gallery)
        self.attendance = AttendanceService(self.db, self.audit, self.settings)
        self.security = SecurityService(self.db, self.keys, self.audit, self.settings, self.dir)
        self.license = LicenseManager(self.db, self.keys, self.dir, self.audit, self.security)
        self.reports = ReportService(self.db, self.settings)
        self.integrity_ok, self.integrity_bad = True, []
        self.engine = None
        self.pad = None

    def startup_checks(self) -> list[str]:
        """Runs at every start (SEC-10, LC-05, retention, sessions)."""
        warnings = []
        self.integrity_ok, self.integrity_bad = verify_manifest()
        if not self.integrity_ok:
            self.security.record(None, "integrity_failure", "high", details={"files": self.integrity_bad}, save_snapshot=False)
            warnings.append("integrity")
        if self.settings.tampered:
            self.security.record(None, "settings_tampered", "high", details={"keys": self.settings.tampered}, save_snapshot=False)
            self.settings.repair_tampered()
            warnings.append("settings_tampered")
        ok, bad = self.audit.verify()
        if not ok:
            warnings.append(f"audit_chain:{bad}")
        self.license.effective_now()
        try:
            self.attendance.materialize()
            self.attendance.auto_close_due()
            self.security.purge_snapshots()
            self.persons.purge_departed()
            self.attendance.purge_old()
        except Exception:
            log.exception("maintenance failed")
        return warnings

    def load_models(self) -> None:
        from .biometrics import FaceEngine
        from .pad import PassivePAD
        self.engine = FaceEngine()
        self.pad = PassivePAD()
        self.persons.load_gallery()

    def backup_dir(self) -> Path:
        d = self.settings.get("backup_dir")
        p = Path(d) if d else self.dir / "backups"
        p.mkdir(parents=True, exist_ok=True)
        return p

    def auto_backup_if_due(self) -> Path | None:
        if not self.settings.b("backup_auto") or not self.keys.has_backup_key():
            return None
        r = self.db.one("SELECT value FROM meta WHERE key='last_backup'")
        last = parse(r[0]) if r else None
        if last and utcnow() - last < timedelta(hours=self.settings.f("backup_interval_hours")):
            return None
        p = backup_mod.create_backup(self.db_path, self.dir, self.keys, self.backup_dir())
        backup_mod.rotate(self.backup_dir(), self.settings.i("backup_keep"))
        with self.db.tx() as c:
            c.execute("INSERT INTO meta(key,value) VALUES('last_backup',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                      (iso(utcnow()),))
        self.audit.log(None, "backup_auto", file=p.name)
        return p
