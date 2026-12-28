# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_submodules
hidden = collect_submodules("pygrabber") + collect_submodules("comtypes") + ["argon2", "_argon2_cffi_bindings", "_cffi_backend"]
a = Analysis(["main.py"], pathex=["."], binaries=[],
             datas=[("models", "models"), ("manifest.json", "."), ("THIRD_PARTY_LICENSES.md", ".")],
             hiddenimports=hidden, excludes=["tkinter", "matplotlib", "PySide6.QtWebEngineCore", "PySide6.Qt3DCore", "pytest"],
             noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="FaceAttend", console=False, icon="assets/app.ico",
          version="version_info.txt", upx=False)
coll = COLLECT(exe, a.binaries, a.datas, upx=False, name="FaceAttend")
