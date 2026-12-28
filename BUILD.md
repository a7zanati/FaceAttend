# Build instructions (Windows 10/11 x64)

```bat
py -3.11 -m venv venv
venv\Scripts\pip install -r requirements.txt pyinstaller==6.11.1 pytest
venv\Scripts\python -m pytest -q
build.bat
```
Output: `dist\FaceAttend\FaceAttend.exe` (one-folder) and `dist\LicenseGenerator.exe` (developer only).
Optional installer: compile `installer.iss` with Inno Setup 6.
Optional code signing: `signtool sign /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 dist\FaceAttend\FaceAttend.exe`

## Rotate the developer key (mandatory before commercial distribution)
```bat
venv\Scripts\python tools\license_generator.py init --keys D:\offline\keys
copy D:\offline\keys\license_key.py faceattend\core\license_key.py
venv\Scripts\python tools\license_generator.py manifest --keys D:\offline\keys --models models --out manifest.json
build.bat
```
Keep `private_key.pem` offline (USB / password manager). Anyone who has it can issue licenses.

## Issue a license
Easiest: double-click LicenseGenerator.exe (keep the `keys` folder next to it) and answer the questions.
Command-line alternative:
```bat
LicenseGenerator.exe issue --keys D:\offline\keys --customer "School X" --hwid XXXXX-XXXXX-XXXXX-XXXXX --type trial --days 14 --max-persons 20 --max-records 500 --out schoolx.lic
LicenseGenerator.exe issue --keys D:\offline\keys --customer "School X" --hwid XXXXX-... --type annual --days 365 --out schoolx.lic
LicenseGenerator.exe issue --keys D:\offline\keys --customer "School X" --hwid XXXXX-... --type full --out schoolx.lic
```

## Field evaluation
`python tools/evaluate.py --data D:\eval` (see docstring for folder layout) reports FPIR/FNIR and APCER/BPCER.
