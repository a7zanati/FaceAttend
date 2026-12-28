"""Settings page (section 10) incl. backup/restore with recovery password."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
                               QLabel, QLineEdit, QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget, QApplication)

from ...core import backup as backup_mod
from ...i18n import T
from ..camera import list_cameras
from ..widgets import ask_text, confirm, error, info


class SettingsPage(QWidget):
    def __init__(self, mw):
        super().__init__()
        self.mw, self.ctx = mw, mw.ctx
        outer = QVBoxLayout(self)
        sc = QScrollArea(); sc.setWidgetResizable(True)
        inner = QWidget(); lay = QVBoxLayout(inner)
        sc.setWidget(inner); outer.addWidget(sc, 1)
        self.w = {}
        s = self.ctx.settings

        def dspin(k, lo, hi, step=0.01, dec=2):
            x = QDoubleSpinBox(); x.setRange(lo, hi); x.setSingleStep(step); x.setDecimals(dec); x.setValue(s.f(k)); self.w[k] = x; return x

        def ispin(k, lo, hi):
            x = QSpinBox(); x.setRange(lo, hi); x.setValue(s.i(k)); self.w[k] = x; return x

        def check(k):
            x = QCheckBox(); x.setChecked(s.b(k)); self.w[k] = x; return x

        def text(k):
            x = QLineEdit(s.get(k)); self.w[k] = x; return x

        def group(title, rows):
            g = QGroupBox(title); f = QFormLayout(g)
            for lab, wid in rows:
                f.addRow(lab, wid)
            lay.addWidget(g)

        # Recognition
        group(T("التعرف (تعريف 1:N)", "Recognition (1:N identification)"), [
            (T("عتبة التشابه (أعلى = أكثر صرامة)", "Similarity threshold (higher = stricter)"), dspin("match_threshold", 0.30, 0.80)),
            (T("الهامش بين أفضل مرشحَين", "Top-1 / top-2 margin"), dspin("match_margin", 0.0, 0.30)),
            (T("عدد الإطارات لتأكيد القرار", "Frames to confirm decision"), ispin("confirm_frames", 1, 15)),
            (T("صور التسجيل لكل شخص", "Enrollment images per person"), ispin("enroll_images", 3, 5)),
            (T("منع التكرار (دقائق)", "Duplicate cooldown (min)"), ispin("cooldown_minutes", 0, 120)),
            (T("أقل مدة بقاء قبل الانصراف (دقائق)", "Minimum stay before check-out (min)"), ispin("min_stay_minutes", 0, 600)),
        ])
        # PAD
        self.pad_cb = check("pad_enabled")
        lvl = QComboBox(); lvl.addItem(T("عادي (تحدٍّ عند الشك)", "Normal (challenge when uncertain)"), "normal")
        lvl.addItem(T("عالٍ (تحدٍّ دائمًا)", "High (always challenge)"), "high")
        lvl.setCurrentIndex(max(0, lvl.findData(s.get("pad_level")))); self.w["pad_level"] = lvl
        group(T("مكافحة الانتحال", "Anti-spoofing"), [
            (T("تفعيل كشف الحيوية (يتطلب مديرًا لإيقافه)", "Liveness detection (admin required to disable)"), self.pad_cb),
            (T("مستوى الأمان", "Security level"), lvl),
            (T("حد الحيوية المؤكد", "Live-confirmed threshold"), dspin("pad_live_high", 0.5, 0.99)),
            (T("حد الاشتباه بالانتحال", "Spoof-suspected threshold"), dspin("pad_live_low", 0.05, 0.6)),
            (T("كشف الشاشات وأنماط موريه", "Screen / moiré detection"), check("pad_screen_check")),
            (T("الحد الأدنى لاختبار العمق 3D", "Minimum 3D parallax"), dspin("pad_parallax_min", 0.0, 0.2, 0.005, 3)),
            (T("مهلة التحدي (ثوانٍ)", "Challenge timeout (s)"), ispin("challenge_timeout", 3, 20)),
            (T("عكس اتجاه الالتفات", "Invert yaw direction"), check("invert_yaw")),
            (T("محاولات فاشلة قبل القفل", "Failed attempts before lock"), ispin("lockout_attempts", 1, 20)),
            (T("نافذة العد (دقائق)", "Counting window (min)"), ispin("lockout_window_minutes", 1, 120)),
            (T("مدة القفل (دقائق)", "Lock duration (min)"), ispin("lockout_duration_minutes", 1, 240)),
            (T("الكاميرات المعتمدة (مفصولة بـ ;)", "Approved cameras (separated by ;)"), text("approved_cameras")),
        ])
        # Camera
        cam = QComboBox()
        self.cam_cb = cam
        self.w["camera_index"] = cam
        self._populate_cameras()
        group(T("الكاميرا", "Camera"), [
            (T("الكاميرا", "Camera"), cam),
            (T("أو رابط RTSP لكاميرا IP", "or RTSP URL for IP camera"), text("camera_url")),
            (T("العرض", "Width"), ispin("camera_width", 320, 3840)),
            (T("الارتفاع", "Height"), ispin("camera_height", 240, 2160)),
            (T("الإطارات/ث", "FPS"), ispin("camera_fps", 5, 60)),
        ])
        # Sessions
        group(T("الجلسات", "Sessions"), [
            (T("إنشاء جلسة يومية تلقائيًا عند عدم وجود جدول", "Auto daily session when no schedule"), check("auto_daily_sessions")),
            (T("بداية يوم العمل (HH:MM)", "Workday start (HH:MM)"), text("workday_start")),
            (T("نهاية يوم العمل (HH:MM)", "Workday end (HH:MM)"), text("workday_end")),
            (T("فترة السماح الافتراضية", "Default grace (min)"), ispin("default_grace_minutes", 0, 240)),
            (T("تنبيه عند تجاوز نسبة غياب %", "Absence alert above %"), ispin("absence_alert_percent", 1, 100)),
        ])
        group(T("جودة صورة الوجه", "Face quality"), [
            (T("أقل حجم للوجه (بكسل)", "Min face size (px)"), ispin("quality_min_face_px", 40, 400)),
            (T("أقل حدة", "Min sharpness"), ispin("quality_min_sharpness", 0, 500)),
            (T("أقل إضاءة", "Min brightness"), ispin("quality_min_brightness", 0, 255)),
            (T("أعلى إضاءة", "Max brightness"), ispin("quality_max_brightness", 0, 255)),
        ])
        group(T("الخصوصية والاحتفاظ بالبيانات", "Privacy & retention"), [
            (T("حفظ لقطات الوجوه غير المعروفة (معطل افتراضيًا)", "Save unknown-face snapshots (off by default)"), check("save_unknown_snapshots")),
            (T("حفظ صورة مرجعية للشخص", "Store reference photo"), check("save_photos")),
            (T("حذف لقطات الأحداث الأمنية بعد (يوم)", "Purge security snapshots after (days)"), ispin("retention_snapshot_days", 7, 3650)),
            (T("حذف بيانات المغادرين بعد (يوم)", "Erase departed persons after (days)"), ispin("retention_departed_days", 30, 3650)),
            (T("حذف سجلات الحضور بعد (يوم، 0 = لا)", "Purge attendance after (days, 0 = never)"), ispin("retention_attendance_days", 0, 3650)),
        ])
        lang = QComboBox(); lang.addItem("العربية", "ar"); lang.addItem("English", "en")
        lang.setCurrentIndex(lang.findData(s.get("language"))); self.w["language"] = lang
        theme = QComboBox(); theme.addItem(T("فاتح", "Light"), "light"); theme.addItem(T("داكن", "Dark"), "dark")
        theme.setCurrentIndex(theme.findData(s.get("theme"))); self.w["theme"] = theme
        logo_row = QHBoxLayout(); logo = text("org_logo"); lb = QPushButton("…")
        lb.clicked.connect(lambda: self._pick(logo, "Images (*.png *.jpg)"))
        logo_row.addWidget(logo); logo_row.addWidget(lb); lw = QWidget(); lw.setLayout(logo_row)
        group(T("الواجهة والمؤسسة", "Interface & organization"), [
            (T("اللغة (تتطلب إعادة التشغيل)", "Language (restart required)"), lang), (T("المظهر", "Theme"), theme),
            (T("التنبيهات الصوتية", "Sound alerts"), check("sound")), (T("اسم المؤسسة", "Organization name"), text("org_name")),
            (T("شعار المؤسسة للتقارير", "Logo for reports"), lw),
        ])
        bdir_row = QHBoxLayout(); bdir = text("backup_dir"); bb = QPushButton("…")
        bb.clicked.connect(lambda: self._pick_dir(bdir))
        bdir_row.addWidget(bdir); bdir_row.addWidget(bb); bw = QWidget(); bw.setLayout(bdir_row)
        group(T("النسخ الاحتياطي", "Backup"), [
            (T("نسخ تلقائي", "Automatic backup"), check("backup_auto")),
            (T("كل (ساعة)", "Every (hours)"), ispin("backup_interval_hours", 1, 720)),
            (T("عدد النسخ المحفوظة", "Copies to keep"), ispin("backup_keep", 1, 100)),
            (T("مجلد النسخ (يفضّل قرص خارجي)", "Backup folder (external drive preferred)"), bw),
        ])
        brow = QHBoxLayout()
        for t_, fn in ((T("نسخة احتياطية الآن", "Backup now"), self.backup_now), (T("استعادة نسخة", "Restore backup"), self.restore),
                       (T("تغيير كلمة مرور الاستعادة", "Change recovery password"), self.set_recovery)):
            b = QPushButton(t_); b.clicked.connect(fn); brow.addWidget(b)
        lay.addLayout(brow)
        save = QPushButton(T("حفظ الإعدادات", "Save settings")); save.clicked.connect(self.save)
        outer.addWidget(save)

    def _populate_cameras(self):
        cur = self.cam_cb.currentData() if self.cam_cb.count() else self.ctx.settings.i("camera_index")
        self.cam_cb.clear()
        names = list_cameras()
        for i, n in enumerate(names or [T("الكاميرا الافتراضية", "Default camera")]):
            self.cam_cb.addItem(f"{i}: {n}", i)
        self.cam_cb.setCurrentIndex(max(0, self.cam_cb.findData(cur)))

    def refresh(self):
        self._populate_cameras()

    def _pick(self, edit, filt):
        fn, _ = QFileDialog.getOpenFileName(self, "", "", filt)
        if fn:
            edit.setText(fn)

    def _pick_dir(self, edit):
        d = QFileDialog.getExistingDirectory(self)
        if d:
            edit.setText(d)

    def _value(self, w):
        if isinstance(w, QCheckBox):
            return "1" if w.isChecked() else "0"
        if isinstance(w, QDoubleSpinBox):
            return f"{w.value():.3f}"
        if isinstance(w, QSpinBox):
            return str(w.value())
        if isinstance(w, QComboBox):
            return str(w.currentData())
        return w.text().strip()

    def save(self):
        s = self.ctx.settings
        new = {k: self._value(w) for k, w in self.w.items()}
        if s.f("pad_live_low") and float(new["pad_live_low"]) >= float(new["pad_live_high"]):
            error(self, T("حد الاشتباه يجب أن يكون أقل من حد الحيوية", "Spoof threshold must be below live threshold"))
            return
        if s.b("pad_enabled") and new["pad_enabled"] == "0":
            if not self.mw.user.can("pad_toggle"):
                error(self, T("إيقاف كشف الحيوية يتطلب صلاحية مدير النظام", "Only an administrator can disable liveness"))
                return
            if not confirm(self, T("تحذير خطير: إيقاف كشف الحيوية يسمح بالحضور بصورة أو فيديو.\nسيظهر شريط تحذير دائم وسيُسجَّل ذلك. متابعة؟",
                                   "DANGER: disabling liveness allows attendance with photos/videos.\nA permanent warning will be shown and this is audited. Continue?")):
                return
            pw = ask_text(self, T("تأكيد", "Confirm"), T("أدخل كلمة مرورك للتأكيد", "Enter your password to confirm"), True)
            if not pw or not self.ctx.users.verify_password(self.mw.user.id, pw):
                error(self, T("كلمة المرور غير صحيحة", "Wrong password"))
                return
        changed = {k: v for k, v in new.items() if s.get(k) != v}
        for k, v in changed.items():
            s.set(k, v)
        if changed:
            self.ctx.audit.log(self.mw.user.id, "settings_changed", changes={k: v for k, v in changed.items()})
            if "pad_enabled" in changed:
                self.ctx.audit.log(self.mw.user.id, "pad_disabled" if changed["pad_enabled"] == "0" else "pad_enabled")
        self.mw.apply_theme()
        self.mw.update_bars()
        info(self, T("تم الحفظ", "Saved") + ("" if "language" not in changed else T("\nأعد تشغيل البرنامج لتطبيق اللغة", "\nRestart to apply language")))

    def backup_now(self):
        if not self.ctx.keys.has_backup_key():
            error(self, T("حدد كلمة مرور الاستعادة أولًا", "Set a recovery password first"))
            return
        p = backup_mod.create_backup(self.ctx.db_path, self.ctx.dir, self.ctx.keys, self.ctx.backup_dir())
        backup_mod.rotate(self.ctx.backup_dir(), self.ctx.settings.i("backup_keep"))
        self.ctx.audit.log(self.mw.user.id, "backup_manual", file=p.name)
        info(self, T("تم إنشاء النسخة:", "Backup created:") + f"\n{p}")

    def restore(self):
        fn, _ = QFileDialog.getOpenFileName(self, T("ملف النسخة", "Backup file"), str(self.ctx.backup_dir()), "Backup (*.fabk)")
        if not fn:
            return
        pw = ask_text(self, T("استعادة", "Restore"), T("كلمة مرور الاستعادة", "Recovery password"), True)
        if not pw or not confirm(self, T("ستُستبدل كل البيانات الحالية بمحتوى النسخة ثم يُغلق البرنامج. متابعة؟",
                                         "All current data will be replaced and the program will close. Continue?")):
            return
        self.ctx.audit.log(self.mw.user.id, "backup_restore_started", file=Path(fn).name)
        self.mw.shutdown()
        self.ctx.db.close()
        try:
            backup_mod.restore_backup(Path(fn), pw, self.ctx.dir, self.ctx.db_path, self.ctx.keys)
            info(self, T("تمت الاستعادة. أعد تشغيل البرنامج.", "Restored. Please restart the program."))
        except ValueError as e:
            error(self, T("كلمة مرور خاطئة أو ملف تالف — لم يتم تغيير أي بيانات. أعد تشغيل البرنامج.",
                          "Wrong password or damaged file — nothing was changed. Please restart.") + f"\n({e})")
        QApplication.instance().exit(0)

    def set_recovery(self):
        p1 = ask_text(self, T("كلمة مرور الاستعادة", "Recovery password"), T("الجديدة (10 أحرف على الأقل)", "New (min 10 chars)"), True)
        if not p1:
            return
        if len(p1) < 10:
            error(self, T("قصيرة جدًا", "Too short"))
            return
        p2 = ask_text(self, T("تأكيد", "Confirm"), T("أعد الإدخال", "Repeat"), True)
        if p1 != p2:
            error(self, T("غير متطابقة", "Does not match"))
            return
        self.ctx.keys.set_backup_password(p1)
        self.ctx.audit.log(self.mw.user.id, "recovery_password_changed")
        info(self, T("تم. النسخ الجديدة ستستخدم كلمة المرور الجديدة.", "Done. New backups use the new password."))
