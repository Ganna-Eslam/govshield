#ifndef AppVersion
#define AppVersion "0.1.4"
#endif

[Setup]
AppId={{7C0E5B1A-3D84-4F6B-9A12-5E8D2C47B9F3}
AppName=GovShield
AppVersion={#AppVersion}
AppPublisher=GovShield team
DefaultDirName={localappdata}\GovShield
DefaultGroupName=GovShield
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
Compression=lzma2
SolidCompression=yes
OutputDir=out
OutputBaseFilename=GovShield-Setup
WizardStyle=modern

[Files]
Source: "stage\GovShield\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autodesktop}\GovShield"; Filename: "{app}\GovShield.exe"; WorkingDir: "{app}"
Name: "{group}\GovShield"; Filename: "{app}\GovShield.exe"; WorkingDir: "{app}"
Name: "{group}\GovShield Chrome extension folder"; Filename: "{app}\ChromeExtension"

[Run]
Filename: "{app}\GovShield.exe"; WorkingDir: "{app}"; Description: "Start GovShield now"; Flags: nowait postinstall skipifsilent
Filename: "{app}\ChromeExtension"; Description: "Open the extension folder (Chrome needs it once)"; Flags: shellexec nowait postinstall skipifsilent
Filename: "chrome.exe"; Parameters: "chrome://extensions"; Description: "Open Chrome extensions page (Developer mode, then Load unpacked)"; Flags: nowait postinstall skipifsilent shellexec
