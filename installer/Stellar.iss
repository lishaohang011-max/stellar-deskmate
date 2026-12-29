#ifndef PayloadDir
  #error Set PayloadDir to the prepared app directory.
#endif

[Setup]
AppId={{49E4FE46-BDCD-4FC9-9482-9638FF0B7C3C}
AppName=Stellar
AppVersion=0.1.0
AppPublisher=Stellar contributors
AppPublisherURL=https://github.com/lishaohang011-max/stellar-deskmate
DefaultDirName={localappdata}\Programs\Stellar
DefaultGroupName=Stellar
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
UninstallDisplayIcon={app}\Stellar.exe
SetupIconFile={#PayloadDir}\native\Stellar.ico
OutputBaseFilename=Stellar-Setup-0.1.0-win-x64
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Files]
Source: "{#PayloadDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Stellar"; Filename: "{app}\Stellar.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\Stellar"; Filename: "{app}\Stellar.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\Stellar.exe"; Description: "Launch Stellar"; Flags: nowait postinstall skipifsilent
