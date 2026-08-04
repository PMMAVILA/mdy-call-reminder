# =====================================================
# MDY WATCHDOG
# =====================================================
# Ejecutar este script (también agregado al autoarranque de Windows)
# en vez de mdy_call_reminder.py directamente.
# Si la app principal se cierra y NO existe el archivo "mdy_close.flag"
# (que solo se crea tras un cierre autorizado con usuario/contraseña),
# el watchdog la vuelve a lanzar automáticamente.
# =====================================================

import os
import subprocess
import sys
import time

BASE_DIR = os.path.dirname(os.path.abspath(sys.argv[0] if getattr(sys, "frozen", False) else __file__))

if os.name == "nt":
    DATA_DIR = os.path.join(os.environ.get("APPDATA", BASE_DIR), "MDYCallReminder")
else:
    DATA_DIR = os.path.join(os.path.expanduser("~"), ".mdy_call_reminder")

os.makedirs(DATA_DIR, exist_ok=True)
FLAG_PATH = os.path.join(DATA_DIR, "mdy_close.flag")

# Si este watchdog ya fue compilado con PyInstaller, busca el .exe de la app
# al lado suyo. Si se está corriendo como script .py, lanza con el mismo
# intérprete de Python que está usando el watchdog.
APP_EXE = os.path.join(BASE_DIR, "MDYCallReminder.exe")
APP_PY = os.path.join(BASE_DIR, "mdy_call_reminder.py")


def lanzar_app():
    if os.path.exists(APP_EXE):
        return subprocess.Popen([APP_EXE])
    return subprocess.Popen([sys.executable, APP_PY])


def main():
    while True:
        # Limpia bandera de cierre autorizado antes de lanzar
        if os.path.exists(FLAG_PATH):
            os.remove(FLAG_PATH)

        proceso = lanzar_app()
        proceso.wait()  # espera a que la app termine (por cualquier motivo)

        if os.path.exists(FLAG_PATH):
            # Cierre autorizado por el administrador: el watchdog también termina
            os.remove(FLAG_PATH)
            break

        # Cierre no autorizado (forzado, error, Task Manager, etc.) -> reiniciar
        time.sleep(2)


if __name__ == "__main__":
    main()
