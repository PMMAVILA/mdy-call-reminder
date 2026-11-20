@echo off
REM  Quita el autoarranque para todos los usuarios (HKLM).
REM  Ejecutar como ADMINISTRADOR.
net session >nul 2>&1
if %errorlevel% neq 0 (
  echo  Pidiendo permiso de administrador...
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs" 2>nul
  exit /b
)
reg delete "HKLM\Software\Microsoft\Windows\CurrentVersion\Run" /v "MDYCallReminderV2" /f
echo.
echo  Autoarranque para todos los usuarios quitado.
pause
