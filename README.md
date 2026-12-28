# FaceAttend — Offline Face Recognition Attendance System

**برنامج الحضور والانصراف ببصمة الوجه (الإصدار 1.2.0)**

Offline Windows desktop application for automated face-recognition attendance and departure, featuring multi-layer anti-spoofing (liveness detection), bilingual Arabic/English UI, encrypted biometric storage, and SQLite crash-safe persistence — running 100% locally on CPU with no cloud dependency.

---

## Key Features / أبرز المميزات

- **Offline 1:N Face Recognition:** Uses OpenCV DNN with `YuNet` (MIT) detector and `SFace` (Apache-2.0) 128-D recognizer with Top-1/Top-2 margin rules and multi-frame voting (`N >= 5`).
- **Multi-Layer Anti-Spoofing (PAD):**
  - Passive liveness detection (`MiniFASNetV2`, Apache-2.0)
  - Screen border & moiré (FFT) analysis
  - Random active head-movement challenge with 3D homography parallax verification
  - Virtual camera blocking (`OBS`, `ManyCam`, etc.) & frozen/replayed frame detection
  - Automatic station lock after repeated bypass attempts
- **Sessions & Schedules:** One-off sessions, recurring weekly timetables, automatic daily employee workdays, night shifts crossing midnight (UTC storage), grace periods, lateness tracking, and automatic closing/absence marking.
- **Bilingual UI (Arabic RTL / English LTR):** Built with `PySide6` (Qt 6, LGPL), Light & Dark themes with explicit Windows dark-mode palette support, and Arabic-capable face overlays.
- **Privacy & Security:**
  - `AES-256-GCM` encryption for face templates, reference photos, and security snapshots
  - `Argon2id` password hashing with no hardcoded default passwords (mandatory First-Run Setup)
  - Role-Based Access Control (Admin, Supervisor, Operator, Enrolled Person)
  - Hash-chained tamper-evident audit log (`HMAC`) and MAC-protected settings
  - Explicit consent tracking, minor/guardian fields, and manual opt-out workflow (inspired by Egyptian PDPL 151/2020)
- **Reports & Backups:** Dashboard analytics, per-person statistics with absence alerts, export to `XLSX`, `PDF` (with Arabic glyph shaping), and `CSV`, plus portable `scrypt`-wrapped encrypted backups (`.fabk`).
- **Offline Licensing:** Hardware-bound `Ed25519` signed licenses with trial/annual/perpetual modes and clock-rollback detection.

---

## Tech Stack / التقنيات المستخدمة

| Layer | Library / Technology |
| --- | --- |
| GUI | `PySide6-Essentials` (Qt 6 — LGPL) |
| Vision & AI | `OpenCV DNN`, `YuNet`, `SFace`, `MiniFASNetV2` (`ONNX`) |
| Database | `SQLite 3` (`WAL` mode, `synchronous=FULL`) |
| Security | `cryptography` (`AES-256-GCM`, `Ed25519`, `scrypt`), `argon2-cffi` |
| Camera Enumeration | `pygrabber`, `comtypes` (Windows DirectShow, COM STA-safe) |
| Reports | `openpyxl`, `reportlab`, `arabic-reshaper`, `python-bidi` |
| Packaging & Tests | `PyInstaller`, `pytest` |

---

## Quick Start (Run from Source) / التشغيل من الكود المصدري

```powershell
# 1. Create and activate a virtual environment
python -m venv venv
venv\Scripts\activate

# 2. Install dependencies
pip install -r requirements.txt pyinstaller pytest

# 3. Run automated tests
python -m pytest -q

# 4. Launch the application
python main.py
```

### Build Windows Executable / بناء النسخة التنفيذية

```powershell
build.bat
```

Output: `dist\FaceAttend\FaceAttend.exe`  
Verify the packaged build headlessly:

```powershell
dist\FaceAttend\FaceAttend.exe --selftest
```

> **Note:** On first launch, complete the **First-Run Setup** dialog to create your administrator account (min 10 characters mixing letters and digits/symbols) and your backup recovery password.

---

## Project Structure / هيكل المشروع

```text
faceattend/
  core/        # Biometrics, PAD, pipeline, enrollment, attendance, crypto, DB, licensing, reports
  ui/          # PySide6 MainWindow, CameraWorker, login, themes, and all application pages
models/        # Bundled ONNX models (YuNet, SFace, MiniFASNetV2)
tests/         # Automated pytest suite (test_core.py, test_vision.py)
tools/         # Field evaluation script (evaluate.py) & developer license generator
docs/          # RTM, SRS 1.2 changes, and sample CSV import template
.github/       # GitHub Actions Windows build workflow
```

---

## Documentation / التوثيق

- Arabic User Guide: [README_AR.md](README_AR.md)
- Build & Key Rotation Instructions: [BUILD.md](BUILD.md)
- SRS 1.2 Changes: [docs/SRS_1.2_changes.md](docs/SRS_1.2_changes.md)
- Requirements Traceability Matrix: [docs/RTM.md](docs/RTM.md)
- Open-Source Licenses: [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)

---

## Security Notice / تنبيه أمني

- Never commit `keys/`, `*.pem`, `*.lic`, `*.db`, `*.fabk`, or customer data to source control.
- Rotate the Ed25519 developer key pair before any commercial distribution (see [BUILD.md](BUILD.md)).

## Author / المطوّر

**Ahmed El-Zanaty (أحمد الزناتي)**  
YouTube: [@a7zanati](https://www.youtube.com/@a7zanati)
