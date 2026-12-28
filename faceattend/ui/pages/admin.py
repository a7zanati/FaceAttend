"""Dashboard, security events, users, license, audit, about pages."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTextEdit, QVBoxLayout, QWidget)

from ...config import (APP_TITLE_AR, APP_TITLE_EN, APP_VERSION, DEVELOPER_AR, DEVELOPER_EN, YOUTUBE_URL, resource_dir)
from ...core.auth import ROLES, AuthError
from ...core.db import fmt_local
from ...i18n import T
from ..messages import err_text
from ..widgets import (BarChart, Card, ask_text, confirm, cv_to_pixmap, error, fill_table, info, make_table, selected_id)

ROLE_NAMES = {"admin": ("مدير النظام", "Administrator"), "supervisor": ("مشرف", "Supervisor"),
              "operator": ("مراقب", "Operator"), "person": ("شخص مسجل", "Enrolled person")}


class DashboardPage(QWidget):
    def __init__(self, mw):
        super().__init__()
        self.mw, self.ctx = mw, mw.ctx
        lay = QVBoxLayout(self)
        t = QLabel(T("لوحة المعلومات", "Dashboard")); t.setObjectName("title")
        lay.addWidget(t)
        g = QGridLayout()
        self.cards = {k: Card(v) for k, v in (("present", T("الحضور اليوم", "Present today")), ("late", T("المتأخرون", "Late")),
                                                ("absent", T("الغائبون", "Absent")), ("persons", T("المسجلون", "Enrolled")),
                                                ("events", T("أحداث أمنية اليوم", "Security events today")),
                                                ("license", T("المدة المتبقية للترخيص", "License days left")))}
        for i, c in enumerate(self.cards.values()):
            g.addWidget(c, i // 3, i % 3)
        lay.addLayout(g)
        lay.addWidget(QLabel(T("الحضور خلال آخر 7 أيام", "Attendance - last 7 days")))
        self.chart = BarChart()
        lay.addWidget(self.chart, 1)
        self.refresh()

    def refresh(self):
        d = self.ctx.reports.dashboard()
        for k in ("present", "late", "absent", "persons", "events"):
            self.cards[k].set(d[k])
        st = self.ctx.license.status()
        self.cards["license"].set(T("دائم", "Perpetual") if st.valid and st.days_left is None else
                                  (st.days_left if st.valid else T("غير مفعّل", "Not active")))
        self.chart.set_data(d["week"])


class SecurityPage(QWidget):
    def __init__(self, mw):
        super().__init__()
        self.mw, self.ctx = mw, mw.ctx
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.unhandled = QCheckBox(T("غير المعالجة فقط", "Unhandled only"))
        self.unhandled.stateChanged.connect(self.refresh)
        top.addWidget(self.unhandled); top.addStretch()
        lay.addLayout(top)
        note = QLabel(T("تنبيه: الهوية المشتبه بها مؤشر للمراجعة وليست إدانة، ولا يُتخذ أي إجراء تأديبي دون مراجعة بشرية.",
                        "Note: a suspected identity is a review indicator, not proof. No disciplinary action without human review."))
        note.setObjectName("warnbar"); note.setWordWrap(True)
        lay.addWidget(note)
        body = QHBoxLayout()
        self.table = make_table([T("الوقت", "Time"), T("المحطة", "Station"), T("النوع", "Type"), T("الخطورة", "Severity"),
                                 T("درجة الحيوية", "Liveness"), T("مشتبه به", "Suspected"), T("معالَج", "Handled")])
        self.table.itemSelectionChanged.connect(self.show_snap)
        body.addWidget(self.table, 3)
        right = QVBoxLayout()
        self.snap = QLabel(T("لا توجد لقطة", "No snapshot")); self.snap.setAlignment(Qt.AlignCenter); self.snap.setMinimumWidth(320)
        self.details = QLabel(""); self.details.setWordWrap(True)
        right.addWidget(self.snap); right.addWidget(self.details); right.addStretch()
        body.addLayout(right, 2)
        lay.addLayout(body, 1)
        row = QHBoxLayout()
        b1 = QPushButton(T("تعليم كمعالَج", "Mark handled")); b1.clicked.connect(self.handle); b1.setVisible(mw.user.can("security_handle"))
        b2 = QPushButton(T("فتح المحطات المقفلة", "Unlock stations")); b2.clicked.connect(self.unlock); b2.setVisible(mw.user.can("unlock_station"))
        b3 = QPushButton(T("حذف الحدث (مدير)", "Delete event (admin)")); b3.setProperty("danger", True); b3.clicked.connect(self.delete)
        b3.setVisible(mw.user.can("security_delete"))
        for b in (b1, b2, b3):
            row.addWidget(b)
        row.addStretch()
        lay.addLayout(row)
        self.refresh()

    def refresh(self):
        self.rows = self.ctx.security.list(unhandled_only=self.unhandled.isChecked())
        fill_table(self.table, [[fmt_local(r["timestamp"], "%Y-%m-%d %H:%M:%S"), r["station_name"] or "-", r["attack_type"], r["severity"],
                                 "" if r["pad_score"] is None else f"{r['pad_score']:.2f}", r["suspected_name"] or "",
                                 "✔" if r["handled_at"] else ""] for r in self.rows], [r["id"] for r in self.rows])

    def show_snap(self):
        eid = selected_id(self.table)
        if not eid:
            return
        img = self.ctx.security.snapshot(eid)
        if img is not None:
            self.snap.setPixmap(cv_to_pixmap(img, 420))
        else:
            self.snap.setText(T("لا توجد لقطة (أو حُذفت وفق سياسة الاحتفاظ)", "No snapshot (or purged by retention)"))
        r = next((x for x in self.rows if x["id"] == eid), None)
        if r:
            self.details.setText(f"{r['details']}\n{r['notes'] or ''}")
        self.ctx.audit.log(self.mw.user.id, "security_event_viewed", event=eid)

    def handle(self):
        eid = selected_id(self.table)
        if eid:
            n = ask_text(self, T("معالجة", "Handle"), T("ملاحظات المراجعة", "Review notes"))
            if n is not None:
                self.ctx.security.handle(self.mw.user.id, eid, n)
                self.refresh()

    def unlock(self):
        for s in self.ctx.db.q("SELECT id FROM stations WHERE locked_until IS NOT NULL"):
            self.ctx.security.unlock_station(self.mw.user.id, s[0])
        info(self, T("تم فتح المحطات", "Stations unlocked"))

    def delete(self):
        eid = selected_id(self.table)
        if not eid:
            return
        reason = ask_text(self, T("حذف حدث أمني", "Delete event"), T("سبب الحذف (إلزامي)", "Reason (required)"))
        if reason and confirm(self, T("حذف الحدث نهائيًا؟ سيُسجَّل ذلك في سجل التدقيق.", "Delete permanently? This is audited.")):
            self.ctx.security.delete(self.mw.user.id, eid, reason)
            self.refresh()


class UsersPage(QWidget):
    def __init__(self, mw):
        super().__init__()
        self.mw, self.ctx = mw, mw.ctx
        lay = QVBoxLayout(self)
        self.table = make_table([T("المستخدم", "User"), T("الدور", "Role"), T("مرتبط بشخص", "Linked person"), T("مفعّل", "Active"),
                                 T("مقفل حتى", "Locked until"), T("أُنشئ", "Created")])
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        for text, fn in ((T("مستخدم جديد", "New user"), self.add), (T("تغيير الدور/الربط", "Change role/link"), self.edit),
                         (T("تفعيل/تعطيل", "Enable/Disable"), self.toggle), (T("إعادة تعيين كلمة المرور", "Reset password"), self.reset),
                         (T("فك القفل", "Unlock"), self.unlock)):
            b = QPushButton(text); b.clicked.connect(fn); row.addWidget(b)
        lay.addLayout(row)
        self.refresh()

    def refresh(self):
        rows = self.ctx.users.list()
        names = {p["id"]: p["full_name"] for p in self.ctx.persons.list()}
        fill_table(self.table, [[r["username"], T(*ROLE_NAMES[r["role"]]), names.get(r["person_id"], ""), "✔" if r["is_active"] else "✖",
                                 fmt_local(r["locked_until"]), fmt_local(r["created_at"], "%Y-%m-%d")] for r in rows], [r["id"] for r in rows])

    def _form(self, user=None):
        d = QDialog(self)
        f = QFormLayout(d)
        un = QLineEdit(user["username"] if user else "")
        un.setEnabled(user is None)
        pw = QLineEdit(); pw.setEchoMode(QLineEdit.Password)
        role = QComboBox()
        for r in ROLES:
            role.addItem(T(*ROLE_NAMES[r]), r)
        person = QComboBox()
        person.addItem("-", None)
        for p in self.ctx.persons.list():
            person.addItem(f"{p['full_name']} ({p['code']})", p["id"])
        if user:
            role.setCurrentIndex(role.findData(user["role"]))
            person.setCurrentIndex(max(0, person.findData(user["person_id"])))
        f.addRow(T("اسم المستخدم", "Username"), un)
        if not user:
            f.addRow(T("كلمة المرور", "Password"), pw)
        f.addRow(T("الدور", "Role"), role)
        f.addRow(T("الشخص (لدور الشخص المسجل)", "Person (for 'person' role)"), person)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel); bb.accepted.connect(d.accept); bb.rejected.connect(d.reject)
        f.addRow(bb)
        if not d.exec():
            return
        try:
            if user:
                self.ctx.users.update(user["id"], self.mw.user.id, role=role.currentData(), person_id=person.currentData())
            else:
                self.ctx.users.create(un.text(), pw.text(), role.currentData(), self.mw.user.id, person.currentData())
        except AuthError as e:
            error(self, err_text(e))
        self.refresh()

    def _sel(self):
        uid = selected_id(self.table)
        return self.ctx.db.one("SELECT * FROM users WHERE id=?", (uid,)) if uid else None

    def add(self):
        self._form()

    def edit(self):
        u = self._sel()
        if u:
            self._form(u)

    def toggle(self):
        u = self._sel()
        if u:
            try:
                self.ctx.users.update(u["id"], self.mw.user.id, is_active=not u["is_active"])
            except AuthError as e:
                error(self, err_text(e))
            self.refresh()

    def reset(self):
        u = self._sel()
        if u:
            p = ask_text(self, T("كلمة مرور جديدة", "New password"), T("كلمة المرور (10 أحرف على الأقل)", "Password (min 10)"), True)
            if p:
                try:
                    self.ctx.users.set_password(u["id"], p, self.mw.user.id)
                    info(self, T("تم التغيير", "Changed"))
                except AuthError as e:
                    error(self, err_text(e))

    def unlock(self):
        u = self._sel()
        if u:
            self.ctx.users.unlock(u["id"], self.mw.user.id)
            self.refresh()


class LicensePage(QWidget):
    def __init__(self, mw):
        super().__init__()
        self.mw, self.ctx = mw, mw.ctx
        lay = QVBoxLayout(self)
        t = QLabel(T("الترخيص والتفعيل", "License & activation")); t.setObjectName("title")
        lay.addWidget(t)
        self.state = QLabel(); self.state.setWordWrap(True)
        lay.addWidget(self.state)
        hw = QHBoxLayout()
        self.hwid = QLineEdit(self.ctx.license.hwid); self.hwid.setReadOnly(True)
        cp = QPushButton(T("نسخ", "Copy")); cp.clicked.connect(lambda: QApplication.clipboard().setText(self.ctx.license.hwid))
        hw.addWidget(QLabel(T("معرّف الجهاز (أرسله للمطوّر):", "Hardware ID (send to developer):"))); hw.addWidget(self.hwid); hw.addWidget(cp)
        lay.addLayout(hw)
        b = QPushButton(T("تحميل ملف ترخيص (.lic)", "Load license file (.lic)")); b.clicked.connect(self.load)
        b.setVisible(mw.user.can("license"))
        lay.addWidget(b)
        lay.addWidget(QLabel(T(f"للحصول على ترخيص تجريبي أو دائم تواصل مع المطوّر: {DEVELOPER_AR}\n{YOUTUBE_URL}",
                               f"For a trial or full license contact the developer: {DEVELOPER_EN}\n{YOUTUBE_URL}")))
        lay.addStretch()
        self.refresh()

    def refresh(self):
        st = self.ctx.license.status()
        names = {"valid": ("مفعّل", "Active"), "expired": ("منتهي — وضع القراءة فقط", "Expired — read-only mode"),
                 "none": ("لا يوجد ترخيص — وضع القراءة فقط", "No license — read-only mode"),
                 "invalid": ("ملف ترخيص غير صالح", "Invalid license file"), "hwid_mismatch": ("الترخيص لجهاز آخر", "License for another PC"),
                 "not_yet_valid": ("لم يبدأ بعد", "Not yet valid")}
        lines = [T("الحالة: ", "State: ") + T(*names.get(st.state, (st.state, st.state)))]
        if st.type:
            lines.append(T("النوع: ", "Type: ") + {"trial": T("تجريبي", "Trial"), "annual": T("سنوي", "Annual"), "full": T("دائم", "Perpetual")}.get(st.type, st.type))
        if st.customer:
            lines.append(T("العميل: ", "Customer: ") + st.customer)
        if st.end:
            lines.append(T("ينتهي: ", "Ends: ") + st.end.astimezone().strftime("%Y-%m-%d %H:%M") + T(f" (متبقٍ {st.days_left} يوم)", f" ({st.days_left} days left)"))
        lim = st.limits or {}
        if lim.get("max_persons"):
            lines.append(T(f"الحد الأقصى للأشخاص: {lim['max_persons']}", f"Max persons: {lim['max_persons']}"))
        if lim.get("max_records"):
            lines.append(T(f"الحد الأقصى لعمليات الحضور: {lim['max_records']}", f"Max attendance records: {lim['max_records']}"))
        if st.clock_rollback:
            lines.append(T("⚠ تم اكتشاف إرجاع ساعة الجهاز", "⚠ System clock rollback detected"))
        self.state.setText("\n".join(lines))

    def load(self):
        fn, _ = QFileDialog.getOpenFileName(self, T("ملف الترخيص", "License file"), "", "License (*.lic *.json)")
        if not fn:
            return
        try:
            self.ctx.license.install(Path(fn).read_text(encoding="utf-8"), self.mw.user.id)
            info(self, T("تم التفعيل دون فقدان أي بيانات", "Activated; no data was lost"))
        except (ValueError, json.JSONDecodeError) as e:
            error(self, err_text(e))
        self.refresh()
        self.mw.update_bars()


class AuditPage(QWidget):
    def __init__(self, mw):
        super().__init__()
        self.mw, self.ctx = mw, mw.ctx
        lay = QVBoxLayout(self)
        row = QHBoxLayout()
        b = QPushButton(T("التحقق من سلامة السجل", "Verify chain integrity")); b.clicked.connect(self.verify)
        row.addWidget(b); row.addStretch()
        lay.addLayout(row)
        self.table = make_table([T("الوقت", "Time"), T("المستخدم", "User"), T("العملية", "Action"), T("التفاصيل", "Details")])
        lay.addWidget(self.table, 1)
        self.refresh()

    def refresh(self):
        users = {u["id"]: u["username"] for u in self.ctx.users.list()}
        rows = self.ctx.db.q("SELECT * FROM audit_log ORDER BY id DESC LIMIT 3000")
        fill_table(self.table, [[fmt_local(r["timestamp"], "%Y-%m-%d %H:%M:%S"), users.get(r["user_id"], T("النظام", "system")),
                                 r["action"], r["details"]] for r in rows])

    def verify(self):
        ok, bad = self.ctx.audit.verify()
        (info if ok else error)(self, T("السجل سليم ولم يُعدَّل", "Audit log intact") if ok else
                                T(f"تم اكتشاف تعديل في السجل عند القيد رقم {bad}", f"Tampering detected at entry {bad}"))


class AboutPage(QWidget):
    def __init__(self, mw):
        super().__init__()
        lay = QVBoxLayout(self)
        t = QLabel(T(APP_TITLE_AR, APP_TITLE_EN)); t.setObjectName("title")
        lay.addWidget(t)
        lay.addWidget(QLabel(T("الإصدار: ", "Version: ") + APP_VERSION))
        lay.addWidget(QLabel(T("المطوّر: ", "Developer: ") + T(DEVELOPER_AR, DEVELOPER_EN)))
        yt = QPushButton(T("قناة اليوتيوب", "YouTube channel") + f"  {YOUTUBE_URL}")
        yt.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(YOUTUBE_URL)))
        lay.addWidget(yt)
        lic = QTextEdit(); lic.setReadOnly(True)
        p = resource_dir() / "THIRD_PARTY_LICENSES.md"
        lic.setPlainText(p.read_text(encoding="utf-8") if p.exists() else "")
        lay.addWidget(QLabel(T("تراخيص المكونات مفتوحة المصدر:", "Third-party licenses:")))
        lay.addWidget(lic, 1)
        lay.addWidget(QLabel(T("جميع الحقوق محفوظة للمطوّر.", "All rights reserved.")))
