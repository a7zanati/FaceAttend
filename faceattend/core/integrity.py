"""SEC-10: verifies that bundled model files match a manifest signed by the developer.
(Authenticode signing of the .exe itself is done with signtool on the build machine.)"""
from __future__ import annotations

import hashlib
import json

from ..config import models_dir, resource_dir
from .licensing import verify_doc


def file_hash(p) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_manifest() -> tuple[bool, list[str]]:
    mp = resource_dir() / "manifest.json"
    if not mp.exists():
        return False, ["manifest_missing"]
    doc = json.loads(mp.read_text(encoding="utf-8"))
    if not verify_doc(doc):
        return False, ["manifest_signature"]
    bad = []
    for name, digest in doc.get("files", {}).items():
        p = models_dir() / name
        if not p.exists() or file_hash(p) != digest:
            bad.append(name)
    return not bad, bad
