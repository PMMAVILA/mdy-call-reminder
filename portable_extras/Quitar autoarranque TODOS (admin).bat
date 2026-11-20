@echo off
REM  Quita el autoarranque para todos los usuarios (HKLM).
REM  Ejecutar como ADMINISTRADOR.
net session >nul 2>&1
if errorlevel 1 (
  echo  Ejecutalo como ADMINISTRADOR (clic derecho ^> Ejecutar como administrador).
  pause
  exit /b 1
)
reg delete "HKLM\Software\Microsoft\Windows\CurrentVersion\Run" /v "MDYCallReminderV2" /f
echo.
echo  Autoarranque para todos los usuarios quitado.
pause
