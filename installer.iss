; =====================================================
; MDY Call Reminder v2 - Instalador con Inno Setup
; =====================================================
; 1. Primero corre build_exe.bat para generar dist\MDYCallReminderV2.exe
;    y dist\MDYCallReminderV2Watchdog.exe
; 2. Descarga Inno Setup (gratis): https://jrsoftware.org/isdl.php
; 3. Abre este .iss con Inno Setup Compiler y presiona Compile (Ctrl+F9)
; 4. Obtendras: MDYCallReminderV2_Setup.exe
;
; El v2 no usa crypto.key ni supabase: los .exe (onefile) ya traen todo
; dentro. No guarda datos de clientes/agentes.
; =====================================================

#define MyAppName "MDY Call Reminder v2"
#define MyAppVersion "2.0"
#define MyAppPublisher "MDY"
#define AppExe "MDYCallReminderV2.exe"
#define WatchdogExe "MDYCallReminderV2Watchdog.exe"

[Setup]
AppId={{A1D2C3B4-2V02-4A1B-9C7B-MDYCALLREMINDERV2}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\MDYCallReminderV2
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputBaseFilename=MDYCallReminderV2_Setup
Compression=lzma
SolidCompression=yes
PrivilegesRequired=admin
ArchitecturesInstallIn64BitMode=x64

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "autostart"; Description: "Iniciar automaticamente con Windows (para TODOS los usuarios, incluidos los nuevos)"; GroupDescription: "Opciones:"

[Dirs]
; Carpeta de configuracion COMPARTIDA (base para todos los usuarios, incl. nuevos)
Name: "{commonappdata}\MDYCallReminderV2"

[Files]
Source: "dist\{#AppExe}"; DestDir: "{app}"; Flags: ignoreversion
Source: "dist\{#WatchdogExe}"; DestDir: "{app}"; Flags: ignoreversion
; Preset OPCIONAL: si dejas un deploy\config.json (exportado desde la app), se
; instala como base para TODOS los usuarios. Si no existe, se omite sin error.
Source: "deploy\config.json"; DestDir: "{commonappdata}\MDYCallReminderV2"; \
  Flags: ignoreversion skipifsourcedoesntexist

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#WatchdogExe}"
Name: "{group}\Desinstalar {#MyAppName}"; Filename: "{uninstallexe}"

; Autoarranque para TODOS los usuarios (HKLM): el instalador corre elevado, el
; agente no necesita admin. Solo se escribe si el usuario marca la tarea.
[Registry]
Root: HKLM; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; \
  ValueType: string; ValueName: "MDYCallReminderV2"; \
  ValueData: """{app}\{#WatchdogExe}"""; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\{#WatchdogExe}"; Description: "Iniciar ahora"; Flags: nowait postinstall skipifsilent
