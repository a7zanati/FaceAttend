"""Presentation-attack detection (SRS section 6).

Layers implemented here:
  SEC-01 passive PAD  : MiniFASNetV2 (Apache-2.0) on every evaluated frame
  SEC-02 screen/device: device-border detection + moire (FFT) analysis
  SEC-03 challenge    : random head-movement challenge (turn left/right, look up, move closer)
  SEC-04 3D parallax  : nose-vs-planar homography residual during head motion
  SEC-05 temporal     : decisions over >= N frames (see pipeline.py)
  SEC-06 camera guard : virtual-camera block-list + optional admin allow-list
  SEC-08 replay       : frame sequence/nonce + frozen-feed (identical frames) detection
NOTE: these are risk-reduction measures. Performance targets (APCER/BPCER) must be
measured with tools/evaluate.py on a real test set before delivery (SRS 15.3)."""
from __future__ import annotations

import hashlib
import os
import random
import threading
import time
from dataclasses import dataclass, field

import cv2
import numpy as np

from ..config import PAD_MODEL, models_dir
from .biometrics import Face

VIRTUAL_CAMERA_MARKERS = (
    "obs", "manycam", "droidcam", "virtual", "splitcam", "xsplit", "snap camera", "e2esoft", "vcam",
    "iriun", "epoccam", "camo", "youcam", "broadcast", "chromacam", "mmhmm", "streamlabs", "webcamoid",
    "akvirtual", "fake", "unity video capture", "newtek", "ndi", "camtwist", "logi capture", "avatarify",
)


class PassivePAD:
    """MiniFASNetV2 2.7_80x80: input raw BGR 0..255, class index 1 == live."""

    def __init__(self):
        self._lock = threading.Lock()
        buf = np.frombuffer((models_dir() / PAD_MODEL).read_bytes(), dtype=np.uint8)
        self.net = cv2.dnn.readNetFromONNX(buf)

    @staticmethod
    def _crop(img: np.ndarray, bbox, scale=2.7, out=80) -> np.ndarray:
        h, w = img.shape[:2]
        x, y, bw, bh = bbox
        bw, bh = max(bw, 1), max(bh, 1)
        s = min((h - 1) / bh, (w - 1) / bw, scale)
        nw, nh = bw * s, bh * s
        cx, cy = x + bw / 2, y + bh / 2
        x1, y1 = max(0, cx - nw / 2), max(0, cy - nh / 2)
        x2, y2 = min(w - 1, cx + nw / 2), min(h - 1, cy + nh / 2)
        crop = img[int(y1):int(y2) + 1, int(x1):int(x2) + 1]
        if crop.size == 0:
            return np.zeros((out, out, 3), dtype=np.uint8)
        return cv2.resize(crop, (out, out))

    def live_score(self, frame: np.ndarray, face: Face) -> float:
        c = self._crop(frame, face.bbox).astype(np.float32)
        blob = c.transpose(2, 0, 1)[None]
        with self._lock:
            self.net.setInput(blob)
            o = self.net.forward()[0]
        o = np.asarray(o, dtype=np.float64).reshape(-1)
        p = np.exp(o - o.max())
        p /= p.sum()
        return float(p[1])


class ScreenDetector:
    """SEC-02: looks for a rectangular device/paper border that encloses the face,
    and for moire energy typical of re-captured screens."""

    @staticmethod
    def device_border(frame: np.ndarray, face: Face) -> bool:
        H, W = frame.shape[:2]
        x, y, w, h = face.bbox
        face_area = max(w * h, 1)
        scale = 480.0 / max(W, H)
        small = cv2.resize(frame, (int(W * scale), int(H * scale)))
        gray = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), (5, 5), 0)
        edges = cv2.Canny(gray, 50, 150)
        edges = cv2.dilate(edges, None, iterations=1)
        cnts, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        cx, cy = (x + w / 2) * scale, (y + h / 2) * scale
        for c in cnts:
            peri = cv2.arcLength(c, True)
            if peri < 100:
                continue
            approx = cv2.approxPolyDP(c, 0.03 * peri, True)
            if len(approx) != 4 or not cv2.isContourConvex(approx):
                continue
            area = cv2.contourArea(approx) / (scale * scale)
            if not (1.6 * face_area < area < 12 * face_area):
                continue
            if area > 0.85 * W * H:
                continue
            if cv2.pointPolygonTest(approx, (float(cx), float(cy)), False) > 0:
                bx, by, bw, bh = cv2.boundingRect(approx)
                # border must surround the face on all sides (device held in front of camera)
                if bx < x * scale and by < y * scale and bx + bw > (x + w) * scale and by + bh > (y + h) * scale:
                    return True
        return False

    @staticmethod
    def moire_score(frame: np.ndarray, face: Face) -> float:
        x, y, w, h = [int(v) for v in face.bbox]
        crop = frame[max(0, y):y + h, max(0, x):x + w]
        if crop.size == 0:
            return 0.0
        g = cv2.resize(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), (128, 128)).astype(np.float32)
        g -= g.mean()
        spec = np.abs(np.fft.fftshift(np.fft.fft2(g * np.hanning(128)[:, None] * np.hanning(128)[None, :])))
        yy, xx = np.mgrid[-64:64, -64:64]
        r = np.sqrt(xx ** 2 + yy ** 2)
        high = spec[(r > 32) & (r < 62)]
        if high.size == 0:
            return 0.0
        # isolated strong peaks in high band => periodic pattern (screen pixel grid / moire)
        return float(np.percentile(high, 99.9) / (np.median(high) + 1e-6))


def planar_residual(lm_a: np.ndarray, lm_b: np.ndarray) -> float:
    """SEC-04: fit a homography with eyes + mouth corners (4 points) from frame a to b,
    predict the nose tip. A flat photo/screen moves as a plane => residual ~ 0.
    A real 3D head turning shows nose parallax => larger residual (normalised by IOD)."""
    src = lm_a[[0, 1, 3, 4]].astype(np.float32)
    dst = lm_b[[0, 1, 3, 4]].astype(np.float32)
    Hm = cv2.getPerspectiveTransform(src, dst)
    p = cv2.perspectiveTransform(lm_a[2].reshape(1, 1, 2).astype(np.float32), Hm)[0, 0]
    iod = float(np.linalg.norm(lm_b[0] - lm_b[1])) + 1e-6
    return float(np.linalg.norm(p - lm_b[2]) / iod)


CHALLENGES = {
    "turn_left": ("التفت برأسك إلى يسارك", "Turn your head to YOUR left"),
    "turn_right": ("التفت برأسك إلى يمينك", "Turn your head to YOUR right"),
    "look_up": ("ارفع رأسك قليلًا لأعلى", "Tilt your head up a little"),
    "move_closer": ("اقترب من الكاميرا", "Move closer to the camera"),
}


@dataclass
class Challenge:
    """SEC-03: two random actions, each must be done within the timeout."""
    timeout: float
    invert_yaw: bool = False
    parallax_min: float = 0.035
    steps: list[str] = field(default_factory=list)
    idx: int = 0
    started: float = 0.0
    base: dict | None = None
    max_parallax: float = 0.0
    first_lm: np.ndarray | None = None
    done: bool = False
    failed: bool = False
    fail_reason: str = ""

    @classmethod
    def random(cls, timeout: float, invert_yaw=False, parallax_min=0.035) -> "Challenge":
        rng = random.SystemRandom()
        first = rng.choice(["turn_left", "turn_right"])
        second = rng.choice(["look_up", "move_closer", "turn_left" if first == "turn_right" else "turn_right"])
        return cls(timeout=timeout, invert_yaw=invert_yaw, parallax_min=parallax_min, steps=[first, second],
                   started=time.monotonic())

    @property
    def current(self) -> str | None:
        return self.steps[self.idx] if self.idx < len(self.steps) else None

    def update(self, face: Face) -> None:
        if self.done or self.failed:
            return
        now = time.monotonic()
        if now - self.started > self.timeout * len(self.steps):
            self.failed, self.fail_reason = True, "timeout"
            return
        if self.first_lm is None:
            self.first_lm = face.landmarks.copy()
        else:
            try:
                self.max_parallax = max(self.max_parallax, planar_residual(self.first_lm, face.landmarks))
            except cv2.error:
                pass
        yaw = -face.yaw() if self.invert_yaw else face.yaw()
        cur = {"yaw": yaw, "pitch": face.pitch(), "iod": face.iod}
        if self.base is None:
            self.base = cur
            return
        step, b = self.current, self.base
        ok = False
        if step == "turn_left":
            ok = cur["yaw"] - b["yaw"] > 0.22
        elif step == "turn_right":
            ok = cur["yaw"] - b["yaw"] < -0.22
        elif step == "look_up":
            ok = cur["pitch"] - b["pitch"] < -0.12
        elif step == "move_closer":
            ok = cur["iod"] / b["iod"] > 1.22
        if ok:
            self.idx += 1
            self.base = None
            if self.idx >= len(self.steps):
                if self.max_parallax < self.parallax_min:
                    self.failed, self.fail_reason = True, "planar_motion"
                else:
                    self.done = True

    def prompt(self, lang_en: bool) -> str:
        c = self.current
        if c is None:
            return ""
        return CHALLENGES[c][1 if lang_en else 0]


class CameraGuard:
    """SEC-06 + SEC-08."""

    def __init__(self, approved: str = ""):
        self.approved = [a.strip().lower() for a in approved.split(";") if a.strip()]

    def check_name(self, name: str | None) -> tuple[bool, str]:
        n = (name or "").lower()
        if self.approved:
            ok = any(a == n for a in self.approved)
            return ok, "" if ok else "not_in_allow_list"
        if not n:
            return True, "unknown_name"  # cannot enumerate (non-Windows); allowed but logged
        for m in VIRTUAL_CAMERA_MARKERS:
            if m in n:
                return False, "virtual_camera"
        return True, ""


class FrameStamp:
    """SEC-08: each frame gets a monotonic sequence + random nonce inside the capture thread;
    the pipeline rejects out-of-order/duplicated sequences and frozen feeds (bit-identical frames:
    a real sensor always has noise, an injected still/looped image often does not)."""

    def __init__(self, frozen_limit: int = 8):
        self.seq = 0
        self.last_seq = -1
        self.frozen_limit = frozen_limit
        self._last_digest = None
        self._same = 0

    def stamp(self) -> tuple[int, bytes, float]:
        self.seq += 1
        return self.seq, os.urandom(8), time.monotonic()

    def accept(self, seq: int, frame: np.ndarray) -> tuple[bool, str]:
        if seq <= self.last_seq:
            return False, "replayed_sequence"
        self.last_seq = seq
        d = hashlib.blake2b(frame[::4, ::4].tobytes(), digest_size=16).digest()
        if d == self._last_digest:
            self._same += 1
            if self._same >= self.frozen_limit:
                return False, "frozen_feed"
        else:
            self._same = 0
        self._last_digest = d
        return True, ""
