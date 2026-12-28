[Setup]
AppName=FaceAttend
AppVersion=1.2.0
AppPublisher=Ahmed El-Zanaty
AppPublisherURL=https://www.youtube.com/@a7zanati
DefaultDirName={autopf}\FaceAttend
DefaultGroupName=FaceAttend
OutputBaseFilename=FaceAttend_Setup_1.2.0
Compression=lzma2
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
SetupIconFile=assets\app.ico
UninstallDisplayIcon={app}\FaceAttend.exe
[Languages]
Name: "arabic"; MessagesFile: "compiler:Languages\Arabic.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"
[Files]
Source: "dist\FaceAttend\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
Source: "README_AR.md"; DestDir: "{app}"
[Icons]
Name: "{group}\FaceAttend"; Filename: "{app}\FaceAttend.exe"
Name: "{autodesktop}\FaceAttend"; Filename: "{app}\FaceAttend.exe"
[Run]
Filename: "{app}\FaceAttend.exe"; Description: "Run FaceAttend"; Flags: nowait postinstall skipifsilent
; User data in %LOCALAPPDATA%\FaceAttend is intentionally NOT removed on uninstall.
