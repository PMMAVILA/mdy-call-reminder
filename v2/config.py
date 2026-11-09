"""
Configuración del v2 — MDY Call Reminder v2.

Valores por defecto + carga/guardado en un `config.json` local dentro de
`%APPDATA%\\MDYCallReminderV2\\`. Aquí SOLO viven parámetros de configuración
(umbrales, proceso objetivo, parámetros de VAD, interruptores de aviso). NO se
guarda ningún dato de cliente ni de agente: eso sigue fuera del v2 a propósito.
"""

import json
import os

try:
    from . import runtime
except ImportError:  # ejecutado como script suelto
    import runtime


CONFIG_PATH = os.path.join(runtime.DATA_DIR, "config.json")

# Valores por defecto (los mismos que usaba el CFG en el código).
DEFAULTS = {
    # Detección
    "umbral_silencio": 0.012,            # nivel bajo el cual el mic se considera en silencio
    "umbral_silencio_cliente": 0.012,    # idem para el loopback del cliente
    "tiempo_espera_inicio_conteo": 10,   # segundos de gracia antes de contar silencio
    "usar_deteccion_audifono": True,     # escuchar el loopback para saber si el cliente habla
    # Fase 2: WebRTC VAD (voz/no-voz) encima del umbral de nivel.
    "usar_vad": True,
    "vad_agresividad": 3,                # 0-3 (agente)
    "vad_agresividad_cliente": 3,        # 0-3 (cliente/loopback)
    "vad_ventana_ms": 400,               # ventana deslizante de decisión
    "vad_ratio_agente": 0.65,            # fracción de frames con voz para "hablando"
    "vad_ratio_cliente": 0.6,
    # Enfoque por proceso
    "proceso_monitoreado": "",           # ej. "dialer.exe" (vacío = escuchar siempre)
    "url_permitida": "",                 # ej. "meet.google.com" (por título de ventana)
    # Alertas de SILENCIO (segundos de silencio contado)
    "primera_alerta_seg": 30,
    "tiempo_critico_seg": 60,
    "loop_alerta_critica_seg": 30,
    # Alertas de MUTE (segundos muteado)
    "mute_primera_alerta_seg": 120,
    "mute_tiempo_critico_seg": 300,
    "mute_loop_alerta_critica_seg": 15,
    # Interruptores de aviso
    "popup_activado": True,
    "sonido_activado": True,
    "vibracion_activada": True,
    # Sistema
    "autoarranque": True,
    # Barra superior: reservar espacio (AppBar) para que las ventanas
    # maximizadas no queden debajo. Si falla o no es Windows, la barra queda
    # solo "topmost".
    "usar_appbar": True,
    # Contraseña de administrador (sha256) para desbloquear Alertas/Avisos.
    # Vacío = aún no configurada (se define la primera vez desde el panel).
    "admin_hash": "",
}


def cargar():
    """Devuelve un dict con los DEFAULTS actualizados con lo que haya en disco.

    Si el archivo no existe o está corrupto, devuelve una copia de DEFAULTS sin
    romper nada.
    """
    cfg = dict(DEFAULTS)
    try:
        if os.path.exists(CONFIG_PATH):
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                # Solo claves conocidas, para no arrastrar basura.
                for k, v in data.items():
                    if k in DEFAULTS:
                        cfg[k] = v
    except Exception:
        pass
    return cfg


def guardar(cfg):
    """Escribe en disco solo las claves conocidas. Devuelve True/False."""
    try:
        runtime._asegurar_data_dir()
        limpio = {k: cfg[k] for k in DEFAULTS if k in cfg}
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(limpio, f, ensure_ascii=False, indent=2)
        return True
    except Exception as e:
        print("No se pudo guardar la configuración:", e)
        return False
