"""Face detection (YuNet, MIT), recognition (SFace, Apache-2.0), quality and 1:N search."""
from __future__ import annotations

import threading
from dataclasses import dataclass, field

import cv2
import numpy as np

from ..config import DETECTOR_MODEL, RECOGNIZER_MODEL, models_dir


@dataclass
class Face:
    bbox: tuple[float, float, float, float]   # x, y, w, h in original frame coords
    landmarks: np.ndarray                     # (5,2): r-eye, l-eye, nose, r-mouth, l-mouth
    score: float
    raw: np.ndarray                           # 15-vector for SFace alignCrop

    @property
    def iod(self) -> float:
        return float(np.linalg.norm(self.landmarks[0] - self.landmarks[1])) + 1e-6

    def yaw(self) -> float:
        eye_mid = (self.landmarks[0] + self.landmarks[1]) / 2
        return float((self.landmarks[2][0] - eye_mid[0]) / self.iod)

    def pitch(self) -> float:
        eye_mid = (self.landmarks[0] + self.landmarks[1]) / 2
        mouth_mid = (self.landmarks[3] + self.landmarks[4]) / 2
        return float((self.landmarks[2][1] - eye_mid[1]) / (mouth_mid[1] - eye_mid[1] + 1e-6))


@dataclass
class Quality:
    ok: bool
    score: float
    reasons: list[str] = field(default_factory=list)


class FaceEngine:
    def __init__(self, det_width: int = 640):
        md = models_dir()
        self.det_width = det_width
        self._lock = threading.Lock()
        # Load ONNX bytes via pathlib so non-ASCII (e.g. Arabic) paths on Windows never break OpenCV C++ file I/O.
        det_buf = np.frombuffer((md / DETECTOR_MODEL).read_bytes(), dtype=np.uint8)
        rec_buf = np.frombuffer((md / RECOGNIZER_MODEL).read_bytes(), dtype=np.uint8)
        empty = np.empty(0, dtype=np.uint8)
        self.detector = cv2.FaceDetectorYN.create("onnx", det_buf, empty, (320, 320), 0.80, 0.3, 50)
        try:
            self.recognizer = cv2.FaceRecognizerSF.create("onnx", rec_buf, empty)
        except TypeError:
            # OpenCV < 4.11 lacks buffer overload for FaceRecognizerSF; fall back to ASCII-safe path.
            rec_path = md / RECOGNIZER_MODEL
            if str(rec_path).isascii():
                self.recognizer = cv2.FaceRecognizerSF.create(str(rec_path), "")
            else:
                import shutil
                import tempfile
                from pathlib import Path
                cache_dir = Path(tempfile.gettempdir()) / "FaceAttend_models"
                cache_dir.mkdir(parents=True, exist_ok=True)
                tmp_path = cache_dir / RECOGNIZER_MODEL
                if not tmp_path.exists() or tmp_path.stat().st_size != rec_path.stat().st_size:
                    shutil.copy2(rec_path, tmp_path)
                self.recognizer = cv2.FaceRecognizerSF.create(str(tmp_path), "")

    def detect(self, frame: np.ndarray) -> list[Face]:
        if frame is None or frame.size == 0:
            return []
        h, w = frame.shape[:2]
        scale = min(1.0, self.det_width / float(w))
        small = cv2.resize(frame, (int(w * scale), int(h * scale))) if scale < 1.0 else frame
        with self._lock:
            self.detector.setInputSize((small.shape[1], small.shape[0]))
            _, res = self.detector.detect(small)
        faces: list[Face] = []
        if res is None:
            return faces
        for r in res:
            raw = r.copy()
            raw[:14] = raw[:14] / scale
            lm = raw[4:14].reshape(5, 2)
            faces.append(Face(tuple(float(v) for v in raw[:4]), lm, float(raw[14]), raw))
        faces.sort(key=lambda f: f.bbox[2] * f.bbox[3], reverse=True)
        return faces

    def embed(self, frame: np.ndarray, face: Face) -> np.ndarray:
        with self._lock:
            aligned = self.recognizer.alignCrop(frame, face.raw)
            feat = self.recognizer.feature(aligned)
        v = feat.flatten().astype(np.float32)
        return v / (np.linalg.norm(v) + 1e-9)

    def aligned(self, frame: np.ndarray, face: Face) -> np.ndarray:
        with self._lock:
            return self.recognizer.alignCrop(frame, face.raw)

    @staticmethod
    def quality(frame: np.ndarray, face: Face, n_faces: int, s) -> Quality:
        """FR-04 (guided by ISO/IEC 29794-5): one face, size, sharpness, brightness, pose."""
        reasons = []
        x, y, w, h = face.bbox
        H, W = frame.shape[:2]
        if n_faces != 1:
            reasons.append("multiple_faces" if n_faces > 1 else "no_face")
        if min(w, h) < s.f("quality_min_face_px"):
            reasons.append("too_small")
        x0, y0 = max(0, int(x)), max(0, int(y))
        x1, y1 = min(W, int(x + w)), min(H, int(y + h))
        if x1 - x0 < 10 or y1 - y0 < 10:
            return Quality(False, 0.0, reasons + ["out_of_frame"])
        if x < 2 or y < 2 or x + w > W - 2 or y + h > H - 2:
            reasons.append("out_of_frame")
        gray = cv2.cvtColor(frame[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
        gray = cv2.resize(gray, (112, 112))
        sharp = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        bright = float(gray.mean())
        if sharp < s.f("quality_min_sharpness"):
            reasons.append("blurry")
        if bright < s.f("quality_min_brightness"):
            reasons.append("too_dark")
        if bright > s.f("quality_max_brightness"):
            reasons.append("too_bright")
        if abs(face.yaw()) > s.f("quality_max_yaw"):
            reasons.append("not_frontal")
        score = min(1.0, sharp / 200.0) * 0.5 + (1 - abs(bright - 130) / 130) * 0.3 + face.score * 0.2
        return Quality(not reasons, round(score, 3), reasons)


QUALITY_MSG = {
    "multiple_faces": ("يوجد أكثر من وجه، يجب أن يظهر شخص واحد فقط", "More than one face; only one person please"),
    "no_face": ("لم يُكتشف وجه", "No face detected"),
    "too_small": ("الوجه بعيد/صغير، اقترب من الكاميرا", "Face too small; move closer"),
    "out_of_frame": ("الوجه خارج الإطار جزئيًا", "Face partially outside the frame"),
    "blurry": ("الصورة غير واضحة، اثبت قليلًا", "Image is blurry; hold still"),
    "too_dark": ("الإضاءة ضعيفة", "Lighting too dark"),
    "too_bright": ("الإضاءة شديدة", "Lighting too bright"),
    "not_frontal": ("انظر للكاميرا مباشرة", "Look straight at the camera"),
}


class Gallery:
    """In-memory matrix of decrypted templates for 1:N identification (NFR-03)."""

    def __init__(self):
        self._lock = threading.Lock()
        self.matrix = np.zeros((0, 128), np.float32)
        self.pids = np.zeros((0,), np.int64)

    def load(self, items: list[tuple[int, np.ndarray]]) -> None:
        with self._lock:
            if items:
                self.pids = np.array([p for p, _ in items], np.int64)
                self.matrix = np.stack([v for _, v in items]).astype(np.float32)
            else:
                self.matrix = np.zeros((0, 128), np.float32)
                self.pids = np.zeros((0,), np.int64)

    def add(self, pid: int, vecs: list[np.ndarray]) -> None:
        with self._lock:
            if not vecs:
                return
            self.matrix = np.vstack([self.matrix, np.stack(vecs).astype(np.float32)])
            self.pids = np.concatenate([self.pids, np.full(len(vecs), pid, np.int64)])

    def remove(self, pid: int) -> None:
        with self._lock:
            keep = self.pids != pid
            self.matrix, self.pids = self.matrix[keep], self.pids[keep]

    def __len__(self) -> int:
        return len(set(self.pids.tolist()))

    def search(self, v: np.ndarray, exclude: int | None = None) -> tuple[int | None, float, float]:
        """Returns (best_pid, best_score, best_other_person_score)."""
        with self._lock:
            if len(self.pids) == 0:
                return None, 0.0, 0.0
            sims = self.matrix @ v
            pids = self.pids
        if exclude is not None:
            m = pids != exclude
            sims, pids = sims[m], pids[m]
            if len(pids) == 0:
                return None, 0.0, 0.0
        i = int(np.argmax(sims))
        best_pid, best = int(pids[i]), float(sims[i])
        other = sims[pids != best_pid]
        second = float(other.max()) if other.size else 0.0
        return best_pid, best, second

    @staticmethod
    def decide(best: float, second: float, thr: float, margin: float) -> bool:
        return best >= thr and (best - second) >= margin
