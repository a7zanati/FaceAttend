"""Entry point: python -m faceattend  [--selftest]"""
from __future__ import annotations

import logging
import sys
import traceback


def selftest() -> int:
    """Headless check used by the build: models, crypto, DB, integrity."""
    import os
    import tempfile
    from pathlib import Path
    import numpy as np
    from .core.context import AppContext
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            for sub in ("logs", "photos", "snapshots", "backups", "exports"):
                (Path(td) / sub).mkdir()
            ctx = AppContext(Path(td))
            warnings = ctx.startup_checks()
            ctx.load_models()
            img = np.zeros((480, 640, 3), np.uint8)
            faces = ctx.engine.detect(img)
            ok, _ = ctx.audit.verify()
            extra = ""
            for arg in sys.argv[sys.argv.index("--selftest") + 1:]:
                import cv2
                im = cv2.imdecode(np.fromfile(arg, np.uint8), cv2.IMREAD_COLOR)
                fs = ctx.engine.detect(im)
                if len(fs) == 1:
                    extra += f" | {Path(arg).name}: live={ctx.pad.live_score(im, fs[0]):.3f}"
                else:
                    extra += f" | {Path(arg).name}: faces={len(fs)}"
            msg = ("selftest integrity_ok=%s warnings=%s faces_on_blank=%d audit_ok=%s license=%s hwid=%s" % (
                ctx.integrity_ok, warnings, len(faces), ok, ctx.license.status().state, ctx.license.hwid[:12])) + extra
            if sys.stdout is not None:
                print(msg)
            if os.environ.get("FACEATTEND_SELFTEST_OUT"):
                Path(os.environ["FACEATTEND_SELFTEST_OUT"]).write_text(msg, encoding="utf-8")
            ctx.db.close()
            for h in list(logging.getLogger().handlers):
                h.close(); logging.getLogger().removeHandler(h)
            return 0 if ctx.integrity_ok and ok else 1
    except Exception:
        err = traceback.format_exc()
        if sys.stderr is not None:
            sys.stderr.write(err)
        if os.environ.get("FACEATTEND_SELFTEST_OUT"):
            Path(os.environ["FACEATTEND_SELFTEST_OUT"]).write_text("ERROR:\n" + err, encoding="utf-8")
        return 1


def main() -> int:
    if "--selftest" in sys.argv:
        return selftest()
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QFont
    from PySide6.QtWidgets import QApplication, QMessageBox
    from .config import APP_TITLE_EN
    from .core.context import AppContext
    from .i18n import T, is_rtl, set_language
    from .ui import style
    from .ui.login import FirstRunDialog, LoginDialog
    from .ui.main_window import MainWindow

    app = QApplication(sys.argv)
    app.setApplicationName(APP_TITLE_EN)
    app.setStyle("Fusion")
    app.setFont(QFont("Segoe UI", 10))

    def excepthook(t, v, tb):
        logging.getLogger("faceattend").error("".join(traceback.format_exception(t, v, tb)))
        QMessageBox.critical(None, "Error", f"{v}")
    sys.excepthook = excepthook

    try:
        ctx = AppContext()
    except Exception as e:
        QMessageBox.critical(None, "FaceAttend", f"Cannot open data store:\n{e}")
        return 2
    set_language(ctx.settings.get("language"))
    app.setLayoutDirection(Qt.RightToLeft if is_rtl() else Qt.LeftToRight)
    style.apply(app, ctx.settings.get("theme"))
    warnings = ctx.startup_checks()
    if any(w.startswith("audit_chain") for w in warnings):
        QMessageBox.warning(None, "FaceAttend", T("تحذير: تم اكتشاف تعديل في سجل التدقيق.", "Warning: audit log tampering detected."))
    if "settings_tampered" in warnings:
        QMessageBox.warning(None, "FaceAttend", T("تم اكتشاف تعديل غير مصرح في الإعدادات وأُعيدت للقيم الآمنة.",
                                                  "Unauthorized settings change detected; safe defaults restored."))
    if not ctx.users.any_admin():
        if FirstRunDialog(ctx).exec() != FirstRunDialog.Accepted:
            return 0
        set_language(ctx.settings.get("language"))
        app.setLayoutDirection(Qt.RightToLeft if is_rtl() else Qt.LeftToRight)
    while True:
        dlg = LoginDialog(ctx)
        if dlg.exec() != LoginDialog.Accepted or not dlg.user:
            break
        win = MainWindow(ctx, dlg.user)
        win.relogin = False
        win.show()
        app.exec()
        if not getattr(win, "relogin", False):
            break
    try:
        ctx.db.close()
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
