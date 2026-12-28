"""Enrollment capture state machine (FR-02/03/04/06, SEC-09): live capture must pass the same PAD
checks as attendance, including one random active challenge, before images are accepted."""
from __future__ import annotations

import time

import numpy as np

from .biometrics import FaceEngine, QUALITY_MSG
from .pad import Challenge, PassivePAD
from .pipeline import AMBER, BLUE, GREEN, GREY, RED, Decision, Overlay, evidence_crop


class EnrollProcessor:
    def __init__(self, engine: FaceEngine, pad: PassivePAD | None, settings, n_images: int, lang_en=False):
        self.engine, self.pad, self.s = engine, pad, settings
        self.n = max(3, min(5, n_images))
        self.lang_en = lang_en
        self.pad_on = settings.b("pad_enabled") and pad is not None
        self.state = "challenge" if self.pad_on else "capture"
        self.challenge: Challenge | None = None
        self.vecs: list[np.ndarray] = []
        self.quals: list[float] = []
        self.best_img = None
        self.best_q = -1.0
        self.last_cap = 0.0
        self.lives: list[float] = []
        self.finished = False

    def T(self, ar, en):
        return en if self.lang_en else ar

    def process(self, frame, seq):
        if self.finished:
            return [], [], ""
        faces = self.engine.detect(frame)
        if len(faces) != 1:
            msg = QUALITY_MSG["multiple_faces" if faces else "no_face"][1 if self.lang_en else 0]
            return [Overlay(f.bbox, AMBER, "") for f in faces], [], msg
        f = faces[0]
        q = FaceEngine.quality(frame, f, 1, self.s)
        live = self.pad.live_score(frame, f) if self.pad_on else 1.0
        self.lives = (self.lives + [live])[-5:]
        hi, lo = self.s.f("pad_live_high"), self.s.f("pad_live_low")
        if self.state == "challenge":
            if self.challenge is None:
                if not q.ok:
                    return [Overlay(f.bbox, AMBER, "")], [], QUALITY_MSG[q.reasons[0]][1 if self.lang_en else 0]
                if len(self.lives) >= 5 and np.mean(self.lives) < lo:
                    self.lives = []
                    return [Overlay(f.bbox, RED, "")], [Decision("spoof", liveness=live, attack_type="PA-08 enrollment",
                                                                 severity="high", reason="passive_pad",
                                                                 evidence=[evidence_crop(frame, f.bbox)])], ""
                self.challenge = Challenge.random(self.s.f("challenge_timeout"), self.s.b("invert_yaw"),
                                                  self.s.f("pad_parallax_min"))
            self.challenge.update(f)
            if self.challenge.failed:
                reason = self.challenge.fail_reason
                self.challenge = None
                if reason == "timeout":
                    return [Overlay(f.bbox, AMBER, "")], [Decision("retry", reason="timeout")], self.T("انتهى الوقت، أعد المحاولة", "Time out, try again")
                return [Overlay(f.bbox, RED, "")], [Decision("spoof", liveness=live, attack_type="PA-08 enrollment",
                                                             severity="high", reason=reason,
                                                             evidence=[evidence_crop(frame, f.bbox)])], ""
            if self.challenge.done:
                self.state = "capture"
                return [Overlay(f.bbox, GREEN, "")], [], self.T("تم التحقق، انظر للكاميرا مباشرة", "Verified, look at the camera")
            return [Overlay(f.bbox, BLUE, "")], [], self.challenge.prompt(self.lang_en)

        # capture phase
        if not q.ok:
            return [Overlay(f.bbox, AMBER, "")], [], QUALITY_MSG[q.reasons[0]][1 if self.lang_en else 0]
        if self.pad_on and live < hi:
            return [Overlay(f.bbox, AMBER, "")], [], self.T("انظر للكاميرا مباشرة", "Look straight at the camera")
        now = time.monotonic()
        if now - self.last_cap < 0.8:
            return [Overlay(f.bbox, GREEN, "")], [], self.T(f"تم التقاط {len(self.vecs)} من {self.n}", f"Captured {len(self.vecs)}/{self.n}")
        v = self.engine.embed(frame, f)
        if self.vecs and max(float(v @ x) for x in self.vecs) > 0.97:
            return [Overlay(f.bbox, GREEN, "")], [], self.T("حرّك رأسك قليلًا لتنويع الزاوية", "Move your head slightly")
        self.vecs.append(v)
        self.quals.append(q.score)
        self.last_cap = now
        if q.score > self.best_q:
            self.best_q, self.best_img = q.score, frame.copy()
        if len(self.vecs) >= self.n:
            self.finished = True
            return [Overlay(f.bbox, GREEN, "")], [Decision("enrolled", liveness=float(np.mean(self.lives)))], \
                self.T("اكتمل الالتقاط", "Capture complete")
        return [Overlay(f.bbox, GREEN, "")], [], self.T(f"تم التقاط {len(self.vecs)} من {self.n}", f"Captured {len(self.vecs)}/{self.n}")
