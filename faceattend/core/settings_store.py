"""Settings with per-row MAC (SEC-10/SEC-11): editing the DB by hand to switch
off liveness detection is detected at start-up."""
from __future__ import annotations

from ..config import DEFAULT_SETTINGS
from .crypto import mac, mac_ok
from .db import Database


class Settings:
    def __init__(self, db: Database, key: bytes):
        self.db = db
        self.key = key
        self.tampered: list[str] = []
        self._cache: dict[str, str] = {}
        self.reload()

    def reload(self) -> None:
        self.tampered = []
        rows = {r["key"]: r for r in self.db.q("SELECT * FROM settings")}
        with self.db.tx() as c:
            for k, v in DEFAULT_SETTINGS.items():
                if k not in rows:
                    c.execute("INSERT INTO settings(key,value,mac) VALUES(?,?,?)", (k, v, mac(self.key, k, v)))
        cache = {}
        for r in self.db.q("SELECT * FROM settings"):
            if not mac_ok(self.key, r["mac"], r["key"], r["value"]):
                self.tampered.append(r["key"])
                cache[r["key"]] = DEFAULT_SETTINGS.get(r["key"], r["value"])  # fall back to safe default
            else:
                cache[r["key"]] = r["value"]
        self._cache = cache

    def repair_tampered(self) -> None:
        with self.db.tx() as c:
            for k in self.tampered:
                v = DEFAULT_SETTINGS.get(k, "")
                c.execute("UPDATE settings SET value=?, mac=? WHERE key=?", (v, mac(self.key, k, v), k))
        self.tampered = []

    def get(self, k: str) -> str:
        return self._cache.get(k, DEFAULT_SETTINGS.get(k, ""))

    def f(self, k: str) -> float:
        try:
            return float(self.get(k))
        except ValueError:
            return float(DEFAULT_SETTINGS.get(k, "0") or 0)

    def i(self, k: str) -> int:
        return int(self.f(k))

    def b(self, k: str) -> bool:
        return self.get(k) in ("1", "true", "True", "yes")

    def set(self, k: str, v) -> None:
        v = str(v)
        with self.db.tx() as c:
            c.execute("INSERT INTO settings(key,value,mac) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value, mac=excluded.mac",
                      (k, v, mac(self.key, k, v)))
        self._cache[k] = v
