; mybooks-desktop Inno Setup 安装器。
;
; 输入 = tools/stage_release.py 组装好的单一目录（默认 dist\stage）：
;   MyBooks.exe                  Tauri 壳
;   backend\mybooks-backend.exe  PyInstaller onedir（含 shim / webserver / app dist）
;   calibre\...                  calibre portable（未修改的独立程序，GPL-3.0）
;   ffmpeg\ffmpeg.exe
;   licenses\...                 GPL-3.0 全文 / 第三方来源说明
;
; 编译（CI）：
;   ISCC.exe /DMyAppVersion=0.1.0 /DSourceDir=<abs dist\stage> installer\mybooks-desktop.iss
;
; 数据目录 = {app}\data，书库 = {app}\library（安装目录下，首启向导不再询问路径；
; 卸载只保留这两个运行时目录，[Files] 装进去的文件仍按 Inno 日志清理）。

#ifndef MyAppVersion
  #define MyAppVersion "0.1.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\dist\stage"
#endif

#define MyAppName "MyBooks Desktop"
#define MyAppPublisher "PoxenStudio"
#define MyAppURL "https://mybooks.top"
#define MyAppExeName "MyBooks.exe"

[Setup]
AppId={{6F1B8C2E-4D3A-4C9B-9E27-0A5B4C8D1E63}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
DefaultDirName={localappdata}\Programs\MyBooks
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist\installer
OutputBaseFilename=MyBooks-Desktop-Setup-{#MyAppVersion}
SetupIconFile=mybooks.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
MinVersion=10.0.19041

[Languages]
; Inno 官方安装包不带简体中文，ChineseSimplified.isl 从 jrsoftware/issrc 取来随仓
Name: "chinesesimplified"; MessagesFile: "ChineseSimplified.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Dirs]
; 数据与书库固定放安装目录下；uninsneveruninstall 只保护目录本身，
; 运行时生成的内容本来就不在 Inno 卸载日志里，不会被卸载器删除。
Name: "{app}\data"; Flags: uninsneveruninstall
Name: "{app}\library"; Flags: uninsneveruninstall

[Files]
Source: "{#SourceDir}\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceDir}\backend\*"; DestDir: "{app}\backend"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#SourceDir}\calibre\*"; DestDir: "{app}\calibre"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#SourceDir}\ffmpeg\*"; DestDir: "{app}\ffmpeg"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#SourceDir}\licenses\*"; DestDir: "{app}\licenses"; Flags: ignoreversion recursesubdirs

[Icons]
Name: "{userdesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Comment: "启动 MyBooks"
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Comment: "启动 MyBooks"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
; 先结束托盘/后端/calibre-server，避免文件占用导致卸载残留
Filename: "{sys}\taskkill.exe"; Parameters: "/IM {#MyAppExeName} /F"; Flags: runhidden; RunOnceId: "KillShell"
Filename: "{sys}\taskkill.exe"; Parameters: "/IM mybooks-backend.exe /F"; Flags: runhidden; RunOnceId: "KillBackend"
Filename: "{sys}\taskkill.exe"; Parameters: "/IM calibre-server.exe /F"; Flags: runhidden; RunOnceId: "KillCalibre"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\backend"
Type: filesandordirs; Name: "{app}\calibre"
Type: filesandordirs; Name: "{app}\ffmpeg"

[Code]
// calibre 7.6 的 portable 目录/资源文件很多，安装进度显示更友好一些
procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    Log('MyBooks Desktop installed to ' + ExpandConstant('{app}'));
end;
