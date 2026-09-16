; =====================================================
; MDY CALL REMINDER - Instalador con Inno Setup
; =====================================================
; 1. Descarga Inno Setup (gratis): https://jrsoftware.org/isdl.php
; 2. Abre este archivo .iss con Inno Setup Compiler
; 3. Presiona "Compile" (Ctrl+F9)
; 4. Obtendrás un único archivo: MDYCallReminder_Setup.exe
;
; IMPORTANTE: antes de compilar este .iss, primero corre build_exe.bat
; para generar dist\MDYCallReminder.exe y dist\MDYWatchdog.exe, y asegurate
; de tener call_reminder_auth.json y crypto.key en esta misma carpeta.
;
; supabase_config.json (migracion a Supabase en curso, ver
; MIGRACION_SUPABASE.md) es OPCIONAL: si esta en esta misma carpeta al
; compilar, el instalador lo copia igual que los otros 2 archivos; si no
; esta, el instalador compila igual (la app sigue funcionando 100% con
; Sheets, sin esa doble escritura).
; =====================================================

#define MyAppName "MDY Call Reminder"
#define MyAppVersion "1.0"
#define MyAppPublisher "MDY"

[Setup]
AppId={{8C2B6F2B-1A4E-4E2D-9C7B-MDYCALLREMINDER}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\MDYCallReminder
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputBaseFilename=MDYCallReminder_Setup
Compression=lzma
SolidCompression=yes
PrivilegesRequired=admin
ArchitecturesInstallIn64BitMode=x64

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Files]
Source: "dist\MDYCallReminder.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "dist\MDYWatchdog.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "call_reminder_auth.json"; DestDir: "{app}"; Flags: ignoreversion
Source: "crypto.key"; DestDir: "{app}"; Flags: ignoreversion
Source: "supabase_config.json"; DestDir: "{app}"; Flags: ignoreversion skipifsourcedoesntexist
Source: "assets\tabler-icons.ttf"; DestDir: "{app}\assets"; Flags: ignoreversion
Source: "assets\icon.ico"; DestDir: "{app}\assets"; Flags: ignoreversion
Source: "assets\tray-icon-256-transparent.png"; DestDir: "{app}\assets"; Flags: ignoreversion
Source: "assets\logotipo-horizontal.png"; DestDir: "{app}\assets"; Flags: ignoreversion
Source: "assets\Archivo-Regular.ttf"; DestDir: "{app}\assets"; Flags: ignoreversion
Source: "assets\Archivo-SemiBold.ttf"; DestDir: "{app}\assets"; Flags: ignoreversion
Source: "assets\Archivo-ExtraBold.ttf"; DestDir: "{app}\assets"; Flags: ignoreversion

[Icons]
Name: "{group}\MDY Call Reminder"; Filename: "{app}\MDYWatchdog.exe"; IconFilename: "{app}\assets\icon.ico"
Name: "{autodesktop}\MDY Call Reminder"; Filename: "{app}\MDYWatchdog.exe"; IconFilename: "{app}\assets\icon.ico"

[Run]
; Inicia el watchdog automáticamente al terminar la instalación
Filename: "{app}\MDYWatchdog.exe"; Description: "Iniciar MDY Call Reminder"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: files; Name: "{app}\mdy_config.json"
Type: files; Name: "{app}\mdy_close.flag"

[UninstallRun]
; La app escribe su propia entrada de autoarranque en el registro
; (HKCU\...\Run) en tiempo de ejecucion, no via el instalador, asi que
; Inno Setup no la conoce para borrarla solo. Sin esto, al desinstalar
; queda una entrada de arranque apuntando a un MDYWatchdog.exe que ya no
; existe, y Windows muestra un error de "CreateProcess fallo" en el
; siguiente inicio de sesion.
Filename: "reg.exe"; Parameters: "delete ""HKCU\Software\Microsoft\Windows\CurrentVersion\Run"" /v MDYCallReminder /f"; Flags: runhidden; RunOnceId: "MDYCallReminderDelAutorun"
