; Inno Setup script for the CSJMU Daily Media Report.
; Build: install Inno Setup 6 (https://jrsoftware.org/isdl.php), open this file, press Ctrl+F9 (Compile).
; Result: installer\Output\CSJMU_MediaReport_Setup_2.1.4.exe
; The resulting Setup.exe copies the files and then runs Install.bat (packages, settings, service).

#define AppName "Nitya Soochna - CSJMU Daily Media Report"
#define AppVersion "2.1.4"
#define AppPublisher "Central Library, CSJM University, Kanpur"
#define SourceDir ".."

[Setup]
AppId={{7C1E7E1C-3B7E-4B1D-9B36-CSJMU-MEDIA-01}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={sd}\CSJMU_MediaReport
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=admin
OutputDir=Output
OutputBaseFilename=CSJMU_MediaReport_Setup_{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
SetupIconFile=
UninstallDisplayName={#AppName}
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion; \
  Excludes: "node_modules\*,venv\*,logs\*,installer\Output\*,python_backend\settings.json,python_backend\archive.db,python_backend\clippings\*,python_backend\pages\*,python_backend\reports\*,__pycache__\*,backup_*\*,*.pyc"

[Icons]
Name: "{group}\Dashboard"; Filename: "http://localhost:3000/"
Name: "{group}\Status"; Filename: "{app}\Status.bat"; WorkingDir: "{app}"
Name: "{group}\Run scan now"; Filename: "{app}\RunScanNow.bat"; WorkingDir: "{app}"
Name: "{group}\Fix e-mail"; Filename: "{app}\FixEmail.bat"; WorkingDir: "{app}"
Name: "{group}\Uninstall service"; Filename: "{app}\Uninstall.bat"; WorkingDir: "{app}"

[Run]
Filename: "{cmd}"; Parameters: "/c ""{app}\Install.bat"""; WorkingDir: "{app}"; \
  Description: "Run the setup now (installs Python packages, asks for e-mail settings and the admin password)"; \
  Flags: postinstall waituntilterminated

[UninstallRun]
Filename: "{cmd}"; Parameters: "/c ""{app}\Uninstall.bat"""; WorkingDir: "{app}"; Flags: runhidden; RunOnceId: "RemoveService"

[Messages]
WelcomeLabel2=This will install [name/ver] on your computer.%n%nAfter the files are copied, a black window will ask for the morning run time, the sender e-mail, its app password, the recipients and a new administrator password.%n%nKeep the previous installation folder handy: the setup can import its archive.
