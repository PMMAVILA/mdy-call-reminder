"""
Registro de errores — MDY Call Reminder v2.

Escribe las excepciones no controladas (y las de callbacks de Tkinter) en
`%APPDATA%\\MDYCallReminderV2\\error.log`. Es un diagnóstico técnico (trazas de
Python), NO datos de clientes/agentes. Clave en modo --windowed: sin consola,
una excepción en un callback de Tk intentaría escribir a un stderr inexistente y
podía tumbar la app; redirigirla al log la mantiene viva y deja rastro.
"""

import datetime
import os
import sys
import traceback

try:
    from . import runtime
except ImportError:  # ejecutado como script suelto
    import runtime


def ruta():
    return os.path.join(runtime.DATA_DIR, "error.log")


def registrar(tipo, valor, tb, origen=""):
    try:
        runtime._asegurar_data_dir()
        with open(ruta(), "a", encoding="utf-8") as f:
            f.write("\n===== " + datetime.datetime.now().isoformat())
            if origen:
                f.write(" [" + origen + "]")
            f.write(" =====\n")
            traceback.print_exception(tipo, valor, tb, file=f)
    except Exception:
        pass


def instalar():
    """Captura excepciones del hilo principal y de los callbacks de Tkinter."""
    sys.excepthook = lambda t, v, tb: registrar(t, v, tb, "excepthook")
    try:
        import tkinter
        tkinter.Tk.report_callback_exception = \
            lambda self, t, v, tb: registrar(t, v, tb, "tk-callback")
    except Exception:
        pass
