; Instalador de Ojeada para Windows 10 y 11 (Inno Setup 6)
;   iscc /DAppVersion=0.5.1 packaging\windows\ojeada.iss
; Espera el programa ya empaquetado por PyInstaller en dist\Ojeada.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{D12D4AB6-96D2-475C-AF5F-71A3873A1494}
AppName=Ojeada
AppVersion={#AppVersion}
AppVerName=Ojeada {#AppVersion}
AppPublisher=Cuco R. Estampa
AppPublisherURL=mailto:empunto@hotmail.com
AppContact=empunto@hotmail.com
AppComments=Lector y editor de PDF inspirado en Skim
AppCopyright=© 2026 Cuco R. Estampa · GPL 3
DefaultDirName={autopf}\Ojeada
DefaultGroupName=Ojeada
DisableProgramGroupPage=yes
LicenseFile=..\..\COPYING
OutputDir=..\..\dist-installer
OutputBaseFilename=Ojeada-{#AppVersion}-Windows-instalador
SetupIconFile=ojeada.ico
UninstallDisplayIcon={app}\Ojeada.exe
UninstallDisplayName=Ojeada {#AppVersion}
Compression=lzma2/max
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
WizardStyle=modern
ChangesAssociations=yes
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=dialog
CloseApplications=yes
VersionInfoVersion={#AppVersion}
VersionInfoDescription=Instalador de Ojeada

[Languages]
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "Crear un acceso directo en el escritorio"; GroupDescription: "Accesos directos:"
Name: "pdfassoc"; Description: "Añadir Ojeada a «Abrir con» para los archivos PDF"; GroupDescription: "Archivos PDF:"

[Files]
Source: "..\..\dist\Ojeada\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Ojeada"; Filename: "{app}\Ojeada.exe"; Comment: "Lector y editor de PDF"
Name: "{autodesktop}\Ojeada"; Filename: "{app}\Ojeada.exe"; Tasks: desktopicon

[Registry]
Root: HKA; Subkey: "Software\Classes\Ojeada.PDF"; ValueType: string; ValueName: ""; ValueData: "Documento PDF"; Flags: uninsdeletekey; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\Ojeada.PDF\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\Ojeada.exe,0"; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\Ojeada.PDF\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\Ojeada.exe"" ""%1"""; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\.pdf\OpenWithProgids"; ValueType: string; ValueName: "Ojeada.PDF"; ValueData: ""; Flags: uninsdeletevalue; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\Applications\Ojeada.exe"; ValueType: string; ValueName: "FriendlyAppName"; ValueData: "Ojeada"; Flags: uninsdeletekey; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\Applications\Ojeada.exe\SupportedTypes"; ValueType: string; ValueName: ".pdf"; ValueData: ""; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\Applications\Ojeada.exe\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\Ojeada.exe"" ""%1"""; Tasks: pdfassoc

[Run]
Filename: "{app}\Ojeada.exe"; Description: "Abrir Ojeada ahora"; Flags: nowait postinstall skipifsilent
