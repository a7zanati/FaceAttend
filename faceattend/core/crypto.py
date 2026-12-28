"""Key management and encryption (ISO/IEC 24745, NFR-07).

* Data key (AES-256) protects face templates, snapshots and backups.
* On Windows the data key is wrapped with DPAPI (never stored in code or the DB).
* Backups carry the data key wrapped by a key derived from the admin's backup
  recovery password (scrypt), so a backup can be restored on a NEW machine
  (fix for the DPAPI-is-machine-bound issue found in the SRS review).
"""
from __future__ import annotations

import base64
import ctypes
import hashlib
import hmac
import json
import os
import sys
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from cryptography.hazmat.primitives import hashes

IS_WINDOWS = os.name == "nt"


# ---------------------------------------------------------------- DPAPI
_FALLBACK = b"MBK1"


def _machine_secret() -> bytes:
    """Used only if DPAPI is unavailable (broken user profile / compatibility layers)."""
    parts = [os.environ.get("USERNAME", ""), os.environ.get("COMPUTERNAME", "")]
    if IS_WINDOWS:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography",
                                0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
                parts.append(winreg.QueryValueEx(k, "MachineGuid")[0])
        except OSError:
            pass
    return hashlib.sha256("|".join(parts).encode("utf-8")).digest()


def _fallback_protect(data: bytes, entropy: bytes) -> bytes:
    import logging
    logging.getLogger(__name__).warning("DPAPI unavailable - using machine-bound fallback key wrapping")
    key = hashlib.sha256(_machine_secret() + entropy).digest()
    nonce = os.urandom(12)
    return _FALLBACK + nonce + AESGCM(key).encrypt(nonce, data, entropy)


def _fallback_unprotect(data: bytes, entropy: bytes) -> bytes:
    key = hashlib.sha256(_machine_secret() + entropy).digest()
    return AESGCM(key).decrypt(data[4:16], data[16:], entropy)


if IS_WINDOWS:
    from ctypes import wintypes

    class _BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    _crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    for _fn in (_crypt32.CryptProtectData, _crypt32.CryptUnprotectData):
        _fn.argtypes = [ctypes.POINTER(_BLOB), ctypes.c_void_p, ctypes.POINTER(_BLOB), ctypes.c_void_p,
                        ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_BLOB)]
        _fn.restype = wintypes.BOOL
    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    _kernel32.LocalFree.restype = ctypes.c_void_p

    def _call(fn, data: bytes, entropy: bytes) -> bytes:
        dbuf = ctypes.create_string_buffer(data, len(data))
        ebuf = ctypes.create_string_buffer(entropy, len(entropy))
        din = _BLOB(len(data), ctypes.cast(dbuf, ctypes.POINTER(ctypes.c_char)))
        ent = _BLOB(len(entropy), ctypes.cast(ebuf, ctypes.POINTER(ctypes.c_char)))
        out = _BLOB()
        if not fn(ctypes.byref(din), None, ctypes.byref(ent), None, None, 0x1, ctypes.byref(out)):
            raise OSError(f"DPAPI error {ctypes.get_last_error():#x}")
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            _kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))

    def dpapi_protect(data: bytes, entropy: bytes = b"FaceAttend") -> bytes:
        try:
            return _call(_crypt32.CryptProtectData, data, entropy)
        except OSError:
            return _fallback_protect(data, entropy)

    def dpapi_unprotect(data: bytes, entropy: bytes = b"FaceAttend") -> bytes:
        if data.startswith(_FALLBACK):
            return _fallback_unprotect(data, entropy)
        return _call(_crypt32.CryptUnprotectData, data, entropy)
else:  # development / Linux: machine-bound wrapping
    def dpapi_protect(data: bytes, entropy: bytes = b"FaceAttend") -> bytes:
        return _fallback_protect(data, entropy)

    def dpapi_unprotect(data: bytes, entropy: bytes = b"FaceAttend") -> bytes:
        if data.startswith(b"NODPAPI"):  # legacy dev format
            return data[7:]
        if not data.startswith(_FALLBACK):
            raise ValueError("bad keystore")
        return _fallback_unprotect(data, entropy)


class KeyStore:
    """Holds the data key and the backup key (both DPAPI-wrapped on disk)."""

    def __init__(self, base: Path):
        self.path = base / "keystore.bin"
        self._state: dict = {}
        if self.path.exists():
            raw = dpapi_unprotect(self.path.read_bytes())
            self._state = json.loads(raw.decode())
        if "data_key" not in self._state:
            self._state["data_key"] = base64.b64encode(os.urandom(32)).decode()
            self._save()

    def _save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_bytes(dpapi_protect(json.dumps(self._state).encode()))
        os.replace(tmp, self.path)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    @property
    def data_key(self) -> bytes:
        return base64.b64decode(self._state["data_key"])

    def replace_data_key(self, key: bytes) -> None:
        self._state["data_key"] = base64.b64encode(key).decode()
        self._save()

    # ---- backup recovery key (derived from admin password; password never stored)
    def set_backup_password(self, password: str) -> None:
        salt = os.urandom(16)
        key = derive_password_key(password, salt)
        self._state["backup_salt"] = base64.b64encode(salt).decode()
        self._state["backup_key"] = base64.b64encode(key).decode()
        self._save()

    def has_backup_key(self) -> bool:
        return "backup_key" in self._state

    def backup_key(self) -> tuple[bytes, bytes]:
        return (base64.b64decode(self._state["backup_salt"]), base64.b64decode(self._state["backup_key"]))

    def subkey(self, label: str) -> bytes:
        return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=label.encode()).derive(self.data_key)


def derive_password_key(password: str, salt: bytes) -> bytes:
    return Scrypt(salt=salt, length=32, n=2 ** 15, r=8, p=1).derive(password.encode("utf-8"))


def encrypt(key: bytes, data: bytes, aad: bytes = b"") -> bytes:
    nonce = os.urandom(12)
    return b"\x01" + nonce + AESGCM(key).encrypt(nonce, data, aad or None)


def decrypt(key: bytes, blob: bytes, aad: bytes = b"") -> bytes:
    if not blob or blob[0] != 1:
        raise ValueError("unsupported ciphertext version")
    return AESGCM(key).decrypt(blob[1:13], blob[13:], aad or None)


def mac(key: bytes, *parts: str) -> str:
    msg = "\x1f".join(parts).encode("utf-8")
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


def mac_ok(key: bytes, expected: str, *parts: str) -> bool:
    return hmac.compare_digest(mac(key, *parts), expected or "")
