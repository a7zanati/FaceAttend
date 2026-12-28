"""Sessions and weekly schedules (FR-18/19)."""
from __future__ import annotations

from datetime import datetime, timedelta

from PySide6.QtCore import QDate, QDateTime, QTime
from PySide6.QtWidgets import (QComboBox, QDateEdit, QDateTimeEdit, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout,
                               QLineEdit, QPushButton, QSpinBox, QTabWidget, QTimeEdit, QVBoxLayout, QWidget, QLabel)

from ...core.db import fmt_local, to_local
from ...i18n import T
from ..widgets import confirm, error, fill_table, info, make_table, selected_id

WEEKDAYS = [("الاثنين", "Monday"), ("الثلاثاء", "Tuesday"), ("الأربعاء", "Wednesday"), ("الخميس", "Thursday"),
            ("الجمعة", "Friday"), ("السبت", "Saturday"), ("الأحد", "Sunday")]


def group_combo(ctx, current=None) -> QComboBox:
    c = QComboBox()
    c.addItem(T("كل الأشخاص", "Everyone"), None)
    for g in ctx.persons.groups():
        c.addItem(g["name"], g["id"])
    if current:
        c.setCurrentIndex(max(0, c.findData(current)))
    return c


class SessionsPage(QWidget):
    def __init__(self, mw):
        super().__init__()
        self.mw, self.ctx = mw, mw.ctx
        lay = QVBoxLayout(self)
        tabs = QTabWidget()
        lay.addWidget(tabs)
        # sessions tab
        w1 = QWidget(); l1 = QVBoxLayout(w1)
        top = QHBoxLayout()
        self.d1, self.d2 = QDateEdit(QDate.currentDate().addDays(-7)), QDateEdit(QDate.currentDate().addDays(7))
        for d in (self.d1, self.d2):
            d.setCalendarPopup(True)
            d.dateChanged.connect(self.refresh)
        top.addWidget(QLabel(T("من", "From"))); top.addWidget(self.d1); top.addWidget(QLabel(T("إلى", "To"))); top.addWidget(self.d2); top.addStretch()
        l1.addLayout(top)
        self.table = make_table([T("الجلسة", "Session"), T("المجموعة", "Group"), T("البداية", "Start"), T("النهاية", "End"),
                                 T("السماح (د)", "Grace (min)"), T("الحالة", "State")])
        l1.addWidget(self.table)
        row = QHBoxLayout()
        for text, fn in ((T("جلسة جديدة", "New session"), self.add), (T("تعديل", "Edit"), self.edit),
                         (T("إغلاق وتسجيل الغياب", "Close & mark absent"), self.close_), (T("حذف", "Delete"), self.delete)):
            b = QPushButton(text); b.clicked.connect(fn); row.addWidget(b)
        l1.addLayout(row)
        tabs.addTab(w1, T("الجلسات", "Sessions"))
        # schedules tab
        w2 = QWidget(); l2 = QVBoxLayout(w2)
        self.st = make_table([T("الاسم", "Name"), T("المجموعة", "Group"), T("اليوم", "Day"), T("من", "From"), T("إلى", "To"),
                              T("السماح", "Grace"), T("الصلاحية", "Validity")])
        l2.addWidget(self.st)
        row2 = QHBoxLayout()
        for text, fn in ((T("جدول أسبوعي جديد", "New weekly schedule"), self.add_sch), (T("تعديل", "Edit"), self.edit_sch),
                         (T("حذف", "Delete"), self.del_sch), (T("توليد جلسات الأسبوع القادم", "Generate next 7 days"), self.generate)):
            b = QPushButton(text); b.clicked.connect(fn); row2.addWidget(b)
        l2.addLayout(row2)
        tabs.addTab(w2, T("الجداول المتكررة", "Recurring schedules"))
        self.refresh()

    def refresh(self):
        s = datetime.combine(self.d1.date().toPython(), datetime.min.time()).astimezone()
        e = datetime.combine(self.d2.date().toPython(), datetime.min.time()).astimezone() + timedelta(days=1)
        rows = self.ctx.attendance.sessions_between(s, e)
        fill_table(self.table, [[r["name"], r["group_name"] or T("الكل", "All"), fmt_local(r["start_at"]), fmt_local(r["end_at"]),
                                 r["grace_minutes"], T("مغلقة", "Closed") if r["closed"] else T("مفتوحة", "Open")] for r in rows],
                   [r["id"] for r in rows])
        sch = self.ctx.db.q("SELECT s.*, g.name AS group_name FROM schedules s LEFT JOIN groups g ON g.id=s.group_id ORDER BY weekday, start_time")
        fill_table(self.st, [[r["name"], r["group_name"] or T("الكل", "All"), T(*WEEKDAYS[r["weekday"]]), r["start_time"], r["end_time"],
                              r["grace_minutes"], f"{r['valid_from'] or ''} → {r['valid_to'] or ''}"] for r in sch], [r["id"] for r in sch])

    def _session_dialog(self, r=None):
        d = QDialog(self); d.setWindowTitle(T("جلسة", "Session"))
        f = QFormLayout(d)
        name = QLineEdit(r["name"] if r else "")
        grp = group_combo(self.ctx, r["group_id"] if r else None)
        now = QDateTime.currentDateTime()
        s = QDateTimeEdit(QDateTime(to_local(r["start_at"]).replace(tzinfo=None)) if r else now)
        e = QDateTimeEdit(QDateTime(to_local(r["end_at"]).replace(tzinfo=None)) if r else now.addSecs(7200))
        for x in (s, e):
            x.setCalendarPopup(True); x.setDisplayFormat("yyyy-MM-dd HH:mm")
        grace = QSpinBox(); grace.setRange(0, 240); grace.setValue(r["grace_minutes"] if r else self.ctx.settings.i("default_grace_minutes"))
        f.addRow(T("الاسم", "Name"), name); f.addRow(T("المجموعة", "Group"), grp); f.addRow(T("البداية", "Start"), s)
        f.addRow(T("النهاية", "End"), e); f.addRow(T("فترة السماح (دقيقة)", "Grace (min)"), grace)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel); bb.accepted.connect(d.accept); bb.rejected.connect(d.reject)
        f.addRow(bb)
        if d.exec() and name.text().strip():
            sl = s.dateTime().toPython().astimezone()
            el = e.dateTime().toPython().astimezone()
            if r:
                self.ctx.attendance.update_session(self.mw.user.id, r["id"], name.text(), grp.currentData(), sl, el, grace.value())
            else:
                self.ctx.attendance.create_session(self.mw.user.id, name.text(), grp.currentData(), sl, el, grace.value())
            self.refresh()

    def add(self):
        self._session_dialog()

    def edit(self):
        sid = selected_id(self.table)
        if sid:
            self._session_dialog(self.ctx.db.one("SELECT * FROM sessions WHERE id=?", (sid,)))

    def close_(self):
        sid = selected_id(self.table)
        if sid and confirm(self, T("إغلاق الجلسة وتسجيل غير الحاضرين غائبين؟", "Close session and mark the rest absent?")):
            n = self.ctx.attendance.close_session(self.mw.user.id, sid)
            info(self, T(f"سُجّل {n} غائبًا", f"{n} marked absent"))
            self.refresh()

    def delete(self):
        sid = selected_id(self.table)
        if sid and confirm(self, T("حذف الجلسة وكل سجلات حضورها؟", "Delete the session and its attendance records?")):
            self.ctx.attendance.delete_session(self.mw.user.id, sid)
            self.refresh()

    def _sch_dialog(self, r=None):
        d = QDialog(self); d.setWindowTitle(T("جدول أسبوعي", "Weekly schedule"))
        f = QFormLayout(d)
        name = QLineEdit(r["name"] if r else "")
        grp = group_combo(self.ctx, r["group_id"] if r else None)
        wd = QComboBox()
        for i, w in enumerate(WEEKDAYS):
            wd.addItem(T(*w), i)
        if r:
            wd.setCurrentIndex(r["weekday"])
        t1 = QTimeEdit(QTime.fromString(r["start_time"], "HH:mm") if r else QTime(9, 0))
        t2 = QTimeEdit(QTime.fromString(r["end_time"], "HH:mm") if r else QTime(10, 30))
        grace = QSpinBox(); grace.setRange(0, 240); grace.setValue(r["grace_minutes"] if r else 15)
        vf = QDateEdit(QDate.fromString(r["valid_from"], "yyyy-MM-dd") if r and r["valid_from"] else QDate.currentDate())
        vt = QDateEdit(QDate.fromString(r["valid_to"], "yyyy-MM-dd") if r and r["valid_to"] else QDate.currentDate().addMonths(4))
        for x in (vf, vt):
            x.setCalendarPopup(True)
        for lab, w in ((T("الاسم", "Name"), name), (T("المجموعة", "Group"), grp), (T("اليوم", "Day"), wd), (T("من", "From"), t1),
                       (T("إلى", "To"), t2), (T("السماح", "Grace"), grace), (T("ساري من", "Valid from"), vf), (T("ساري حتى", "Valid to"), vt)):
            f.addRow(lab, w)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel); bb.accepted.connect(d.accept); bb.rejected.connect(d.reject)
        f.addRow(bb)
        if d.exec() and name.text().strip():
            self.ctx.attendance.save_schedule(self.mw.user.id, {
                "name": name.text(), "group_id": grp.currentData(), "weekday": wd.currentData(),
                "start_time": t1.time().toString("HH:mm"), "end_time": t2.time().toString("HH:mm"), "grace_minutes": grace.value(),
                "valid_from": vf.date().toString("yyyy-MM-dd"), "valid_to": vt.date().toString("yyyy-MM-dd")}, r["id"] if r else None)
            self.ctx.attendance.materialize()
            self.refresh()

    def add_sch(self):
        self._sch_dialog()

    def edit_sch(self):
        i = selected_id(self.st)
        if i:
            self._sch_dialog(self.ctx.db.one("SELECT * FROM schedules WHERE id=?", (i,)))

    def del_sch(self):
        i = selected_id(self.st)
        if i and confirm(self, T("حذف الجدول؟ (الجلسات المولدة سابقًا تبقى)", "Delete schedule? (generated sessions remain)")):
            self.ctx.attendance.delete_schedule(self.mw.user.id, i)
            self.refresh()

    def generate(self):
        n = self.ctx.attendance.materialize(7)
        info(self, T(f"تم توليد {n} جلسة", f"{n} sessions generated"))
        self.refresh()
