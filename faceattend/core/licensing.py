"""Licensing & free trial (SRS section 7).

Design (fixes LC-05/LC-09 weaknesses):
* Every license (trial or full) is a JSON document signed with the developer's Ed25519
  private key (kept ONLY by the developer, tools/license_generator.py). The app embeds the
  public key, so licenses cannot be forged or edited.
* Trials carry ABSOLUTE start/end dates and are bound to the Hardware ID, so reinstalling
  or deleting files cannot restart a trial (LC-09).
* Clock rollback: the highest time ever seen is stored (DB + registry/file, HMAC-protected).
  If the clock goes backwards, the stored time is used as 'now' and an event is logged (LC-05).
* Expiry never interrupts an active kiosk run (LC-10): the app checks at kiosk start.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import platform
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from . import crypto
from .db import Database, iso, parse, utcnow
from .license_key import PUBLIC_KEY_B64

ROLLBACK_TOLERANCE = timedelta(minutes=10)


def canonical(doc: dict) -> bytes:
    d = {k: v for k, v in doc.items() if k != "sig"}
    return json.dumps(d, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def verify_doc(doc: dict, public_b64: str = PUBLIC_KEY_B64) -> bool:
    try:
        Ed25519PublicKey.from_public_bytes(base64.b64decode(public_b64)).verify(base64.b64decode(doc["sig"]), canonical(doc))
        return True
    except (InvalidSignature, KeyError, ValueError):
        return False


def hardware_id() -> str:
    parts = []
    if os.name == "nt":
        try:
            import winreg
            k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography", 0,
                               winreg.KEY_READ | winreg.KEY_WOW64_64KEY)
            parts.append(winreg.QueryValueEx(k, "MachineGuid")[0])
        except OSError:
            pass
        try:
            import ctypes
            serial = ctypes.c_uint32()
            ctypes.windll.kernel32.GetVolumeInformationW("C:\\", None, 0, ctypes.byref(serial), None, None, None, 0)
            parts.append(str(serial.value))
        except Exception:
            pass
    else:
        for p in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
            if Path(p).exists():
                parts.append(Path(p).read_text().strip())
                break
    parts.append(platform.machine())
    h = hashlib.sha256("|".join(parts).encode()).hexdigest().upper()[:20]
    return "-".join(h[i:i + 5] for i in range(0, 20, 5))


@dataclass
class LicenseStatus:
    state: str                       # valid | expired | none | invalid | hwid_mismatch | not_yet_valid
    type: str = ""
    customer: str = ""
    end: datetime | None = None
    days_left: int | None = None
    limits: dict = field(default_factory=dict)
    clock_rollback: bool = False

    @property
    def valid(self) -> bool:
        return self.state == "valid"

    def feature(self, name: str) -> bool:
        return bool(self.limits.get("features", {}).get(name, True))


class LicenseManager:
    def __init__(self, db: Database, keys: crypto.KeyStore, data_dir: Path, audit=None, security=None):
        self.db, self.data_dir, self.audit, self.security = db, data_dir, audit, security
        self.key = keys.subkey("license")
        self.path = data_dir / "license.lic"
        self.hwid = hardware_id()
        self._clock_alarm_logged = False

    # ---- monotonic clock guard
    def _stored_max(self) -> datetime | None:
        vals = []
        r = self.db.one("SELECT value, mac FROM meta WHERE key='last_seen'")
        if r and crypto.mac_ok(self.key, r[1], "last_seen", r[0]):
            vals.append(parse(r[0]))
        f = self.data_dir / ".ls"
        if f.exists():
            try:
                v, m = f.read_text().split("|")
                if crypto.mac_ok(self.key, m, "last_seen", v):
                    vals.append(parse(v))
            except ValueError:
                pass
        if os.name == "nt":
            try:
                import winreg
                k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\FaceAttend")
                v, m = winreg.QueryValueEx(k, "ls")[0].split("|")
                if crypto.mac_ok(self.key, m, "last_seen", v):
                    vals.append(parse(v))
            except (OSError, ValueError):
                pass
        return max(vals) if vals else None

    def _store_max(self, t: datetime) -> None:
        v = iso(t)
        m = crypto.mac(self.key, "last_seen", v)
        with self.db.tx() as c:
            c.execute("INSERT INTO meta(key,value,mac) VALUES('last_seen',?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value, mac=excluded.mac", (v, m))
        try:
            (self.data_dir / ".ls").write_text(f"{v}|{m}")
        except OSError:
            pass
        if os.name == "nt":
            try:
                import winreg
                k = winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\FaceAttend")
                winreg.SetValueEx(k, "ls", 0, winreg.REG_SZ, f"{v}|{m}")
            except OSError:
                pass

    def effective_now(self) -> tuple[datetime, bool]:
        now = utcnow()
        stored = self._stored_max()
        if stored and now + ROLLBACK_TOLERANCE < stored:
            if not self._clock_alarm_logged and self.security:
                self.security.record(None, "clock_rollback", "high", details={"system": iso(now), "last_seen": iso(stored)},
                                     save_snapshot=False)
                self._clock_alarm_logged = True
            return stored, True
        if stored is None or now > stored:
            self._store_max(now)
        return max(now, stored or now), False

    # ---- license documents
    def load_doc(self) -> dict | None:
        if not self.path.exists():
            return None
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            return {"_corrupt": True}

    def status(self) -> LicenseStatus:
        doc = self.load_doc()
        now, rolled = self.effective_now()
        if doc is None:
            return LicenseStatus("none", clock_rollback=rolled)
        if doc.get("_corrupt") or not verify_doc(doc):
            return LicenseStatus("invalid", clock_rollback=rolled)
        st = LicenseStatus("valid", doc.get("type", ""), doc.get("customer", ""), limits=doc.get("limits", {}),
                           clock_rollback=rolled)
        if doc.get("hwid", "*") not in ("*", self.hwid):
            st.state = "hwid_mismatch"
            return st
        start = parse(doc.get("start")) if doc.get("start") else None
        end = parse(doc.get("end")) if doc.get("end") else None
        st.end = end
        if start and now < start - ROLLBACK_TOLERANCE:
            st.state = "not_yet_valid"
        elif end:
            st.days_left = max(0, (end - now).days + (1 if (end - now).seconds > 0 else 0))
            if now >= end:
                st.state = "expired"
                st.days_left = 0
        return st

    def install(self, text: str, actor=None) -> LicenseStatus:
        doc = json.loads(text)
        if not verify_doc(doc):
            raise ValueError("invalid_signature")
        if doc.get("hwid", "*") not in ("*", self.hwid):
            raise ValueError("hwid_mismatch")
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)
        if self.audit:
            self.audit.log(actor, "license_installed", license=doc.get("license_id"), type=doc.get("type"))
        return self.status()

    # ---- limits
    def check_limit(self, kind: str, st: LicenseStatus | None = None) -> bool:
        st = st or self.status()
        if not st.valid:
            return False
        lim = st.limits or {}
        if kind == "persons" and lim.get("max_persons"):
            n = self.db.scalar("SELECT COUNT(*) FROM persons", default=0)
            return n < int(lim["max_persons"])
        if kind == "records" and lim.get("max_records"):
            n = self.db.scalar("SELECT COUNT(*) FROM attendance WHERE check_in IS NOT NULL", default=0)
            return n < int(lim["max_records"])
        return True
