@echo off
setlocal
call venv\Scripts\activate.bat 2>nul
python -m pytest -q || exit /b 1
python -m PyInstaller --noconfirm --clean FaceAttend.spec || exit /b 1
python -m PyInstaller --noconfirm --onefile --console --name LicenseGenerator tools\license_generator.py || exit /b 1
dist\FaceAttend\FaceAttend.exe --selftest
echo Done: dist\FaceAttend\FaceAttend.exe
