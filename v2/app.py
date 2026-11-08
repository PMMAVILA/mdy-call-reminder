"""
App v2 (alertador supervisado) — MDY Call Reminder v2.

Punto de entrada que LANZA el watchdog (ver `watchdog.py` / `runtime.py`).
Corre `MonitorAudio` + overlay de alertas y ofrece un icono en la bandeja para
cerrar de forma AUTORIZADA. Al cerrar desde la bandeja se crea la bandera de
cierre para que el watchdog NO relance; ante una caída o cierre forzado no hay
bandera y el watchdog relanza.

Sin almacenamiento de datos: reutiliza los callbacks de `demo_overlay`, que
solo informan y alertan, nada se persiste.

Uso (PC Windows del agente), normalmente vía el watchdog:
    python -m v2.watchdog        # supervisado (recomendado)
    python -m v2.app             # solo la app, sin supervisión
"""

import sys
import time
import threading

try:
    from . import audio_core, runtime, focus
    from . import demo_overlay as alert
except ImportError:  # ejecutado como script suelto (python v2/app.py)
    import audio_core
    import runtime
    import focus
    import demo_overlay as alert

_detener = threading.Event()


def _crear_tray(on_salir):
    """Icono de bandeja con 'Salir' (cierre autorizado). None si no hay pystray."""
    try:
        import pystray
        from PIL import Image, ImageDraw
    except Exception:
        return None
    img = Image.new("RGB", (64, 64), "#16301F")
    d = ImageDraw.Draw(img)
    d.ellipse((16, 16, 48, 48), fill="#2FA876")
    menu = pystray.Menu(
        pystray.MenuItem("MDY Call Reminder v2", None, enabled=False),
        pystray.MenuItem("Salir", lambda icon, item: on_salir(icon)),
    )
    return pystray.Icon("mdy_v2", img, "MDY Call Reminder v2", menu)


def main():
    if audio_core.sd is None:
        print("Falta 'sounddevice' (pip install sounddevice). Es obligatorio.")
        return 1

    monitor = audio_core.MonitorAudio(
        alert.CFG,
        on_estado_cambiado=alert.on_estado_cambiado,
        on_tick_silencio=alert.on_tick_silencio,
        on_mute_cambiado=alert.on_mute_cambiado,
        on_mute_tick=alert.on_mute_tick,
        on_nivel_agente=alert.on_nivel_agente,
        on_nivel_cliente=alert.on_nivel_cliente,
        on_procesos_mic=alert.on_procesos_mic,
    )
    alert.set_monitor(monitor)
    monitor.iniciar()
    print("MDY Call Reminder v2 — alertador. Sin almacenamiento.")

    # Enfoque por proceso: solo escucha mientras el software de llamada está
    # activo, y muestra qué proceso tiene el micrófono (ver focus.py / CFG).
    estado = {"icon": None}

    def _on_proceso(texto, activo):
        etiqueta = f"MDY Call Reminder v2 — mic: {texto or 'sin proceso'}"
        ic = estado["icon"]
        if ic is not None:
            try:
                ic.title = etiqueta
            except Exception:
                pass
        print(f"\n[{'ESCUCHANDO' if activo else 'en espera'}] micrófono: {texto or 'sin proceso'}")

    gate = focus.GateProceso(monitor, alert.CFG, on_proceso=_on_proceso)
    gate.iniciar()

    def salir_autorizado(icon=None):
        # El watchdog verá la bandera y NO relanzará.
        runtime.marcar_cierre_autorizado()
        _detener.set()
        try:
            gate.detener()
        except Exception:
            pass
        try:
            monitor.detener()
        except Exception:
            pass
        if icon is not None:
            try:
                icon.stop()
            except Exception:
                pass

    icon = _crear_tray(salir_autorizado)
    estado["icon"] = icon
    if icon is not None:
        # La bandeja corre en el hilo principal (bloqueante) hasta "Salir".
        icon.run()
    else:
        print("Sin bandeja (pystray no disponible). Ctrl+C = cierre autorizado.")
        try:
            while not _detener.is_set():
                time.sleep(0.5)
        except KeyboardInterrupt:
            salir_autorizado()

    try:
        gate.detener()
    except Exception:
        pass
    try:
        monitor.detener()
    except Exception:
        pass
    time.sleep(0.3)
    return 0


if __name__ == "__main__":
    sys.exit(main())
