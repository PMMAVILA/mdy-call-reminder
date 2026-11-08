"""
Watchdog del v2 — relanza la app si cae sin cierre autorizado.

Ejecutar ESTE archivo (o su .exe) en vez de `app.py` directamente; es también
el que va al autoarranque (ver `runtime.configurar_autoarranque`). Si la app se
cierra y NO existe la bandera `mdy_close.flag` (solo creada en un cierre pedido
por el usuario), el watchdog la vuelve a lanzar.

Usa el directorio de datos propio del v2 (`runtime.DATA_DIR`), así que no
interfiere con el watchdog del v1.
"""

import os
import subprocess
import sys
import time

try:
    from . import runtime
except ImportError:  # ejecutado como script suelto
    import runtime

BASE_DIR = os.path.dirname(os.path.abspath(
    sys.argv[0] if getattr(sys, "frozen", False) else __file__))

# Si el watchdog está compilado, busca el .exe de la app a su lado; si corre
# como .py, lanza app.py con el mismo intérprete que usa el watchdog.
APP_EXE = os.path.join(BASE_DIR, "MDYCallReminderV2.exe")
APP_PY = os.path.join(BASE_DIR, "app.py")


def lanzar_app():
    if os.path.exists(APP_EXE):
        return subprocess.Popen([APP_EXE])
    return subprocess.Popen([sys.executable, APP_PY])


def main():
    while True:
        runtime.limpiar_flag()          # limpia bandera antes de lanzar
        proceso = lanzar_app()
        proceso.wait()                  # espera a que la app termine (por lo que sea)

        if os.path.exists(runtime.CLOSE_FLAG):
            # Cierre autorizado por el usuario: el watchdog también termina.
            runtime.limpiar_flag()
            break

        # Cierre no autorizado (forzado, error, Task Manager...) -> reiniciar.
        time.sleep(2)


if __name__ == "__main__":
    main()
