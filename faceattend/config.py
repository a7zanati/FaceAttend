"""Application-wide constants, paths and default settings."""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "FaceAttend"
APP_TITLE_AR = "نظام الحضور والانصراف ببصمة الوجه"
APP_TITLE_EN = "Face Attendance System"
APP_VERSION = "1.2.0"
DEVELOPER_AR = "أحمد الزناتي"
DEVELOPER_EN = "Ahmed El-Zanaty"
YOUTUBE_URL = "http://www.youtube.com/@a7zanati"
CONSENT_VERSION = "1.0"

DETECTOR_MODEL = "face_detection_yunet_2023mar.onnx"
RECOGNIZER_MODEL = "face_recognition_sface_2021dec.onnx"
PAD_MODEL = "minifasnet_v2.onnx"
MODEL_VERSION = "sface_2021dec"


def resource_dir() -> Path:
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base)
    return Path(__file__).resolve().parent.parent


def models_dir() -> Path:
    return resource_dir() / "models"


def data_dir() -> Path:
    env = os.environ.get("FACEATTEND_DATA")
    if env:
        p = Path(env)
    elif os.name == "nt":
        p = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / APP_NAME
    else:
        p = Path.home() / ".local" / "share" / APP_NAME
    p.mkdir(parents=True, exist_ok=True)
    for sub in ("photos", "snapshots", "backups", "logs", "exports"):
        (p / sub).mkdir(exist_ok=True)
    return p


# Every key here is a configurable setting (FR-28..FR-32). Values are strings in the DB.
DEFAULT_SETTINGS: dict[str, str] = {
    # Recognition (1:N identification, see SRS 1.2 section 6.4: FPIR/FNIR instead of FAR)
    "match_threshold": "0.45",        # SFace cosine similarity for top-1 candidate
    "match_margin": "0.06",           # top1 - top2(other person) must exceed margin
    "confirm_frames": "5",            # SEC-05 multi-frame decision
    "enroll_images": "3",             # FR-03 (3..5)
    "cooldown_minutes": "5",          # FR-13
    "min_stay_minutes": "10",         # FR-12
    # PAD / anti-spoofing (section 6)
    "pad_enabled": "1",
    "pad_level": "normal",            # normal | high (high = active challenge always)
    "pad_live_high": "0.80",          # >= -> live confirmed
    "pad_live_low": "0.30",           # <  -> spoof likely ; between -> challenge
    "pad_screen_check": "1",          # SEC-02
    "pad_parallax_min": "0.035",      # SEC-04 3D consistency during challenge
    "challenge_timeout": "6",         # seconds
    "invert_yaw": "0",
    "lockout_attempts": "3",
    "lockout_window_minutes": "10",
    "lockout_duration_minutes": "5",
    "approved_cameras": "",           # SEC-06 allow-list (names / RTSP URLs separated by ;)
    # Camera
    "camera_index": "0",
    "camera_url": "",
    "camera_width": "1280",
    "camera_height": "720",
    "camera_fps": "30",
    # Sessions
    "auto_daily_sessions": "1",
    "workday_start": "09:00",
    "workday_end": "17:00",
    "default_grace_minutes": "15",
    "absence_alert_percent": "25",    # FR-23
    # Quality (FR-04)
    "quality_min_face_px": "100",
    "quality_min_sharpness": "40",
    "quality_min_brightness": "60",
    "quality_max_brightness": "210",
    "quality_max_yaw": "0.35",
    # Privacy (section 12) - unknown-face snapshots are OFF by default
    "save_unknown_snapshots": "0",
    "save_photos": "1",
    "retention_snapshot_days": "90",
    "retention_departed_days": "365",
    "retention_attendance_days": "0", # 0 = keep
    # UI
    "language": "ar",
    "theme": "light",
    "sound": "1",
    "org_name": "",
    "org_logo": "",
    # Backup
    "backup_auto": "1",
    "backup_interval_hours": "24",
    "backup_keep": "7",
    "backup_dir": "",
}
