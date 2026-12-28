# Third-party components / تراخيص المكونات الخارجية

| Component | License | Use |
|---|---|---|
| Python 3.11 | PSF License | Runtime |
| Qt 6 / PySide6-Essentials 6.8 | LGPL-3.0 (dynamically linked, replaceable DLLs in `_internal/PySide6`) | GUI |
| OpenCV 4.10 (opencv-python-headless) | Apache-2.0 | Camera, YuNet, SFace, ONNX inference |
| YuNet face detector (face_detection_yunet_2023mar.onnx) | MIT | Face detection + landmarks |
| SFace recognizer (face_recognition_sface_2021dec.onnx) | Apache-2.0 | Face embeddings |
| MiniFASNetV2 anti-spoofing ONNX (Silent-Face-Anti-Spoofing, minivision-ai; ONNX export garciafido) | Apache-2.0 | Passive liveness |
| NumPy | BSD-3-Clause | Arrays |
| cryptography | Apache-2.0 / BSD | AES-256-GCM, Ed25519, scrypt, HMAC |
| argon2-cffi | MIT | Password hashing (Argon2id) |
| openpyxl | MIT | Excel export |
| ReportLab | BSD | PDF export |
| arabic-reshaper | MIT | Arabic shaping in PDF |
| python-bidi | LGPL-3.0 | Bidirectional text in PDF |
| pygrabber / comtypes | MIT | Camera names (DirectShow) |
| PyInstaller bootloader | GPL-2.0 with bootloader exception | Packaging |

LGPL notice: you may replace the Qt/PySide6 and python-bidi libraries shipped in `_internal` with your own compatible builds.
Source for these libraries is available from https://download.qt.io , https://pypi.org .
No InsightFace models (non-commercial) and no PyQt (GPL) are used.
