; GovShield Pilot - Windows installer (Inno Setup 6).
; Build:  BUILD_INSTALLER.bat   (after BUILD_WINDOWS.bat finished).
; Per-user install, no administrator rights needed. ASCII only on purpose.

#define AppName "GovShield Pilot"
#define AppVersion "0.3.0-pilot"
#define DistDir "..\.govshield-pilot-dist\GovShield"

[Setup]
AppId={{6F1B7C52-3D2E-4C7A-9B0E-5A7D1E0A4C11}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=GovShield team
DefaultDirName={localappdata}\Programs\GovShield
DefaultGroupName=GovShield
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\.govshield-pilot-dist
OutputBaseFilename=GovShield-Setup
SetupIconFile=govshield.ico
UninstallDisplayIcon={app}\govshield.ico
Compression=lzma2/max
SolidCompression=yes
; The app is bigger than 2 GiB, so the installer is GovShield-Setup.exe + GovShield-Setup-1.bin, -2.bin ...
; Send ALL of them together (same folder). With a smaller app, DiskSpanning=no gives one single exe.
DiskSpanning=yes
WizardStyle=modern
UninstallDisplayName={#AppName}
DisableDirPage=yes
DisableReadyPage=yes
DisableWelcomePage=yes
DisableFinishedPage=yes

[Files]
Source: "{#DistDir}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "THIRD_PARTY_NOTICES.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "govshield.ico"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Start GovShield"; Filename: "{app}\RUN_GOVSHIELD.bat"; WorkingDir: "{app}"; IconFilename: "{app}\govshield.ico"
Name: "{group}\Chrome extension folder"; Filename: "{app}\ChromeExtension"
Name: "{group}\Uninstall GovShield"; Filename: "{uninstallexe}"

[UninstallDelete]
; the access token lives here; remove it with the app
Type: filesandordirs; Name: "{localappdata}\GovShield"

[Run]
Filename: "{app}\RUN_GOVSHIELD.bat"; WorkingDir: "{app}"; Flags: nowait shellexec skipifsilent
