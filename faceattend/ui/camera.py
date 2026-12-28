"""Capture thread: camera integrity (SEC-06), frame stamping (SEC-08), auto-reconnect (NFR-04)."""
from __future__ import annotations

import logging
import os
import time

import cv2
from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QImage

from ..core.pad import CameraGuard, FrameStamp
from .widgets import cv_to_qimage

log = logging.getLogger("faceattend.camera")


def list_cameras() -> list[str]:
    """DirectShow device names in the same order as cv2.CAP_DSHOW indices (Windows)."""
    if os.name != "nt":
        return []
    need_uninit = False
    try:
        import ctypes
        # COINIT_APARTMENTTHREADED (0x2) matches both Qt's GUI thread and comtypes' default apartment mode.
        hr = ctypes.windll.ole32.CoInitializeEx(None, 2)
        need_uninit = hr in (0, 1)
        from pygrabber.dshow_graph import FilterGraph
        return list(FilterGraph().get_input_devices())
    except Exception:
        log.exception("camera enumeration failed")
        return []
    finally:
        if need_uninit:
            try:
                import ctypes
                ctypes.windll.ole32.CoUninitialize()
            except Exception:
                pass


def _ensure_bgr(frame):
    if frame is None or frame.size == 0:
        return None
    if frame.ndim == 2:
        return cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
    if frame.ndim == 3 and frame.shape[2] == 4:
        return cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)
    return frame


class CameraWorker(QThread):
    frame_ready = Signal(QImage, list, str)
    decisions = Signal(list)
    failed = Signal(str, str)        # reason, camera name

    def __init__(self, settings, processor, parent=None):
        super().__init__(parent)
        self.s = settings
        self.processor = processor
        self._run = True
        self.camera_name = ""
        self.camera_id = ""
        self._first_frame = None

    def stop(self) -> None:
        self._run = False
        self.wait(3000)

    @staticmethod
    def _probe_read(cap) -> object:
        for _ in range(5):
            ok, frm = cap.read()
            frm = _ensure_bgr(frm) if ok else None
            if frm is not None:
                return frm
            time.sleep(0.03)
        return None

    def _open(self):
        self._first_frame = None
        url = self.s.get("camera_url").strip()
        guard = CameraGuard(self.s.get("approved_cameras"))
        if url:
            self.camera_name, self.camera_id = url, url
            if guard.approved and url.lower() not in guard.approved:
                return None, "not_in_allow_list"
            cap = cv2.VideoCapture(url, cv2.CAP_FFMPEG)
            if not cap.isOpened():
                cap.release()
                return None, "open_failed"
            return cap, ""

        idx = self.s.i("camera_index")
        names = list_cameras()
        self.camera_name = names[idx] if idx < len(names) else ""
        self.camera_id = str(idx)
        ok, why = guard.check_name(self.camera_name)
        if not ok:
            return None, why

        backends = (cv2.CAP_DSHOW, cv2.CAP_MSMF, cv2.CAP_ANY) if os.name == "nt" else (cv2.CAP_ANY,)
        w, h, fps = self.s.i("camera_width"), self.s.i("camera_height"), self.s.i("camera_fps")
        for api in backends:
            cap = cv2.VideoCapture(idx, api)
            if not cap.isOpened():
                cap.release()
                continue
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, w)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, h)
            cap.set(cv2.CAP_PROP_FPS, fps)
            frm = self._probe_read(cap)
            if frm is not None:
                self._first_frame = frm
                return cap, ""
            cap.release()
            # Fallback to native driver resolution if requested width/height is unsupported
            cap = cv2.VideoCapture(idx, api)
            if cap.isOpened():
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                frm = self._probe_read(cap)
                if frm is not None:
                    self._first_frame = frm
                    return cap, ""
            cap.release()
        return None, "open_failed"

    def run(self) -> None:
        cap, why = self._open()
        if cap is None:
            self.failed.emit(why, self.camera_name)
            return
        stamp = FrameStamp()
        lost_since = None
        while self._run:
            if self._first_frame is not None:
                ok, frame = True, self._first_frame
                self._first_frame = None
            else:
                ok, frame = cap.read()
                frame = _ensure_bgr(frame) if ok else None
            if not ok or frame is None:
                if lost_since is None:
                    lost_since = time.monotonic()
                    self.frame_ready.emit(QImage(), [], "camera_lost")
                cap.release()
                time.sleep(0.5)
                if time.monotonic() - lost_since > 10:
                    self.failed.emit("camera_lost", self.camera_name)
                    return
                cap, why = self._open()
                if cap is None:
                    time.sleep(1)
                    cap = cv2.VideoCapture()
                continue
            lost_since = None
            seq, _nonce, _ts = stamp.stamp()
            try:
                overlays, decs, prompt = self.processor(frame, seq)
            except Exception:
                log.exception("processing error")
                overlays, decs, prompt = [], [], ""
            self.frame_ready.emit(cv_to_qimage(frame), overlays, prompt)
            if decs:
                self.decisions.emit(decs)
        cap.release()
