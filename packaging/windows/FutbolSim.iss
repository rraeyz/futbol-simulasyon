; Futbol Mac Simulasyonu - Windows kurulumu (Inno Setup 6).
; Yonetici izni istemez; kullanicinin klasorune kurar. Ilk kurulumda Python ve paketler (~150 MB) indirilir.
#define AppVersion GetEnv("APP_VERSION")

[Setup]
AppId={{6C1F3A52-9D0B-4E8F-A7C2-5B3E0D4F8A11}
AppName=Futbol Maç Simülasyonu
AppVersion={#AppVersion}
AppPublisher=İdris Avlar
DefaultDirName={localappdata}\Programs\FutbolSim
DefaultGroupName=Futbol Maç Simülasyonu
PrivilegesRequired=lowest
OutputDir=..\..\dist
OutputBaseFilename=FutbolSim-Kurulum
SetupIconFile=..\icon.ico
UninstallDisplayIcon={app}\packaging\icon.ico
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
DisableProgramGroupPage=yes

[Languages]
Name: "turkish"; MessagesFile: "compiler:Languages\Turkish.isl"

[Tasks]
Name: "desktopicon"; Description: "Masaüstüne kısayol oluştur"; GroupDescription: "Kısayollar:"

[Files]
Source: "..\..\build\app\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
Source: "..\..\build\uv.exe"; DestDir: "{app}"; Flags: ignoreversion

[Run]
Filename: "{app}\uv.exe"; Parameters: "sync --frozen --no-dev --project ""{app}"""; \
  StatusMsg: "Python ve gerekli paketler indiriliyor (ilk kurulumda birkaç dakika sürebilir)..."; \
  Flags: runhidden waituntilterminated
Filename: "{app}\.venv\Scripts\futbolsim-gui.exe"; Description: "Programı şimdi başlat"; \
  Flags: postinstall nowait skipifsilent

[Icons]
Name: "{group}\Futbol Maç Simülasyonu"; Filename: "{app}\.venv\Scripts\futbolsim-gui.exe"; \
  WorkingDir: "{app}"; IconFilename: "{app}\packaging\icon.ico"
Name: "{group}\Kaldır"; Filename: "{uninstallexe}"
Name: "{userdesktop}\Futbol Maç Simülasyonu"; Filename: "{app}\.venv\Scripts\futbolsim-gui.exe"; \
  WorkingDir: "{app}"; IconFilename: "{app}\packaging\icon.ico"; Tasks: desktopicon

[UninstallDelete]
Type: filesandordirs; Name: "{app}\.venv"
; Veriler (%LOCALAPPDATA%\FutbolSim) kaldirmada silinmez: simulasyon gecmisi ve anahtarlar korunur.
