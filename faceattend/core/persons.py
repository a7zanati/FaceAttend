"""Enrollment, templates (encrypted, separated from identity data), privacy erasure, bulk import."""
from __future__ import annotations

import csv
from datetime import timedelta
from pathlib import Path

import cv2
import numpy as np

from ..config import CONSENT_VERSION, MODEL_VERSION
from . import crypto
from .biometrics import FaceEngine, Gallery
from .db import Database, iso, utcnow


class PersonError(Exception):
    pass


class PersonService:
    def __init__(self, db: Database, keys: crypto.KeyStore, audit, settings, data_dir: Path, gallery: Gallery):
        self.db, self.keys, self.audit, self.s = db, keys, audit, settings
        self.data_dir, self.gallery = data_dir, gallery
        self.tkey = keys.subkey("templates")
        self.pkey = keys.subkey("photos")

    # ---------------------------------------------------------------- templates
    def _enc(self, v: np.ndarray, pid: int) -> bytes:
        return crypto.encrypt(self.tkey, v.astype(np.float32).tobytes(), aad=f"p{pid}".encode())

    def _dec(self, blob: bytes, pid: int) -> np.ndarray:
        return np.frombuffer(crypto.decrypt(self.tkey, blob, aad=f"p{pid}".encode()), np.float32).copy()

    def load_gallery(self) -> int:
        items = []
        for r in self.db.q("""SELECT f.person_id, f.encoding FROM face_encodings f JOIN persons p ON p.id=f.person_id
                              WHERE p.status='active' AND f.model_version=?""", (MODEL_VERSION,)):
            items.append((r["person_id"], self._dec(r["encoding"], r["person_id"])))
        self.gallery.load(items)
        return len(self.gallery)

    # ---------------------------------------------------------------- groups
    def groups(self):
        return self.db.q("SELECT * FROM groups ORDER BY name")

    def group_id(self, name: str, create=True) -> int | None:
        name = (name or "").strip()
        if not name:
            return None
        r = self.db.one("SELECT id FROM groups WHERE name=?", (name,))
        if r:
            return r[0]
        if not create:
            return None
        with self.db.tx() as c:
            return c.execute("INSERT INTO groups(name) VALUES(?)", (name,)).lastrowid

    def save_group(self, gid, name, gtype, desc, actor) -> int:
        with self.db.tx() as c:
            if gid:
                c.execute("UPDATE groups SET name=?, type=?, description=? WHERE id=?", (name, gtype, desc, gid))
            else:
                gid = c.execute("INSERT INTO groups(name,type,description) VALUES(?,?,?)", (name, gtype, desc)).lastrowid
        self.audit.log(actor, "group_saved", group=gid)
        return gid

    def delete_group(self, gid, actor) -> None:
        with self.db.tx() as c:
            c.execute("DELETE FROM groups WHERE id=?", (gid,))
        self.audit.log(actor, "group_deleted", group=gid)

    # ---------------------------------------------------------------- persons
    def list(self, search="", group_id=None, status=None):
        sql = """SELECT p.*, g.name AS group_name,
                 (SELECT COUNT(*) FROM face_encodings f WHERE f.person_id=p.id) AS n_templates
                 FROM persons p LEFT JOIN groups g ON g.id=p.group_id WHERE 1=1"""
        args: list = []
        if search:
            sql += " AND (p.full_name LIKE ? OR p.code LIKE ?)"
            args += [f"%{search}%", f"%{search}%"]
        if group_id:
            sql += " AND p.group_id=?"
            args.append(group_id)
        if status:
            sql += " AND p.status=?"
            args.append(status)
        return self.db.q(sql + " ORDER BY p.full_name", args)

    def get(self, pid):
        return self.db.one("SELECT p.*, g.name AS group_name FROM persons p LEFT JOIN groups g ON g.id=p.group_id WHERE p.id=?", (pid,))

    def check_duplicate(self, vecs: list[np.ndarray], exclude: int | None = None) -> tuple[int | None, float]:
        """FR-06: returns an existing person that matches the new face."""
        thr = self.s.f("match_threshold")
        best_pid, best = None, 0.0
        for v in vecs:
            pid, sc, _ = self.gallery.search(v, exclude=exclude)
            if pid is not None and sc > best:
                best_pid, best = pid, sc
        return (best_pid, best) if best >= thr else (None, best)

    def save(self, actor, data: dict, pid: int | None = None) -> int:
        """data: full_name, code, group (name), phone, email, consent(bool), is_minor, guardian_name, opt_out."""
        name, code = data.get("full_name", "").strip(), data.get("code", "").strip()
        if not name or not code:
            raise PersonError("name_code_required")
        if not data.get("consent") and not data.get("opt_out"):
            raise PersonError("consent_required")
        if data.get("is_minor") and not data.get("opt_out") and not data.get("guardian_name", "").strip():
            raise PersonError("guardian_required")
        dup = self.db.one("SELECT id FROM persons WHERE code=? AND id<>?", (code, pid or -1))
        if dup:
            raise PersonError("code_exists")
        gid = self.group_id(data.get("group", ""))
        now = iso(utcnow())
        with self.db.tx() as c:
            if pid:
                c.execute("""UPDATE persons SET full_name=?, code=?, group_id=?, phone=?, email=?, is_minor=?,
                             guardian_name=?, updated_at=? WHERE id=?""",
                          (name, code, gid, data.get("phone", ""), data.get("email", ""), int(bool(data.get("is_minor"))),
                           data.get("guardian_name", ""), now, pid))
            else:
                opt = bool(data.get("opt_out"))
                pid = c.execute("""INSERT INTO persons(full_name,code,group_id,phone,email,status,enrollment_method,
                        biometric_opt_out,enrolled_by,consent_at,consent_version,is_minor,guardian_name,created_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                                (name, code, gid, data.get("phone", ""), data.get("email", ""),
                                 "active" if opt else "pending_capture", "none" if opt else "camera", int(opt), actor,
                                 None if opt else now, None if opt else CONSENT_VERSION,
                                 int(bool(data.get("is_minor"))), data.get("guardian_name", ""), now)).lastrowid
        self.audit.log(actor, "person_saved", person=pid)
        return pid

    def set_templates(self, actor, pid: int, vecs: list[np.ndarray], qualities: list[float], method: str,
                      photo: np.ndarray | None = None) -> None:
        """Store encrypted templates. method: camera (passed PAD) | uploaded (needs approval, FR-02)."""
        now = iso(utcnow())
        status = "active" if method == "camera" else "pending_approval"
        photo_path = ""
        if photo is not None and self.s.b("save_photos"):
            ok, buf = cv2.imencode(".jpg", photo, [cv2.IMWRITE_JPEG_QUALITY, 85])
            if ok:
                p = self.data_dir / "photos" / f"{pid}.enc"
                p.write_bytes(crypto.encrypt(self.pkey, buf.tobytes(), aad=f"photo{pid}".encode()))
                photo_path = p.name
        with self.db.tx() as c:
            c.execute("DELETE FROM face_encodings WHERE person_id=?", (pid,))
            for v, q in zip(vecs, qualities):
                c.execute("INSERT INTO face_encodings(person_id,encoding,model_version,quality_score,created_at) VALUES(?,?,?,?,?)",
                          (pid, self._enc(v, pid), MODEL_VERSION, q, now))
            c.execute("""UPDATE persons SET status=?, enrollment_method=?, photo_path=?, biometric_opt_out=0,
                         approved_by=?, approved_at=?, updated_at=? WHERE id=?""",
                      (status, method, photo_path, actor if method == "camera" else None,
                       now if method == "camera" else None, now, pid))
        self.gallery.remove(pid)
        if status == "active":
            self.gallery.add(pid, vecs)
        self.audit.log(actor, "templates_set", person=pid, method=method, count=len(vecs))

    def photo(self, pid: int) -> np.ndarray | None:
        r = self.get(pid)
        if not r or not r["photo_path"]:
            return None
        p = self.data_dir / "photos" / r["photo_path"]
        if not p.exists():
            return None
        raw = crypto.decrypt(self.pkey, p.read_bytes(), aad=f"photo{pid}".encode())
        return cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)

    def approve(self, actor, pid: int) -> None:
        with self.db.tx() as c:
            c.execute("UPDATE persons SET status='active', approved_by=?, approved_at=? WHERE id=? AND status='pending_approval'",
                      (actor, iso(utcnow()), pid))
        self.audit.log(actor, "person_approved", person=pid)
        self.load_gallery()

    def set_status(self, actor, pid: int, status: str) -> None:
        with self.db.tx() as c:
            c.execute("UPDATE persons SET status=?, departed_at=?, updated_at=? WHERE id=?",
                      (status, iso(utcnow()) if status == "departed" else None, iso(utcnow()), pid))
        self.audit.log(actor, "person_status", person=pid, status=status)
        self.load_gallery()

    def erase(self, actor, pid: int, reason: str) -> None:
        """Right to erasure (Law 151/2020): removes identity, templates, photo, attendance and
        snapshots; audit keeps only the numeric id (no personal data)."""
        r = self.get(pid)
        if r is None:
            return
        snaps = self.db.q("SELECT snapshot_path FROM security_events WHERE suspected_person_id=? AND snapshot_path IS NOT NULL", (pid,))
        with self.db.tx() as c:
            c.execute("UPDATE security_events SET suspected_person_id=NULL, snapshot_path=NULL WHERE suspected_person_id=?", (pid,))
            c.execute("UPDATE users SET person_id=NULL WHERE person_id=?", (pid,))
            c.execute("DELETE FROM persons WHERE id=?", (pid,))
        for s in snaps:
            (self.data_dir / "snapshots" / s[0]).unlink(missing_ok=True)
        if r["photo_path"]:
            (self.data_dir / "photos" / r["photo_path"]).unlink(missing_ok=True)
        self.gallery.remove(pid)
        self.audit.log(actor, "person_erased", person=pid, reason=reason)

    def purge_departed(self, actor=None) -> int:
        days = self.s.i("retention_departed_days")
        if days <= 0:
            return 0
        cutoff = iso(utcnow() - timedelta(days=days))
        ids = [r[0] for r in self.db.q("SELECT id FROM persons WHERE status='departed' AND departed_at < ?", (cutoff,))]
        for pid in ids:
            self.erase(actor, pid, "retention_policy")
        return len(ids)

    # ---------------------------------------------------------------- bulk import (FR-08)
    def import_file(self, actor, table_path: Path, photos_dir: Path | None, engine: FaceEngine) -> dict:
        rows = read_table(table_path)
        res = {"added": 0, "updated": 0, "photos": 0, "errors": []}
        for i, row in enumerate(rows, start=2):
            try:
                code = str(row.get("code", "")).strip()
                existing = self.db.one("SELECT id FROM persons WHERE code=?", (code,))
                data = {"full_name": row.get("full_name", ""), "code": code, "group": row.get("group", ""),
                        "phone": row.get("phone", ""), "email": row.get("email", ""),
                        "consent": str(row.get("consent", "")).strip().lower() in ("1", "yes", "true", "نعم"),
                        "is_minor": str(row.get("is_minor", "")).strip().lower() in ("1", "yes", "true", "نعم"),
                        "guardian_name": row.get("guardian_name", "")}
                pid = self.save(actor, data, existing[0] if existing else None)
                res["updated" if existing else "added"] += 1
                if photos_dir:
                    img = find_photo(photos_dir, code)
                    if img is not None:
                        faces = engine.detect(img)
                        if len(faces) == 1:
                            q = FaceEngine.quality(img, faces[0], 1, self.s)
                            v = engine.embed(img, faces[0])
                            dup, sc = self.check_duplicate([v], exclude=pid)
                            if dup:
                                res["errors"].append(f"{i}: duplicate_of:{dup}")
                            else:
                                self.set_templates(actor, pid, [v], [q.score], "uploaded", img)
                                res["photos"] += 1
                        else:
                            res["errors"].append(f"{i}: faces={len(faces)}")
            except PersonError as e:
                res["errors"].append(f"{i}: {e}")
        self.audit.log(actor, "bulk_import", added=res["added"], updated=res["updated"], photos=res["photos"])
        return res


def read_table(path: Path) -> list[dict]:
    path = Path(path)
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook
        ws = load_workbook(path, read_only=True, data_only=True).active
        it = ws.iter_rows(values_only=True)
        head = [str(h or "").strip() for h in next(it)]
        return [{h: ("" if v is None else str(v)) for h, v in zip(head, r)} for r in it if any(r)]
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def find_photo(folder: Path, code: str) -> np.ndarray | None:
    for ext in (".jpg", ".jpeg", ".png", ".bmp"):
        p = Path(folder) / f"{code}{ext}"
        if p.exists():
            return cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)
    return None
