@echo off
REM =====================================================
REM BUILD MDY Call Reminder v2 - genera los .exe (app + watchdog)
REM =====================================================
REM Ejecutar en una PC Windows (PyInstaller no cross-compila).
REM NO abrir "como administrador": doble clic normal.
REM =====================================================
cd /d "%~dp0"
echo Carpeta de trabajo: %cd%
echo.

echo Instalando dependencias...
pip install pyinstaller sounddevice numpy pywin32 psutil pycaw comtypes PyAudioWPatch webrtcvad-wheels
if errorlevel 1 (
  echo.
  echo Error instalando dependencias. Revisa pip/python y reintenta.
  pause
  exit /b 1
)

echo.
echo === Compilando MDYCallReminderV2 (app) ===
pyinstaller --noconfirm --clean --onefile --windowed ^
  --name "MDYCallReminderV2" ^
  --icon "v2\assets\icon.ico" ^
  --add-data "v2\assets\Archivo-Regular.ttf;v2\assets" ^
  --add-data "v2\assets\Archivo-SemiBold.ttf;v2\assets" ^
  --add-data "v2\assets\Archivo-ExtraBold.ttf;v2\assets" ^
  --add-data "v2\assets\icon.ico;v2\assets" ^
  --hidden-import "webrtcvad" ^
  --collect-submodules pycaw ^
  --collect-submodules comtypes ^
  --collect-binaries sounddevice ^
  --collect-data sounddevice ^
  --collect-binaries pyaudiowpatch ^
  run_app.py
if errorlevel 1 ( echo Fallo el build de la app & pause & exit /b 1 )

echo.
echo === Compilando MDYCallReminderV2Watchdog ===
pyinstaller --noconfirm --clean --onefile --windowed ^
  --name "MDYCallReminderV2Watchdog" ^
  --icon "v2\assets\icon.ico" ^
  run_watchdog.py
if errorlevel 1 ( echo Fallo el build del watchdog & pause & exit /b 1 )

echo.
echo ============================================================
echo  Listo. Los .exe quedaron en  dist\
echo  - dist\MDYCallReminderV2.exe
echo  - dist\MDYCallReminderV2Watchdog.exe
echo  COPIA LOS DOS A LA MISMA CARPETA y ejecuta el WATCHDOG.
echo.
echo  Para DEPURAR (ver logs en consola), reemplaza --windowed por
echo  --console en el bloque de la app y vuelve a compilar.
echo ============================================================
pause
