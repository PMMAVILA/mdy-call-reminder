"""
Configuración del v2 — MDY Call Reminder v2.

Valores por defecto + carga/guardado en un `config.json` local dentro de
`%APPDATA%\\MDYCallReminderV2\\`. Aquí SOLO viven parámetros de configuración
(umbrales, proceso objetivo, VAD, alertas, interruptores). NO se guarda ningún
dato de cliente ni de agente.

Los ajustes de ADMINISTRADOR (tiempos de overlay, avisos y el hash de la clave)
NO se guardan en texto plano: van en un único blob **cifrado y autenticado**
(`_admin`). Así manipularlos a mano es complicado; si el blob se altera, al
cargar la autenticación falla y esos valores vuelven a los de por defecto (no a
los que quisiera el agente). La clave va embebida en la app: es ofuscación —
razonable en PCs restringidas, no criptografía a prueba de todo.
"""

import base64
import hashlib
import hmac
import json
import os

try:
    from . import runtime
except ImportError:  # ejecutado como script suelto
    import runtime


CONFIG_PATH = os.path.join(runtime.DATA_DIR, "config.json")

# Clave embebida (derivada) para cifrar/autenticar el bloque de admin.
_APP_SECRET = hashlib.sha256(b"MDY::CallReminder::v2::admin-block::7cf1a9d2").digest()

# Claves controladas por administrador (van cifradas, no en texto plano).
_ADMIN_KEYS = {
    "admin_hash",
    "primera_alerta_seg", "tiempo_critico_seg", "loop_alerta_critica_seg",
    "mute_primera_alerta_seg", "mute_tiempo_critico_seg", "mute_loop_alerta_critica_seg",
    "popup_activado", "sonido_activado", "vibracion_activada",
    "autoarranque",   # el autoarranque solo lo gestiona un administrador
}

DEFAULTS = {
    # Detección
    "umbral_silencio": 0.012,
    "umbral_silencio_cliente": 0.012,
    "tiempo_espera_inicio_conteo": 10,
    "usar_deteccion_audifono": True,
    # Fase 2: WebRTC VAD
    "usar_vad": True,
    "vad_agresividad": 3,
    "vad_agresividad_cliente": 3,
    "vad_ventana_ms": 400,
    "vad_ratio_agente": 0.65,
    "vad_ratio_cliente": 0.6,
    # Enfoque por proceso
    "proceso_monitoreado": "",
    "url_permitida": "",
    # Alertas de SILENCIO (admin)
    "primera_alerta_seg": 30,
    "tiempo_critico_seg": 60,
    "loop_alerta_critica_seg": 30,
    # Alertas de MUTE (admin)
    "mute_primera_alerta_seg": 120,
    "mute_tiempo_critico_seg": 300,
    "mute_loop_alerta_critica_seg": 15,
    # Interruptores de aviso (admin)
    "popup_activado": True,
    "sonido_activado": True,
    "vibracion_activada": True,
    # Sistema
    "autoarranque": True,
    "usar_appbar": True,
    # Contraseña de administrador (sha256) — va dentro del bloque cifrado.
    "admin_hash": "",
}


# --- Cifrado autenticado del bloque de admin (stdlib, sin dependencias) ------
def _keystream(nonce, n):
    out = b""
    i = 0
    while len(out) < n:
        out += hashlib.sha256(_APP_SECRET + nonce + i.to_bytes(8, "big")).digest()
        i += 1
    return out[:n]


def _cifrar(datos):
    nonce = os.urandom(16)
    ks = _keystream(nonce, len(datos))
    ct = bytes(a ^ b for a, b in zip(datos, ks))
    mac = hmac.new(_APP_SECRET, nonce + ct, hashlib.sha256).digest()
    return base64.b64encode(nonce + ct + mac).decode("ascii")


def _descifrar(blob):
    try:
        raw = base64.b64decode(blob)
        nonce, ct, mac = raw[:16], raw[16:-32], raw[-32:]
        esperado = hmac.new(_APP_SECRET, nonce + ct, hashlib.sha256).digest()
        if not hmac.compare_digest(mac, esperado):
            return None   # alterado → se ignora
        ks = _keystream(nonce, len(ct))
        return bytes(a ^ b for a, b in zip(ct, ks))
    except Exception:
        return None


# --- Carga / guardado --------------------------------------------------------
def _fusionar(cfg, ruta):
    """Mezcla en `cfg` lo que haya en `ruta` (claves de agente en texto plano y
    claves de admin desde el blob cifrado). Ignora lo que no corresponda."""
    try:
        if not ruta or not os.path.exists(ruta):
            return
        with open(ruta, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return
        for k, val in data.items():
            if k in DEFAULTS and k not in _ADMIN_KEYS:
                cfg[k] = val
        blob = data.get("_admin")
        if blob:
            raw = _descifrar(blob)
            if raw is not None:
                try:
                    admin = json.loads(raw.decode("utf-8"))
                    for k, val in admin.items():
                        if k in _ADMIN_KEYS:
                            cfg[k] = val
                except Exception:
                    pass
    except Exception:
        pass


def cargar():
    """DEFAULTS + base COMPARTIDA (ProgramData, si IT la dejó) + lo del usuario.
    El usuario tiene prioridad sobre la base compartida; los usuarios nuevos, al
    no tener config propia, heredan la compartida. Las claves de admin se leen
    solo del blob cifrado; si falta o está alterado, quedan por defecto."""
    cfg = dict(DEFAULTS)
    _fusionar(cfg, getattr(runtime, "SHARED_CONFIG", None))   # base para todos
    _fusionar(cfg, CONFIG_PATH)                               # ajustes del usuario
    return cfg


def _escribir(cfg, ruta):
    data = {k: cfg[k] for k in DEFAULTS if k not in _ADMIN_KEYS and k in cfg}
    admin = {k: cfg[k] for k in _ADMIN_KEYS if k in cfg}
    data["_admin"] = _cifrar(json.dumps(admin).encode("utf-8"))
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def guardar(cfg):
    """Escribe claves de agente en texto plano y las de admin en el blob
    cifrado `_admin`. Devuelve True/False."""
    try:
        runtime._asegurar_data_dir()
        _escribir(cfg, CONFIG_PATH)
        return True
    except Exception as e:
        print("No se pudo guardar la configuración:", e)
        return False


def exportar(cfg, ruta):
    """Guarda la configuración actual en `ruta` (mismo formato que config.json,
    con el bloque de admin cifrado). Devuelve True/False."""
    try:
        _escribir(cfg, ruta)
        return True
    except Exception as e:
        print("No se pudo exportar:", e)
        return False


def importar(ruta):
    """Lee un config exportado y devuelve SOLO las claves de agente (sensibilidad,
    proceso, VAD, etc.). Los ajustes de administrador NO se importan: quedan como
    están en este equipo (evita que importar un archivo cambie tiempos/avisos sin
    la contraseña). Devuelve un dict, o None si el archivo no se pudo leer."""
    try:
        with open(ruta, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return None
        return {k: v for k, v in data.items()
                if k in DEFAULTS and k not in _ADMIN_KEYS}
    except Exception:
        return None
