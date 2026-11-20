@echo off
REM ============================================================
REM  MDY Call Reminder v2 - Autoarranque para TODOS los usuarios
REM  (incluidos los usuarios que se creen despues)
REM ------------------------------------------------------------
REM  Ejecutar UNA sola vez como ADMINISTRADOR.
REM  Despues, CADA usuario arranca con sus permisos normales:
REM  NINGUN agente necesita ser administrador.
REM
REM  Consejo: copia primero esta carpeta a una ruta FIJA del disco
REM  local (por ej. C:\MDYCallReminder\) y corre este .bat ahi,
REM  para que la ruta de arranque no dependa de la letra del USB.
REM ============================================================
REM Si no es admin, se re-lanza pidiendo permiso (UAC) automaticamente.
net session >nul 2>&1
if %errorlevel% neq 0 (
  echo  Pidiendo permiso de administrador...
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs" 2>nul
  if errorlevel 1 (
    echo.
    echo  No se pudo elevar. La APP igual funciona sin admin;
    echo  solo no queda el arranque para TODOS los usuarios.
    echo.
    pause
  )
  exit /b
)
set "EXE=%~dp0MDYCallReminderV2Watchdog.exe"
if not exist "%EXE%" (
  echo  No encuentro %EXE%
  echo  Deja este .bat junto a MDYCallReminderV2Watchdog.exe
  pause
  exit /b 1
)
reg add "HKLM\Software\Microsoft\Windows\CurrentVersion\Run" /v "MDYCallReminderV2" /t REG_SZ /d "\"%EXE%\"" /f
if errorlevel 1 ( echo  Error al escribir el registro. & pause & exit /b 1 )
echo.
echo  Listo. Arranca para TODOS los usuarios al iniciar sesion.
echo  Apunta a: %EXE%
echo.
pause
