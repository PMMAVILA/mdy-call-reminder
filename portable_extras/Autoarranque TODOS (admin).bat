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
net session >nul 2>&1
if errorlevel 1 (
  echo.
  echo  Debes ejecutarlo como ADMINISTRADOR:
  echo  clic derecho  ^>  "Ejecutar como administrador".
  echo.
  pause
  exit /b 1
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
