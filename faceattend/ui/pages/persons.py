"""Persons management + enrollment dialog (FR-01..08, law 151 consent)."""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget)

from ...config import CONSENT_VERSION
from ...core.biometrics import FaceEngine, QUALITY_MSG
from ...core.enroll import EnrollProcessor
from ...core.persons import PersonError
from ...i18n import T, language
from ..camera import CameraWorker
from ..messages import BYPASS_MSG, err_text
from ..widgets import ask_text, confirm, error, fill_table, info, make_table, paint_overlays, selected_id

STATUS = {"active": ("مفعّل", "Active"), "disabled": ("معطّل", "Disabled"), "pending_approval": ("بانتظار الاعتماد", "Pending approval"),
          "pending_capture": ("بانتظار التقاط الوجه", "Awaiting capture"), "departed": ("غادر المؤسسة", "Departed")}
METHOD = {"camera": ("كاميرا", "Camera"), "uploaded": ("صورة مرفوعة", "Uploaded photo"), "none": ("يدوي (بدون بصمة)", "Manual (no biometrics)")}

CONSENT_TEXT = ("أوافق على التقاط صورة وجهي واستخراج بصمة رقمية منها وتخزينها مشفّرة لاستخدامها في تسجيل الحضور فقط، "
                "ولي حق طلب حذفها نهائيًا في أي وقت (قانون حماية البيانات الشخصية 151 لسنة 2020).",
                "I consent to capturing my face and storing an encrypted template used only for attendance; "
                "I may request permanent deletion at any time (Egyptian PDPL 151/2020).")


class EnrollDialog(QDialog):
    def __init__(self, mw, pid=None, capture_only=False):
        super().__init__(mw)
        self.mw, self.ctx, self.pid = mw, mw.ctx, pid
        self.worker = None
        self.proc = None
        self.uploaded = None   # (vec, quality, img)
        self.setWindowTitle(T("تسجيل شخص", "Enroll person"))
        self.resize(1050, 600)
        lay = QHBoxLayout(self)
        left = QVBoxLayout()
        form = QFormLayout()
        self.name, self.code, self.phone, self.email, self.guardian = (QLineEdit() for _ in range(5))
        self.group = QComboBox()
        self.group.setEditable(True)
        self.group.addItem("")
        for g in self.ctx.persons.groups():
            self.group.addItem(g["name"])
        self.minor = QCheckBox(T("قاصر (أقل من 18 سنة)", "Minor (under 18)"))
        self.consent = QCheckBox(T("تم الحصول على الموافقة (نسخة نموذج ", "Consent obtained (form v") + CONSENT_VERSION + ")")
        self.optout = QCheckBox(T("رفض البصمة: تسجيل يدوي فقط بواسطة المشرف", "Declined biometrics: manual attendance only"))
        form.addRow(T("الاسم الكامل *", "Full name *"), self.name)
        form.addRow(T("الرقم التعريفي *", "ID number *"), self.code)
        form.addRow(T("المجموعة", "Group"), self.group)
        form.addRow(T("الهاتف", "Phone"), self.phone)
        form.addRow(T("البريد", "Email"), self.email)
        form.addRow("", self.minor)
        form.addRow(T("اسم ولي الأمر", "Guardian name"), self.guardian)
        left.addLayout(form)
        ct = QLabel(T(*CONSENT_TEXT))
        ct.setWordWrap(True)
        ct.setStyleSheet("color:#555; font-size:9pt;")
        left.addWidget(ct)
        left.addWidget(self.consent)
        left.addWidget(self.optout)
        left.addStretch()
        lay.addLayout(left, 2)
        right = QVBoxLayout()
        self.video = QLabel(T("اضغط «بدء الالتقاط»", "Press 'Start capture'"))
        self.video.setAlignment(Qt.AlignCenter)
        self.video.setMinimumSize(560, 380)
        self.video.setStyleSheet("background:#111; color:#bbb; border-radius:8px;")
        self.prompt = QLabel("")
        self.prompt.setObjectName("infobanner")
        self.prompt.setAlignment(Qt.AlignCenter)
        self.prompt.setWordWrap(True)
        right.addWidget(self.video, 1)
        right.addWidget(self.prompt)
        row = QHBoxLayout()
        self.cap_btn = QPushButton(T("بدء الالتقاط", "Start capture"))
        self.cap_btn.clicked.connect(self.start_capture)
        self.up_btn = QPushButton(T("رفع صورة (يحتاج اعتماد)", "Upload photo (needs approval)"))
        self.up_btn.setProperty("secondary", True)
        self.up_btn.clicked.connect(self.upload)
        self.up_btn.setVisible(mw.user.can("upload_photo"))
        row.addWidget(self.cap_btn)
        row.addWidget(self.up_btn)
        right.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.save)
        bb.rejected.connect(self.reject)
        right.addWidget(bb)
        lay.addLayout(right, 3)
        if pid:
            p = self.ctx.persons.get(pid)
            self.name.setText(p["full_name"]); self.code.setText(p["code"]); self.group.setCurrentText(p["group_name"] or "")
            self.phone.setText(p["phone"]); self.email.setText(p["email"]); self.minor.setChecked(bool(p["is_minor"]))
            self.guardian.setText(p["guardian_name"] or ""); self.consent.setChecked(bool(p["consent_at"]))
            self.optout.setChecked(bool(p["biometric_opt_out"]))
        if capture_only:
            for w in (self.name, self.code, self.group, self.phone, self.email):
                w.setEnabled(False)

    def data(self):
        return {"full_name": self.name.text(), "code": self.code.text(), "group": self.group.currentText(),
                "phone": self.phone.text(), "email": self.email.text(), "is_minor": self.minor.isChecked(),
                "guardian_name": self.guardian.text(), "consent": self.consent.isChecked(), "opt_out": self.optout.isChecked()}

    def _ensure_models(self) -> bool:
        if self.ctx.engine is not None:
            return True
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.ctx.load_models()
            return True
        except Exception as e:
            error(self, T(f"تعذر تحميل نماذج التعرف على الوجه:\n{e}", f"Failed to load face models:\n{e}"))
            return False
        finally:
            QApplication.restoreOverrideCursor()

    def start_capture(self):
        if not self.consent.isChecked():
            error(self, err_text("consent_required"))
            return
        if getattr(self.mw, "kiosk", None) and self.mw.kiosk.worker:
            self.mw.kiosk.stop()
        if self.worker:
            self.worker.stop()
            self.worker = None
        if not self._ensure_models():
            return
        self.proc = EnrollProcessor(self.ctx.engine, self.ctx.pad, self.ctx.settings, self.ctx.settings.i("enroll_images"),
                                    lang_en=language() == "en")
        self.worker = CameraWorker(self.ctx.settings, self.proc.process, self)
        self.worker.frame_ready.connect(self.on_frame)
        self.worker.decisions.connect(self.on_decisions)
        self.worker.failed.connect(lambda r, n: (self.ctx.security.record(None, "PA-06", "high", details={"camera": n, "reason": r}, save_snapshot=False)
                                                  if r in ("virtual_camera", "not_in_allow_list") else None,
                                                  error(self, T(f"تعذر تشغيل الكاميرا ({r})", f"Camera failed ({r})"))))
        self.worker.start()
        self.cap_btn.setText(T("إعادة الالتقاط", "Restart capture"))

    def on_frame(self, img, overlays, prompt):
        if img.isNull():
            self.video.setText(T("انقطعت الكاميرا... جارِ إعادة الاتصال", "Camera lost... reconnecting"))
            return
        img = paint_overlays(img, overlays, mirror=not self.ctx.settings.get("camera_url"))
        self.video.setPixmap(QPixmap.fromImage(img).scaled(self.video.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        if prompt:
            self.prompt.setText(prompt)

    def on_decisions(self, decs):
        for d in decs:
            if d.kind == "spoof":
                self.ctx.security.record(None, d.attack_type, d.severity, d.liveness, None, d.evidence, {"reason": d.reason})
                self.prompt.setText(T(*BYPASS_MSG))
                if self.worker:
                    self.worker.stop()
                    self.worker = None
                self.mw.notify_security()
            elif d.kind == "enrolled":
                if self.worker:
                    self.worker.stop()
                    self.worker = None
                self.prompt.setText(T("اكتمل الالتقاط. اضغط حفظ.", "Capture complete. Press Save."))

    def upload(self):
        fn, _ = QFileDialog.getOpenFileName(self, T("اختر صورة", "Choose photo"), "", "Images (*.jpg *.jpeg *.png *.bmp)")
        if not fn:
            return
        img = cv2.imdecode(np.fromfile(fn, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            return
        if not self._ensure_models():
            return
        faces = self.ctx.engine.detect(img)
        if len(faces) != 1:
            error(self, T(*QUALITY_MSG["multiple_faces" if faces else "no_face"]))
            return
        q = FaceEngine.quality(img, faces[0], 1, self.ctx.settings)
        if not q.ok:
            error(self, "\n".join(T(*QUALITY_MSG[r]) for r in q.reasons))
            return
        self.uploaded = (self.ctx.engine.embed(img, faces[0]), q.score, img)
        self.prompt.setText(T("تم قبول الصورة المرفوعة؛ سيحتاج الشخص اعتماد المشرف.", "Photo accepted; approval required."))

    def save(self):
        ctx, uid = self.ctx, self.mw.user.id
        d = self.data()
        if not self.pid and not ctx.license.check_limit("persons"):
            error(self, T("تم بلوغ الحد الأقصى للأشخاص في الترخيص الحالي", "License person limit reached"))
            return
        vecs, quals, img, method = None, None, None, None
        if self.proc and self.proc.finished:
            vecs, quals, img, method = self.proc.vecs, self.proc.quals, self.proc.best_img, "camera"
        elif self.uploaded:
            vecs, quals, img, method = [self.uploaded[0]], [self.uploaded[1]], self.uploaded[2], "uploaded"
        if not d["opt_out"] and vecs is None and not self.pid:
            error(self, T("التقط صور الوجه أولًا أو اختر التسجيل اليدوي", "Capture the face first or choose manual"))
            return
        if vecs:
            dup, score = ctx.persons.check_duplicate(vecs, exclude=self.pid)
            if dup:
                other = ctx.persons.get(dup)
                msg = T(f"هذا الوجه يطابق شخصًا مسجلًا: {other['full_name']} ({other['code']}) بنسبة {score:.2f}",
                        f"This face matches an enrolled person: {other['full_name']} ({other['code']}) score {score:.2f}")
                if not self.mw.user.can("settings") or not confirm(self, msg + T("\nهل تريد المتابعة رغم ذلك؟", "\nContinue anyway?")):
                    error(self, msg)
                    return
                ctx.audit.log(uid, "duplicate_override", person=self.pid, other=dup)
        try:
            pid = ctx.persons.save(uid, d, self.pid)
        except PersonError as e:
            error(self, err_text(e))
            return
        if vecs:
            ctx.persons.set_templates(uid, pid, vecs, quals, method, img)
        self.accept()

    def done(self, r):
        if self.worker:
            self.worker.stop()
            self.worker = None
        super().done(r)


class PersonsPage(QWidget):
    def __init__(self, mw):
        super().__init__()
        self.mw, self.ctx = mw, mw.ctx
        u = mw.user
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText(T("بحث بالاسم أو الرقم", "Search name or ID"))
        self.search.textChanged.connect(self.refresh)
        self.gf = QComboBox()
        self.gf.currentIndexChanged.connect(self.refresh)
        self.sf = QComboBox()
        self.sf.addItem(T("كل الحالات", "All statuses"), None)
        for k, v in STATUS.items():
            self.sf.addItem(T(*v), k)
        self.sf.currentIndexChanged.connect(self.refresh)
        top.addWidget(self.search, 2); top.addWidget(self.gf, 1); top.addWidget(self.sf, 1)
        lay.addLayout(top)
        self.table = make_table([T("الاسم", "Name"), T("الرقم", "ID"), T("المجموعة", "Group"), T("الحالة", "Status"),
                                 T("طريقة التسجيل", "Method"), T("عدد البصمات", "Templates"), T("الموافقة", "Consent")])
        lay.addWidget(self.table, 1)
        btns = QHBoxLayout()

        def add(text, fn, perm, danger=False):
            b = QPushButton(text)
            b.clicked.connect(fn)
            if danger:
                b.setProperty("danger", True)
            b.setVisible(u.can(perm))
            btns.addWidget(b)
        add(T("إضافة شخص", "Add person"), self.add, "enroll")
        add(T("تعديل", "Edit"), self.edit, "enroll")
        add(T("إعادة التقاط الصور", "Recapture"), self.recapture, "enroll")
        add(T("اعتماد", "Approve"), self.approve, "approve")
        add(T("تفعيل/تعطيل", "Enable/Disable"), self.toggle, "persons")
        add(T("غادر المؤسسة", "Mark departed"), self.depart, "persons")
        add(T("استيراد Excel/CSV", "Import Excel/CSV"), self.import_, "enroll")
        add(T("المجموعات", "Groups"), self.groups, "persons")
        add(T("حذف نهائي", "Erase permanently"), self.erase, "erase", danger=True)
        lay.addLayout(btns)
        self.refresh_groups()
        self.refresh()

    def refresh_groups(self):
        self.gf.blockSignals(True)
        self.gf.clear()
        self.gf.addItem(T("كل المجموعات", "All groups"), None)
        for g in self.ctx.persons.groups():
            self.gf.addItem(g["name"], g["id"])
        self.gf.blockSignals(False)

    def refresh(self):
        rows = self.ctx.persons.list(self.search.text(), self.gf.currentData(), self.sf.currentData())
        fill_table(self.table, [[r["full_name"], r["code"], r["group_name"] or "", T(*STATUS.get(r["status"], (r["status"],) * 2)),
                                 T(*METHOD.get(r["enrollment_method"], ("",) * 2)), r["n_templates"],
                                 (r["consent_version"] or "") + (T(" (ولي أمر)", " (guardian)") if r["is_minor"] else "")]
                                for r in rows], [r["id"] for r in rows])

    def _sel(self):
        pid = selected_id(self.table)
        if pid is None:
            error(self, T("اختر شخصًا من الجدول", "Select a person"))
        return pid

    def add(self):
        if EnrollDialog(self.mw).exec():
            self.refresh_groups(); self.refresh()

    def edit(self):
        pid = self._sel()
        if pid and EnrollDialog(self.mw, pid).exec():
            self.refresh()

    def recapture(self):
        pid = self._sel()
        if pid and EnrollDialog(self.mw, pid, capture_only=True).exec():
            self.refresh()

    def approve(self):
        pid = self._sel()
        if pid:
            p = self.ctx.persons.get(pid)
            if p["status"] != "pending_approval":
                info(self, T("هذا الشخص لا يحتاج اعتمادًا", "No approval needed"))
                return
            if confirm(self, T("تأكد من مطابقة الصورة المرفوعة لهوية الشخص قبل الاعتماد. اعتماد؟",
                               "Verify the uploaded photo matches the person's identity. Approve?")):
                self.ctx.persons.approve(self.mw.user.id, pid)
                self.refresh()

    def toggle(self):
        pid = self._sel()
        if pid:
            p = self.ctx.persons.get(pid)
            self.ctx.persons.set_status(self.mw.user.id, pid, "disabled" if p["status"] == "active" else "active")
            self.refresh()

    def depart(self):
        pid = self._sel()
        if pid and confirm(self, T("تعليم الشخص كمغادر؟ ستُحذف بياناته تلقائيًا بعد مدة الاحتفاظ.", "Mark as departed? Data will be purged after retention.")):
            self.ctx.persons.set_status(self.mw.user.id, pid, "departed")
            self.refresh()

    def erase(self):
        pid = self._sel()
        if not pid:
            return
        reason = ask_text(self, T("حذف نهائي", "Erase"), T("سبب الحذف (مثل: طلب الشخص)", "Reason (e.g. data subject request)"))
        if reason and confirm(self, T("سيتم حذف كل بيانات الشخص وصوره وسجلات حضوره نهائيًا. متابعة؟",
                                      "All data, photos and attendance of this person will be permanently deleted. Continue?")):
            self.ctx.persons.erase(self.mw.user.id, pid, reason)
            self.refresh()

    def import_(self):
        fn, _ = QFileDialog.getOpenFileName(self, T("ملف الأشخاص", "Persons file"), "", "Excel/CSV (*.xlsx *.csv)")
        if not fn:
            return
        d = QFileDialog.getExistingDirectory(self, T("مجلد الصور (اختياري) - الاسم = الرقم التعريفي", "Photos folder (optional, file name = ID)"))
        if self.ctx.engine is None:
            self.ctx.load_models()
        res = self.ctx.persons.import_file(self.mw.user.id, Path(fn), Path(d) if d else None, self.ctx.engine)
        info(self, T(f"أضيف: {res['added']}، حُدّث: {res['updated']}، صور: {res['photos']} (بانتظار الاعتماد)\nأخطاء: {len(res['errors'])}\n",
                     f"Added {res['added']}, updated {res['updated']}, photos {res['photos']} (pending approval)\nErrors: {len(res['errors'])}\n")
             + "\n".join(res["errors"][:20]))
        self.refresh_groups(); self.refresh()

    def groups(self):
        GroupsDialog(self.mw).exec()
        self.refresh_groups(); self.refresh()


class GroupsDialog(QDialog):
    def __init__(self, mw):
        super().__init__(mw)
        self.mw, self.ctx = mw, mw.ctx
        self.setWindowTitle(T("المجموعات", "Groups"))
        self.resize(560, 420)
        lay = QVBoxLayout(self)
        self.table = make_table([T("الاسم", "Name"), T("النوع", "Type"), T("الوصف", "Description")])
        lay.addWidget(self.table)
        row = QHBoxLayout()
        for text, fn in ((T("إضافة", "Add"), self.add), (T("تعديل", "Edit"), self.edit), (T("حذف", "Delete"), self.delete)):
            b = QPushButton(text); b.clicked.connect(fn); row.addWidget(b)
        lay.addLayout(row)
        self.refresh()

    def refresh(self):
        rows = self.ctx.persons.groups()
        fill_table(self.table, [[r["name"], r["type"], r["description"]] for r in rows], [r["id"] for r in rows])

    def _dlg(self, r=None):
        d = QDialog(self)
        f = QFormLayout(d)
        n, t, ds = QLineEdit(r["name"] if r else ""), QComboBox(), QLineEdit(r["description"] if r else "")
        for k, v in (("department", T("قسم", "Department")), ("class", T("فصل/فرقة", "Class/Year")), ("shift", T("وردية", "Shift"))):
            t.addItem(v, k)
        if r:
            t.setCurrentIndex(max(0, t.findData(r["type"])))
        f.addRow(T("الاسم", "Name"), n); f.addRow(T("النوع", "Type"), t); f.addRow(T("الوصف", "Description"), ds)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(d.accept); bb.rejected.connect(d.reject); f.addRow(bb)
        if d.exec() and n.text().strip():
            self.ctx.persons.save_group(r["id"] if r else None, n.text().strip(), t.currentData(), ds.text(), self.mw.user.id)
            self.refresh()

    def add(self):
        self._dlg()

    def edit(self):
        gid = selected_id(self.table)
        if gid:
            self._dlg(self.ctx.db.one("SELECT * FROM groups WHERE id=?", (gid,)))

    def delete(self):
        gid = selected_id(self.table)
        if gid and confirm(self, T("حذف المجموعة؟ (لن يُحذف الأشخاص)", "Delete group? (persons are kept)")):
            self.ctx.persons.delete_group(gid, self.mw.user.id)
            self.refresh()
