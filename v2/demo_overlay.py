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


# --- Configuración (en memoria; no se persiste) ----------------------------
CFG = {
    # Detección
    "umbral_silencio": 0.012,            # nivel bajo el cual el mic se considera en silencio
    "umbral_silencio_cliente": 0.012,    # idem para el loopback del cliente
    "tiempo_espera_inicio_conteo": 10,   # segundos de gracia antes de contar silencio
    "usar_deteccion_audifono": True,     # escuchar el loopback para saber si el cliente habla
    # Fase 2: WebRTC VAD (voz/no-voz) encima del umbral de nivel. Si no está
    # webrtcvad instalado o usar_vad=False, se usa solo el nivel (como antes).
    "usar_vad": True,
    "vad_agresividad": 3,                # 0-3 (agente); 3 = más estricto con ruido
    "vad_agresividad_cliente": 3,        # 0-3 (cliente/loopback)
    "vad_ventana_ms": 400,               # ventana deslizante de decisión
    "vad_ratio_agente": 0.65,            # fracción de frames con voz para "hablando"
    "vad_ratio_cliente": 0.6,
    # Enfoque por proceso
    "proceso_monitoreado": "",           # ej. "dialer.exe" (vacío = escuchar siempre)
    "url_permitida": "",                 # ej. "meet.google.com" (por título de ventana)
    # Alertas de SILENCIO (segundos de silencio contado)
    "primera_alerta_seg": 30,            # primer pop-up
    "tiempo_critico_seg": 60,            # pop-up crítico (con sonido fuerte + vibración)
    "loop_alerta_critica_seg": 30,       # repetición del crítico cada N s
    # Alertas de MUTE (segundos muteado)
    "mute_primera_alerta_seg": 120,
    "mute_tiempo_critico_seg": 300,
    "mute_loop_alerta_critica_seg": 15,
    # Interruptores de aviso
    "popup_activado": True,
    "sonido_activado": True,
    "vibracion_activada": True,
}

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


def _overlay(emoji, titulo, subtitulo, color="#2FA876", critico=False):
    """Overlay visible (tkinter). Vibra en crítico; se cierra solo a los ~8 s."""
    try:
        import tkinter as tk
    except Exception:
        print(f"\a[ALERTA] {titulo} — {subtitulo}")
        return

    root = tk.Tk()
    root.title("MDY Call Reminder")
    root.configure(bg="#16301F")
    root.attributes("-topmost", True)
    w, h = 460, 200
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    px, py = (sw - w) // 2, (sh - h) // 2
    root.geometry(f"{w}x{h}+{px}+{py}")
    tk.Label(root, text=emoji, font=("Segoe UI Emoji", 42),
             bg="#16301F", fg=color).pack(pady=(16, 4))
    tk.Label(root, text=titulo, font=("Segoe UI", 16, "bold"),
             bg="#16301F", fg="#FFFFFF").pack()
    tk.Label(root, text=subtitulo, font=("Segoe UI", 10),
             bg="#16301F", fg="#8AA898").pack(pady=(0, 14))
    tk.Button(root, text="  Entendido  ", bg=color, fg="white", relief="flat",
              command=root.destroy).pack()

    if critico and CFG.get("vibracion_activada", True):
        def _vibrar(i, dx):
            if not root.winfo_exists():
                return
            if i <= 0:
                root.geometry(f"+{px}+{py}")
                return
            root.geometry(f"+{px + dx}+{py}")
            root.after(35, lambda: _vibrar(i - 1, -dx))
        root.after(120, lambda: _vibrar(10, 10))

    root.after(8000, root.destroy)  # auto-cierre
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
