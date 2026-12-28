"""Tamper-evident audit log (NFR-12): keyed hash chain (HMAC-SHA256).

Details must never contain personal data (names, phones, images); persons are
referenced by numeric id only, so erasing a person (right to erasure) does not
require breaking the chain."""
from __future__ import annotations

import hashlib
import hmac
import json

from .db import Database, iso, utcnow

GENESIS = "0" * 64


class AuditLog:
    def __init__(self, db: Database, key: bytes):
        self.db = db
        self.key = key

    def _hash(self, prev: str, user_id, action: str, details: str, ts: str) -> str:
        msg = json.dumps([prev, user_id, action, details, ts], ensure_ascii=False, separators=(",", ":"))
        return hmac.new(self.key, msg.encode("utf-8"), hashlib.sha256).hexdigest()

    def log(self, user_id, action: str, **details) -> None:
        d = json.dumps(details, ensure_ascii=False, sort_keys=True, default=str)
        with self.db.tx() as c:
            r = c.execute("SELECT entry_hash FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
            prev = r[0] if r else GENESIS
            ts = iso(utcnow())
            h = self._hash(prev, user_id, action, d, ts)
            c.execute("INSERT INTO audit_log(user_id,action,details,timestamp,prev_hash,entry_hash) VALUES(?,?,?,?,?,?)",
                      (user_id, action, d, ts, prev, h))

    def verify(self) -> tuple[bool, int | None]:
        prev = GENESIS
        for r in self.db.q("SELECT * FROM audit_log ORDER BY id"):
            if r["prev_hash"] != prev:
                return False, r["id"]
            if not hmac.compare_digest(self._hash(prev, r["user_id"], r["action"], r["details"], r["timestamp"]), r["entry_hash"]):
                return False, r["id"]
            prev = r["entry_hash"]
        return True, None
