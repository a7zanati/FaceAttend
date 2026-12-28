from __future__ import annotations

from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QVBoxLayout)

from ..config import APP_TITLE_AR, APP_TITLE_EN, DEVELOPER_AR, DEVELOPER_EN
from ..core.auth import AuthError
from ..i18n import T
from .messages import err_text
from .widgets import error


class LoginDialog(QDialog):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.user = None
        self.setWindowTitle(T(APP_TITLE_AR, APP_TITLE_EN))
        self.setMinimumWidth(380)
        lay = QVBoxLayout(self)
        t = QLabel(T(APP_TITLE_AR, APP_TITLE_EN))
        t.setObjectName("title")
        lay.addWidget(t)
        form = QFormLayout()
        self.u = QLineEdit()
        self.p = QLineEdit()
        self.p.setEchoMode(QLineEdit.Password)
        form.addRow(T("اسم المستخدم", "Username"), self.u)
        form.addRow(T("كلمة المرور", "Password"), self.p)
        lay.addLayout(form)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText(T("دخول", "Login"))
        bb.accepted.connect(self.try_login)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        lay.addWidget(QLabel(T(f"تطوير: {DEVELOPER_AR}", f"Developed by {DEVELOPER_EN}")))

    def try_login(self):
        try:
            self.user = self.ctx.users.authenticate(self.u.text(), self.p.text())
            self.accept()
        except AuthError as e:
            self.p.clear()
            error(self, err_text(e))


class FirstRunDialog(QDialog):
    """No default password: the first administrator and the backup recovery password are set here."""

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle(T("الإعداد الأول", "First-run setup"))
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(T("أنشئ حساب مدير النظام وكلمة مرور استعادة النسخ الاحتياطية.\n"
                               "احتفظ بكلمة مرور الاستعادة في مكان آمن: بدونها لا يمكن استعادة النسخ على جهاز آخر.",
                               "Create the administrator account and the backup recovery password.\n"
                               "Keep the recovery password safe: backups cannot be restored on another PC without it.")))
        form = QFormLayout()
        self.org = QLineEdit()
        self.u = QLineEdit("admin")
        self.p1, self.p2, self.b1, self.b2 = QLineEdit(), QLineEdit(), QLineEdit(), QLineEdit()
        for w in (self.p1, self.p2, self.b1, self.b2):
            w.setEchoMode(QLineEdit.Password)
        form.addRow(T("اسم المؤسسة", "Organization"), self.org)
        form.addRow(T("اسم مستخدم المدير", "Admin username"), self.u)
        form.addRow(T("كلمة المرور (10 أحرف على الأقل)", "Password (min 10)"), self.p1)
        form.addRow(T("تأكيد كلمة المرور", "Confirm password"), self.p2)
        form.addRow(T("كلمة مرور الاستعادة", "Recovery password"), self.b1)
        form.addRow(T("تأكيد كلمة مرور الاستعادة", "Confirm recovery password"), self.b2)
        lay.addLayout(form)
        self.en = QCheckBox("English interface")
        lay.addWidget(self.en)
        bb = QDialogButtonBox(QDialogButtonBox.Ok)
        bb.accepted.connect(self.save)
        lay.addWidget(bb)

    def save(self):
        if self.p1.text() != self.p2.text() or self.b1.text() != self.b2.text():
            error(self, T("كلمتا المرور غير متطابقتين", "Passwords do not match"))
            return
        if len(self.b1.text()) < 10:
            error(self, T("كلمة مرور الاستعادة يجب ألا تقل عن 10 أحرف", "Recovery password must be at least 10 characters"))
            return
        try:
            self.ctx.users.create(self.u.text(), self.p1.text(), "admin", None)
        except AuthError as e:
            error(self, err_text(e))
            return
        self.ctx.keys.set_backup_password(self.b1.text())
        self.ctx.settings.set("org_name", self.org.text().strip())
        if self.en.isChecked():
            self.ctx.settings.set("language", "en")
        self.ctx.audit.log(None, "first_run_setup")
        self.accept()
