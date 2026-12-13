#define MyAppName "棱声"
#define MyAppNameEn "Prismdub"
#define MyAppVersion "1.4.0"
#define MyAppPublisher "棱声"
#define MyAppExeName "YanyiStudio.exe"

[Setup]
AppId={{8F3C1A2B-6D74-4E91-9B2A-17C4E8D5A6F0}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
DisableWelcomePage=yes
UsePreviousAppDir=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=棱声-安装包
SetupIconFile=app.ico
UninstallDisplayName={#MyAppName}
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SetupMutex=YanyiStudio.SetupMutex
CloseApplications=yes
RestartApplications=no
RestartIfNeededByRun=no
MinVersion=10.0
LanguageDetectionMethod=uilanguage

[Languages]
Name: "chinesesimplified"; MessagesFile: "ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加图标"; Flags: checkedonce

[Files]
; 注意：ffmpeg/ffprobe 由 lipsync.spec 打进 dist\YanyiStudio\_internal\bin\，
; 这里递归整目录拷贝即可随包分发，无需单独声明（见 P0-2）。
Source: "..\dist\YanyiStudio\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\YanyiStudio\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Comment: "批量多语译制工作台"
Name: "{group}\卸载 {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon; Comment: "双击打开棱声"

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "立即运行棱声"; Flags: nowait postinstall skipifsilent
