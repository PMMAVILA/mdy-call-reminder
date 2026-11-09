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

# Sumidero de alertas: si la barra superior lo fija, los pop-ups se crean como
# ventanas hijas de su Tk (un solo Tk en el hilo principal). Si no, se usa el
# overlay standalone en su propio hilo (demo / sin barra).
_sink = {"fn": None}


def set_alert_sink(fn):
    _sink["fn"] = fn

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


# Paleta del Call Reminder original (tema claro, jade). Suave y elegante.
_PAL = {
    "card":         "#FFFFFF",   # tarjeta
    "card_warning": "#FBF0DA",   # tinte suave para aviso de mute
    "card_danger":  "#FBE7E5",   # tinte suave para crítico
    "text":         "#16301F",   # título
    "text_dim":     "#5C8B71",   # subtítulo
    "text_muted":   "#8AA898",   # pie
    "border":       "#DCE7DE",   # borde
    "jade":         "#188A5C",
    "jade_light":   "#2FA876",
    "warning":      "#C6821E",
    "danger":       "#C0433C",
    "bg_fallback":  "#F4F8F5",   # si el SO no soporta transparencia por color
}
_HOLD_MS = 7000
_ALPHA_MAX = 0.98

_fuentes_ok = False


def _activar_fuentes():
    global _fuentes_ok
    if _fuentes_ok:
        return
    try:
        from . import fonts
    except ImportError:
        import fonts
    try:
        fonts.activar()
    except Exception:
        pass
    _fuentes_ok = True


def _rrect(cv, x1, y1, x2, y2, r, **kw):
    """Rectángulo redondeado (polígono suavizado) en un Canvas."""
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
           x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
           x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return cv.create_polygon(pts, smooth=True, **kw)


def construir_toast(ventana, emoji, titulo, subtitulo, color="#2FA876",
                    critico=False, on_close=None):
    """Monta el toast dentro de `ventana` (Tk o Toplevel), centrado, con fade y
    (en crítico) tinte + vibración. NO crea Tk ni llama mainloop: sirve para
    reutilizarlo como hija de la barra superior (un solo Tk en el hilo principal).
    """
    import tkinter as tk

    try:
        ventana.overrideredirect(True)
    except Exception:
        pass
    try:
        ventana.attributes("-topmost", True)
    except Exception:
        pass

    KEY = "#0A0B0C"
    try:
        ventana.attributes("-transparentcolor", KEY)
    except Exception:
        KEY = _PAL["bg_fallback"]
    try:
        ventana.attributes("-alpha", 0.0)
    except Exception:
        pass
    ventana.configure(bg=KEY)

    w, h = 460, 150
    sw, sh = ventana.winfo_screenwidth(), ventana.winfo_screenheight()
    px, py = (sw - w) // 2, (sh - h) // 2
    ventana.geometry(f"{w}x{h}+{px}+{py}")

    tint = {"#C0433C": _PAL["card_danger"],
            "#C6821E": _PAL["card_warning"]}.get(color, _PAL["card"])

    R = 18
    cv = tk.Canvas(ventana, width=w, height=h, bg=KEY, highlightthickness=0)
    cv.pack(fill="both", expand=True)
    _rrect(cv, 2, 2, w - 2, h - 2, R, fill=color)
    _rrect(cv, 2, 8, w - 2, h - 2, R, fill=tint, outline=_PAL["border"])

    lx = 92
    etiquetas = [
        tk.Label(cv, text=emoji, font=("Segoe UI Emoji", 30), bg=tint, fg=color),
        tk.Label(cv, text=titulo, font=("Archivo ExtraBold", 14), bg=tint,
                 fg=_PAL["text"], anchor="w"),
        tk.Label(cv, text=subtitulo, font=("Archivo", 10), bg=tint,
                 fg=_PAL["text_dim"], anchor="w", justify="left"),
        tk.Label(cv, text="Clic o Esc para cerrar", font=("Archivo", 8), bg=tint,
                 fg=_PAL["text_muted"], anchor="w"),
    ]
    etiquetas[0].place(x=26, y=46)
    etiquetas[1].place(x=lx, y=34)
    etiquetas[2].place(x=lx, y=64)
    etiquetas[3].place(x=lx, y=104)

    cerrado = {"v": False}

    def _fade(a, objetivo, paso):
        if not ventana.winfo_exists():
            return
        a = round(a + paso, 3)
        try:
            ventana.attributes("-alpha", max(0.0, min(_ALPHA_MAX, a)))
        except Exception:
            pass
        if (paso > 0 and a < objetivo) or (paso < 0 and a > objetivo):
            ventana.after(12, lambda: _fade(a, objetivo, paso))
        elif paso < 0:
            try:
                if on_close:
                    on_close()
            finally:
                try:
                    ventana.destroy()
                except Exception:
                    pass

    def _cerrar(*_):
        if cerrado["v"]:
            return
        cerrado["v"] = True
        _fade(_ALPHA_MAX, 0.0, -0.08)

    for wdg in (cv, *etiquetas):
        wdg.bind("<Button-1>", _cerrar)
    try:
        ventana.bind("<Escape>", _cerrar)
        ventana.bind("<Button-1>", _cerrar)
    except Exception:
        pass

    if critico and CFG.get("vibracion_activada", True):
        def _vibrar(i, dx):
            if not ventana.winfo_exists() or cerrado["v"]:
                return
            ventana.geometry(f"+{px + (dx if i > 0 else 0)}+{py}")
            if i > 0:
                ventana.after(35, lambda: _vibrar(i - 1, -dx))
        ventana.after(160, lambda: _vibrar(10, 9))

    _fade(0.0, _ALPHA_MAX, 0.08)
    ventana.after(_HOLD_MS, _cerrar)


def _overlay(emoji, titulo, subtitulo, color="#2FA876", critico=False):
    """Versión standalone: crea su propio Tk y corre mainloop (para la demo o
    cuando no hay barra superior que aloje el toast)."""
    try:
        import tkinter as tk
    except Exception:
        print(f"\a[ALERTA] {titulo} — {subtitulo}")
        return
    _activar_fuentes()
    root = tk.Tk()
    construir_toast(root, emoji, titulo, subtitulo, color, critico)
    root.mainloop()


def _disparar_alerta(emoji, titulo, subtitulo, color, critico):
    """Lanza el aviso completo respetando los interruptores de CFG."""
    if CFG.get("popup_activado", True):
        if _sink["fn"] is not None:
            # La barra superior lo mostrará como hija de su Tk (hilo principal).
            try:
                _sink["fn"](emoji, titulo, subtitulo, color, critico)
            except Exception:
                pass
        else:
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
