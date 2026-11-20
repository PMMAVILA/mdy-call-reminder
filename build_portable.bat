@echo off
REM ==========================================================
REM  MDY Call Reminder v2 - BUILD PORTABLE (app + watchdog)
REM  Arma una carpeta autocontenida (USB) + un .zip.
REM  Ejecutar en Windows (PyInstaller no cross-compila).
REM  NO abrir como administrador: doble clic normal.
REM ==========================================================
cd /d "%~dp0"
setlocal
set NAME=MDYCallReminderV2
set OUT=dist\%NAME%_Portable

echo Carpeta de trabajo: %cd%
echo.
echo === Instalando dependencias ===
pip install pyinstaller sounddevice numpy pywin32 psutil pycaw comtypes PyAudioWPatch webrtcvad-wheels pillow
if errorlevel 1 ( echo Error instalando dependencias. & pause & exit /b 1 )

echo.
echo === Compilando la app (%NAME%) ===
pyinstaller --noconfirm --clean --onefile --windowed ^
  --name "%NAME%" ^
  --icon "v2\assets\icon.ico" ^
  --additional-hooks-dir "hooks" ^
  --add-data "v2\assets\Archivo-Regular.ttf;v2\assets" ^
  --add-data "v2\assets\Archivo-SemiBold.ttf;v2\assets" ^
  --add-data "v2\assets\Archivo-ExtraBold.ttf;v2\assets" ^
  --add-data "v2\assets\icon.ico;v2\assets" ^
  --hidden-import "webrtcvad" ^
  --collect-submodules pycaw ^
  --collect-submodules comtypes ^
  --collect-binaries pyaudiowpatch ^
  run_app.py
if errorlevel 1 ( echo Fallo el build de la app & pause & exit /b 1 )

echo.
echo === Compilando el watchdog ===
pyinstaller --noconfirm --clean --onefile --windowed ^
  --name "%NAME%Watchdog" ^
  --icon "v2\assets\icon.ico" ^
  run_watchdog.py
if errorlevel 1 ( echo Fallo el build del watchdog & pause & exit /b 1 )

echo.
echo === Armando la carpeta portable ===
if exist "%OUT%" rmdir /s /q "%OUT%"
mkdir "%OUT%"
copy /y "dist\%NAME%.exe"          "%OUT%\" >nul
copy /y "dist\%NAME%Watchdog.exe"  "%OUT%\" >nul

REM Marca de modo portable: la config y la bandera viven en .\datos (no en %APPDATA%)
echo portable> "%OUT%\portable.flag"

REM Lanzador (arranca el watchdog, que supervisa la app)
> "%OUT%\Iniciar MDY Call Reminder.bat" echo @echo off
>>"%OUT%\Iniciar MDY Call Reminder.bat" echo start "" "%%~dp0%NAME%Watchdog.exe"

REM Cierre para mantenimiento/pruebas (crea la bandera y detiene los procesos)
> "%OUT%\Cerrar (mantenimiento).bat" echo @echo off
>>"%OUT%\Cerrar (mantenimiento).bat" echo if not exist "%%~dp0datos" mkdir "%%~dp0datos"
>>"%OUT%\Cerrar (mantenimiento).bat" echo echo cierre autorizado^> "%%~dp0datos\mdy_close.flag"
>>"%OUT%\Cerrar (mantenimiento).bat" echo taskkill /IM %NAME%Watchdog.exe /F ^>nul 2^>^&1
>>"%OUT%\Cerrar (mantenimiento).bat" echo taskkill /IM %NAME%.exe /F ^>nul 2^>^&1
>>"%OUT%\Cerrar (mantenimiento).bat" echo del "%%~dp0datos\mdy_close.flag" ^>nul 2^>^&1

REM Extras de autoarranque para TODOS los usuarios (IT, una vez como admin)
copy /y "portable_extras\Autoarranque TODOS (admin).bat"        "%OUT%\" >nul
copy /y "portable_extras\Quitar autoarranque TODOS (admin).bat" "%OUT%\" >nul

> "%OUT%\LEEME.txt" echo MDY Call Reminder v2 - Portable
>>"%OUT%\LEEME.txt" echo.
>>"%OUT%\LEEME.txt" echo Doble clic en "Iniciar MDY Call Reminder.bat" para arrancar.
>>"%OUT%\LEEME.txt" echo La configuracion se guarda en la carpeta .\datos (viaja con el USB).
>>"%OUT%\LEEME.txt" echo NO guarda audio ni datos de clientes/agentes: solo configuracion.
>>"%OUT%\LEEME.txt" echo Para cerrar (pruebas/mantenimiento) usa "Cerrar (mantenimiento).bat".
>>"%OUT%\LEEME.txt" echo.
>>"%OUT%\LEEME.txt" echo Autoarranque SOLO para este usuario: Ajustes ^> Avisos (admin de la app).
>>"%OUT%\LEEME.txt" echo Autoarranque para TODOS los usuarios (incluidos nuevos):
>>"%OUT%\LEEME.txt" echo   copia esta carpeta a una ruta fija del disco y corre, UNA vez como
>>"%OUT%\LEEME.txt" echo   administrador, "Autoarranque TODOS (admin).bat". Luego ningun agente
>>"%OUT%\LEEME.txt" echo   necesita ser admin.

echo.
echo === Comprimiendo a .zip ===
powershell -NoProfile -Command "Compress-Archive -Path '%OUT%\*' -DestinationPath 'dist\%NAME%_Portable.zip' -Force"

echo.
echo ============================================================
echo  Portable listo:
echo    %OUT%\
echo    dist\%NAME%_Portable.zip
echo  Copia la carpeta (o descomprime el zip) donde quieras y
echo  ejecuta "Iniciar MDY Call Reminder.bat".
echo ============================================================
endlocal
pause
