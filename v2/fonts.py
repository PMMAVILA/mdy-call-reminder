"""
Registro de la tipografía Archivo — MDY Call Reminder v2.

Registra los 3 pesos de Archivo (Regular/SemiBold/ExtraBold, en assets/) como
fuentes PRIVADAS del proceso vía AddFontResourceExW con FR_PRIVATE: no requiere
administrador, no las instala para todo Windows y se liberan solas al cerrar el
proceso. Debe llamarse una vez antes de crear widgets que usen estas fuentes.
Si algo falla (archivo faltante, otro SO, API ausente) no rompe nada: los
widgets caen a la fuente por defecto de Tk. Portado del proyecto original.
"""

import os
import platform

IS_WINDOWS = platform.system() == "Windows"
_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
_FUENTES = (
    os.path.join(_DIR, "Archivo-Regular.ttf"),
    os.path.join(_DIR, "Archivo-SemiBold.ttf"),
    os.path.join(_DIR, "Archivo-ExtraBold.ttf"),
)

_activadas = False


def activar():
    global _activadas
    if _activadas or not IS_WINDOWS:
        return
    try:
        import ctypes
    except Exception:
        return
    FR_PRIVATE = 0x10
    for ruta in _FUENTES:
        try:
            ctypes.windll.gdi32.AddFontResourceExW(ruta, FR_PRIVATE, 0)
        except Exception:
            pass
    _activadas = True
