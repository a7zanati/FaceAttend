"""Attendance screen (FR-09..17, section 6.3 behaviour)."""
from __future__ import annotations

import os
import socket
import threading
from datetime import datetime

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QApplication, QComboBox, QHBoxLayout, QLabel, QListWidget, QPushButton, QVBoxLayout,
                               QWidget)

from ...core.db import fmt_local, iso
from ...core.pipeline import Pipeline
from ...i18n import T, language
from ..camera import CameraWorker
from ..messages import BYPASS_MSG
from ..widgets import ask_text, cv_to_pixmap, error, paint_overlays

ACTIONS = {
    "check_in": ("تم تسجيل الحضور", "Check-in recorded"),
    "check_out": ("تم تسجيل الانصراف", "Check-out recorded"),
    "duplicate": ("تم التسجيل مسبقًا", "Already recorded"),
    "already_in": ("الحضور مسجل مسبقًا", "Already checked in"),
    "too_early_out": ("لم يمضِ الحد الأدنى للبقاء للانصراف", "Minimum stay not reached"),
    "not_in_group": ("ليس ضمن مجموعة هذه الجلسة", "Not in this session's group"),
    "no_check_in": ("لا يوجد حضور مسجل لهذه الجلسة", "No check-in for this session"),
    "no_session": ("لا توجد جلسة نشطة", "No active session"),
    "session_closed": ("الجلسة مغلقة", "Session closed"),
    "inactive": ("الشخص غير مفعّل", "Person not active"),
}


def beep(kind: str) -> None:
    if os.name == "nt":
        import winsound
        snd = {"ok": winsound.MB_OK, "warn": winsound.MB_ICONASTERISK, "alarm": winsound.MB_ICONHAND}[kind]

        def _p():
            if kind == "alarm":
                for _ in range(3):
                    winsound.Beep(1400, 220)
            else:
                winsound.MessageBeep(snd)
        threading.Thread(target=_p, daemon=True).start()
    else:
        QApplication.beep()


class KioskPage(QWidget):
    def __init__(self, mw):
        super().__init__()
        self.mw, self.ctx = mw, mw.ctx
        self.worker: CameraWorker | None = None
        self.pipeline: Pipeline | None = None
        self.station_id = None
        self.lic = None
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.session = QComboBox()
        self.mode = QComboBox()
        self.mode.addItem(T("تلقائي (حضور/انصراف)", "Auto (in/out)"), "auto")
        self.mode.addItem(T("حضور", "Check-in"), "in")
        self.mode.addItem(T("انصراف", "Check-out"), "out")
        self.btn = QPushButton(T("بدء التشغيل", "Start"))
        self.btn.clicked.connect(self.toggle)
        self.close_btn = QPushButton(T("إغلاق الجلسة", "Close session"))
        self.close_btn.setProperty("secondary", True)
        self.close_btn.clicked.connect(self.close_session)
        self.close_btn.setVisible(mw.user.can("sessions"))
        top.addWidget(QLabel(T("الجلسة:", "Session:")))
        top.addWidget(self.session, 2)
        top.addWidget(QLabel(T("الوضع:", "Mode:")))
        top.addWidget(self.mode, 1)
        top.addWidget(self.btn)
        top.addWidget(self.close_btn)
        lay.addLayout(top)
        body = QHBoxLayout()
        self.video = QLabel(T("الكاميرا متوقفة", "Camera stopped"))
        self.video.setAlignment(Qt.AlignCenter)
        self.video.setMinimumSize(640, 400)
        self.video.setStyleSheet("background:#111; color:#bbb; border-radius:8px;")
        body.addWidget(self.video, 3)
        side = QVBoxLayout()
        self.banner = QLabel("")
        self.banner.setWordWrap(True)
        self.banner.setAlignment(Qt.AlignCenter)
        self.banner.setVisible(False)
        self.photo = QLabel()
        self.photo.setAlignment(Qt.AlignCenter)
        self.photo.setFixedHeight(170)
        self.unlock_btn = QPushButton(T("فتح المحطة (مشرف)", "Unlock station (supervisor)"))
        self.unlock_btn.setProperty("danger", True)
        self.unlock_btn.clicked.connect(self.unlock)
        self.unlock_btn.setVisible(False)
        self.recent = QListWidget()
        side.addWidget(self.banner)
        side.addWidget(self.photo)
        side.addWidget(self.unlock_btn)
        side.addWidget(QLabel(T("آخر 10 عمليات", "Last 10 operations")))
        side.addWidget(self.recent, 1)
        body.addLayout(side, 2)
        lay.addLayout(body, 1)
        self.banner_timer = QTimer(self, singleShot=True, timeout=lambda: self.banner.setVisible(False))
        self.lock_timer = QTimer(self, interval=1000, timeout=self.check_lock)
        self.refresh()

    # ---------------------------------------------------------------- helpers
    def refresh(self):
        cur = self.session.currentData()
        self.session.clear()
        self.session.addItem(T("تلقائي حسب مجموعة الشخص", "Automatic by person's group"), None)
        for s in self.ctx.attendance.active_sessions(early_minutes=60):
            self.session.addItem(f"{s['name']} - {s['group_name'] or T('الكل', 'All')} ({fmt_local(s['start_at'], '%H:%M')}-{fmt_local(s['end_at'], '%H:%M')})", s["id"])
        i = self.session.findData(cur)
        if i >= 0:
            self.session.setCurrentIndex(i)

    def show_banner(self, text, kind="info", ms=4000):
        self.banner.setObjectName({"ok": "okbanner", "bad": "banner", "info": "infobanner"}[kind])
        self.banner.setStyleSheet("")
        self.banner.style().unpolish(self.banner)
        self.banner.style().polish(self.banner)
        self.banner.setText(text)
        self.banner.setVisible(True)
        self.banner_timer.start(ms)

    # ---------------------------------------------------------------- start/stop
    def toggle(self):
        if self.worker:
            self.stop()
        else:
            self.start()

    def start(self):
        ctx = self.ctx
        self.lic = ctx.license.status()
        if not self.lic.valid:
            error(self, T("الترخيص غير صالح أو منتهي: البرنامج في وضع القراءة فقط. أدخل مفتاح التفعيل من شاشة الترخيص.",
                          "License invalid/expired: read-only mode. Install a license from the License screen."))
            return
        if not ctx.integrity_ok:
            error(self, T("فشل فحص سلامة ملفات البرنامج؛ التسجيل موقوف وتم تسجيل حدث أمني.",
                          "Program integrity check failed; recording is blocked and a security event was logged."))
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            if ctx.engine is None:
                ctx.load_models()
        except Exception as e:
            error(self, T(f"تعذر تحميل نماذج التعرف على الوجه:\n{e}", f"Failed to load face models:\n{e}"))
            return
        finally:
            QApplication.restoreOverrideCursor()
        if len(ctx.gallery) == 0:
            self.show_banner(T("لا يوجد أشخاص مسجلون بعد", "No enrolled persons yet"), "info")
        self.station_id = ctx.security.ensure_station(socket.gethostname(), ctx.settings.get("camera_index"), "")
        self.pipeline = Pipeline(ctx.engine, ctx.pad, ctx.gallery, ctx.settings, lang_en=language() == "en")
        self.worker = CameraWorker(ctx.settings, self.pipeline.process, self)
        self.worker.frame_ready.connect(self.on_frame)
        self.worker.decisions.connect(self.on_decisions)
        self.worker.failed.connect(self.on_failed)
        self.worker.start()
        self.btn.setText(T("إيقاف", "Stop"))
        self.lock_timer.start()
        self.check_lock()
        ctx.audit.log(self.mw.user.id, "kiosk_started", station=self.station_id)

    def stop(self):
        if self.worker:
            self.worker.stop()
            self.worker = None
            self.ctx.audit.log(self.mw.user.id, "kiosk_stopped", station=self.station_id)
        self.lock_timer.stop()
        self.btn.setText(T("بدء التشغيل", "Start"))
        self.video.setPixmap(QPixmap())
        self.video.setText(T("الكاميرا متوقفة", "Camera stopped"))

    def close_session(self):
        sid = self.session.currentData()
        if not sid:
            error(self, T("اختر جلسة محددة أولًا", "Select a specific session first"))
            return
        n = self.ctx.attendance.close_session(self.mw.user.id, sid)
        self.show_banner(T(f"أُغلقت الجلسة، وسُجّل {n} غائبًا", f"Session closed; {n} marked absent"), "info")
        self.refresh()

    # ---------------------------------------------------------------- signals
    def on_frame(self, img, overlays, prompt):
        if img.isNull():
            self.video.setText(T("انقطعت الكاميرا... جارِ إعادة الاتصال", "Camera lost... reconnecting"))
            return
        img = paint_overlays(img, overlays, mirror=not self.ctx.settings.get("camera_url"))
        pm = QPixmap.fromImage(img).scaled(self.video.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.video.setPixmap(pm)
        if prompt and not self.banner.isVisible():
            self.show_banner(prompt, "info", 1200)

    def on_failed(self, reason, name):
        if reason in ("virtual_camera", "not_in_allow_list"):
            self.ctx.security.record(self.station_id, "PA-06", "high", details={"camera": name, "reason": reason},
                                     save_snapshot=False)
            self.alarm()
        else:
            error(self, T(f"تعذر تشغيل الكاميرا ({reason})", f"Camera failed ({reason})"))
        self.stop()

    def locked(self):
        return self.station_id and self.ctx.security.station_locked_until(self.station_id)

    def check_lock(self):
        lu = self.locked()
        self.unlock_btn.setVisible(bool(lu))
        if lu:
            rem = int((lu - datetime.now(lu.tzinfo)).total_seconds())
            self.banner.setObjectName("banner")
            self.banner.style().unpolish(self.banner)
            self.banner.style().polish(self.banner)
            self.banner.setText(T(f"المحطة مقفلة بسبب محاولات تخطٍّ متكررة.\nمطلوب تدخل المشرف. ({rem // 60}:{rem % 60:02d})",
                                  f"Station locked after repeated bypass attempts.\nSupervisor required. ({rem // 60}:{rem % 60:02d})"))
            self.banner.setVisible(True)

    def unlock(self):
        u = ask_text(self, T("فتح المحطة", "Unlock"), T("اسم المستخدم (مشرف/مدير)", "Supervisor username"))
        if not u:
            return
        p = ask_text(self, T("فتح المحطة", "Unlock"), T("كلمة المرور", "Password"), password=True)
        if p is None:
            return
        try:
            user = self.ctx.users.authenticate(u, p)
        except Exception:
            error(self, T("بيانات غير صحيحة", "Invalid credentials"))
            return
        if not user.can("unlock_station"):
            error(self, T("لا توجد صلاحية", "Not permitted"))
            return
        self.ctx.security.unlock_station(user.id, self.station_id)
        self.unlock_btn.setVisible(False)
        self.banner.setVisible(False)

    def alarm(self):
        self.show_banner(T(*BYPASS_MSG), "bad", 6000)
        if self.ctx.settings.b("sound"):
            beep("alarm")

    def add_recent(self, text):
        self.recent.insertItem(0, f"{datetime.now().strftime('%H:%M:%S')}  {text}")
        while self.recent.count() > 10:
            self.recent.takeItem(10)

    def on_decisions(self, decs):
        ctx = self.ctx
        if self.locked():
            return
        for d in decs:
            if d.kind == "accept":
                if not ctx.license.check_limit("records", self.lic):
                    self.show_banner(T("تم بلوغ حد عمليات التسجيل في النسخة التجريبية", "Trial record limit reached"), "bad")
                    continue
                res = ctx.attendance.record(d.person_id, self.mode.currentData(), self.session.currentData(),
                                            self.station_id, round(d.confidence, 3), round(d.liveness, 3), "pass:" + d.reason)
                p = ctx.persons.get(d.person_id)
                name = p["full_name"] if p else "?"
                msg = T(*ACTIONS.get(res["action"], (res["action"], res["action"])))
                if res.get("status") == "late":
                    msg += T(f" (متأخر {res.get('late_minutes', 0)} دقيقة)", f" (late {res.get('late_minutes', 0)} min)")
                good = res["action"] in ("check_in", "check_out")
                self.show_banner(f"{name}\n{msg}", "ok" if good else "info", 3000)
                self.pipeline.set_label(name)
                self.add_recent(f"{name} — {msg}")
                ph = ctx.persons.photo(d.person_id)
                if ph is not None:
                    self.photo.setPixmap(cv_to_pixmap(ph, 220).scaledToHeight(160))
                if good and ctx.settings.b("sound"):
                    beep("ok")
            elif d.kind == "unknown":
                self.show_banner(T("غير مسجل", "Not registered"), "info", 2500)
                if ctx.settings.b("save_unknown_snapshots"):
                    ctx.security.record(self.station_id, "unknown_face", "low", d.liveness, None, d.evidence)
            elif d.kind in ("spoof", "attack"):
                ctx.security.record(self.station_id, d.attack_type, d.severity, round(d.liveness, 3), d.suspected_id,
                                    d.evidence, {"reason": d.reason})
                self.add_recent(T("⚠ محاولة تخطٍّ", "⚠ Bypass attempt"))
                self.alarm()
                until = ctx.security.escalate_if_needed(self.station_id)
                if until:
                    self.check_lock()
                self.mw.notify_security()
            elif d.kind == "retry":
                txt = T("تقدّم واحدًا واحدًا", "One person at a time") if d.reason == "one_at_a_time" else \
                    T("انظر للكاميرا مباشرة وأعد المحاولة", "Look straight at the camera and try again")
                self.show_banner(txt, "info", 2000)
            elif d.kind == "info" and d.reason == "challenge_started":
                self.show_banner(T("انظر للكاميرا مباشرة واتبع التعليمات", "Look at the camera and follow the instruction"), "info", 1500)

    def shutdown(self):
        self.stop()
