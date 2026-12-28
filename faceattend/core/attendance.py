"""Sessions, schedules and attendance rules (FR-12/13/16/18-21).

SRS 1.2 fix: attendance is ALWAYS per session (never 'per day'), so several lectures
per day and night shifts crossing midnight work. For employees an automatic daily
session per group is created from workday_start/workday_end. Times are stored in UTC."""
from __future__ import annotations

from datetime import date, datetime, time as dtime, timedelta

from .db import Database, iso, parse, utcnow

STATUSES = ("present", "late", "absent", "excused", "leave")


def local_dt(d: date, hhmm: str) -> datetime:
    h, m = [int(x) for x in hhmm.split(":")]
    return datetime.combine(d, dtime(h, m)).astimezone()


class AttendanceService:
    def __init__(self, db: Database, audit, settings):
        self.db, self.audit, self.s = db, audit, settings

    # ---------------------------------------------------------------- sessions
    def create_session(self, actor, name, group_id, start_local: datetime, end_local: datetime, grace: int,
                       schedule_id=None, auto=False) -> int:
        if end_local <= start_local:
            end_local += timedelta(days=1)  # crosses midnight
        with self.db.tx() as c:
            sid = c.execute("""INSERT INTO sessions(name,group_id,start_at,end_at,grace_minutes,schedule_id,local_date,auto)
                               VALUES(?,?,?,?,?,?,?,?)""",
                            (name, group_id, iso(start_local), iso(end_local), grace, schedule_id,
                             start_local.date().isoformat(), int(auto))).lastrowid
        self.audit.log(actor, "session_created", session=sid)
        return sid

    def update_session(self, actor, sid, name, group_id, start_local, end_local, grace) -> None:
        if end_local <= start_local:
            end_local += timedelta(days=1)
        with self.db.tx() as c:
            c.execute("UPDATE sessions SET name=?, group_id=?, start_at=?, end_at=?, grace_minutes=?, local_date=? WHERE id=?",
                      (name, group_id, iso(start_local), iso(end_local), grace, start_local.date().isoformat(), sid))
        self.audit.log(actor, "session_updated", session=sid)

    def delete_session(self, actor, sid) -> None:
        with self.db.tx() as c:
            c.execute("DELETE FROM sessions WHERE id=?", (sid,))
        self.audit.log(actor, "session_deleted", session=sid)

    def sessions_between(self, start_utc: datetime, end_utc: datetime):
        return self.db.q("""SELECT s.*, g.name AS group_name FROM sessions s LEFT JOIN groups g ON g.id=s.group_id
                            WHERE s.start_at < ? AND s.end_at > ? ORDER BY s.start_at""", (iso(end_utc), iso(start_utc)))

    def active_sessions(self, now=None, early_minutes=30):
        now = now or utcnow()
        return self.db.q("""SELECT s.*, g.name AS group_name FROM sessions s LEFT JOIN groups g ON g.id=s.group_id
                            WHERE s.closed=0 AND s.start_at <= ? AND s.end_at >= ? ORDER BY s.start_at""",
                         (iso(now + timedelta(minutes=early_minutes)), iso(now)))

    # ---------------------------------------------------------------- schedules (FR-19)
    def save_schedule(self, actor, data: dict, sch_id=None) -> int:
        f = ("name", "group_id", "weekday", "start_time", "end_time", "grace_minutes", "valid_from", "valid_to")
        vals = [data.get(k) for k in f]
        with self.db.tx() as c:
            if sch_id:
                c.execute(f"UPDATE schedules SET {', '.join(k + '=?' for k in f)} WHERE id=?", vals + [sch_id])
            else:
                sch_id = c.execute(f"INSERT INTO schedules({','.join(f)}) VALUES({','.join('?' * len(f))})", vals).lastrowid
        self.audit.log(actor, "schedule_saved", schedule=sch_id)
        return sch_id

    def delete_schedule(self, actor, sch_id) -> None:
        with self.db.tx() as c:
            c.execute("DELETE FROM schedules WHERE id=?", (sch_id,))
        self.audit.log(actor, "schedule_deleted", schedule=sch_id)

    def materialize(self, days_ahead: int = 7, today: date | None = None) -> int:
        """Creates concrete sessions from weekly schedules (idempotent) + auto daily sessions."""
        today = today or datetime.now().date()
        n = 0
        for sch in self.db.q("SELECT * FROM schedules WHERE active=1"):
            for k in range(days_ahead + 1):
                d = today + timedelta(days=k)
                if d.weekday() != int(sch["weekday"]):
                    continue
                if sch["valid_from"] and d.isoformat() < sch["valid_from"]:
                    continue
                if sch["valid_to"] and d.isoformat() > sch["valid_to"]:
                    continue
                if self.db.one("SELECT 1 FROM sessions WHERE schedule_id=? AND local_date=?", (sch["id"], d.isoformat())):
                    continue
                self.create_session(None, sch["name"], sch["group_id"], local_dt(d, sch["start_time"]),
                                    local_dt(d, sch["end_time"]), sch["grace_minutes"], schedule_id=sch["id"], auto=True)
                n += 1
        return n

    def daily_session_for(self, group_id, now_local: datetime | None = None) -> int | None:
        if not self.s.b("auto_daily_sessions"):
            return None
        now_local = now_local or datetime.now().astimezone()
        d = now_local.date()
        r = self.db.one("SELECT id FROM sessions WHERE auto=1 AND schedule_id IS NULL AND local_date=? AND group_id IS ?",
                        (d.isoformat(), group_id))
        if r:
            return r[0]
        name = "دوام يومي / Daily"
        return self.create_session(None, name, group_id, local_dt(d, self.s.get("workday_start")),
                                   local_dt(d, self.s.get("workday_end")), self.s.i("default_grace_minutes"), auto=True)

    # ---------------------------------------------------------------- recording
    def resolve_session(self, person, selected_session_id=None):
        """Selected session (kiosk) has priority; else the active session of the person's group; else daily."""
        if selected_session_id:
            s = self.db.one("SELECT * FROM sessions WHERE id=?", (selected_session_id,))
            if s and s["group_id"] and person["group_id"] != s["group_id"]:
                return None, "not_in_group"
            if s and s["closed"]:
                return None, "session_closed"
            return s, ""
        for s in self.active_sessions():
            if s["group_id"] is None or s["group_id"] == person["group_id"]:
                return s, ""
        sid = self.daily_session_for(person["group_id"])
        if sid:
            return self.db.one("SELECT * FROM sessions WHERE id=?", (sid,)), ""
        return None, "no_session"

    def record(self, person_id: int, mode: str = "auto", session_id=None, station_id=None,
               confidence=0.0, liveness=0.0, pad_result="", now=None) -> dict:
        now = now or utcnow()
        person = self.db.one("SELECT * FROM persons WHERE id=?", (person_id,))
        if person is None or person["status"] != "active":
            return {"action": "inactive"}
        sess, why = self.resolve_session(person, session_id)
        if sess is None:
            return {"action": why}
        cooldown = timedelta(minutes=self.s.f("cooldown_minutes"))
        min_stay = timedelta(minutes=self.s.f("min_stay_minutes"))
        r = self.db.one("SELECT * FROM attendance WHERE person_id=? AND session_id=?", (person_id, sess["id"]))
        last = parse(r["last_seen"]) if r else None
        if last and now - last < cooldown and mode != "out":
            return {"action": "duplicate", "session": sess["id"]}
        start = parse(sess["start_at"])
        late = now > start + timedelta(minutes=sess["grace_minutes"])
        with self.db.tx() as c:
            if r is None or r["check_in"] is None:
                if mode == "out":
                    return {"action": "no_check_in", "session": sess["id"]}
                status = "late" if late else "present"
                if r is None:
                    c.execute("""INSERT INTO attendance(person_id,session_id,station_id,check_in,last_seen,status,method,
                                 confidence,liveness_score,pad_result) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                              (person_id, sess["id"], station_id, iso(now), iso(now), status, "auto", confidence, liveness, pad_result))
                else:  # pre-existing absent/excused row
                    c.execute("""UPDATE attendance SET check_in=?, last_seen=?, status=?, station_id=?, confidence=?,
                                 liveness_score=?, pad_result=? WHERE id=?""",
                              (iso(now), iso(now), status, station_id, confidence, liveness, pad_result, r["id"]))
                return {"action": "check_in", "status": status, "session": sess["id"], "late_minutes":
                        max(0, int((now - start).total_seconds() // 60)) if late else 0}
            if mode == "in":
                c.execute("UPDATE attendance SET last_seen=? WHERE id=?", (iso(now), r["id"]))
                return {"action": "already_in", "session": sess["id"]}
            if now - parse(r["check_in"]) < min_stay:
                c.execute("UPDATE attendance SET last_seen=? WHERE id=?", (iso(now), r["id"]))
                return {"action": "too_early_out", "session": sess["id"]}
            c.execute("UPDATE attendance SET check_out=?, last_seen=? WHERE id=?", (iso(now), iso(now), r["id"]))
            return {"action": "check_out", "session": sess["id"]}

    def manual_set(self, actor, person_id, session_id, status, reason) -> None:
        """FR-21: manual edit with reason, user and time in the audit log."""
        if status not in STATUSES:
            raise ValueError("status")
        if not reason.strip():
            raise ValueError("reason_required")
        r = self.db.one("SELECT * FROM attendance WHERE person_id=? AND session_id=?", (person_id, session_id))
        with self.db.tx() as c:
            if r:
                c.execute("UPDATE attendance SET status=?, method='manual', note=? WHERE id=?", (status, reason, r["id"]))
            else:
                ci = iso(utcnow()) if status in ("present", "late") else None
                c.execute("""INSERT INTO attendance(person_id,session_id,check_in,last_seen,status,method,note)
                             VALUES(?,?,?,?,?,'manual',?)""", (person_id, session_id, ci, ci, status, reason))
        self.audit.log(actor, "attendance_manual", person=person_id, session=session_id,
                       old=r["status"] if r else None, new=status, reason=reason)

    def close_session(self, actor, sid) -> int:
        """Members of the session group without a record become 'absent'."""
        s = self.db.one("SELECT * FROM sessions WHERE id=?", (sid,))
        if s is None:
            return 0
        if s["group_id"]:
            members = self.db.q("SELECT id FROM persons WHERE group_id=? AND status='active'", (s["group_id"],))
        else:
            members = self.db.q("SELECT id FROM persons WHERE status='active'")
        n = 0
        with self.db.tx() as c:
            for m in members:
                cur = c.execute("INSERT OR IGNORE INTO attendance(person_id,session_id,status,method) VALUES(?,?,'absent','auto')",
                                (m[0], sid))
                n += cur.rowcount
            c.execute("UPDATE sessions SET closed=1 WHERE id=?", (sid,))
        self.audit.log(actor, "session_closed", session=sid, absent=n)
        return n

    def auto_close_due(self) -> int:
        """Fix for 'session never closed' (crash/forgotten): closes ended sessions automatically."""
        due = self.db.q("SELECT id FROM sessions WHERE closed=0 AND end_at < ?", (iso(utcnow()),))
        for r in due:
            self.close_session(None, r[0])
        return len(due)

    def purge_old(self) -> int:
        days = self.s.i("retention_attendance_days")
        if days <= 0:
            return 0
        cutoff = iso(utcnow() - timedelta(days=days))
        with self.db.tx() as c:
            n = c.execute("DELETE FROM sessions WHERE end_at < ?", (cutoff,)).rowcount
        return n
