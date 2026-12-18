; Parto — Windows x64 Installer Script (Inno Setup 6)
; UTF-8 with BOM (required by Inno Setup 6 for Unicode display name: Parto — پرتو).
; Do NOT hardcode a release version here. Pass /DAppVersion=X.Y.Z via build.ps1 or ISCC.exe.

#ifndef AppVersion
  #error "AppVersion must be defined (example: ISCC /DAppVersion=X.Y.Z parto.iss)"
#endif

#ifndef SourceDir
  #define SourceDir "..\..\dist\Parto"
#endif

#ifndef OutputDir
  #define OutputDir "..\..\dist\release"
#endif

#ifndef AppIcon
  #define AppIcon "parto.ico"
#endif

#ifndef LicenseFile
  #define LicenseFile "..\..\LICENSE"
#endif

#define AppName "Parto"
#define AppDisplayName "Parto — پرتو"
#define AppPublisher "Ali Kamrani"
#define AppURL "https://github.com/MRThugh/Parto"
#define AppExeName "Parto.exe"

[Setup]
; Permanent GUID so upgrades cleanly replace earlier Parto installations
AppId={{8E3C6B2A-4D71-4F9A-B15E-9A7C2F5D8E14}
AppName={#AppName}
AppVerName={#AppDisplayName} {#AppVersion}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}/issues
AppUpdatesURL={#AppURL}/releases
AppComments=Fast, modern, and lightweight desktop image editor

; Windows 10/11 x64 only
MinVersion=10.0
#if VER >= 0x06030000
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
#else
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
#endif

; Allow system-wide install (Program Files) or per-user override (AppData\Local\Programs)
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=dialog commandline
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableDirPage=no
DisableProgramGroupPage=auto
AllowNoIcons=yes

LicenseFile={#LicenseFile}
OutputDir={#OutputDir}
OutputBaseFilename=Parto-Setup-{#AppVersion}-Windows-x64
SetupIconFile={#AppIcon}

; Uninstaller & Add/Remove Programs metadata
UninstallDisplayName={#AppDisplayName}
UninstallDisplayIcon={app}\{#AppExeName}
CreateUninstallRegKey=yes
CloseApplications=yes
RestartApplications=no
ChangesEnvironment=no

; Compression & UI
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
DisableWelcomePage=no

; Windows PE file version metadata on the Setup executable
VersionInfoVersion={#AppVersion}.0
VersionInfoCompany={#AppPublisher}
VersionInfoDescription=Parto — Lightweight Desktop Image Editor Installer
VersionInfoProductName={#AppDisplayName}
VersionInfoProductVersion={#AppVersion}
VersionInfoCopyright=Copyright (c) {#AppPublisher}. MIT License.
VersionInfoOriginalFileName=Parto-Setup-{#AppVersion}-Windows-x64.exe

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#SourceDir}\{#AppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceDir}\*"; DestDir: "{app}"; Excludes: "{#AppExeName}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"; Comment: "Parto — Lightweight Desktop Image Editor"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon; Comment: "Parto — Lightweight Desktop Image Editor"

[Run]
Filename: "{app}\{#AppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(AppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Clean up only transient bytecode inside the install folder; never touch user data under %USERPROFILE%\.parto or %LOCALAPPDATA%\Parto
Type: filesandordirs; Name: "{app}\_internal\__pycache__"
