"""
App v2 (alertador supervisado) — MDY Call Reminder v2.

Punto de entrada supervisado por el watchdog (ver `watchdog.py` / `runtime.py`).
Corre `MonitorAudio` y una **barra superior permanente** (topbar.py) con los
radares de voz agente/cliente, el estado (Escuchando/Muteado/…) y el acceso a
Configuración. Arranca con Windows y está SIEMPRE activa: NO tiene encendido/
apagado ni opción de cerrar para el agente. Lo que decide cuándo escuchar es el
enfoque por proceso (focus.py), que pausa fuera de la llamada. El watchdog
relanza si el proceso cae.

El cierre autorizado (bandera `mdy_close.flag`) queda solo para mantenimiento/
desinstalación por un administrador, no se expone al agente.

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
    from . import audio_core, runtime, focus, config, topbar, settings_panel, splash, errores
    from . import demo_overlay as alert
except ImportError:  # ejecutado como script suelto (python v2/app.py)
    import audio_core
    import runtime
    import focus
    import config
    import topbar
    import settings_panel
    import splash
    import errores
    import demo_overlay as alert

_detener = threading.Event()


def _abrir_config_toplevel(parent):
    """Abre el panel de ajustes como ventana hija de la barra (hilo principal);
    al guardar, actualiza CFG en caliente para que el monitor tome los valores."""
    settings_panel.abrir_panel(cfg=alert.CFG,
                               on_guardar=lambda nuevo: alert.CFG.update(nuevo),
                               parent=parent)


def main():
    # Mitigación de access violations al liberar objetos COM (pycaw) en el hilo
    # equivocado durante una recolección cíclica: se desactiva el GC cíclico y
    # NO se vuelve a invocar (gc.collect/gc.enable) en ningún lado. Igual que el
    # Call Reminder original. Debe hacerse antes de usar COM.
    import gc
    gc.disable()
    # Log de errores (clave en modo --windowed, sin consola).
    try:
        errores.instalar()
    except Exception:
        pass

    if audio_core.sd is None:
        print("Falta 'sounddevice' (pip install sounddevice). Es obligatorio.")
        return 1

    alert.CFG.update(config.cargar())  # aplica lo guardado en config.json (si existe)

    bar = topbar.TopBar(alert.CFG, abrir_config_fn=_abrir_config_toplevel)

    monitor = audio_core.MonitorAudio(
        alert.CFG,
        on_estado_cambiado=alert.on_estado_cambiado,
        on_tick_silencio=alert.on_tick_silencio,
        on_mute_cambiado=alert.on_mute_cambiado,
        on_mute_tick=alert.on_mute_tick,
        on_nivel_agente=bar.set_nivel_agente,     # radar agente
        on_nivel_cliente=bar.set_nivel_cliente,   # radar cliente
        on_procesos_mic=None,                     # se fija abajo (necesita bar)
    )
    bar.monitor = monitor
    alert.set_monitor(monitor)
    alert.set_alert_sink(bar.solicitar_alerta)    # alertas como hijas de la barra

    def _on_proceso(texto, activo):
        bar.set_proceso(texto, activo)
        print(f"[{'ESCUCHANDO' if activo else 'en espera'}] micrófono: {texto or 'sin proceso'}")

    # El texto del proceso en la barra lo provee el gate (on_proceso). El
    # enumerador propio del monitor (on_procesos_mic, que entrega una LISTA) se
    # deja en None para no mezclar firmas (ese mismatch tiraba el hilo _loop).
    gate = focus.GateProceso(monitor, alert.CFG, on_proceso=_on_proceso)

    monitor.iniciar()
    gate.iniciar()
    print("MDY Call Reminder v2 — barra superior activa. Sin almacenamiento.")

    def salir_autorizado():
        # Solo mantenimiento / pruebas en consola (no se expone al agente).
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

    # Animación de apertura (splash). Mientras se muestra, el monitor ya está
    # iniciando en segundo plano. Si no hay Pillow, no se muestra.
    try:
        splash.mostrar()
    except Exception:
        pass

    ok = bar.run()   # bloquea en el hilo principal mientras viva el proceso
    if not ok:
        print("tkinter no disponible: modo consola. Ctrl+C solo para pruebas.")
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
