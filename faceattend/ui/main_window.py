"""Main window: permission-filtered navigation + persistent warning bars."""
from __future__ import annotations

import logging

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMainWindow, QPushButton,
                               QStackedWidget, QVBoxLayout, QWidget)

from ..config import APP_TITLE_AR, APP_TITLE_EN, APP_VERSION
from ..i18n import T
from . import style
from .pages.admin import AboutPage, AuditPage, DashboardPage, LicensePage, SecurityPage, UsersPage
from .pages.kiosk import KioskPage
from .pages.persons import PersonsPage
from .pages.reports import ReportsPage
from .pages.sessions import SessionsPage
from .pages.settings import SettingsPage

log = logging.getLogger(__name__)


class MainWindow(QMainWindow):
    def __init__(self, ctx, user):
        super().__init__()
        self.ctx, self.user = ctx, user
        self.setWindowTitle(f"{T(APP_TITLE_AR, APP_TITLE_EN)}  v{APP_VERSION}  —  {user.username}")
        self.resize(1360, 820)
        central = QWidget(); self.setCentralWidget(central)
        root = QVBoxLayout(central); root.setContentsMargins(0, 0, 0, 0); root.setSpacing(0)
        self.danger = QLabel(); self.danger.setObjectName("dangerbar"); self.danger.setWordWrap(True)
        self.warn = QLabel(); self.warn.setObjectName("warnbar"); self.warn.setWordWrap(True)
        root.addWidget(self.danger); root.addWidget(self.warn)
        body = QHBoxLayout(); root.addLayout(body, 1)
        side = QVBoxLayout()
        self.nav = QListWidget(); self.nav.setObjectName("nav"); self.nav.setFixedWidth(230)
        side.addWidget(self.nav, 1)
        lo = QPushButton(T("تسجيل الخروج", "Log out")); lo.clicked.connect(self.logout)
        side.addWidget(lo)
        body.addLayout(side)
        self.stack = QStackedWidget(); body.addWidget(self.stack, 1)
        self.pages = []
        u = user
        spec = [
            ("dashboard", T("لوحة المعلومات", "Dashboard"), lambda: DashboardPage(self)),
            ("kiosk", T("تسجيل الحضور", "Attendance kiosk"), lambda: KioskPage(self)),
            ("persons", T("الأشخاص", "Persons"), lambda: PersonsPage(self)),
            ("sessions", T("الجلسات والجداول", "Sessions & schedules"), lambda: SessionsPage(self)),
            ("reports", T("التقارير", "Reports"), lambda: ReportsPage(self)),
            ("self_view", T("حضوري", "My attendance"), lambda: ReportsPage(self, self_only=True)),
            ("security_view", T("الأحداث الأمنية", "Security events"), lambda: SecurityPage(self)),
            ("users", T("المستخدمون", "Users"), lambda: UsersPage(self)),
            ("settings", T("الإعدادات", "Settings"), lambda: SettingsPage(self)),
            ("audit", T("سجل التدقيق", "Audit log"), lambda: AuditPage(self)),
            ("license", T("الترخيص", "License"), lambda: LicensePage(self)),
            (None, T("حول البرنامج", "About"), lambda: AboutPage(self)),
        ]
        self._factories = []
        for perm, title, factory in spec:
            if perm is None or u.can(perm) or (perm == "license"):
                self.nav.addItem(QListWidgetItem(title))
                self._factories.append(factory)
                self.pages.append(None)
                self.stack.addWidget(QWidget())
        self.nav.currentRowChanged.connect(self.open_page)
        self.nav.setCurrentRow(0)
        self.kiosk = None
        # timers
        self.t_fast = QTimer(self); self.t_fast.timeout.connect(self.tick_fast); self.t_fast.start(60_000)
        self.t_slow = QTimer(self); self.t_slow.timeout.connect(self.tick_slow); self.t_slow.start(15 * 60_000)
        self.apply_theme()
        self.update_bars()

    def open_page(self, row):
        if row < 0:
            return
        if self.pages[row] is None:
            try:
                w = self._factories[row]()
            except Exception as e:  # never crash the whole app because of one page
                log.exception("page failed")
                w = QLabel(T("تعذر فتح الصفحة: ", "Could not open page: ") + str(e))
            self.pages[row] = w
            old = self.stack.widget(row)
            self.stack.removeWidget(old); old.deleteLater()
            self.stack.insertWidget(row, w)
            if isinstance(w, KioskPage):
                self.kiosk = w
        elif hasattr(self.pages[row], "refresh"):
            try:
                self.pages[row].refresh()
            except Exception:
                log.exception("refresh failed")
        self.stack.setCurrentIndex(row)

    def apply_theme(self):
        style.apply(QApplication.instance(), self.ctx.settings.get("theme"))

    def update_bars(self):
        d = []
        if not self.ctx.settings.b("pad_enabled"):
            d.append(T("⚠ كشف الحيوية (مكافحة الانتحال) معطل — يمكن تسجيل الحضور بصورة أو فيديو.",
                       "⚠ Liveness detection is DISABLED — photos/videos could be accepted."))
        if not self.ctx.integrity_ok:
            d.append(T("⚠ فشل التحقق من سلامة ملفات النماذج — التعرف موقوف. أعد تثبيت البرنامج.",
                       "⚠ Model integrity check failed — recognition disabled. Reinstall the program."))
        self.danger.setText("\n".join(d)); self.danger.setVisible(bool(d))
        st = self.ctx.license.status()
        w = []
        if not st.valid:
            w.append(T("البرنامج في وضع القراءة فقط (لا يوجد ترخيص ساري). يمكنك عرض وتصدير البيانات السابقة. فعّل الترخيص من صفحة الترخيص.",
                       "Read-only mode (no valid license). Existing data can be viewed. Activate from the License page."))
        elif st.days_left is not None and st.days_left <= 3:
            w.append(T(f"تنبيه: ينتهي الترخيص خلال {st.days_left} يوم.", f"License expires in {st.days_left} day(s)."))
        if st.clock_rollback:
            w.append(T("تم اكتشاف إرجاع ساعة الجهاز للخلف وتسجيله.", "System clock rollback was detected and logged."))
        self.warn.setText("\n".join(w)); self.warn.setVisible(bool(w))

    def notify_security(self):
        """Called by the kiosk when a security event is recorded."""
        for p in self.pages:
            if isinstance(p, (SecurityPage, DashboardPage)):
                try:
                    p.refresh()
                except Exception:
                    log.exception("refresh failed")

    def tick_fast(self):
        try:
            n = self.ctx.attendance.auto_close_due()
            if n:
                log.info("auto-closed sessions, %s absent", n)
            self.update_bars()
            if self.kiosk:
                self.kiosk.refresh()
        except Exception:
            log.exception("tick failed")

    def tick_slow(self):
        try:
            self.ctx.attendance.materialize()
            self.ctx.auto_backup_if_due()
            self.ctx.security.purge_snapshots()
        except Exception:
            log.exception("maintenance failed")

    def shutdown(self):
        self.t_fast.stop(); self.t_slow.stop()
        if self.kiosk:
            self.kiosk.shutdown()

    def logout(self):
        self.ctx.audit.log(self.user.id, "logout")
        self.shutdown()
        self.relogin = True
        self.close()

    def closeEvent(self, e):
        self.shutdown()
        try:
            self.ctx.auto_backup_if_due()
        except Exception:
            log.exception("backup on exit failed")
        super().closeEvent(e)
