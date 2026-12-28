"""Encrypted backup/restore (FR-32, NFR-09).

File format: b'FABK1' | salt(16) | AES-GCM(blob) where key = scrypt(recovery password, salt).
The archive contains a consistent DB copy (SQLite backup API), photos, snapshots AND the data
key, so a backup can be restored on a different PC (DPAPI is machine-bound)."""
from __future__ import annotations

import io
import json
import os
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from . import crypto

MAGIC = b"FABK1"


def create_backup(db_path: Path, data_dir: Path, keys: crypto.KeyStore, dest: Path) -> Path:
    if not keys.has_backup_key():
        raise ValueError("no_backup_password")
    salt, key = keys.backup_key()
    buf = io.BytesIO()
    with tempfile.TemporaryDirectory() as td:
        tmpdb = Path(td) / "db.sqlite"
        src = sqlite3.connect(str(db_path))
        dst = sqlite3.connect(str(tmpdb))
        with dst:
            src.backup(dst)
        src.close()
        dst.close()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(tmpdb, "db.sqlite")
            for sub in ("photos", "snapshots"):
                for p in (data_dir / sub).glob("*"):
                    if p.is_file():
                        z.write(p, f"{sub}/{p.name}")
            lic = data_dir / "license.lic"
            if lic.exists():
                z.write(lic, "license.lic")
            z.writestr("key.json", json.dumps({"data_key": keys.data_key.hex(), "created": datetime.now().isoformat()}))
    dest = Path(dest)
    if dest.is_dir():
        dest = dest / f"FaceAttend_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.fabk"
    tmp = dest.with_suffix(".part")
    tmp.write_bytes(MAGIC + salt + crypto.encrypt(key, buf.getvalue(), aad=MAGIC))
    os.replace(tmp, dest)
    return dest


def restore_backup(src: Path, password: str, data_dir: Path, db_path: Path, keys: crypto.KeyStore) -> None:
    raw = Path(src).read_bytes()
    if not raw.startswith(MAGIC):
        raise ValueError("not_a_backup")
    salt = raw[5:21]
    key = crypto.derive_password_key(password, salt)
    try:
        blob = crypto.decrypt(key, raw[21:], aad=MAGIC)
    except Exception:
        raise ValueError("wrong_password")
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        meta = json.loads(z.read("key.json"))
        with tempfile.TemporaryDirectory() as td:
            z.extractall(td)
            # verify DB opens before replacing anything
            c = sqlite3.connect(str(Path(td) / "db.sqlite"))
            c.execute("PRAGMA integrity_check").fetchone()
            c.close()
            for suffix in ("-wal", "-shm"):
                Path(str(db_path) + suffix).unlink(missing_ok=True)
            shutil.copy2(Path(td) / "db.sqlite", db_path)
            for sub in ("photos", "snapshots"):
                d = data_dir / sub
                shutil.rmtree(d, ignore_errors=True)
                d.mkdir(exist_ok=True)
                sd = Path(td) / sub
                if sd.exists():
                    for p in sd.iterdir():
                        shutil.copy2(p, d / p.name)
            if (Path(td) / "license.lic").exists() and not (data_dir / "license.lic").exists():
                shutil.copy2(Path(td) / "license.lic", data_dir / "license.lic")
    keys.replace_data_key(bytes.fromhex(meta["data_key"]))
    keys.set_backup_password(password)


def rotate(folder: Path, keep: int) -> None:
    files = sorted(Path(folder).glob("FaceAttend_backup_*.fabk"))
    for p in files[:-keep] if keep > 0 else []:
        p.unlink(missing_ok=True)
