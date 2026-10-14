@echo off
REM =====================================================
REM BUILD MDY CALL REMINDER - genera un .exe unico
REM =====================================================

REM Se posiciona en la carpeta donde está este .bat, sin importar
REM desde dónde se haya lanzado (evita el problema de System32)
cd /d "%~dp0"

echo Carpeta de trabajo: %cd%
echo.
echo IMPORTANTE: este script NO debe ejecutarse como administrador.
echo Si lo abriste con "Ejecutar como administrador", cierralo y
echo hazle doble clic normal.
echo.
echo Instalando dependencias...
REM customtkinter queda fijado a una version concreta (no "la ultima que
REM haya en ese momento"): versiones mas nuevas mostraron un TclError
REM intermitente ("invalid command name") al reconstruir pantallas
REM completas (login, dashboard) justo despues de destruir muchos widgets
REM de la pantalla anterior - version elegida por ser una release estable
REM y ampliamente usada de la serie 5.x.
pip install pyinstaller "customtkinter==5.2.2" sounddevice numpy pystray pillow pywin32 psutil pycaw comtypes PyAudioWPatch cryptography supabase xlrd openpyxl

echo.
echo Verificando supabase_config.json y crypto.key ...
python tools\verificar_config.py
if errorlevel 1 (
  echo.
  echo Build cancelado: corrige el error de arriba y vuelve a correr este .bat
  pause
  exit /b 1
)

echo.
echo Compilando mdy_call_reminder.py ...
pyinstaller --noconfirm --clean --onefile --windowed ^
  --name "MDYCallReminder" ^
  --icon "assets\icon.ico" ^
  --add-data "crypto.key;." ^
  --add-data "assets\tabler-icons.ttf;assets" ^
  --add-data "assets\icon.ico;assets" ^
  --add-data "assets\tray-icon-256-transparent.png;assets" ^
  --add-data "assets\logotipo-horizontal.png;assets" ^
  --add-data "assets\Archivo-Regular.ttf;assets" ^
  --add-data "assets\Archivo-SemiBold.ttf;assets" ^
  --add-data "assets\Archivo-ExtraBold.ttf;assets" ^
  --add-data "assets\medallas;assets\medallas" ^
  --collect-data customtkinter ^
  mdy_call_reminder.py

echo.
echo Compilando mdy_watchdog.py ...
pyinstaller --noconfirm --clean --onefile --windowed ^
  --name "MDYWatchdog" ^
  --icon "assets\icon.ico" ^
  mdy_watchdog.py

echo.
echo Listo. Los .exe quedaron en la carpeta dist\
pause
