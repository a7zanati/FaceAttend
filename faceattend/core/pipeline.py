"""Real-time decision pipeline (SRS 9.2) with per-face tracking.

Decision table (SRS 6.3, two thresholds):
  live >= high and identity confirmed      -> ACCEPT
  low <= live < high (grey zone)           -> random active challenge, neutral message
  challenge failed / live < low            -> SPOOF  (bypass banner + security event)
  device border + low liveness, virtual cam,
  replayed/frozen frames                   -> ATTACK (banner + event + escalation)
  live face but not enrolled               -> UNKNOWN ("not registered", no accusation)
Identity is only USED for attendance on frames that passed PAD; on attack frames it is
computed only to tag the security event as 'suspected' (review indicator, not proof)."""
from __future__ import annotations

import time
from collections import Counter
from dataclasses import dataclass, field

import cv2
import numpy as np

from .biometrics import Face, FaceEngine, Gallery
from .pad import Challenge, FrameStamp, PassivePAD, ScreenDetector


@dataclass
class Decision:
    kind: str                      # accept | unknown | spoof | attack | retry | info
    person_id: int | None = None
    confidence: float = 0.0
    liveness: float = 0.0
    attack_type: str = ""
    severity: str = ""
    reason: str = ""
    evidence: list = field(default_factory=list)
    suspected_id: int | None = None


@dataclass
class Overlay:
    bbox: tuple
    color: tuple
    label: str


@dataclass
class Track:
    id: int
    bbox: tuple
    seen: float
    live: list = field(default_factory=list)
    screen: int = 0
    moire: int = 0
    ids: list = field(default_factory=list)
    n: int = 0
    challenge: Challenge | None = None
    cooldown_until: float = 0.0
    label: str = ""
    color: tuple = (200, 200, 200)
    evidence: list = field(default_factory=list)

    def reset(self) -> None:
        self.live, self.ids, self.evidence = [], [], []
        self.screen = self.moire = self.n = 0
        self.challenge = None


def _iou(a, b) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    x1, y1 = max(ax, bx), max(ay, by)
    x2, y2 = min(ax + aw, bx + bw), min(ay + ah, by + bh)
    inter = max(0, x2 - x1) * max(0, y2 - y1)
    u = aw * ah + bw * bh - inter
    return inter / u if u > 0 else 0.0


def evidence_crop(frame: np.ndarray, bbox, pad=0.6) -> np.ndarray:
    H, W = frame.shape[:2]
    x, y, w, h = bbox
    x0, y0 = int(max(0, x - w * pad)), int(max(0, y - h * pad))
    x1, y1 = int(min(W, x + w * (1 + pad))), int(min(H, y + h * (1 + pad)))
    c = frame[y0:y1, x0:x1]
    return cv2.resize(c, (200, int(200 * c.shape[0] / max(c.shape[1], 1)))) if c.size else frame[:10, :10]


GREEN, RED, AMBER, GREY, BLUE = (60, 180, 75), (40, 40, 220), (0, 170, 255), (180, 180, 180), (220, 140, 30)


class Pipeline:
    def __init__(self, engine: FaceEngine, pad: PassivePAD | None, gallery: Gallery, settings, lang_en=False):
        self.engine, self.pad, self.gallery, self.s = engine, pad, gallery, settings
        self.lang_en = lang_en
        self.tracks: dict[int, Track] = {}
        self._next = 1
        self.stamp = FrameStamp()
        self._last_feed_alarm = 0.0
        self.frame_i = 0

    def T(self, ar, en):
        return en if self.lang_en else ar

    # ------------------------------------------------------------------
    def process(self, frame: np.ndarray, seq: int) -> tuple[list[Overlay], list[Decision], str]:
        s = self.s
        now = time.monotonic()
        self.frame_i += 1
        ok, why = self.stamp.accept(seq, frame)
        if not ok:
            if now - self._last_feed_alarm > 10:
                self._last_feed_alarm = now
                return [], [Decision("attack", attack_type="PA-07", severity="high", reason=why,
                                     evidence=[cv2.resize(frame, (320, 180))])], ""
            return [], [], ""

        faces = self.engine.detect(frame)
        pad_on = s.b("pad_enabled") and self.pad is not None
        thr, margin = s.f("match_threshold"), s.f("match_margin")
        need = max(3, s.i("confirm_frames"))
        hi, lo = s.f("pad_live_high"), s.f("pad_live_low")

        # ---- associate faces to tracks
        assigned: list[tuple[Face, Track]] = []
        used = set()
        for f in faces:
            best, best_iou = None, 0.3
            for t in self.tracks.values():
                if t.id in used:
                    continue
                v = _iou(f.bbox, t.bbox)
                if v > best_iou:
                    best, best_iou = t, v
            if best is None:
                best = Track(self._next, f.bbox, now)
                self.tracks[best.id] = best
                self._next += 1
            best.bbox, best.seen = f.bbox, now
            used.add(best.id)
            assigned.append((f, best))
        for tid in [t.id for t in self.tracks.values() if now - t.seen > 1.5]:
            del self.tracks[tid]

        overlays, decisions, prompt = [], [], ""
        for f, t in assigned:
            if t.cooldown_until > now:
                overlays.append(Overlay(f.bbox, t.color, t.label))
                continue
            if min(f.bbox[2], f.bbox[3]) < s.f("quality_min_face_px") * 0.8:
                overlays.append(Overlay(f.bbox, GREY, self.T("اقترب من الكاميرا", "Move closer")))
                t.reset()
                continue

            live = 1.0
            if pad_on:
                live = self.pad.live_score(frame, f)
                t.live.append(live)
                if s.b("pad_screen_check") and (self.frame_i + t.id) % 2 == 0:
                    if ScreenDetector.device_border(frame, f):
                        t.screen += 1
                    if ScreenDetector.moire_score(frame, f) > 40:
                        t.moire += 1
            emb = self.engine.embed(frame, f)
            pid, best, second = self.gallery.search(emb)
            t.ids.append((pid if pid is not None and Gallery.decide(best, second, thr, margin) else None, best, pid))
            t.n += 1
            if len(t.evidence) < 3 and t.n % 2 == 1:
                t.evidence.append(evidence_crop(frame, f.bbox))

            # ---- active challenge in progress
            if t.challenge is not None:
                if len(assigned) > 1:
                    t.reset()
                    decisions.append(Decision("retry", reason="one_at_a_time"))
                    self._cool(t, 1.5, AMBER, self.T("شخص واحد فقط أمام الكاميرا", "One person at a time"))
                    overlays.append(Overlay(f.bbox, AMBER, t.label))
                    continue
                t.challenge.update(f)
                if t.challenge.failed:
                    reason = t.challenge.fail_reason
                    d = self._spoof(t, "PA-01/PA-02" if reason == "planar_motion" else "challenge_failed",
                                    "high" if reason == "planar_motion" else "medium", reason)
                    decisions.append(d)
                elif t.challenge.done:
                    decisions.append(self._identity(t, np.mean(t.live) if t.live else 1.0, passed_challenge=True))
                else:
                    prompt = t.challenge.prompt(self.lang_en)
                    overlays.append(Overlay(f.bbox, BLUE, prompt))
                    continue
                overlays.append(Overlay(f.bbox, t.color, t.label))
                continue

            if t.n < need:
                overlays.append(Overlay(f.bbox, GREY, self.T("جارِ التحقق...", "Verifying...")))
                continue

            # ---- decision after N frames (SEC-05)
            live_mean = float(np.mean(t.live[-need:])) if t.live else 1.0
            screen_ratio = t.screen / max(1, t.n / 2)
            moire_ratio = t.moire / max(1, t.n / 2)
            if pad_on and screen_ratio >= 0.5 and live_mean < hi:
                decisions.append(self._spoof(t, "PA-01/PA-02 device", "high", "device_border", kind="attack"))
            elif pad_on and live_mean < lo:
                decisions.append(self._spoof(t, "PA-01/PA-02/PA-05 suspected", "medium", "passive_pad"))
            elif pad_on and (live_mean < hi or s.get("pad_level") == "high" or screen_ratio >= 0.5 or moire_ratio >= 0.5):
                if len(assigned) > 1:
                    t.reset()
                    decisions.append(Decision("retry", reason="one_at_a_time"))
                    self._cool(t, 1.5, AMBER, self.T("تقدّم واحدًا واحدًا", "One person at a time"))
                else:
                    t.challenge = Challenge.random(s.f("challenge_timeout"), s.b("invert_yaw"), s.f("pad_parallax_min"))
                    t.label = self.T("انظر للكاميرا مباشرة واتبع التعليمات", "Look at the camera and follow the instruction")
                    t.color = BLUE
                    decisions.append(Decision("info", reason="challenge_started"))
            else:
                decisions.append(self._identity(t, live_mean))
            overlays.append(Overlay(f.bbox, t.color, t.label))
        return overlays, decisions, prompt

    # ------------------------------------------------------------------
    def _cool(self, t: Track, secs: float, color, label) -> None:
        t.cooldown_until = time.monotonic() + secs
        t.color, t.label = color, label

    def _suspect(self, t: Track) -> int | None:
        raw = [r[2] for r in t.ids if r[2] is not None and r[1] >= self.s.f("match_threshold")]
        return Counter(raw).most_common(1)[0][0] if raw else None

    def _spoof(self, t: Track, attack_type, severity, reason, kind="spoof") -> Decision:
        d = Decision(kind, liveness=float(np.mean(t.live)) if t.live else 0.0, attack_type=attack_type,
                     severity=severity, reason=reason, evidence=list(t.evidence), suspected_id=self._suspect(t))
        t.reset()
        self._cool(t, 4.0, RED, self.T("محاولة تخطٍّ!", "Bypass attempt!"))
        return d

    def _identity(self, t: Track, live_mean: float, passed_challenge=False) -> Decision:
        ids = [r[0] for r in t.ids]
        best_scores = [r[1] for r in t.ids]
        votes = Counter([i for i in ids if i is not None])
        evidence = list(t.evidence)
        t.reset()
        if votes:
            pid, n = votes.most_common(1)[0]
            if n >= max(2, int(0.6 * len(ids))):
                conf = float(np.mean([r for i, r in zip(ids, best_scores) if i == pid]))
                self._cool(t, 3.0, GREEN, "")
                return Decision("accept", person_id=pid, confidence=conf, liveness=live_mean,
                                reason="challenge" if passed_challenge else "passive", evidence=evidence)
            self._cool(t, 1.0, AMBER, self.T("أعد المحاولة", "Please retry"))
            return Decision("retry", reason="ambiguous", liveness=live_mean)
        self._cool(t, 3.0, GREY, self.T("غير مسجل", "Not registered"))
        return Decision("unknown", liveness=live_mean, confidence=float(np.mean(best_scores)) if best_scores else 0.0,
                        evidence=evidence)

    def set_label(self, person_label: str) -> None:
        for t in self.tracks.values():
            if t.color == GREEN and not t.label:
                t.label = person_label


def draw(frame: np.ndarray, overlays: list[Overlay]) -> np.ndarray:
    out = frame.copy()
    for o in overlays:
        x, y, w, h = [int(v) for v in o.bbox]
        cv2.rectangle(out, (x, y), (x + w, y + h), o.color, 3)
    return out
