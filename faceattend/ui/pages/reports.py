"""Reports, search, manual edit and export (FR-21..26)."""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QDate
from PySide6.QtWidgets import (QComboBox, QDateEdit, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QPushButton, QTabWidget, QVBoxLayout, QWidget)

from ...core import reports as R
from ...core.db import fmt_local
from ...i18n import T, is_rtl
from ..widgets import error, fill_table, info, make_table, selected_id


def status_text(s):
    return T(*R.STATUS_LABELS.get(s, (s, s)))


class ReportsPage(QWidget):
    def __init__(self, mw, self_only=False):
        super().__init__()
        self.mw, self.ctx, self.self_only = mw, mw.ctx, self_only
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.period = QComboBox()
        for k, v in (("daily", T("يومي", "Daily")), ("weekly", T("أسبوعي", "Weekly")), ("monthly", T("شهري", "Monthly")),
                     ("quarterly", T("فصلي", "Quarterly")), ("custom", T("مخصص", "Custom"))):
            self.period.addItem(v, k)
        self.period.setCurrentIndex(2)
        self.d1, self.d2 = QDateEdit(QDate.currentDate().addDays(-30)), QDateEdit(QDate.currentDate())
        for d in (self.d1, self.d2):
            d.setCalendarPopup(True)
        self.group = QComboBox()
        self.group.addItem(T("كل المجموعات", "All groups"), None)
        for g in self.ctx.persons.groups():
            self.group.addItem(g["name"], g["id"])
        self.status = QComboBox()
        self.status.addItem(T("كل الحالات", "All statuses"), None)
        for k in R.STATUS_LABELS:
            self.status.addItem(status_text(k), k)
        self.search = QLineEdit()
        self.search.setPlaceholderText(T("بحث بالاسم/الرقم", "Search name/ID"))
        go = QPushButton(T("عرض", "Show"))
        go.clicked.connect(self.refresh)
        for w in (self.period, self.d1, self.d2, self.group, self.status, self.search, go):
            top.addWidget(w)
        if self_only:
            for w in (self.group, self.search):
                w.setVisible(False)
        lay.addLayout(top)
        self.tabs = QTabWidget()
        self.detail = make_table([T("الاسم", "Name"), T("الرقم", "ID"), T("المجموعة", "Group"), T("الجلسة", "Session"),
                                  T("التاريخ", "Date"), T("الحضور", "In"), T("الانصراف", "Out"), T("الحالة", "Status"),
                                  T("الطريقة", "Method"), T("ملاحظة", "Note")])
        self.summ = make_table([T("الاسم", "Name"), T("الرقم", "ID"), T("المجموعة", "Group"), T("الجلسات", "Sessions"),
                                T("حاضر", "Present"), T("متأخر", "Late"), T("غائب", "Absent"), T("بعذر", "Excused"),
                                T("إجازة", "Leave"), T("نسبة الحضور %", "Attendance %"), T("نسبة الغياب %", "Absence %"),
                                T("تنبيه", "Alert")])
        self.tabs.addTab(self.detail, T("السجلات", "Records"))
        self.tabs.addTab(self.summ, T("الإحصائيات لكل شخص", "Per-person statistics"))
        lay.addWidget(self.tabs, 1)
        row = QHBoxLayout()
        self.edit_btn = QPushButton(T("تعديل يدوي للحالة", "Manual status edit"))
        self.edit_btn.clicked.connect(self.manual)
        self.edit_btn.setVisible(mw.user.can("manual_edit"))
        self.add_btn = QPushButton(T("تسجيل يدوي (لمن رفض البصمة)", "Manual record (no biometrics)"))
        self.add_btn.clicked.connect(self.manual_new)
        self.add_btn.setVisible(mw.user.can("manual_edit"))
        row.addWidget(self.edit_btn); row.addWidget(self.add_btn); row.addStretch()
        for fmt in ("xlsx", "pdf", "csv"):
            b = QPushButton(T("تصدير ", "Export ") + fmt.upper())
            b.clicked.connect(lambda _=False, f=fmt: self.export(f))
            b.setVisible(mw.user.can("export") or self_only)
            row.addWidget(b)
        lay.addLayout(row)
        self.rows, self.summary = [], []
        self.refresh()

    def range(self):
        k = self.period.currentData()
        if k == "custom":
            s = datetime.combine(self.d1.date().toPython(), datetime.min.time()).astimezone()
            e = datetime.combine(self.d2.date().toPython(), datetime.min.time()).astimezone() + timedelta(days=1)
            return s, e
        return R.period_range(k)

    def refresh(self):
        s, e = self.range()
        pid = self.mw.user.person_id if self.self_only else None
        if self.self_only and not pid:
            self.rows, self.summary = [], []
        else:
            self.rows = self.ctx.reports.records(s, e, self.group.currentData(), pid, None, self.status.currentData(), self.search.text())
            self.summary = self.ctx.reports.summary(s, e, self.group.currentData(), pid)
        fill_table(self.detail, self.detail_rows(), [(r["person_id"], r["session_id"]) for r in self.rows])
        fill_table(self.summ, self.summary_rows())

    def detail_rows(self):
        return [[r["full_name"], r["code"], r["group_name"] or "", r["session_name"], fmt_local(r["start_at"], "%Y-%m-%d"),
                 fmt_local(r["check_in"], "%H:%M"), fmt_local(r["check_out"], "%H:%M"), status_text(r["status"]),
                 T("يدوي", "Manual") if r["method"] == "manual" else T("تلقائي", "Auto"), r["note"] or ""] for r in self.rows]

    def summary_rows(self):
        return [[a["full_name"], a["code"], a["group_name"], a["total"], a["present"], a["late"], a["absent"], a["excused"],
                 a["leave"], a["attendance_pct"], a["absence_pct"], "⚠" if a["alert"] else ""] for a in self.summary]

    def manual(self):
        key = selected_id(self.detail)
        if not key:
            error(self, T("اختر سجلًا", "Select a record"))
            return
        self._manual_dialog(*key)

    def manual_new(self):
        d = QDialog(self)
        f = QFormLayout(d)
        person = QComboBox()
        for p in self.ctx.persons.list(status="active"):
            person.addItem(f"{p['full_name']} ({p['code']})", p["id"])
        sess = QComboBox()
        for s in self.ctx.attendance.sessions_between(datetime.now().astimezone() - timedelta(days=7), datetime.now().astimezone() + timedelta(days=1)):
            sess.addItem(f"{s['name']} {fmt_local(s['start_at'])}", s["id"])
        f.addRow(T("الشخص", "Person"), person); f.addRow(T("الجلسة", "Session"), sess)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel); bb.accepted.connect(d.accept); bb.rejected.connect(d.reject)
        f.addRow(bb)
        if d.exec() and person.currentData() and sess.currentData():
            self._manual_dialog(person.currentData(), sess.currentData())

    def _manual_dialog(self, pid, sid):
        d = QDialog(self)
        f = QFormLayout(d)
        st = QComboBox()
        for k in R.STATUS_LABELS:
            st.addItem(status_text(k), k)
        reason = QLineEdit()
        f.addRow(T("الحالة الجديدة", "New status"), st); f.addRow(T("السبب (إلزامي)", "Reason (required)"), reason)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel); bb.accepted.connect(d.accept); bb.rejected.connect(d.reject)
        f.addRow(bb)
        if d.exec():
            try:
                self.ctx.attendance.manual_set(self.mw.user.id, pid, sid, st.currentData(), reason.text())
            except ValueError as e:
                error(self, T("السبب مطلوب", "Reason is required") if "reason" in str(e) else str(e))
                return
            self.refresh()

    def export(self, fmt):
        lic = self.ctx.license.status()
        if not lic.feature("export"):
            error(self, T("التصدير غير متاح في هذا الترخيص التجريبي", "Export is disabled in this trial license"))
            return
        summary = self.tabs.currentIndex() == 1
        headers = [self.summ.horizontalHeaderItem(i).text() for i in range(self.summ.columnCount())] if summary else \
            [self.detail.horizontalHeaderItem(i).text() for i in range(self.detail.columnCount())]
        rows = self.summary_rows() if summary else self.detail_rows()
        s, e = self.range()
        title = T("تقرير الحضور", "Attendance report") + f"  {s:%Y-%m-%d} → {(e - timedelta(days=1)):%Y-%m-%d}"
        default = str(self.ctx.dir / "exports" / f"attendance_{datetime.now():%Y%m%d_%H%M}.{fmt}")
        fn, _ = QFileDialog.getSaveFileName(self, T("حفظ التقرير", "Save report"), default, f"*.{fmt}")
        if not fn:
            return
        org = self.ctx.settings.get("org_name")
        if fmt == "csv":
            R.export_csv(Path(fn), headers, rows)
        elif fmt == "xlsx":
            R.export_xlsx(Path(fn), title, org, headers, rows, rtl=is_rtl())
        else:
            R.export_pdf(Path(fn), title, org, headers, rows, rtl=is_rtl(), logo=self.ctx.settings.get("org_logo"))
        self.ctx.audit.log(self.mw.user.id, "report_exported", format=fmt, rows=len(rows))
        info(self, T("تم حفظ التقرير", "Report saved") + f"\n{fn}")
