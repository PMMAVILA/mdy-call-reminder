"""
Runtime del v2: cierre autorizado y autoarranque — MDY Call Reminder v2.

Lo ÚNICO que el v2 escribe a disco es una bandera de cierre autorizado
(`mdy_close.flag`). No guarda datos de llamadas, clientes ni agentes. La
bandera solo le dice al watchdog que el cierre lo pidió el usuario (para NO
relanzar); ante una caída/cierre forzado no existe la bandera y el watchdog
relanza.

Todo vive en un directorio y una clave de registro PROPIOS del v2
(`MDYCallReminderV2`), para no interferir con el v1.
"""

import os
import sys

APP_NAME = "MDYCallReminderV2"


def _dir_ejecutable():
    """Carpeta del .exe (empaquetado) o del proyecto (en desarrollo)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def _portable_dir():
    """Si junto al ejecutable hay un `portable.flag`, devuelve la carpeta de
    datos portable (`datos\\` al lado del .exe). Si no, None."""
    base = _dir_ejecutable()
    for marca in ("portable.flag", os.path.join("..", "portable.flag")):
        if os.path.exists(os.path.join(base, marca)):
            return os.path.normpath(os.path.join(base, os.path.dirname(marca), "datos"))
    return None


# Modo portable: todo (config + bandera) viaja junto al .exe; si no, %APPDATA%.
PORTABLE = _portable_dir()
if PORTABLE:
    DATA_DIR = PORTABLE
elif os.name == "nt":
    DATA_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), APP_NAME)
else:
    DATA_DIR = os.path.join(os.path.expanduser("~"), ".mdy_call_reminder_v2")

CLOSE_FLAG = os.path.join(DATA_DIR, "mdy_close.flag")

# Configuración COMPARTIDA (toda la máquina). Si IT deja un config.json aquí,
# sirve de base para TODOS los usuarios, incluidos los nuevos (cada usuario puede
# luego ajustar lo suyo, que se guarda en su propio DATA_DIR y tiene prioridad).
# En modo portable no aplica (todo vive junto al .exe).
if PORTABLE:
    SHARED_CONFIG = None
elif os.name == "nt":
    SHARED_CONFIG = os.path.join(os.environ.get("PROGRAMDATA", r"C:\ProgramData"),
                                 APP_NAME, "config.json")
else:
    SHARED_CONFIG = os.path.join("/etc", "mdy_call_reminder_v2", "config.json")


def _asegurar_data_dir():
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
    except Exception:
        pass


def marcar_cierre_autorizado():
    """Crea la bandera para que el watchdog NO relance tras un cierre pedido."""
    _asegurar_data_dir()
    try:
        with open(CLOSE_FLAG, "w", encoding="utf-8") as f:
            f.write("cierre autorizado\n")
    except Exception:
        pass


def limpiar_flag():
    try:
        if os.path.exists(CLOSE_FLAG):
            os.remove(CLOSE_FLAG)
    except Exception:
        pass


def _ruta_base():
    return _dir_ejecutable()


def configurar_autoarranque(activar: bool):
    """Registra/quita el autoarranque en HKCU\\...\\Run apuntando al WATCHDOG
    del v2 (no a la app directamente), para que el watchdog la supervise.

    Solo Windows; no-op (devuelve False) en otros SO o si falla.
    """
    if os.name != "nt":
        return False
    try:
        import winreg
    except Exception:
        return False

    key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    base = _ruta_base()
    try:
        reg = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_ALL_ACCESS)
        if activar:
            if getattr(sys, "frozen", False):
                watchdog_exe = os.path.join(base, "MDYCallReminderV2Watchdog.exe")
                cmd = f'"{watchdog_exe}"'
            else:
                watchdog_py = os.path.join(base, "watchdog.py")
                # pythonw.exe para que el watchdog no abra una consola visible.
                py = sys.executable
                pyw = os.path.join(os.path.dirname(py), "pythonw.exe")
                interprete = pyw if os.path.exists(pyw) else py
                cmd = f'"{interprete}" "{watchdog_py}"'
            winreg.SetValueEx(reg, APP_NAME, 0, winreg.REG_SZ, cmd)
        else:
            try:
                winreg.DeleteValue(reg, APP_NAME)
            except FileNotFoundError:
                pass
        winreg.CloseKey(reg)
        return True
    except Exception as e:
        print("No se pudo configurar autoarranque:", e)
        return False
