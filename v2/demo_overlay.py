"""
Capa de alertas del MDY Call Reminder v2 — SIN almacenamiento.

Consume los callbacks de `audio_core.MonitorAudio` y dispara avisos en la
pantalla del agente (overlay + sonido + vibración), replicando el comportamiento
del v1 pero sin registrar nada: no escribe a disco, no abre red, no guarda datos
de cliente ni de agente. En particular, NO registra el tiempo de espera (eso en
el v1 iba a Supabase/Sheets y aquí se omite a propósito).

Alertas (todas en pantalla del propio agente; nada va a un supervisor):
  - Silencio en la llamada: primer aviso / crítico / repetición.
  - Micrófono muteado: primer aviso / crítico / repetición.
Con sonido (winsound.Beep) y vibración de la ventana en el nivel crítico.

Uso directo como demo:
    python -m v2.demo_overlay
"""

import sys
import time
import threading

try:
    from . import audio_core
except ImportError:  # ejecutado como script suelto
    import audio_core


# --- Configuración ---------------------------------------------------------
# Los valores por defecto y la persistencia (config.json) viven en config.py.
# CFG es un dict MUTABLE compartido: la app lo actualiza en caliente (p.ej. al
# guardar en el panel de ajustes) y los callbacks / el monitor leen cfg.get(...)
# en vivo. No guarda datos personales, solo parámetros de configuración.
try:
    from . import config as _config
except ImportError:  # ejecutado como script suelto
    import config as _config

CFG = dict(_config.DEFAULTS)


# Referencia al monitor (para silenciar la detección del cliente antes del beep,
# así el propio beep no se detecta como "el cliente volvió a hablar").
_monitor = {"ref": None}

# Estado de escalamiento (se rearma al cambiar de estado).
_sil_primaria = threading.Event()
_sil_sig_critico = {"umbral": None}
_mute_primaria = threading.Event()
_mute_sig_critico = {"umbral": None}


def set_monitor(monitor):
    _monitor["ref"] = monitor


# --- Sonido y overlay -------------------------------------------------------
def _reproducir_sonido(critico=False):
    try:
        import winsound
        frecuencia = 1200 if critico else 900
        duracion = 350 if critico else 200
        winsound.Beep(frecuencia, duracion)
        if critico:
            winsound.Beep(1500, 250)
    except Exception:
        print("\a", end="", flush=True)  # campana de terminal donde no haya winsound


# Paleta de marca (verde jade MDY) para el overlay.
_PAL = {
    "bg": "#15271C",      # fondo (verde muy oscuro)
    "card": "#1C3327",    # tarjeta
    "texto": "#EAF6EF",   # título
    "sub": "#8FB3A1",     # subtítulo
    "boton_fg": "#0E1A13",
}
_HOLD_MS = 7000           # cuánto se mantiene antes de desvanecerse
_ALPHA_MAX = 0.97


def _overlay(emoji, titulo, subtitulo, color="#2FA876", critico=False):
    """Toast de alerta (tkinter puro): sin barra de título, esquina inferior
    derecha, barra de acento por severidad, aparición/cierre con fade, y en
    crítico además pulsa el borde y vibra. Se cierra con clic, Esc o solo."""
    try:
        import tkinter as tk
    except Exception:
        print(f"\a[ALERTA] {titulo} — {subtitulo}")
        return

    root = tk.Tk()
    try:
        root.overrideredirect(True)          # sin barra de título (estilo toast)
    except Exception:
        pass
    root.attributes("-topmost", True)
    try:
        root.attributes("-alpha", 0.0)       # para el fade-in
    except Exception:
        pass
    root.configure(bg=color)                 # el bg del root hace de borde (2 px)

    w, h = 440, 150
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    px, py = sw - w - 24, sh - h - 56        # esquina inferior derecha
    root.geometry(f"{w}x{h}+{px}+{py}")

    cont = tk.Frame(root, bg=_PAL["card"])
    cont.pack(fill="both", expand=True, padx=2, pady=2)
    tk.Frame(cont, bg=color, height=6).pack(fill="x")        # barra de acento

    cuerpo = tk.Frame(cont, bg=_PAL["card"])
    cuerpo.pack(fill="both", expand=True, padx=18, pady=12)
    tk.Label(cuerpo, text=emoji, font=("Segoe UI Emoji", 30),
             bg=_PAL["card"], fg=color).grid(row=0, column=0, rowspan=2,
                                             padx=(0, 14), sticky="n")
    tk.Label(cuerpo, text=titulo, font=("Segoe UI", 15, "bold"),
             bg=_PAL["card"], fg=_PAL["texto"], anchor="w").grid(
                 row=0, column=1, sticky="w")
    tk.Label(cuerpo, text=subtitulo, font=("Segoe UI", 10),
             bg=_PAL["card"], fg=_PAL["sub"], anchor="w", justify="left").grid(
                 row=1, column=1, sticky="w", pady=(2, 0))
    tk.Label(cuerpo, text="Clic o Esc para cerrar", font=("Segoe UI", 8),
             bg=_PAL["card"], fg=_PAL["sub"]).grid(
                 row=2, column=1, sticky="w", pady=(10, 0))

    cerrado = {"v": False}

    def _cerrar(*_):
        if cerrado["v"]:
            return
        cerrado["v"] = True
        _fade(_ALPHA_MAX, 0.0, -0.08)

    def _fade(a, objetivo, paso):
        if not root.winfo_exists():
            return
        a = round(a + paso, 3)
        try:
            root.attributes("-alpha", max(0.0, min(_ALPHA_MAX, a)))
        except Exception:
            pass
        if (paso > 0 and a < objetivo) or (paso < 0 and a > objetivo):
            root.after(12, lambda: _fade(a, objetivo, paso))
        elif paso < 0:
            try:
                root.destroy()
            except Exception:
                pass

    root.bind("<Escape>", _cerrar)
    root.bind("<Button-1>", _cerrar)

    if critico:
        if CFG.get("vibracion_activada", True):
            def _vibrar(i, dx):
                if not root.winfo_exists() or cerrado["v"]:
                    return
                root.geometry(f"+{px + (dx if i > 0 else 0)}+{py}")
                if i > 0:
                    root.after(35, lambda: _vibrar(i - 1, -dx))
            root.after(150, lambda: _vibrar(10, 10))

        def _pulso(n):
            if not root.winfo_exists() or cerrado["v"] or n <= 0:
                return
            root.configure(bg=color if n % 2 else _PAL["card"])
            root.after(200, lambda: _pulso(n - 1))
        root.after(150, lambda: _pulso(8))

    _fade(0.0, _ALPHA_MAX, 0.08)             # fade-in
    root.after(_HOLD_MS, _cerrar)            # auto-cierre con fade-out
    root.mainloop()


def _disparar_alerta(emoji, titulo, subtitulo, color, critico):
    """Lanza el aviso completo respetando los interruptores de CFG."""
    if CFG.get("popup_activado", True):
        threading.Thread(target=_overlay,
                         args=(emoji, titulo, subtitulo, color, critico),
                         daemon=True).start()
    if CFG.get("sonido_activado", True):
        m = _monitor.get("ref")
        if m is not None:
            try:
                m.silenciar_deteccion_cliente()  # evita autodetección del beep
            except Exception:
                pass
        threading.Thread(target=_reproducir_sonido, args=(critico,), daemon=True).start()


# --- Callbacks del monitor --------------------------------------------------
def on_nivel_agente(nivel):
    pass  # descomentar para depurar: print(f"agente={nivel:.3f}")


def on_nivel_cliente(nivel):
    pass


def on_tick_silencio(segundos):
    # Escalamiento en pantalla del agente: primer aviso / crítico / repetición.
    primera = CFG.get("primera_alerta_seg", 30)
    critica = CFG.get("tiempo_critico_seg", 60)
    loop_critico = max(CFG.get("loop_alerta_critica_seg", 30), 1)
    print(f"\r[silencio] {segundos:5.1f}s", end="", flush=True)

    if _sil_sig_critico["umbral"] is None:
        _sil_sig_critico["umbral"] = critica
    if segundos >= _sil_sig_critico["umbral"]:
        _sil_sig_critico["umbral"] += loop_critico
        _disparar_alerta("\U0001f4de", "¡Retoma tu llamada!",
                         f"No se detectó actividad durante {int(segundos)} s.",
                         "#C0433C", critico=True)
    elif segundos >= primera and not _sil_primaria.is_set():
        _sil_primaria.set()
        _disparar_alerta("\U0001f4de", "¿Sigues en la llamada?",
                         f"No se detectó actividad durante {int(segundos)} s.",
                         "#2FA876", critico=False)


def on_estado_cambiado(en_silencio, tiempo_final):
    # Se llama al RETOMAR actividad. En el v1 aquí se registraba el tiempo de
    # espera en Sheets/Supabase; en v2 NO se guarda nada: solo se rearma el aviso.
    print(f"\n[actividad retomada] silencio previo: {tiempo_final:.1f}s")
    _sil_primaria.clear()
    _sil_sig_critico["umbral"] = None


def on_mute_cambiado(muteado, segundos):
    # Al entrar o salir de mute se reinicia el escalamiento de pop-ups.
    _mute_primaria.clear()
    _mute_sig_critico["umbral"] = None
    print(f"\n[mute] {'ACTIVADO' if muteado else 'desactivado'}"
          + ("" if muteado else f" (duró {segundos:.0f}s)"))


def on_mute_tick(segundos):
    # Mismo escalamiento que el silencio, pero para el mute.
    primera = CFG.get("mute_primera_alerta_seg", 120)
    critica = CFG.get("mute_tiempo_critico_seg", 300)
    loop_critico = max(CFG.get("mute_loop_alerta_critica_seg", 15), 1)
    print(f"\r[mute] {segundos:5.0f}s", end="", flush=True)

    if _mute_sig_critico["umbral"] is None:
        _mute_sig_critico["umbral"] = critica
    if segundos >= _mute_sig_critico["umbral"]:
        _mute_sig_critico["umbral"] += loop_critico
        _disparar_alerta("\U0001f399️", "¿Estás muteado?",
                         f"Micrófono muteado hace {int(segundos)} s.",
                         "#C0433C", critico=True)
    elif segundos >= primera and not _mute_primaria.is_set():
        _mute_primaria.set()
        _disparar_alerta("\U0001f399️", "¿Estás muteado?",
                         f"Micrófono muteado hace {int(segundos)} s.",
                         "#C6821E", critico=False)


def on_procesos_mic(lista):
    if not lista:
        return
    activos = ", ".join(f"{p['nombre']}{'*' if p['activo'] else ''}" for p in lista)
    print(f"\n[procesos usando el micrófono] {activos}   (* = capturando ahora)")


def main():
    if audio_core.sd is None:
        print("Falta 'sounddevice' (pip install sounddevice). Es obligatorio.")
        return 1
    CFG.update(_config.cargar())  # aplica lo guardado en config.json (si existe)
    monitor = audio_core.MonitorAudio(
        CFG,
        on_estado_cambiado=on_estado_cambiado,
        on_tick_silencio=on_tick_silencio,
        on_mute_cambiado=on_mute_cambiado,
        on_mute_tick=on_mute_tick,
        on_nivel_agente=on_nivel_agente,
        on_nivel_cliente=on_nivel_cliente,
        on_procesos_mic=on_procesos_mic,
    )
    set_monitor(monitor)
    print("MDY Call Reminder v2 — alertador (Ctrl+C para salir). Sin almacenamiento.")
    print(f"Silencio: aviso a {CFG['primera_alerta_seg']}s, crítico a "
          f"{CFG['tiempo_critico_seg']}s (repite cada {CFG['loop_alerta_critica_seg']}s).\n")
    monitor.iniciar()
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\nDeteniendo...")
    finally:
        monitor.detener()
        time.sleep(0.3)
    return 0


if __name__ == "__main__":
    sys.exit(main())
