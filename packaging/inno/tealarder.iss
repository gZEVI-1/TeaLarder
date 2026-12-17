; Tea Larder: установщик Windows-сборки (Inno Setup 6/7).
; Собирается scripts/build_installer.py после scripts/build_exe.py --skip-onefile.

#define MyAppName "Чайная кладовая"
#define MyAppExeName "TeaLarder.exe"
#define MyAppPublisher "gZEVI-1"
#define MyAppURL "https://github.com/gZEVI-1/TeaLarder"
#ifndef MyAppVersion
  #define MyAppVersion "1.0.3alpha"
#endif
#ifndef MyAppVersionQuad
  #define MyAppVersionQuad "1.0.3.0"
#endif
#define BuildDir "..\..\.build\exe\onedir\dist\TeaLarder"

[Setup]
AppId=TeaLarder
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
DefaultDirName={autopf}\TeaLarder
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
; Всегда показывать выбор папки. При auto Inno Setup скрывает страницу,
; если уже установлена версия с тем же AppId, и берёт папку прошлой установки.
DisableDirPage=no
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=commandline
OutputDir=..\..\Releases\{#MyAppVersion}
OutputBaseFilename=TeaLarder-{#MyAppVersion}-setup
SetupIconFile=..\pyinstaller\tealarder.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName} {#MyAppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
CloseApplications=yes
RestartApplications=no
UsePreviousAppDir=yes
UsePreviousTasks=yes
VersionInfoVersion={#MyAppVersionQuad}
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription={#MyAppName} setup
VersionInfoTextVersion={#MyAppVersion}
VersionInfoProductName={#MyAppName}
VersionInfoProductVersion={#MyAppVersionQuad}
VersionInfoProductTextVersion={#MyAppVersion}
SetupLogging=yes

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "Создать ярлык на рабочем столе"; GroupDescription: "Дополнительно:"; Flags: unchecked

[Dirs]
; База, медиа, журналы и config.json лежат в папке установки, а не в AppData.
Name: "{app}\data"

[Files]
Source: "{#BuildDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; При обновлении убираем старые файлы PyInstaller, чтобы не смешивать версии.
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Запустить {#MyAppName}"; Flags: nowait postinstall skipifsilent

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    // В тихом режиме данные не удаляем: решение принимает администратор.
    if UninstallSilent then
      Exit;
    DataDir := ExpandConstant('{app}\data');
    if DirExists(DataDir) then
    begin
      if MsgBox(
        'Удалить базу данных, фотографии и настройки?' + #13#10 +
        'Если ответить «Нет», папка data останется на диске.',
        mbConfirmation, MB_YESNO or MB_DEFBUTTON2
      ) = IDYES then
        DelTree(DataDir, True, True, True);
    end;
  end;
end;
