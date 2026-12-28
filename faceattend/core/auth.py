"""Users, roles (RBAC) and password handling (OWASP ASVS: Argon2id, lockout)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, InvalidHashError

from .db import Database, iso, parse, utcnow

ROLES = ("admin", "supervisor", "operator", "person")

PERMISSIONS: dict[str, set[str]] = {
    "admin": {"kiosk", "enroll", "upload_photo", "approve", "persons", "erase", "sessions", "reports", "export",
              "manual_edit", "security_view", "security_delete", "security_handle", "unlock_station",
              "settings", "pad_toggle", "users", "license", "backup", "audit", "dashboard"},
    "supervisor": {"kiosk", "enroll", "upload_photo", "approve", "persons", "sessions", "reports", "export",
                   "manual_edit", "security_view", "security_handle", "unlock_station", "dashboard"},
    "operator": {"kiosk"},
    "person": {"self_view"},
}

MAX_FAILED = 5
LOCK_MINUTES = 15
MIN_PASSWORD = 10

_ph = PasswordHasher()  # Argon2id defaults


@dataclass
class User:
    id: int
    username: str
    role: str
    person_id: int | None

    def can(self, perm: str) -> bool:
        return perm in PERMISSIONS.get(self.role, set())


class AuthError(Exception):
    pass


def validate_password(pw: str, username: str = "") -> None:
    if len(pw) < MIN_PASSWORD:
        raise AuthError(f"min_length:{MIN_PASSWORD}")
    if username and username.lower() in pw.lower():
        raise AuthError("contains_username")
    if pw.isdigit() or pw.isalpha():
        raise AuthError("too_simple")


class UserService:
    def __init__(self, db: Database, audit):
        self.db = db
        self.audit = audit

    def any_admin(self) -> bool:
        return bool(self.db.scalar("SELECT COUNT(*) FROM users WHERE role='admin' AND is_active=1", default=0))

    def create(self, username: str, password: str, role: str, actor: int | None, person_id=None) -> int:
        if role not in ROLES:
            raise AuthError("bad_role")
        username = username.strip()
        if not username:
            raise AuthError("empty_username")
        validate_password(password, username)
        with self.db.tx() as c:
            cur = c.execute("INSERT INTO users(username,password_hash,role,person_id,created_at) VALUES(?,?,?,?,?)",
                            (username, _ph.hash(password), role, person_id, iso(utcnow())))
            uid = cur.lastrowid
        self.audit.log(actor, "user_created", user=uid, role=role)
        return uid

    def authenticate(self, username: str, password: str) -> User:
        r = self.db.one("SELECT * FROM users WHERE username=?", (username.strip(),))
        if r is None:
            _ph.hash(password)  # constant-ish time
            self.audit.log(None, "login_failed", reason="unknown_user")
            raise AuthError("invalid")
        now = utcnow()
        lu = parse(r["locked_until"])
        if lu and lu > now:
            raise AuthError("locked")
        if not r["is_active"]:
            raise AuthError("inactive")
        try:
            _ph.verify(r["password_hash"], password)
        except (VerificationError, InvalidHashError):
            fails = r["failed_attempts"] + 1
            locked = iso(now + timedelta(minutes=LOCK_MINUTES)) if fails >= MAX_FAILED else None
            with self.db.tx() as c:
                c.execute("UPDATE users SET failed_attempts=?, locked_until=? WHERE id=?",
                          (0 if locked else fails, locked, r["id"]))
            self.audit.log(r["id"], "login_failed", locked=bool(locked))
            raise AuthError("locked" if locked else "invalid")
        with self.db.tx() as c:
            c.execute("UPDATE users SET failed_attempts=0, locked_until=NULL WHERE id=?", (r["id"],))
            if _ph.check_needs_rehash(r["password_hash"]):
                c.execute("UPDATE users SET password_hash=? WHERE id=?", (_ph.hash(password), r["id"]))
        self.audit.log(r["id"], "login")
        return User(r["id"], r["username"], r["role"], r["person_id"])

    def verify_password(self, user_id: int, password: str) -> bool:
        r = self.db.one("SELECT password_hash FROM users WHERE id=?", (user_id,))
        try:
            return bool(r) and _ph.verify(r[0], password)
        except (VerificationError, InvalidHashError):
            return False

    def set_password(self, user_id: int, password: str, actor: int | None) -> None:
        r = self.db.one("SELECT username FROM users WHERE id=?", (user_id,))
        validate_password(password, r["username"] if r else "")
        with self.db.tx() as c:
            c.execute("UPDATE users SET password_hash=?, failed_attempts=0, locked_until=NULL WHERE id=?",
                      (_ph.hash(password), user_id))
        self.audit.log(actor, "password_changed", user=user_id)

    def update(self, user_id: int, actor: int, role=None, is_active=None, person_id=-1) -> None:
        r = self.db.one("SELECT * FROM users WHERE id=?", (user_id,))
        if r is None:
            raise AuthError("not_found")
        new_role = role or r["role"]
        new_active = r["is_active"] if is_active is None else int(is_active)
        if r["role"] == "admin" and (new_role != "admin" or not new_active):
            n = self.db.scalar("SELECT COUNT(*) FROM users WHERE role='admin' AND is_active=1 AND id<>?", (user_id,), 0)
            if n == 0:
                raise AuthError("last_admin")
        with self.db.tx() as c:
            c.execute("UPDATE users SET role=?, is_active=?, person_id=? WHERE id=?",
                      (new_role, new_active, r["person_id"] if person_id == -1 else person_id, user_id))
        self.audit.log(actor, "user_updated", user=user_id, role=new_role, active=new_active)

    def unlock(self, user_id: int, actor: int) -> None:
        with self.db.tx() as c:
            c.execute("UPDATE users SET failed_attempts=0, locked_until=NULL WHERE id=?", (user_id,))
        self.audit.log(actor, "user_unlocked", user=user_id)

    def list(self):
        return self.db.q("SELECT id,username,role,person_id,is_active,locked_until,created_at FROM users ORDER BY id")
