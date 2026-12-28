import json
import sqlite3
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from faceattend.core import crypto
from faceattend.core.auth import AuthError
from faceattend.core.db import iso, utcnow


def test_crypto_roundtrip_and_aad():
    k = b"k" * 32
    blob = crypto.encrypt(k, b"secret", b"p1")
    assert crypto.decrypt(k, blob, b"p1") == b"secret"
    with pytest.raises(Exception):
        crypto.decrypt(k, blob, b"p2")   # template cannot be moved to another person


def test_audit_chain_detects_tamper(ctx):
    ctx.audit.log(1, "a", x=1)
    ctx.audit.log(1, "b", x=2)
    assert ctx.audit.verify()[0]
    with ctx.db.tx() as c:
        c.execute("UPDATE audit_log SET details='{\"x\": 99}' WHERE action='a'")
    ok, bad = ctx.audit.verify()
    assert not ok and bad is not None


def test_settings_tamper_detected_and_safe_default(ctx):
    ctx.settings.set("pad_enabled", "1")
    with ctx.db.tx() as c:
        c.execute("UPDATE settings SET value='0' WHERE key='pad_enabled'")  # attacker edits DB
    ctx.settings.reload()
    assert "pad_enabled" in ctx.settings.tampered
    assert ctx.settings.b("pad_enabled")  # falls back to safe default
    w = ctx.startup_checks()
    assert "settings_tampered" in w
    assert ctx.db.scalar("SELECT COUNT(*) FROM security_events WHERE attack_type='settings_tampered'") == 1


def test_password_policy_and_lockout(ctx):
    with pytest.raises(AuthError):
        ctx.users.create("admin", "short", "admin", None)
    uid = ctx.users.create("admin", "Str0ng-Passw0rd", "admin", None)
    assert ctx.users.authenticate("admin", "Str0ng-Passw0rd").role == "admin"
    for _ in range(4):
        with pytest.raises(AuthError):
            ctx.users.authenticate("admin", "wrong-password")
    with pytest.raises(AuthError) as e:
        ctx.users.authenticate("admin", "wrong-password")
    assert str(e.value) == "locked"
    with pytest.raises(AuthError):
        ctx.users.authenticate("admin", "Str0ng-Passw0rd")  # still locked
    with pytest.raises(AuthError):
        ctx.users.update(uid, uid, role="operator")  # cannot demote last admin


def _person(ctx, code="S1", group="G1"):
    pid = ctx.persons.save(1, {"full_name": "طالب " + code, "code": code, "group": group, "consent": True})
    v = np.random.RandomState(abs(hash(code)) % 1000).randn(128).astype(np.float32)
    v /= np.linalg.norm(v)
    ctx.persons.set_templates(1, pid, [v], [0.9], "camera")
    return pid, v


def test_consent_and_minor_rules(ctx):
    from faceattend.core.persons import PersonError
    with pytest.raises(PersonError):
        ctx.persons.save(1, {"full_name": "x", "code": "1"})               # no consent
    with pytest.raises(PersonError):
        ctx.persons.save(1, {"full_name": "x", "code": "1", "consent": True, "is_minor": True})  # no guardian
    pid = ctx.persons.save(1, {"full_name": "x", "code": "1", "opt_out": True})  # alternative path (manual)
    assert ctx.persons.get(pid)["enrollment_method"] == "none"


def test_attendance_rules(ctx):
    pid, _ = _person(ctx)
    gid = ctx.persons.get(pid)["group_id"]
    start = datetime.now().astimezone().replace(microsecond=0) - timedelta(minutes=30)
    sid = ctx.attendance.create_session(1, "Lecture", gid, start, start + timedelta(hours=2), 15)
    t0 = utcnow()
    r = ctx.attendance.record(pid, now=t0)
    assert r["action"] == "check_in" and r["status"] == "late"           # 30 min > 15 grace (FR-16)
    assert ctx.attendance.record(pid, now=t0 + timedelta(minutes=2))["action"] == "duplicate"   # FR-13
    assert ctx.attendance.record(pid, now=t0 + timedelta(minutes=6))["action"] == "too_early_out"  # min stay
    assert ctx.attendance.record(pid, now=t0 + timedelta(minutes=40))["action"] == "check_out"
    other, _ = _person(ctx, "S2", "G2")
    assert ctx.attendance.record(other, session_id=sid)["action"] == "not_in_group"
    absent, _ = _person(ctx, "S3", "G1")
    assert ctx.attendance.close_session(1, sid) == 1
    assert ctx.db.scalar("SELECT status FROM attendance WHERE person_id=?", (absent,)) == "absent"
    ctx.attendance.manual_set(1, absent, sid, "excused", "شهادة مرضية")
    assert ctx.db.scalar("SELECT status FROM attendance WHERE person_id=?", (absent,)) == "excused"
    with pytest.raises(ValueError):
        ctx.attendance.manual_set(1, absent, sid, "present", "")       # reason required


def test_session_crossing_midnight(ctx):
    s = datetime.now().astimezone().replace(hour=22, minute=0, second=0, microsecond=0)
    sid = ctx.attendance.create_session(1, "Night", None, s, s.replace(hour=6), 10)
    r = ctx.db.one("SELECT * FROM sessions WHERE id=?", (sid,))
    assert datetime.fromisoformat(r["end_at"]) - datetime.fromisoformat(r["start_at"]) == timedelta(hours=8)


def test_weekly_schedule_materialize_idempotent(ctx):
    gid = ctx.persons.group_id("G1")
    for wd in range(7):
        ctx.attendance.save_schedule(1, {"name": "Math", "group_id": gid, "weekday": wd, "start_time": "10:00",
                                         "end_time": "11:30", "grace_minutes": 10, "valid_from": None, "valid_to": None})
    n1 = ctx.attendance.materialize(6)
    n2 = ctx.attendance.materialize(6)
    assert n1 == 7 and n2 == 0


def test_daily_auto_session(ctx):
    pid, _ = _person(ctx)
    r = ctx.attendance.record(pid)
    assert r["action"] == "check_in"


def test_gallery_margin_rule():
    from faceattend.core.biometrics import Gallery
    g = Gallery()
    a = np.ones(128, np.float32) / np.sqrt(128)
    b = a.copy(); b[0] += 0.05; b /= np.linalg.norm(b)
    g.load([(1, a), (2, b)])
    pid, s1, s2 = g.search(a)
    assert pid == 1 and not Gallery.decide(s1, s2, 0.45, 0.06)   # look-alikes => no auto decision (TC-PAD-10)


def _issue(devkeys, tmp_path, **kw):
    from tools.license_generator import main
    out = tmp_path / "l.lic"
    args = ["issue", "--keys", str(devkeys), "--customer", "C", "--out", str(out)]
    for k, v in kw.items():
        args += [f"--{k.replace('_', '-')}", str(v)]
    main(args)
    return out.read_text(encoding="utf-8")


import os
from pathlib import Path

DEVKEYS = os.environ.get("FA_DEVKEYS", str(Path(__file__).resolve().parents[2] / "keys"))


@pytest.mark.skipif(not (Path(DEVKEYS) / "private_key.pem").exists(),
                    reason="developer private_key.pem not present (expected in CI)")
def test_license_states(ctx, tmp_path):
    assert ctx.license.status().state == "none"
    txt = _issue(DEVKEYS, tmp_path, hwid=ctx.license.hwid, type="trial", days=14, max_persons=1)
    st = ctx.license.install(txt)
    assert st.valid and st.days_left == 14
    _person(ctx)
    assert not ctx.license.check_limit("persons")                     # trial limit
    doc = json.loads(txt); doc["limits"]["max_persons"] = 9999         # tamper
    (ctx.dir / "license.lic").write_text(json.dumps(doc))
    assert ctx.license.status().state == "invalid"
    with pytest.raises(ValueError):
        ctx.license.install(_issue(DEVKEYS, tmp_path, hwid="AAAAA-BBBBB-CCCCC-DDDDD"))
    expired = json.loads(_issue(DEVKEYS, tmp_path, hwid="*", days=0))
    (ctx.dir / "license.lic").write_text(json.dumps(expired))
    assert ctx.license.status().state == "expired"


def test_clock_rollback(ctx, monkeypatch):
    from faceattend.core import licensing
    future = utcnow() + timedelta(days=30)
    ctx.license._store_max(future)
    now, rolled = ctx.license.effective_now()
    assert rolled and now >= future - timedelta(seconds=1)
    assert ctx.db.scalar("SELECT COUNT(*) FROM security_events WHERE attack_type='clock_rollback'") == 1


def test_backup_restore_on_new_machine(ctx, tmp_path, monkeypatch):
    pid, v = _person(ctx)
    ctx.keys.set_backup_password("Recovery-Pass-123")
    from faceattend.core import backup
    f = backup.create_backup(ctx.db_path, ctx.dir, ctx.keys, tmp_path)
    # "new machine": fresh data dir and fresh keystore (different data key)
    monkeypatch.setenv("FACEATTEND_DATA", str(tmp_path / "new"))
    from faceattend.config import data_dir
    from faceattend.core.context import AppContext
    c2 = AppContext(data_dir())
    with pytest.raises(ValueError):
        backup.restore_backup(f, "wrong", c2.dir, c2.db_path, c2.keys)
    c2.db.close()
    backup.restore_backup(f, "Recovery-Pass-123", c2.dir, c2.db_path, c2.keys)
    c3 = AppContext(data_dir())
    assert c3.persons.load_gallery() == 1
    assert c3.gallery.search(v)[0] == pid
    assert c3.audit.verify()[0]


def test_erasure_keeps_audit_valid(ctx):
    pid, _ = _person(ctx)
    ctx.security.record(None, "PA-01", "high", suspected_id=pid, evidence=[np.zeros((50, 50, 3), np.uint8)])
    ctx.persons.erase(1, pid, "طلب الشخص")
    assert ctx.persons.get(pid) is None
    assert ctx.db.scalar("SELECT suspected_person_id FROM security_events") is None
    assert list((ctx.dir / "snapshots").glob("*")) == []
    assert ctx.audit.verify()[0]


def test_escalation_lock(ctx):
    st = ctx.security.ensure_station("S", "0", "cam")
    for _ in range(3):
        ctx.security.record(st, "PA-01", "high", save_snapshot=False)
    assert ctx.security.escalate_if_needed(st) is not None
    assert ctx.security.station_locked_until(st) is not None


def test_snapshot_retention_keeps_metadata(ctx):
    eid = ctx.security.record(None, "PA-01", "high", evidence=[np.zeros((50, 50, 3), np.uint8)])
    with ctx.db.tx() as c:
        c.execute("UPDATE security_events SET timestamp=?", (iso(utcnow() - timedelta(days=100)),))
    assert ctx.security.purge_snapshots() == 1
    assert ctx.db.scalar("SELECT COUNT(*) FROM security_events") == 1


def test_integrity_manifest():
    from faceattend.core.integrity import verify_manifest
    assert verify_manifest() == (True, [])


def test_reports_export(ctx, tmp_path):
    from faceattend.core import reports
    pid, _ = _person(ctx)
    ctx.attendance.record(pid)
    s, e = reports.period_range("monthly")
    rows = ctx.reports.records(s, e)
    assert len(rows) == 1
    summ = ctx.reports.summary(s, e)
    assert summ[0]["attendance_pct"] == 100.0
    data = [[r["full_name"], r["code"], r["status"]] for r in rows]
    reports.export_csv(tmp_path / "r.csv", ["الاسم", "الرقم", "الحالة"], data)
    reports.export_xlsx(tmp_path / "r.xlsx", "تقرير", "مؤسسة", ["الاسم", "الرقم", "الحالة"], data)
    reports.export_pdf(tmp_path / "r.pdf", "تقرير الحضور", "مؤسسة", ["الاسم", "الرقم", "الحالة"], data)
    assert (tmp_path / "r.pdf").stat().st_size > 1000
    for k in ("daily", "weekly", "monthly", "quarterly"):
        a, b = reports.period_range(k)
        assert b > a
