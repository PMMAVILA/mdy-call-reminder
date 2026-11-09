"""
Enfoque por proceso — MDY Call Reminder v2.

Reproduce el "gate" del v1 (`_verificar_proceso_periodicamente` /
`_evaluar_si_debe_escuchar`): el monitor **solo escucha** mientras hay micrófono
de hardware disponible Y el proceso/URL objetivo está activo (el softphone/
dialer de la llamada). Así la lectura se enfoca en la llamada en curso y no se
cuentan silencios fuera de ella.

Además informa qué proceso tiene el micrófono abierto ahora mismo, priorizando
el que está transmitiendo audio (sesión activa).

No guarda nada: solo pausa/reanuda el monitor y emite texto informativo.
"""

import threading
import time

try:
    from . import audio_core
except ImportError:  # ejecutado como script suelto
    import audio_core

INTERVALO_GATE_SEG = 3.0       # cada cuánto se evalúa si debe escuchar (como el v1)
INTERVALO_PROCESO_SEG = 5.0    # cada cuánto se refresca el proceso que usa el mic


def debe_escuchar(cfg):
    """True si el monitor debe estar activo. Solo se condiciona al proceso/URL
    objetivo: si no hay proceso configurado, escucha siempre. (No se usa la
    disponibilidad de micrófono de pycaw como gate: un falso-negativo ahí
    congelaría la detección; si de verdad no hay mic, el loop lee silencio.)"""
    return audio_core.proceso_objetivo_activo(cfg)


def proceso_mic_actual():
    """(texto, hay_activo) del proceso que tiene el micrófono abierto ahora,
    priorizando el que transmite audio. ("", False) si no hay ninguno."""
    procesos = audio_core.procesos_usando_microfono()
    if not procesos:
        return ("", False)
    activos = [p for p in procesos if p.get("activo")]
    elegido = (activos or procesos)[0]
    sufijo = "" if activos else " (en segundo plano)"
    texto = f"{elegido['nombre']}{sufijo}"
    if len(procesos) > 1:
        texto += f" (+{len(procesos) - 1} más)"
    return (texto, bool(activos))


class GateProceso:
    """Hilo que pausa/reanuda el monitor según `debe_escuchar(cfg)` y, opcional-
    mente, informa el proceso que usa el micrófono vía `on_proceso(texto, activo)`.
    """

    def __init__(self, monitor, cfg, on_proceso=None,
                 intervalo_gate=INTERVALO_GATE_SEG,
                 intervalo_proceso=INTERVALO_PROCESO_SEG):
        self.monitor = monitor
        self.cfg = cfg
        self.on_proceso = on_proceso
        self.intervalo_gate = intervalo_gate
        self.intervalo_proceso = intervalo_proceso
        self._stop = threading.Event()
        self._thread = None

    def iniciar(self):
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def detener(self):
        self._stop.set()

    def _loop(self):
        ultimo_proceso = 0.0
        while not self._stop.is_set():
            try:
                self.monitor.pausar(not debe_escuchar(self.cfg))
            except Exception:
                pass
            ahora = time.monotonic()
            if self.on_proceso and (ahora - ultimo_proceso) >= self.intervalo_proceso:
                ultimo_proceso = ahora
                try:
                    texto, activo = proceso_mic_actual()
                    self.on_proceso(texto, activo)
                except Exception:
                    pass
            self._stop.wait(self.intervalo_gate)
