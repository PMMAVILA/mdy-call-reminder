# =====================================================
# MDY CALL REMINDER - VERSION COMPLETA v2.2
# =====================================================
# Requisitos (instalar con pip):
# pip install gspread google-auth sounddevice numpy pystray pillow pywin32
# pip install customtkinter   # interfaz grafica (obligatorio para esta version)
# pip install pycaw comtypes  # deteccion real de mute/hardware del microfono (Windows)
# pip install PyAudioWPatch   # captura en loopback del audifono (Windows) - sounddevice no soporta esto
# Notas de plataforma:
# - Autoarranque con Windows e icono en bandeja usan APIs de Windows
# (winreg, pywin32). En otro SO esas partes se omiten automaticamente.
# - pycaw/comtypes y PyAudioWPatch son opcionales: si faltan, la deteccion de
# mute y la deteccion de audifono se desactivan solas y el resto de la app
# sigue funcionando con el control de silencio de siempre.
# - El watchdog se implementa con un proceso "vigilante" externo
# (mdy_watchdog.py) que relanza esta app si se cierra sin autorizacion.
# =====================================================
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog, filedialog
try:
    import customtkinter as ctk
    from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageTk
    UI_MODERNA_DISPONIBLE = True
except Exception as _e_ui:
    UI_MODERNA_DISPONIBLE = False
    _ERROR_UI_MODERNA = str(_e_ui)
from datetime import datetime, date, timedelta
import calendar as calendar_mod
import threading

# Serializa las lecturas a Google Sheets entre hilos. Desde que varias pantallas
# (supervisor, bitacora, agenda) pueden refrescarse en segundo plano casi al
# mismo tiempo, dos hilos podian golpear la API de Sheets en simultaneo, lo cual
# puede colgar la conexion (el cliente de gspread/requests no garantiza ser
# thread-safe para uso concurrente). Con este candado, solo una lectura a la
# vez llega a Google, evitando esos "Read timed out" intermitentes.
_LOCK_SHEETS = threading.Lock()


def _leer_con_candado_sheets(func, *args, **kwargs):
    """Ejecuta una lectura de Sheets protegida por el candado global, pero con
    un tiempo maximo de espera del candado (30s). Si otro hilo ya esta usando
    Sheets y no suelta a tiempo (por ejemplo por un timeout de red colgado),
    esta llamada desiste con un error claro en vez de congelarse para siempre
    esperando un candado que quiza nunca se libere."""
    if not _LOCK_SHEETS.acquire(timeout=30):
        raise TimeoutError("Sheets esta ocupado con otra operacion; se agoto el tiempo de espera.")
    try:
        return func(*args, **kwargs)
    finally:
        _LOCK_SHEETS.release()
import time
import json
import os
import sys
import queue
import platform
import math
import faulthandler
import atexit
import gc
import numpy as np
import sounddevice as sd
import gspread
from google.oauth2.service_account import Credentials

# Bandeja del sistema (opcional, solo si esta disponible)
try:
    import pystray
    from PIL import Image, ImageDraw
    TRAY_AVAILABLE = True
except Exception:
    TRAY_AVAILABLE = False

IS_WINDOWS = platform.system() == "Windows"
if IS_WINDOWS:
    try:
        import winreg
    except Exception:
        IS_WINDOWS = False

try:
    import psutil  # para listar y detectar procesos en ejecucion
    PSUTIL_AVAILABLE = True
except Exception:
    PSUTIL_AVAILABLE = False

# Control de audio de hardware (Windows Core Audio via COM). Opcional: si no
# esta instalado, la deteccion de mute/hardware se desactiva sola y el resto
# de la app sigue funcionando con el control de silencio existente.
try:
    import comtypes as _comtypes
    from pycaw.pycaw import (AudioUtilities, IAudioEndpointVolume, EDataFlow, ERole,
                             IMMDeviceEnumerator, IAudioSessionManager2, IAudioSessionControl2)
    from pycaw.constants import CLSID_MMDeviceEnumerator as _CLSID_MMDeviceEnumerator
    from comtypes import CLSCTX_ALL
    from ctypes import cast as _cast_com, POINTER as _POINTER_com
    PYCAW_AVAILABLE = True
except Exception:
    PYCAW_AVAILABLE = False

# Captura en loopback del dispositivo de salida (lo que se oye por el
# audifono), para detectar si el cliente esta hablando. sounddevice/PortAudio
# normal NO soporta loopback WASAPI; PyAudioWPatch es un fork de PyAudio
# hecho especificamente para esto. Opcional: si no esta instalado, esta
# mejora anti-falsos-positivos se desactiva sola.
try:
    import pyaudiowpatch as _pyaudio_wpatch
    PYAUDIO_WPATCH_AVAILABLE = True
except Exception:
    PYAUDIO_WPATCH_AVAILABLE = False

# Capa de datos Supabase (migracion en curso, ver MIGRACION_SUPABASE.md en
# la rama migracion-supabase). Opcional: si el archivo no esta presente en
# este build o falta supabase_config.json, la app sigue funcionando 100%
# contra Sheets como hasta ahora - Supabase se usa en modo "doble escritura"
# donde ya este migrado un dominio, nunca como unica fuente todavia.
try:
    import datos_supabase as _datos_supabase
    DATOS_SUPABASE_DISPONIBLE = True
except Exception:
    DATOS_SUPABASE_DISPONIBLE = False

# =====================================================
# RUTAS Y ARCHIVOS DE CONFIGURACION
# =====================================================
if getattr(sys, "frozen", False):
    # Ejecutandose como .exe compilado con PyInstaller
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    # __file__ puede no existir en ciertos contextos (python -c, REPL, etc.)
    _file_path = globals().get("__file__")
    if _file_path:
        BASE_DIR = os.path.dirname(os.path.abspath(_file_path))
    else:
        BASE_DIR = os.getcwd()

# La configuracion y el archivo de credenciales de Google se buscan primero
# junto al ejecutable (BASE_DIR). Pero como ahi (ej. Program Files) puede no
# haber permiso de escritura, la config y los logs se GUARDAN en una carpeta
# de datos del usuario (%APPDATA%) en vez de junto al .exe.
if IS_WINDOWS:
    # Proteccion contra APPDATA=None o APPDATA=""
    _appdata = os.environ.get("APPDATA")
    if not _appdata:
        _home = os.path.expanduser("~")
        if not _home:
            _home = BASE_DIR
        _appdata = os.path.join(_home, "AppData", "Roaming")
    DATA_DIR = os.path.join(_appdata, "MDYCallReminder")
else:
    _home = os.path.expanduser("~")
    if not _home:
        _home = BASE_DIR
    DATA_DIR = os.path.join(_home, ".mdy_call_reminder")

os.makedirs(DATA_DIR, exist_ok=True)

CONFIG_PATH = os.path.join(DATA_DIR, "mdy_config.json")
JSON_KEY_FILE = os.path.join(BASE_DIR, "call_reminder_auth.json")
CRYPTO_KEY_FILE = os.path.join(BASE_DIR, "crypto.key")
LOG_PATH = os.path.join(DATA_DIR, "mdy_sheets_log.txt")
CRASH_LOG_PATH = os.path.join(DATA_DIR, "mdy_crash.log")
RUTA_FUENTE_ICONOS = os.path.join(BASE_DIR, "assets", "tabler-icons.ttf")
# Archivo (Google Fonts, licencia OFL, ver assets/Archivo-OFL.txt): la
# tipografia real del mockup de referencia - se empaqueta como archivo
# en vez de depender de que este instalada en el sistema.
RUTA_FUENTE_ARCHIVO_REGULAR = os.path.join(BASE_DIR, "assets", "Archivo-Regular.ttf")
RUTA_FUENTE_ARCHIVO_SEMIBOLD = os.path.join(BASE_DIR, "assets", "Archivo-SemiBold.ttf")
RUTA_FUENTE_ARCHIVO_EXTRABOLD = os.path.join(BASE_DIR, "assets", "Archivo-ExtraBold.ttf")


def log_evento(mensaje):
    """Escribe un renglon con fecha/hora en un archivo de log (LOG_PATH)."""
    linea = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {mensaje}"
    print(linea)
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(linea + "\n")
    except Exception:
        pass


def activar_diagnostico_de_cierres():
    """Instala toda la red de deteccion de cierres intempestivos, para que
    si la app se cierra sola (como el crash reportado de la barra de
    titulo) quede un rastro util en disco en vez de desaparecer sin dejar
    pista. Se llama una sola vez, lo antes posible al arrancar.

    Cubre 3 categorias distintas de cierre, cada una con su propio
    mecanismo porque NINGUNO por si solo las cubre todas:

    1. Crash NATIVO (segfault, access violation de Windows, stack
       overflow) - el tipico "se cerro solo, ni siquiera hay traceback de
       Python". Un try/except normal NO PUEDE atajar esto (el proceso
       muere a nivel del sistema operativo, no lanza una excepcion de
       Python). Se usa faulthandler.enable(), que registra un manejador a
       nivel del interprete de C: si el proceso recibe una señal fatal
       (o, en Windows, una excepcion estructurada como un access
       violation), vuelca el estado de todos los hilos de Python a
       mdy_crash.log ANTES de morir.
    2. Excepcion de Python sin capturar que escape del hilo principal
       fuera de cualquier try/except (poco comun, pero posible antes de
       que exista la ventana o dentro de codigo a nivel de modulo) -
       sys.excepthook.
    3. Excepcion sin capturar dentro de un hilo en segundo plano (esta
       app crea muchos threading.Thread para las llamadas a Google
       Sheets) - por defecto Python solo la imprime a stderr, invisible
       en un .exe --windowed. threading.excepthook la deja en el log.

    Ademas dej a un marcador de "sesion iniciada" con el PID al arrancar y
    uno de "cierre normal" via atexit - si en el log aparece un inicio sin
    su cierre normal correspondiente, eso por si solo ya confirma que esa
    sesion termino de forma anormal, incluso si ninguno de los mecanismos
    de arriba logro registrar la causa exacta.

    mdy_crash.log en particular NO trae fecha/hora en sus propios volcados:
    faulthandler los escribe desde un manejador de señal de muy bajo nivel
    (para poder funcionar incluso en un access violation, que es
    literalmente el proceso cayendose) que no puede llamar a codigo Python
    arbitrario como datetime.now() de forma segura - por eso el formato del
    volcado es fijo y no acepta timestamps propios. Para poder ubicar
    CUANDO paso un crash real, se escribe una marca de fecha/hora en ESE
    mismo archivo al arrancar la sesion y despues cada 15s mientras la app
    siga viva (ver MDYCallReminderApp._latido_log_crash) - un crash real
    queda "encajonado" entre la ultima marca antes de el (todavia vivo) y
    la ausencia de la siguiente (murio antes de llegar a escribirla),
    suficiente precision para cruzarlo con otros logs con hora
    (mdy_sheets_log.txt)."""
    try:
        _archivo_crash = open(CRASH_LOG_PATH, "a", encoding="utf-8")
        _archivo_crash.write(
            f"\n[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] "
            f"===== INICIO DE SESION (PID {os.getpid()}) =====\n")
        _archivo_crash.flush()
        faulthandler.enable(file=_archivo_crash, all_threads=True)
    except Exception:
        pass

    def _excepthook(tipo, valor, tb):
        try:
            import traceback
            log_evento("EXCEPCION NO CAPTURADA (hilo principal):\n"
                      + "".join(traceback.format_exception(tipo, valor, tb)))
        except Exception:
            pass
        sys.__excepthook__(tipo, valor, tb)
    sys.excepthook = _excepthook

    def _threading_excepthook(args):
        try:
            import traceback
            nombre_hilo = getattr(args.thread, "name", "?")
            log_evento(f"EXCEPCION NO CAPTURADA (hilo '{nombre_hilo}'):\n"
                      + "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)))
        except Exception:
            pass
    try:
        threading.excepthook = _threading_excepthook
    except Exception:
        pass

    pid = os.getpid()
    log_evento(f"===== INICIO DE SESION (PID {pid}, build {globals().get('APP_BUILD', '?')}) =====")

    def _marcar_cierre_normal():
        log_evento(f"===== CIERRE NORMAL (PID {pid}) =====")
    atexit.register(_marcar_cierre_normal)


def activar_dpi_awareness():
    """Sin esto, en una PC con la escala de pantalla de Windows en mas de
    100% (muy comun en laptops modernas: 125%, 150%...) el proceso corre
    en modo "DPI-unaware": Windows dibuja toda la ventana a 96 DPI y
    despues la estira por bitmap para que ocupe el tamano fisico
    correcto. Eso se ve borroso y, mas relevante para lo reportado, hace
    que el contenido armado dentro de una geometria fija (ej.
    "1200x680") no entre en el espacio real ya estirado - dando la
    sensacion de una ventana "recortada" que solo se arregla
    redimensionandola a mano (al hacerlo, Tk recalcula su layout con mas
    espacio disponible y el contenido faltante aparece).

    Pedirle a Windows que el proceso sea consciente del DPI evita ese
    estiramiento: se prueban las 3 formas de pedirlo, de la mas nueva a
    la mas vieja, quedandose con la primera que funcione en esa version
    de Windows. Debe llamarse UNA vez, antes de crear cualquier ventana
    (root = tk.Tk()) - despues de eso ya no tiene efecto. Si todas
    fallan (otro sistema operativo, Windows muy viejo) no hace nada y la
    app sigue funcionando como hasta ahora."""
    if not IS_WINDOWS:
        return
    try:
        import ctypes
    except Exception:
        return
    try:
        # Windows 10 1703+: reconoce la escala de cada monitor por
        # separado (varios monitores con distinto DPI conectados a la vez).
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        # Windows 8.1+: un solo valor de DPI para todo el sistema.
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
        return
    except Exception:
        pass
    try:
        # Windows Vista/7: variante mas vieja y limitada, mejor que nada.
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def activar_fuente_archivo():
    """Registra los 3 archivos de la tipografia Archivo (Regular/SemiBold/
    ExtraBold, empaquetados en assets/) como fuentes PRIVADAS del proceso
    via AddFontResourceExW con FR_PRIVATE - no requiere ser administrador,
    no las instala para el resto de Windows, y se desregistran solas al
    cerrar el proceso (Windows lo hace automaticamente). Debe llamarse UNA
    vez, antes de crear cualquier ventana o widget que use estas fuentes
    (los FONT_* de mas abajo). Si algo falla (archivo faltante, otro
    sistema operativo, version de Windows sin esta API) no rompe nada: los
    widgets simplemente caen de vuelta a la fuente por defecto de Tk, como
    pasaba antes de este cambio."""
    if not IS_WINDOWS:
        return
    try:
        import ctypes
    except Exception:
        return
    FR_PRIVATE = 0x10
    for ruta in (RUTA_FUENTE_ARCHIVO_REGULAR, RUTA_FUENTE_ARCHIVO_SEMIBOLD, RUTA_FUENTE_ARCHIVO_EXTRABOLD):
        try:
            ctypes.windll.gdi32.AddFontResourceExW(ruta, FR_PRIVATE, 0)
        except Exception:
            pass


SPREADSHEET_ID = "16JoylekXICMwufUOCd-bXFOX9XwNr3XbdlhTh9-w380"
APP_NAME = "MDYCallReminder"
# Se muestra en chiquito en el login (ver _construir_pantalla_login_impl) y
# se sube a mano en cada cambio relevante. Unico proposito: poder confirmar
# de un vistazo, sin ambiguedad, si un .exe instalado en una PC realmente
# trae un fix puntual, en vez de asumirlo por fecha/hora de compilacion.
APP_BUILD = "2026-09-16.30 (migracion-supabase: doble escritura de los 7 dominios completa)"


SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

AGENTS_SPREADSHEET_ID = "1Uupi9Sq0xZckf9wojLUU3vJ3_p-B4X2PwinuYHL8w1I"
AGENTS_HEADERS = [
    "Usuario", "Nombre del Agente", "Campana", "Contrasena",
    "Fecha de Alta", "Debe Cambiar Clave", "Rol", "Campanas asignadas",
]
ROL_AGENTE = "Agente"
ROL_SUPERVISOR = "Supervisor"
ROL_EJECUTIVO = "Ejecutivo"
ROL_MASTER = "Master"

# =====================================================
# CIFRADO DE DATOS SENSIBLES (numeros de telefono)
# =====================================================
# Clave simetrica leida de un archivo externo (crypto.key, junto al .exe,
# igual que call_reminder_auth.json) en vez de embebida en el codigo fuente.
# El objetivo es que un numero de telefono no quede legible para quien solo
# tiene acceso de vista a la hoja de Google Sheets (sin pasar por la app) -
# el mismo nivel de confianza que ya tiene el archivo de credenciales de
# Google. No protege contra alguien con el ejecutable/codigo fuente, eso no
# es el riesgo que se pidio cubrir.
try:
    with open(CRYPTO_KEY_FILE, "rb") as _f:
        _CIFRADO_CLAVE = _f.read().strip()
    from cryptography.fernet import Fernet as _Fernet, InvalidToken as _InvalidToken
    _fernet = _Fernet(_CIFRADO_CLAVE)
    CIFRADO_DISPONIBLE = True
except Exception:
    _fernet = None
    _InvalidToken = Exception
    CIFRADO_DISPONIBLE = False


def cifrar_texto(valor):
    """Cifra un texto sensible (ej. numero de telefono) antes de guardarlo
    en Sheets. Si el cifrado no esta disponible en este entorno, devuelve el
    valor tal cual (no bloquea el guardado, solo se pierde la proteccion)."""
    valor = (valor or "").strip()
    if not valor or not CIFRADO_DISPONIBLE:
        return valor
    return _fernet.encrypt(valor.encode("utf-8")).decode("ascii")


def descifrar_texto(valor):
    """Descifra un valor guardado con cifrar_texto. Si el valor no es un
    token valido (ej. una fila historica guardada antes de activar el
    cifrado, o el cifrado no esta disponible), lo devuelve tal cual para no
    perder informacion ya guardada."""
    valor = str(valor or "").strip()
    if not valor or not CIFRADO_DISPONIBLE:
        return valor
    try:
        return _fernet.decrypt(valor.encode("ascii")).decode("utf-8")
    except (_InvalidToken, ValueError, Exception):
        return valor

BITACORA_SPREADSHEET_ID = "1J4k98qmgRAIgfXazveLiK6Y1p6_2pbm3onqR50qc-OY"
BITACORA_HOJA_NOMBRE = "Bitacora"
BITACORA_HEADERS = [
    "Fecha y hora de guardado",
    "Fecha de ultima modificacion",
    "Usuario",
    "Nombre del agente",
    "SN de llamada",
    "Motivo de llamada",
    "Notas de la llamada",
    "solucion",
    "Customer ID",
]

# =====================================================
# CONFIGURACION POR DEFECTO
# =====================================================
DEFAULT_CONFIG = {
    "primera_alerta_seg": 30,
    "tiempo_critico_seg": 60,
    "loop_alerta_critica_seg": 30,
    "tiempo_espera_inicio_conteo": 10,
    "popup_activado": True,
    "sonido_activado": True,
    "vibracion_activada": True,
    "proceso_monitoreado": "",
    "url_permitida": "",
    "umbral_silencio": 0.012,
    "umbral_silencio_cliente": 0.012,
    "autoarranque": True,
    "usar_deteccion_audifono": True,
    # Nuevos umbrales para el semaforo de pendientes (minutos)
    "semaforo_verde_min": 30,   # falta mas de esto -> verde
    "semaforo_amarillo_min": 0, # entre esto y verde -> amarillo; menos -> rojo
    # Alertas de mute (mismo patron que primera_alerta_seg/tiempo_critico_seg/
    # loop_alerta_critica_seg, pero para cuando el microfono esta muteado)
    "mute_primera_alerta_seg": 120,
    "mute_tiempo_critico_seg": 300,
    "mute_loop_alerta_critica_seg": 15,
}


def hash_password(texto):
    import hashlib
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def cargar_config():
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            cfg = DEFAULT_CONFIG.copy()
            cfg.update(data)
            return cfg
        except Exception:
            pass
    cfg = DEFAULT_CONFIG.copy()
    guardar_config(cfg)
    return cfg


def guardar_config(cfg):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=4, ensure_ascii=False)


def agregar_bloque_bitacora(sn_llamada, customer_id, cliente, motivo, notas, remedio,
                            worksheet_bitacora=None, usuario="", nombre_agente=""):
    """Guarda el registro de bitacora UNICAMENTE en Google Sheets. Antes
    tambien escribia una copia en texto plano sin cifrar en el Escritorio
    del usuario (bitacora_de_llamadas.txt) - se saco por pedido explicito
    (vulneraba el protocolo de seguridad: datos de clientes en un archivo
    local sin cifrar, fuera del control de acceso de la hoja de calculo)."""
    fecha_hora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    ok_sheets = True
    if worksheet_bitacora is not None:
        try:
            worksheet_bitacora.append_row([
                fecha_hora, fecha_hora, usuario or "", nombre_agente or "",
                sn_llamada or "", motivo or "", notas or "", remedio or "", customer_id or "",
            ])
        except Exception as e:
            log_evento(f"BITACORA: no se pudo escribir la fila en Google Sheets: {e}")
            ok_sheets = False
    else:
        log_evento("BITACORA: worksheet_bitacora es None (sin conexion).")
        ok_sheets = False
    return ok_sheets


def listar_bitacora_usuario(worksheet, usuario, fecha=None, sn_llamada=None):
    if worksheet is None:
        return []
    try:
        registros = _leer_con_candado_sheets(worksheet.get_all_records)
    except Exception as e:
        log_evento(f"BITACORA: error listando registros: {e}")
        return []
    usuario_norm = (usuario or "").strip().lower()
    sn_norm = (sn_llamada or "").strip().lower()
    resultado = []
    for i, registro in enumerate(registros):
        if str(registro.get("Usuario", "")).strip().lower() != usuario_norm:
            continue
        if fecha is not None:
            fecha_guardado_txt = str(registro.get("Fecha y hora de guardado", "")).strip()
            fecha_registro = None
            for formato in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
                try:
                    fecha_registro = datetime.strptime(fecha_guardado_txt[:19], formato).date()
                    break
                except Exception:
                    continue
            if fecha_registro is None or fecha_registro != fecha:
                continue
        if sn_norm and sn_norm not in str(registro.get("SN de llamada", "")).strip().lower():
            continue
        registro["_fila"] = i + 2
        resultado.append(registro)
    resultado.sort(key=lambda r: str(r.get("Fecha y hora de guardado", "")), reverse=True)
    return resultado


def listar_bitacora_todos(worksheet, fecha=None, usuario=None, sn_llamada=None, usuarios_permitidos=None):
    """usuarios_permitidos: si se pasa (set/lista de nombres de usuario), solo
    se devuelven registros de esos usuarios - se usa para limitar la vista de
    un supervisor a los agentes de su campana (la bitacora no tiene columna
    propia de campana, asi que se filtra por pertenencia de usuario)."""
    if worksheet is None:
        return []
    try:
        registros = _leer_con_candado_sheets(worksheet.get_all_records)
    except Exception as e:
        log_evento(f"BITACORA: error listando registros (supervisor): {e}")
        return []
    usuario_norm = (usuario or "").strip().lower()
    sn_norm = (sn_llamada or "").strip().lower()
    permitidos_norm = ({u.strip().lower() for u in usuarios_permitidos} if usuarios_permitidos is not None else None)
    resultado = []
    for i, registro in enumerate(registros):
        if usuario_norm and str(registro.get("Usuario", "")).strip().lower() != usuario_norm:
            continue
        if permitidos_norm is not None and str(registro.get("Usuario", "")).strip().lower() not in permitidos_norm:
            continue
        if fecha is not None:
            fecha_guardado_txt = str(registro.get("Fecha y hora de guardado", "")).strip()
            fecha_registro = None
            for formato in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
                try:
                    fecha_registro = datetime.strptime(fecha_guardado_txt[:19], formato).date()
                    break
                except Exception:
                    continue
            if fecha_registro is None or fecha_registro != fecha:
                continue
        if sn_norm and sn_norm not in str(registro.get("SN de llamada", "")).strip().lower():
            continue
        registro["_fila"] = i + 2
        resultado.append(registro)
    resultado.sort(key=lambda r: str(r.get("Fecha y hora de guardado", "")), reverse=True)
    return resultado


def actualizar_registro_bitacora(worksheet, fila, motivo=None, notas=None,
                                 remedio=None, sn_llamada=None, customer_id=None):
    if worksheet is None or fila is None:
        return False
    try:
        if sn_llamada is not None:
            worksheet.update_cell(fila, BITACORA_HEADERS.index("SN de llamada") + 1, sn_llamada.strip())
        if customer_id is not None:
            worksheet.update_cell(fila, BITACORA_HEADERS.index("Customer ID") + 1, customer_id.strip())
        if motivo is not None:
            worksheet.update_cell(fila, BITACORA_HEADERS.index("Motivo de llamada") + 1, motivo.strip())
        if notas is not None:
            worksheet.update_cell(fila, BITACORA_HEADERS.index("Notas de la llamada") + 1, notas.strip())
        if remedio is not None:
            worksheet.update_cell(fila, BITACORA_HEADERS.index("solucion") + 1, remedio.strip())
        fecha_mod = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        worksheet.update_cell(fila, BITACORA_HEADERS.index("Fecha de ultima modificacion") + 1, fecha_mod)
        return True
    except Exception as e:
        log_evento(f"BITACORA: error actualizando el registro (fila {fila}): {e}")
        return False

# =====================================================
# CONEXION GOOGLE SHEETS
# =====================================================
CALL_LOG_HEADERS = [
    "Usuario", "Nombre del agente", "Nombre de la campana", "Fecha_Hora",
    "Status", "Tiempo en espera", "Estado", "Sustento / Evidencia",
]
_COL_ESTADO = 7
_COL_SUSTENTO = 8

_ALIAS_CAMPOS_EVENTO = {
    "usuario": ["Usuario"],
    "nombre_agente": ["Nombre del agente", "Nombre del Agente"],
    "campana": ["Nombre de la campana", "Campana"],
    "fecha_hora": ["Fecha_Hora", "Fecha y hora"],
    "status": ["Status", "Tipo de evento"],
    "tiempo_espera": ["Tiempo en espera", "Duracion (segundos)", "Duracion (segundos)"],
}


def _valor_evento(registro, campo):
    for clave in _ALIAS_CAMPOS_EVENTO.get(campo, []):
        if clave in registro and str(registro[clave]).strip() != "":
            return registro[clave]
    return ""


def conectar_sheets():
    try:
        creds = Credentials.from_service_account_file(JSON_KEY_FILE, scopes=SCOPES)
        gc = gspread.authorize(creds)
        sheet = gc.open_by_key(SPREADSHEET_ID)
        worksheet = sheet.get_worksheet(0)
    except Exception as e:
        log_evento(f"EVENTOS: error al conectar (ID {SPREADSHEET_ID}): {e}")
        print("No se pudo conectar a Google Sheets:", e)
        return None
    try:
        primera_fila = [c.strip() for c in worksheet.row_values(1)]
    except Exception:
        primera_fila = []
    try:
        if not primera_fila:
            worksheet.insert_row(CALL_LOG_HEADERS, 1)
        elif primera_fila[0].lower() != "usuario":
            worksheet.insert_row(CALL_LOG_HEADERS, 1)
        else:
            cabecera_actualizada = list(primera_fila)
            for col_nombre in CALL_LOG_HEADERS:
                if col_nombre not in cabecera_actualizada:
                    cabecera_actualizada.append(col_nombre)
            _alias_inv = {
                "Tipo de evento": "Status",
                "Duracion (segundos)": "Tiempo en espera",
                "Fecha y hora": "Fecha_Hora",
                "Nombre del Agente": "Nombre del agente",
                "Campana": "Nombre de la campana",
            }
            cabecera_actualizada = [_alias_inv.get(c, c) for c in cabecera_actualizada]
            if cabecera_actualizada != primera_fila:
                worksheet.update("A1", [cabecera_actualizada])
    except Exception as e:
        log_evento(f"EVENTOS: no se pudo preparar el encabezado: {e}")
        print("Aviso: no se pudo preparar el encabezado de eventos:", e)
    return worksheet


def listar_eventos(worksheet, fecha=None, usuario=None, status=None, campana=None):
    if worksheet is None:
        return []
    try:
        registros = worksheet.get_all_records()
    except Exception as e:
        log_evento(f"EVENTOS: error al listar registros: {e}")
        return []
    campanas_permitidas = _filtro_campanas_normalizado(campana)
    resultado = []
    for r in registros:
        status_fila = str(_valor_evento(r, "status")).strip()
        if status and status.strip().lower() not in ("todos", "") and \
                status_fila.lower() != status.strip().lower():
            continue
        if fecha and not str(_valor_evento(r, "fecha_hora")).startswith(fecha):
            continue
        if usuario and str(_valor_evento(r, "usuario")).strip().lower() != usuario.strip().lower():
            continue
        if campanas_permitidas and str(_valor_evento(r, "campana")).strip().lower() not in campanas_permitidas:
            continue
        resultado.append(r)
    return resultado


def listar_status_disponibles(worksheet):
    if worksheet is None:
        return []
    try:
        registros = worksheet.get_all_records()
    except Exception:
        return []
    valores = {str(_valor_evento(r, "status")).strip() for r in registros}
    valores.discard("")
    return sorted(valores)


def conectar_hoja_bitacora():
    if not os.path.exists(JSON_KEY_FILE):
        log_evento(f"BITACORA: no se encontro el archivo de credenciales en: {JSON_KEY_FILE}.")
        return None
    try:
        creds = Credentials.from_service_account_file(JSON_KEY_FILE, scopes=SCOPES)
    except Exception as e:
        log_evento(f"BITACORA: error leyendo credenciales: {e}")
        return None
    try:
        gc = gspread.authorize(creds)
    except Exception as e:
        log_evento(f"BITACORA: error autorizando: {e}")
        return None
    try:
        sheet = gc.open_by_key(BITACORA_SPREADSHEET_ID)
    except gspread.exceptions.SpreadsheetNotFound:
        log_evento(f"BITACORA: spreadsheet no encontrada. ID: {BITACORA_SPREADSHEET_ID}")
        return None
    except Exception as e:
        log_evento(f"BITACORA: error abriendo spreadsheet: {e}")
        return None
    try:
        try:
            hojas_existentes = {ws.title: ws for ws in sheet.worksheets()}
        except Exception:
            hojas_existentes = {}
        worksheet = hojas_existentes.get(BITACORA_HOJA_NOMBRE)
        if worksheet is None:
            try:
                worksheet = sheet.add_worksheet(
                    title=BITACORA_HOJA_NOMBRE, rows=1000, cols=len(BITACORA_HEADERS)
                )
            except gspread.exceptions.APIError as e:
                if "already exists" in str(e):
                    for ws in sheet.worksheets():
                        if ws.title.strip().lower() == BITACORA_HOJA_NOMBRE.strip().lower():
                            worksheet = ws
                            break
                    if worksheet is None:
                        raise
                else:
                    raise
        primera_fila = worksheet.row_values(1)
        if [c.strip() for c in primera_fila] != BITACORA_HEADERS:
            worksheet.update("A1", [BITACORA_HEADERS])
        log_evento("BITACORA: conexion establecida correctamente.")
        return worksheet
    except Exception as e:
        log_evento(f"BITACORA: error preparando pestana: {e}")
        return None

# =====================================================
# CONEXION Y CRUD: HOJA DE AGENTES
# =====================================================
def conectar_hoja_agentes():
    try:
        creds = Credentials.from_service_account_file(JSON_KEY_FILE, scopes=SCOPES)
        gc = gspread.authorize(creds)
        sheet = gc.open_by_key(AGENTS_SPREADSHEET_ID)
        worksheet = sheet.get_worksheet(0)
    except Exception as e:
        log_evento(f"AGENTES: error al conectar (ID {AGENTS_SPREADSHEET_ID}): {e}")
        return None
    try:
        primera_fila = worksheet.row_values(1)
        if [c.strip() for c in primera_fila] != AGENTS_HEADERS:
            if worksheet.col_count < len(AGENTS_HEADERS):
                worksheet.resize(cols=len(AGENTS_HEADERS))
            worksheet.update("A1", [AGENTS_HEADERS])
    except Exception as e:
        log_evento(f"AGENTES: no se pudo actualizar el encabezado: {e}")
    return worksheet


def _filtro_campanas_normalizado(filtro):
    """Normaliza el parametro 'campana' que aceptan listar_agentes() y
    listar_estado_en_vivo(): None/vacio -> sin filtro (None); un string ->
    esa unica campana; una lista/tupla/set -> varias campanas a la vez
    (ej. las asignadas por un Master a un Ejecutivo/Supervisor). Siempre
    en minuscula/sin espacios para comparar sin distinguir eso."""
    if not filtro:
        return None
    if isinstance(filtro, (list, set, tuple)):
        normalizado = {str(c).strip().lower() for c in filtro if str(c).strip()}
        return normalizado or None
    return {str(filtro).strip().lower()}


def listar_agentes(worksheet, campana=None):
    if worksheet is None:
        return []
    try:
        registros = worksheet.get_all_records()
    except Exception as e:
        print("Error al listar agentes:", e)
        return []
    permitidas = _filtro_campanas_normalizado(campana)
    if not permitidas:
        return registros
    return [r for r in registros if str(r.get("Campana", "")).strip().lower() in permitidas]


def buscar_agente(worksheet, usuario):
    if worksheet is None:
        return None, None
    try:
        registros = worksheet.get_all_records()
    except Exception as e:
        print("Error al buscar agente:", e)
        return None, None
    usuario_norm = usuario.strip().lower()
    for i, registro in enumerate(registros):
        if str(registro.get("Usuario", "")).strip().lower() == usuario_norm:
            return i + 2, registro
    return None, None


def crear_agente(worksheet, usuario, nombre, campana, password_plano, rol=ROL_AGENTE, campanas_asignadas=None):
    if worksheet is None:
        return False
    fecha_alta = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        worksheet.append_row([
            usuario.strip(), nombre.strip(), campana.strip(),
            hash_password(password_plano), fecha_alta, "Si", rol or ROL_AGENTE,
            _campanas_asignadas_a_texto(campanas_asignadas),
        ])
        return True
    except Exception as e:
        print("Error al crear agente:", e)
        return False


def campanas_asignadas_de_registro(registro):
    """Lista de campanas de vista asignadas por un Master a un Ejecutivo/
    Supervisor especifico (columna 'Campanas asignadas', separadas por
    coma). Lista vacia = sin restriccion (ese usuario ve lo de siempre
    segun su rol: Ejecutivo ve todas, Supervisor ve solo la suya)."""
    valor = str(registro.get("Campanas asignadas", "") or "").strip()
    if not valor:
        return []
    return [c.strip() for c in valor.split(",") if c.strip()]


def _campanas_asignadas_a_texto(campanas):
    return ", ".join(c.strip() for c in (campanas or []) if c.strip())


# =====================================================
# CONEXION Y CRUD: HOJA DE CAMPANAS
# =====================================================
# Lista maestra de campanas validas, para que al crear/editar un agente el
# campo "Campana" sea un seleccionable (sin escribirlo a mano) y no se
# generen variantes distintas del mismo nombre (mayusculas, espacios,
# errores de tipeo) que despues rompen los filtros de la vista de
# supervisor (listar_agentes(campana=...), _campana_activa(), etc.).
CAMPANAS_HEADERS = ["Nombre"]


def conectar_hoja_campanas():
    """Pestana 'Campanas' dentro del mismo libro de agentes (se crea sola
    la primera vez si no existe)."""
    try:
        creds = Credentials.from_service_account_file(JSON_KEY_FILE, scopes=SCOPES)
        gc = gspread.authorize(creds)
        libro = gc.open_by_key(AGENTS_SPREADSHEET_ID)
    except Exception as e:
        log_evento(f"CAMPANAS: error al conectar: {e}")
        return None
    try:
        worksheet = libro.worksheet("Campanas")
    except gspread.exceptions.WorksheetNotFound:
        try:
            worksheet = libro.add_worksheet(title="Campanas", rows=200, cols=len(CAMPANAS_HEADERS) + 1)
            worksheet.update("A1", [CAMPANAS_HEADERS])
        except Exception as e:
            log_evento(f"CAMPANAS: no se pudo crear la pestana: {e}")
            return None
    except Exception as e:
        log_evento(f"CAMPANAS: error al abrir la pestana: {e}")
        return None
    try:
        primera_fila = [c.strip() for c in worksheet.row_values(1)]
        if not primera_fila:
            worksheet.update("A1", [CAMPANAS_HEADERS])
    except Exception as e:
        log_evento(f"CAMPANAS: no se pudo preparar el encabezado: {e}")
    return worksheet


def listar_campanas(worksheet):
    """Nombres de campana ya registrados, unicos y ordenados. Lista vacia
    si no hay conexion (el llamador debe permitir seguir usando el campo
    de todas formas, ver _campo_campana)."""
    if worksheet is None:
        return []
    try:
        valores = worksheet.col_values(1)[1:]  # se salta el encabezado
    except Exception as e:
        print("Error al listar campanas:", e)
        return []
    nombres = {v.strip() for v in valores if v and v.strip()}
    return sorted(nombres, key=str.lower)


def crear_campana(worksheet, nombre):
    """Agrega una campana nueva a la lista maestra. Devuelve False si ya
    existe (comparacion sin distinguir mayusculas/espacios) para no
    duplicar el mismo nombre con variantes."""
    if worksheet is None or not nombre or not nombre.strip():
        return False
    nombre = nombre.strip()
    existentes = {n.lower() for n in listar_campanas(worksheet)}
    if nombre.lower() in existentes:
        return False
    try:
        worksheet.append_row([nombre])
        return True
    except Exception as e:
        print("Error al crear campana:", e)
        return False


def rol_de_registro(registro):
    valor = str(registro.get("Rol", "")).strip().lower()
    if valor.startswith("master"):
        return ROL_MASTER
    if valor.startswith("ejecut"):
        return ROL_EJECUTIVO
    if valor.startswith("super"):
        return ROL_SUPERVISOR
    return ROL_AGENTE


def actualizar_agente(worksheet, fila, nombre=None, campana=None,
                      password_plano=None, debe_cambiar=None, rol=None,
                      campanas_asignadas=None):
    if worksheet is None or fila is None:
        return False
    try:
        if nombre is not None:
            worksheet.update_cell(fila, AGENTS_HEADERS.index("Nombre del Agente") + 1, nombre.strip())
        if campana is not None:
            worksheet.update_cell(fila, AGENTS_HEADERS.index("Campana") + 1, campana.strip())
        if password_plano is not None:
            worksheet.update_cell(fila, AGENTS_HEADERS.index("Contrasena") + 1, hash_password(password_plano))
        if debe_cambiar is not None:
            worksheet.update_cell(fila, AGENTS_HEADERS.index("Debe Cambiar Clave") + 1, debe_cambiar)
        if rol is not None:
            worksheet.update_cell(fila, AGENTS_HEADERS.index("Rol") + 1, rol)
        if campanas_asignadas is not None:
            worksheet.update_cell(fila, AGENTS_HEADERS.index("Campanas asignadas") + 1,
                                  _campanas_asignadas_a_texto(campanas_asignadas))
        return True
    except Exception as e:
        print("Error al actualizar agente:", e)
        return False


def eliminar_agente(worksheet, fila):
    if worksheet is None or fila is None:
        return False
    try:
        worksheet.delete_rows(fila)
        return True
    except Exception as e:
        print("Error al eliminar agente:", e)
        return False


def clave_pendiente_de_cambio(registro):
    valor = str(registro.get("Debe Cambiar Clave", "")).strip().lower()
    return valor in ("si", "yes", "true", "1")

# =====================================================
# AUTOARRANQUE CON WINDOWS
# =====================================================
def configurar_autoarranque(activar: bool):
    if not IS_WINDOWS:
        return
    key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    try:
        reg = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_ALL_ACCESS)
        if activar:
            if getattr(sys, "frozen", False):
                watchdog_exe = os.path.join(BASE_DIR, "MDYWatchdog.exe")
                exe_path = f'"{watchdog_exe}"'
            else:
                watchdog_py = os.path.join(BASE_DIR, "mdy_watchdog.py")
                exe_path = f'"{sys.executable}" "{watchdog_py}"'
            winreg.SetValueEx(reg, APP_NAME, 0, winreg.REG_SZ, exe_path)
        else:
            try:
                winreg.DeleteValue(reg, APP_NAME)
            except FileNotFoundError:
                pass
        winreg.CloseKey(reg)
    except Exception as e:
        print("No se pudo configurar autoarranque:", e)

# =====================================================
# VERIFICACION DE PROCESO / URL PERMITIDA
# =====================================================
def listar_procesos_activos():
    nombres = set()
    if PSUTIL_AVAILABLE:
        for proc in psutil.process_iter(["name"]):
            try:
                nombre = proc.info.get("name")
                if nombre:
                    nombres.add(nombre)
            except Exception:
                continue
    return sorted(nombres, key=str.lower)


def listar_titulos_ventana():
    titulos = []
    if IS_WINDOWS:
        try:
            import win32gui
            def callback(hwnd, lista):
                if win32gui.IsWindowVisible(hwnd):
                    titulo = win32gui.GetWindowText(hwnd)
                    if titulo and titulo.strip():
                        lista.append(titulo.strip())
            win32gui.EnumWindows(callback, titulos)
        except Exception:
            pass
    return sorted(set(titulos), key=str.lower)


_HILOS_COM_INICIALIZADOS = set()


def _mitigar_crash_com_multihilo():
    """Access violation reportado en produccion (mdy_crash.log), 2 VECES:
    un objeto COM (pycaw/comtypes en el hilo de MonitorAudio._loop, o
    PyAudioWPatch/PortAudio en el hilo de _loop_audifono - cada uno con su
    propio apartamento COM inicializado por separado, ver
    _asegurar_com_inicializado) terminaba liberandose (Release()) durante
    una recoleccion de basura CICLICA - segun el propio volcado, la
    excepcion ocurrio dentro de __del__/Release() con "Garbage-collecting"
    como primera linea del hilo.

    La recoleccion ciclica de Python NO respeta que hilo "es dueno" de un
    objeto: corre quien sea que dispare el umbral de asignaciones en ese
    momento (el candidato tipico: los propios objetos POINTER(...) que usan
    tanto comtypes como PortAudio para hablarle a WASAPI, que por como
    cachean su tabla de metodos internamente pueden terminar en un ciclo de
    referencias en vez de liberarse por conteo de referencias simple e
    inmediato). Liberar una interfaz COM STA desde un hilo que nunca llamo
    CoInitialize para ESE apartamento es memoria invalida -> access
    violation.

    PRIMER INTENTO (insuficiente): desactivar el recolector automatico pero
    seguir llamando gc.collect() a mano desde hilos "seguros" (el propio
    hilo de audio, periodicamente). Parecia razonable pero volvio a
    crashear exactamente ahi - gc.collect() NO esta scopeado por hilo ni
    por apartamento: una vez invocado, recorre y libera CUALQUIER objeto
    colectable de TODO el proceso, sin importar en que hilo se lo llamo.
    Con 2 apartamentos COM distintos activos a la vez (pycaw en _loop,
    PortAudio/WASAPI en _loop_audifono), un gc.collect() lanzado desde
    CUALQUIERA de los 2 hilos puede terminar liberando un objeto del OTRO
    apartamento - el mismo bug, solo que mas raro en vez de eliminado.

    MITIGACION REAL: se desactiva el recolector ciclico Y NUNCA se lo
    vuelve a invocar a mano en ningun lado (ni gc.collect() ni gc.enable())
    - sin ninguna recoleccion ciclica en todo el proceso, un objeto COM que
    solo se usa dentro de un hilo se libera por conteo de referencias
    simple, en ESE MISMO hilo, en el momento en que deja de usarse (nunca
    necesita que el recolector ciclico intervenga). El costo real es que
    un verdadero ciclo de referencias en Python (closures de dialogos que
    se reconstruyen, etc.) ya no se libera solo y queda en memoria hasta
    que el proceso termina - un memory leak lento a lo largo de un turno,
    pero un problema muchisimo mas chico que un crash que corta una
    llamada en curso."""
    gc.disable()


def _asegurar_com_inicializado():
    """pycaw/comtypes usan COM, que exige inicializarse una vez por hilo
    (CoInitialize) antes de crear objetos COM en ese hilo. El monitor de
    audio corre en un hilo de background aparte; sin esto, cada llamada a
    microfono_esta_muteado() desde ese hilo creaba objetos COM "huerfanos"
    (sin apartamento inicializado), lo que con el tiempo termina colgando o
    crasheando el proceso. Se llama una vez por hilo (idempotente)."""
    if not PYCAW_AVAILABLE:
        return
    tid = threading.get_ident()
    if tid in _HILOS_COM_INICIALIZADOS:
        return
    try:
        _comtypes.CoInitialize()
    except Exception:
        pass
    _HILOS_COM_INICIALIZADOS.add(tid)


def _endpoint_volumen_microfono(rol="communications"):
    """Crea (sin cachear - el llamador decide si cachea) la interfaz
    IAudioEndpointVolume del microfono por defecto para el rol pedido
    ('communications' o 'multimedia'). Se consulta 'communications' primero
    porque es el rol que Windows usa para llamadas/VoIP - algunos audifonos
    USB (ej. Plantronics/Poly) quedan como default de comunicaciones pero no
    como default multimedia, y pycaw por defecto solo mira multimedia."""
    _asegurar_com_inicializado()
    deviceEnumerator = _comtypes.CoCreateInstance(
        _CLSID_MMDeviceEnumerator, IMMDeviceEnumerator, _comtypes.CLSCTX_INPROC_SERVER)
    role_val = ERole.eCommunications.value if rol == "communications" else ERole.eMultimedia.value
    dispositivo = deviceEnumerator.GetDefaultAudioEndpoint(EDataFlow.eCapture.value, role_val)
    interface = dispositivo.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return _cast_com(interface, _POINTER_com(IAudioEndpointVolume))


def microfono_hardware_disponible():
    """Reemplaza la vieja heuristica de 'un navegador esta usando el
    microfono' (leia el registro de Windows CapabilityAccessManager
    adivinando por nombre de proceso, poco confiable y no aplica a
    softphones que no son navegador) por el estado real de hardware: el
    microfono por defecto de Windows existe y se puede activar. Devuelve
    None si no se puede determinar (pycaw no disponible)."""
    if not (IS_WINDOWS and PYCAW_AVAILABLE):
        return None
    try:
        _asegurar_com_inicializado()
        mic = AudioUtilities.GetMicrophone()
        return mic is not None
    except Exception:
        return None


def microfono_esta_muteado(cache_endpoints=None):
    """Estado real de mute del microfono por defecto, via la API de Windows
    Core Audio (IAudioEndpointVolume). Revisa el rol 'communications' Y
    'multimedia' (ver _endpoint_volumen_microfono) y considera muteado si
    CUALQUIERA de los dos lo reporta asi, porque el rol que efectivamente usa
    la llamada depende de cada equipo/audifono. Devuelve None si no se puede
    determinar (pycaw no disponible o sin microfono).

    cache_endpoints: dict opcional (provisto por el llamador, ej. una
    instancia de MonitorAudio) donde se guardan las interfaces COM ya
    resueltas para no crear objetos nuevos en cada chequeo (se llama
    ~1 vez por segundo mientras dura la llamada). Los objetos COM son de
    apartamento unico (STA): este cache NUNCA debe compartirse entre hilos
    distintos - cada hilo que llame a esta funcion debe pasar su propio
    dict."""
    if not (IS_WINDOWS and PYCAW_AVAILABLE):
        return None
    cache = cache_endpoints if cache_endpoints is not None else {}
    algun_resultado = False
    muteado = False
    for rol in ("communications", "multimedia"):
        endpoint = cache.get(rol)
        if endpoint is None:
            try:
                endpoint = _endpoint_volumen_microfono(rol)
                cache[rol] = endpoint
            except Exception:
                continue
        try:
            if bool(endpoint.GetMute()):
                muteado = True
            algun_resultado = True
        except Exception:
            # El dispositivo por defecto pudo haber cambiado (headset
            # desconectado/reconectado) - se descarta del cache para que la
            # proxima llamada lo vuelva a resolver en vez de seguir fallando.
            cache.pop(rol, None)
    return muteado if algun_resultado else None


def procesos_usando_microfono():
    """Enumera los procesos que tienen abierta una sesion de audio en el
    microfono por defecto (via IAudioSessionManager2, la misma API de
    Windows Core Audio que microfono_esta_muteado() usa para el mute).
    Revisa el dispositivo de captura por defecto de los roles 'communications'
    y 'multimedia' (sin duplicar cuando ambos son el mismo dispositivo
    fisico), porque no se sabe de antemano cual de los dos usa la
    plataforma de llamadas en cada equipo/audifono.

    Devuelve una lista de dicts: {"pid": int, "nombre": str, "activo": bool}.
    'activo' es True si la sesion esta en AudioSessionStateActive (hay audio
    fluyendo ahora mismo), False si solo tiene el canal abierto en segundo
    plano (ej. quedo con el microfono reservado pero sin usarlo). Lista
    vacia si no se puede determinar (pycaw/psutil no disponibles, sin
    microfono, sin permisos, etc.) - nunca lanza excepcion hacia afuera."""
    if not (IS_WINDOWS and PYCAW_AVAILABLE and PSUTIL_AVAILABLE):
        return []
    try:
        _asegurar_com_inicializado()
        deviceEnumerator = _comtypes.CoCreateInstance(
            _CLSID_MMDeviceEnumerator, IMMDeviceEnumerator, _comtypes.CLSCTX_INPROC_SERVER)
        procesos = {}
        ids_vistos = set()
        for role_val in (ERole.eCommunications.value, ERole.eMultimedia.value):
            try:
                dispositivo = deviceEnumerator.GetDefaultAudioEndpoint(EDataFlow.eCapture.value, role_val)
                dev_id = dispositivo.GetId()
            except Exception:
                continue
            if dev_id in ids_vistos:
                continue
            ids_vistos.add(dev_id)
            try:
                interfaz = dispositivo.Activate(IAudioSessionManager2._iid_, CLSCTX_ALL, None)
                manager = _cast_com(interfaz, _POINTER_com(IAudioSessionManager2))
                enumerador = manager.GetSessionEnumerator()
                cantidad = enumerador.GetCount()
            except Exception:
                continue
            for i in range(cantidad):
                try:
                    ctl = enumerador.GetSession(i)
                    if ctl is None:
                        continue
                    ctl2 = ctl.QueryInterface(IAudioSessionControl2)
                    pid = ctl2.GetProcessId()
                    if not pid:
                        continue
                    activo = (int(ctl2.GetState()) == 1)  # AudioSessionStateActive
                except Exception:
                    continue
                if pid in procesos:
                    procesos[pid]["activo"] = procesos[pid]["activo"] or activo
                    continue
                try:
                    nombre = psutil.Process(pid).name()
                except Exception:
                    nombre = f"pid {pid}"
                procesos[pid] = {"pid": pid, "nombre": nombre, "activo": activo}
        return list(procesos.values())
    except Exception:
        return []


def proceso_objetivo_activo(cfg):
    nombre_proceso = cfg.get("proceso_monitoreado", "").strip()
    url_permitida = cfg.get("url_permitida", "").strip()
    if not nombre_proceso and not url_permitida:
        return True
    if nombre_proceso and PSUTIL_AVAILABLE:
        for proc in psutil.process_iter(["name"]):
            try:
                if proc.info["name"] and proc.info["name"].lower() == nombre_proceso.lower():
                    return True
            except Exception:
                continue
    if url_permitida and IS_WINDOWS:
        try:
            import win32gui
            encontrado = {"ok": False}
            def callback(hwnd, _):
                titulo = win32gui.GetWindowText(hwnd)
                if titulo and url_permitida.lower() in titulo.lower():
                    encontrado["ok"] = True
            win32gui.EnumWindows(callback, None)
            if encontrado["ok"]:
                return True
        except Exception:
            pass
    return False

# =====================================================
# PALETA DE DISEÑO - MDY Call Reminder v2.2
# =====================================================
COLORS = {
    "bg":             "#F4F8F5",
    "bg_panel":       "#F4F8F5",
    "bg_header":      "#FFFFFF",
    "card":           "#FFFFFF",
    "card_alt":       "#EDF3EE",
    "card_dark":      "#EDF3EE",
    "card_selected":  "#DCEEE3",
    "accent":         "#188A5C",
    "accent_dim":     "#12704A",
    "accent_dark":    "#DCEEE3",
    "accent_glow":    "#2FA876",
    "warning":        "#C6821E",
    "danger":         "#C0433C",
    "danger_hover":   "#A83831",
    "danger_dark":    "#8C2E27",
    "danger_light":   "#FBE7E5",
    "warning_light":  "#FBF0DA",
    "text":           "#16301F",
    "text_dim":       "#5C8B71",
    "text_muted":     "#8AA898",
    "border":         "#DCE7DE",
    "border_light":   "#C7D6CB",
    "scrollbar":      "#C7D6CB",
    "status_bar":     "#EDF3EE",
    "bg_alt":         "#EDF3EE",
    "accent_hover":   "#12704A",
    "grad_top":       "#F4F8F5",
    "grad_bottom":    "#FFFFFF",
    "bg_panel_light": "#F4F8F5",
    "card_light":     "#FFFFFF",
    "text_on_light":  "#16301F",
    "text_on_light_dim": "#5C8B71",
    # Colores del semaforo de pendientes
    "semaforo_verde":     "#188A5C",
    "semaforo_amarillo":  "#C6821E",
    "semaforo_rojo":      "#C0433C",
    "semaforo_gris":      "#9FB3A6",
    "bg2":            "#EDF3EE",
    "card_hover":     "#E4EEE6",
    "accent2":        "#12704A",
    "jade":           "#188A5C",
    "jade_light":     "#2FA876",
    "jade_dark":      "#0D5A3C",
    "warning_dim":    "#B5791A",
    "shadow":         "#E4EEE6",
    "glass":          "#EDF3EE",
    "glass_light":    "#F4F8F5",
    "on_accent":      "#FFFFFF",
}

# Archivo (mockup de referencia) en vez de Segoe UI: "ExtraBold"/
# "SemiBold" son familias DISTINTAS de verdad (3 archivos .ttf separados,
# registrados por activar_fuente_archivo()), no un "bold" sintetico sobre
# la regular - por eso estos tuples NO llevan un tercer elemento "bold".
# Si el usuario corre esto en Linux/Mac (sin activar_fuente_archivo, que
# es Windows-only) o el registro de fuente fallara, Tk cae de vuelta a su
# fuente por defecto para una familia desconocida - se sigue viendo bien,
# solo sin Archivo.
FONT_TITLE      = ("Archivo ExtraBold", 15)
FONT_HEADER     = ("Archivo ExtraBold", 12)
FONT_SUBTITLE   = ("Archivo", 10)
FONT_LABEL      = ("Archivo", 9)
FONT_LABEL_BOLD = ("Archivo SemiBold", 9)
FONT_BIG_TIMER  = ("Archivo ExtraBold", 48)
FONT_MED_TIMER  = ("Archivo ExtraBold", 14)
FONT_BUTTON     = ("Archivo SemiBold", 9)
FONT_BADGE      = ("Archivo SemiBold", 7)
FONT_SMALL      = ("Archivo", 8)


def aplicar_estilo_ttk(root):
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except Exception:
        pass
    style.configure(
        "MDY.TCombobox",
        fieldbackground=COLORS["card"],
        background=COLORS["card_alt"],
        foreground=COLORS["text"],
        arrowcolor=COLORS["text"],
        bordercolor=COLORS["border"],
        lightcolor=COLORS["card"],
        darkcolor=COLORS["card"],
        padding=6,
    )
    style.map(
        "MDY.TCombobox",
        fieldbackground=[("readonly", COLORS["card"])],
        foreground=[("readonly", COLORS["text"])],
    )
    style.configure(
        "MDY.Horizontal.TProgressbar",
        troughcolor=COLORS["card_dark"],
        background=COLORS["accent"],
        bordercolor=COLORS["card_dark"],
        lightcolor=COLORS["accent_glow"],
        darkcolor=COLORS["accent_dim"],
        thickness=6,
    )
    return style


def _estilizar_desplegable_combobox(combobox):
    """El menu desplegable de un ttk.Combobox (la lista de opciones que se
    abre al hacer clic) NO es un widget ttk - es un tk.Listbox nativo que
    ttk arma aparte por su cuenta (via el comando Tcl interno
    ttk::combobox::PopdownWindow), asi que style.configure(...) no lo
    toca en absoluto: por defecto sale con la seleccion resaltada en gris/
    celeste de Windows, la fuente del sistema y ningun aire con el resto
    de la app ya rediseñada - la razon real de que "las listboxes se vean
    feas" pese a que el campo cerrado del combobox ya estuviera bien.

    Se estiliza a mano via el mismo mecanismo Tcl que usa ttk
    internamente. Conviene llamarla una vez, apenas se crea el
    combobox (ttk::combobox::PopdownWindow crea la ventana del
    desplegable en ese momento si todavia no existe, asi que no hace
    falta esperar a que el usuario la abra la primera vez)."""
    try:
        popdown = combobox.tk.eval(f"ttk::combobox::PopdownWindow {combobox}")
        combobox.tk.call(f"{popdown}.f.l", "configure",
                         "-background", COLORS["card"], "-foreground", COLORS["text"],
                         "-selectbackground", COLORS["card_alt"], "-selectforeground", COLORS["accent"],
                         "-font", ("Archivo", 10), "-relief", "flat", "-borderwidth", 0,
                         "-highlightthickness", 0, "-activestyle", "none")
        combobox.tk.call(popdown, "configure", "-background", COLORS["border"])
    except Exception:
        pass


def combobox_moderno(parent, **kwargs):
    """Reemplazo de ttk.Combobox que calca el estilo del mockup: el mismo
    uso/firma de siempre (parent + kwargs de toda la vida), pero fuerza el
    estilo MDY.TCombobox (campo blanco con borde en vez del gris nativo)
    y ademas estiliza a mano el menu desplegable, que ttk no toca por su
    cuenta (ver _estilizar_desplegable_combobox)."""
    kwargs.setdefault("style", "MDY.TCombobox")
    cb = ttk.Combobox(parent, **kwargs)
    _estilizar_desplegable_combobox(cb)
    return cb


def _mezclar_color(hex1, hex2, factor):
    """Mezcla lineal entre dos colores hexadecimales (#RRGGBB). factor=0 ->
    hex1, factor=1 -> hex2. Sirve para aproximar transparencias (rgba(...))
    del mockup de diseno, ya que Tkinter no compone alfa real."""
    def _rgb(h):
        h = h.lstrip("#")
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    r1, g1, b1 = _rgb(hex1)
    r2, g2, b2 = _rgb(hex2)
    factor = max(0.0, min(1.0, factor))
    r = round(r1 + (r2 - r1) * factor)
    g = round(g1 + (g2 - g1) * factor)
    b = round(b1 + (b2 - b1) * factor)
    return f"#{r:02X}{g:02X}{b:02X}"


def _dibujar_rect_redondeado(canvas, x1, y1, x2, y2, radio, **kwargs):
    puntos = [
        x1 + radio, y1, x2 - radio, y1, x2, y1, x2, y1 + radio,
        x2, y2 - radio, x2, y2, x2 - radio, y2, x1 + radio, y2,
        x1, y2, x1, y2 - radio, x1, y1 + radio, x1, y1,
    ]
    return canvas.create_polygon(puntos, smooth=True, **kwargs)


_CACHE_ICONOS = {}
_CACHE_FUENTES_ICONOS = {}

# Glifos de Tabler Icons (MIT, assets/tabler-icons.ttf) por tipo de icono.
# Codepoints tomados de la hoja de estilos oficial del paquete.
_GLIFOS_ICONOS = {
    "check": "", "bell": "", "alert": "", "calendar": "",
    "phone": "", "settings": "", "chart": "", "user": "",
    "plus": "", "clock": "", "lock": "", "refresh": "",
    "expandir": "", "minimize": "",
}


def _fuente_iconos(tam_px):
    """Carga (con cache) la fuente de iconos Tabler al tamano pedido.
    Devuelve None si el archivo no esta disponible, para poder caer de
    vuelta al dibujo a mano con PIL sin romper nada."""
    if tam_px in _CACHE_FUENTES_ICONOS:
        return _CACHE_FUENTES_ICONOS[tam_px]
    try:
        fuente = ImageFont.truetype(RUTA_FUENTE_ICONOS, tam_px)
    except Exception:
        fuente = None
    _CACHE_FUENTES_ICONOS[tam_px] = fuente
    return fuente


def _icono_pil(tipo, color, tam):
    """Genera un icono como imagen PIL, dibujado a 4x resolucion y reducido con
    LANCZOS para lograr antialiasing real (algo que Tkinter Canvas no ofrece).
    Si esta disponible assets/tabler-icons.ttf, usa el glifo vectorial real de
    Tabler Icons; si no, cae de vuelta al dibujo a mano con primitivas PIL.
    Se cachea por (tipo, color, tam) para no regenerar en cada dibujo."""
    clave = (tipo, color, tam)
    if clave in _CACHE_ICONOS:
        return _CACHE_ICONOS[clave]
    esc = 4
    S = int(tam * esc)
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    glifo = _GLIFOS_ICONOS.get(tipo)
    fuente = _fuente_iconos(int(S * 0.86)) if glifo else None
    if glifo and fuente is not None:
        d.text((S / 2, S / 2), glifo, font=fuente, fill=color, anchor="mm")
        img = img.resize((tam, tam), Image.LANCZOS)
        _CACHE_ICONOS[clave] = img
        return img
    cx = cy = S / 2
    r = S / 2 * 0.78
    w = max(3, int(S * 0.09))
    if tipo == "check":
        d.line([(cx - r * 0.6, cy + r * 0.05), (cx - r * 0.05, cy + r * 0.55),
               (cx + r * 0.7, cy - r * 0.5)], fill=color, width=w, joint="curve")
        d.ellipse([cx - r * 0.6 - w/2, cy + r * 0.05 - w/2, cx - r * 0.6 + w/2, cy + r * 0.05 + w/2], fill=color)
        d.ellipse([cx + r * 0.7 - w/2, cy - r * 0.5 - w/2, cx + r * 0.7 + w/2, cy - r * 0.5 + w/2], fill=color)
    elif tipo == "bell":
        d.arc([cx - r * 0.75, cy - r * 0.85, cx + r * 0.75, cy + r * 0.35], 180, 360, fill=color, width=w)
        d.line([(cx - r * 0.75, cy - r * 0.25), (cx - r * 0.9, cy + r * 0.35), (cx + r * 0.9, cy + r * 0.35),
               (cx + r * 0.75, cy - r * 0.25)], fill=color, width=w, joint="curve")
        d.ellipse([cx - r * 0.2, cy + r * 0.42, cx + r * 0.2, cy + r * 0.78], fill=color)
    elif tipo == "alert":
        d.line([(cx, cy - r), (cx + r * 0.95, cy + r * 0.75), (cx - r * 0.95, cy + r * 0.75), (cx, cy - r)],
              fill=color, width=w, joint="curve")
        d.line([(cx, cy - r * 0.15), (cx, cy + r * 0.25)], fill=color, width=w)
        d.ellipse([cx - w * 0.6, cy + r * 0.48, cx + w * 0.6, cy + r * 0.62 + w * 0.4], fill=color)
    elif tipo == "calendar":
        d.rounded_rectangle([cx - r * 0.9, cy - r * 0.7, cx + r * 0.9, cy + r * 0.9], radius=S*0.04, outline=color, width=w)
        d.line([(cx - r * 0.9, cy - r * 0.15), (cx + r * 0.9, cy - r * 0.15)], fill=color, width=w)
        d.line([(cx - r * 0.45, cy - r * 1.0), (cx - r * 0.45, cy - r * 0.5)], fill=color, width=w)
        d.line([(cx + r * 0.45, cy - r * 1.0), (cx + r * 0.45, cy - r * 0.5)], fill=color, width=w)
    elif tipo == "phone":
        d.rounded_rectangle([cx - r * 0.42, cy - r * 0.9, cx + r * 0.42, cy + r * 0.9],
                            radius=S * 0.035, outline=color, width=w)
        d.ellipse([cx - r * 0.12, cy + r * 0.6, cx + r * 0.12, cy + r * 0.76], fill=color)
    elif tipo == "settings":
        d.ellipse([cx - r * 0.4, cy - r * 0.4, cx + r * 0.4, cy + r * 0.4], outline=color, width=w)
        import math as _m
        for ang in range(0, 360, 45):
            rad = _m.radians(ang)
            x1, y1 = cx + r * 0.55 * _m.cos(rad), cy + r * 0.55 * _m.sin(rad)
            x2, y2 = cx + r * 0.95 * _m.cos(rad), cy + r * 0.95 * _m.sin(rad)
            d.line([(x1, y1), (x2, y2)], fill=color, width=w)
    elif tipo == "chart":
        base = cy + r * 0.8
        d.rounded_rectangle([cx - r * 0.85, base - r * 0.6, cx - r * 0.35, base], radius=S*0.02, fill=color)
        d.rounded_rectangle([cx - r * 0.2, base - r * 1.2, cx + r * 0.3, base], radius=S*0.02, fill=color)
        d.rounded_rectangle([cx + r * 0.45, base - r * 0.9, cx + r * 0.95, base], radius=S*0.02, fill=color)
    elif tipo == "user":
        d.ellipse([cx - r * 0.4, cy - r * 0.95, cx + r * 0.4, cy - r * 0.2], outline=color, width=w)
        d.arc([cx - r * 0.85, cy - r * 0.1, cx + r * 0.85, cy + r * 1.4], 180, 360, fill=color, width=w)
    elif tipo == "plus":
        d.line([(cx, cy - r * 0.8), (cx, cy + r * 0.8)], fill=color, width=w)
        d.line([(cx - r * 0.8, cy), (cx + r * 0.8, cy)], fill=color, width=w)
    elif tipo == "clock":
        d.ellipse([cx - r * 0.9, cy - r * 0.9, cx + r * 0.9, cy + r * 0.9], outline=color, width=w)
        d.line([(cx, cy), (cx, cy - r * 0.5)], fill=color, width=w)
        d.line([(cx, cy), (cx + r * 0.4, cy + r * 0.15)], fill=color, width=w)
    elif tipo == "lock":
        d.rounded_rectangle([cx - r * 0.75, cy - r * 0.05, cx + r * 0.75, cy + r * 0.85], radius=S*0.03, outline=color, width=w)
        d.arc([cx - r * 0.45, cy - r * 0.95, cx + r * 0.45, cy + r * 0.05], 180, 360, fill=color, width=w)
    elif tipo == "refresh":
        d.arc([cx - r * 0.8, cy - r * 0.8, cx + r * 0.8, cy + r * 0.8], 30, 300, fill=color, width=w)
        d.polygon([(cx + r * 0.6, cy - r * 0.78), (cx + r * 1.0, cy - r * 0.4), (cx + r * 0.28, cy - r * 0.42)],
                 fill=color)
    elif tipo == "expandir":
        d.line([(cx - r * 0.9, cy - r * 0.3), (cx - r * 0.9, cy - r * 0.9), (cx - r * 0.3, cy - r * 0.9)],
              fill=color, width=w, joint="curve")
        d.line([(cx + r * 0.3, cy - r * 0.9), (cx + r * 0.9, cy - r * 0.9), (cx + r * 0.9, cy - r * 0.3)],
              fill=color, width=w, joint="curve")
        d.line([(cx + r * 0.9, cy + r * 0.3), (cx + r * 0.9, cy + r * 0.9), (cx + r * 0.3, cy + r * 0.9)],
              fill=color, width=w, joint="curve")
        d.line([(cx - r * 0.3, cy + r * 0.9), (cx - r * 0.9, cy + r * 0.9), (cx - r * 0.9, cy + r * 0.3)],
              fill=color, width=w, joint="curve")
    elif tipo == "mic":
        d.rounded_rectangle([cx - r * 0.35, cy - r * 0.95, cx + r * 0.35, cy + r * 0.15],
                            radius=S * 0.05, outline=color, width=w)
        d.arc([cx - r * 0.65, cy - r * 0.3, cx + r * 0.65, cy + r * 0.55], 0, 180, fill=color, width=w)
        d.line([(cx, cy + r * 0.55), (cx, cy + r * 0.95)], fill=color, width=w)
        d.line([(cx - r * 0.35, cy + r * 0.95), (cx + r * 0.35, cy + r * 0.95)], fill=color, width=w)
    elif tipo == "eye":
        d.arc([cx - r * 0.95, cy - r * 0.75, cx + r * 0.95, cy + r * 0.75], 200, 340, fill=color, width=w)
        d.arc([cx - r * 0.95, cy - r * 0.75, cx + r * 0.95, cy + r * 0.75], 20, 160, fill=color, width=w)
        d.ellipse([cx - r * 0.22, cy - r * 0.22, cx + r * 0.22, cy + r * 0.22], fill=color)
    elif tipo == "eye-off":
        d.arc([cx - r * 0.95, cy - r * 0.75, cx + r * 0.95, cy + r * 0.75], 200, 340, fill=color, width=w)
        d.arc([cx - r * 0.95, cy - r * 0.75, cx + r * 0.95, cy + r * 0.75], 20, 160, fill=color, width=w)
        d.ellipse([cx - r * 0.22, cy - r * 0.22, cx + r * 0.22, cy + r * 0.22], fill=color)
        d.line([(cx - r * 0.85, cy - r * 0.85), (cx + r * 0.85, cy + r * 0.85)], fill=color, width=w)
    elif tipo == "minimize":
        d.line([(cx - r * 0.6, cy), (cx + r * 0.6, cy)], fill=color, width=w)
    elif tipo == "close":
        d.line([(cx - r * 0.55, cy - r * 0.55), (cx + r * 0.55, cy + r * 0.55)], fill=color, width=w)
        d.line([(cx - r * 0.55, cy + r * 0.55), (cx + r * 0.55, cy - r * 0.55)], fill=color, width=w)
    else:
        d.ellipse([cx - r * 0.5, cy - r * 0.5, cx + r * 0.5, cy + r * 0.5], fill=color)
    img = img.resize((tam, tam), Image.LANCZOS)
    _CACHE_ICONOS[clave] = img
    return img


def _pil_isotipo_carga(fases, tam=120):
    """Isotipo de la pantalla de carga: el mismo ecualizador de 5 barras del
    set de marca, dibujado como una sola imagen PIL antialiased. 'fases' trae
    5 valores 0..1 con la altura relativa de cada barra en este cuadro de la
    animacion (un nuevo frame por tick de '_tick_animacion_carga')."""
    esc = 3
    S = tam * esc
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle(
        [0, 0, S - 1, S - 1], radius=int(S * 0.233),
        fill=_mezclar_color(COLORS["jade_dark"], "#FFFFFF", 0.08),
        outline=_mezclar_color(COLORS["jade_dark"], "#FFFFFF", 0.12),
        width=max(1, int(S * 0.006)),
    )
    tenue = _mezclar_color(COLORS["jade_dark"], "#FFFFFF", 0.45)
    colores = [tenue, COLORS["jade_light"], "#FFFFFF", COLORS["jade_light"], tenue]
    n = len(colores)
    barra_ancho = S * 0.052
    espacio = S * 0.047
    alto_max = S * 0.367
    ancho_total = n * barra_ancho + (n - 1) * espacio
    x0 = (S - ancho_total) / 2
    cy = S / 2
    for i, (color, fase) in enumerate(zip(colores, fases)):
        alto = max(barra_ancho, alto_max * fase)
        x1 = x0 + i * (barra_ancho + espacio)
        x2 = x1 + barra_ancho
        d.rounded_rectangle([x1, cy - alto / 2, x2, cy + alto / 2], radius=barra_ancho / 2, fill=color)
    return img.resize((tam, tam), Image.LANCZOS)


_CACHE_ANILLOS = {}
_CACHE_FUENTE_ANILLO = {}


def _fuente_anillo(tam_px):
    """Fuente en negrita para el porcentaje dentro del anillo, con cache por
    tamano. Se prueba primero Archivo ExtraBold empaquetada (assets/, la
    tipografia real del mockup, dibujada directo con PIL - esto NO pasa
    por Tk asi que no depende de activar_fuente_archivo()/AddFontResourceEx,
    solo necesita el archivo en disco). Si falta el asset cae de vuelta a
    Segoe UI Bold del sistema y, si tampoco esta, a la fuente por defecto
    de PIL (se sigue viendo, solo mas simple)."""
    if tam_px in _CACHE_FUENTE_ANILLO:
        return _CACHE_FUENTE_ANILLO[tam_px]
    fuente = None
    for nombre in (RUTA_FUENTE_ARCHIVO_EXTRABOLD, "segoeuib.ttf", "seguisb.ttf", "arialbd.ttf"):
        try:
            fuente = ImageFont.truetype(nombre, tam_px)
            break
        except Exception:
            continue
    if fuente is None:
        try:
            fuente = ImageFont.load_default(size=tam_px)
        except Exception:
            fuente = ImageFont.load_default()
    _CACHE_FUENTE_ANILLO[tam_px] = fuente
    return fuente


def _anillo_pil(pct, color, tam=76, grosor=7, color_fondo=None, color_texto=None):
    """Genera un anillo de progreso (0-100%) como imagen PIL antialiased,
    igual tecnica que los iconos (4x + LANCZOS), con el porcentaje dibujado
    DENTRO de la misma imagen (no como un Label de Tkinter superpuesto) para
    que el texto y el anillo siempre compartan exactamente el mismo escalado
    - un Label aparte podia quedar mas grande que el hueco del anillo en
    pantallas con escalado de Windows distinto al 100%, haciendo que el
    porcentaje se superpusiera al trazo del anillo."""
    pct = max(0, min(100, pct))
    # El mockup dibuja siempre el "riel" del donut (la porcion sin
    # completar) en #EDF3EE (= COLORS["card_alt"]), no en COLORS["border"].
    color_fondo = color_fondo or COLORS["card_alt"]
    color_texto = color_texto or COLORS["text"]
    clave = (round(pct, 1), color, tam, grosor, color_fondo, color_texto)
    if clave in _CACHE_ANILLOS:
        return _CACHE_ANILLOS[clave]
    esc = 4
    S = tam * esc
    G = grosor * esc
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    box = [G / 2, G / 2, S - G / 2, S - G / 2]
    d.arc(box, 0, 360, fill=color_fondo, width=G)
    if pct > 0:
        d.arc(box, -90, -90 + 360 * (pct / 100.0), fill=color, width=G)
    texto = f"{int(round(pct))}%"
    fuente = _fuente_anillo(int(S * 0.2))
    d.text((S / 2, S / 2), texto, font=fuente, fill=color_texto, anchor="mm")
    img = img.resize((tam, tam), Image.LANCZOS)
    _CACHE_ANILLOS[clave] = img
    return img


def anillo_widget(parent, pct, color, tam=76, titulo="", bg=None, grosor=None):
    """Anillo de progreso con el porcentaje centrado (dibujado dentro de la
    misma imagen del anillo) y una leyenda debajo, listo para usarse en
    filas de metricas (diario/semanal/mensual/rango)."""
    if not isinstance(tam, (int, float)):
        raise TypeError(
            f"anillo_widget: 'tam' debe ser un numero (ancho/alto en pixeles), "
            f"recibio {type(tam).__name__}={tam!r}. "
            f"Si quisiste pasar un titulo, usa titulo=... por nombre."
        )
    tam = int(tam)
    bg = bg or COLORS["card"]
    cont = tk.Frame(parent, bg=bg)
    kwargs_grosor = {"grosor": grosor} if grosor is not None else {}
    imagen_pil = _anillo_pil(pct, color, tam=tam, color_texto=COLORS["text"], **kwargs_grosor)
    imagen = ctk.CTkImage(light_image=imagen_pil, dark_image=imagen_pil, size=(tam, tam))
    base = tk.Frame(cont, bg=bg, width=tam, height=tam)
    base.pack()
    base.pack_propagate(False)
    lbl_img = ctk.CTkLabel(base, image=imagen, text="", fg_color="transparent", bg_color=bg)
    lbl_img.image = imagen
    lbl_img.place(relx=0.5, rely=0.5, anchor="center")
    if titulo:
        tk.Label(cont, text=titulo, bg=bg, fg=COLORS["text_dim"], font=FONT_LABEL_BOLD).pack(pady=(4, 0))
    return cont


def ctk_icono(tipo, color=None, tam=18):
    """Devuelve un CTkImage con antialiasing real, listo para usarse en el
    parametro image= de cualquier widget de CustomTkinter (botones, labels)."""
    color = color or COLORS["accent"]
    img = _icono_pil(tipo, color, tam)
    return ctk.CTkImage(light_image=img, dark_image=img, size=(tam, tam))


def insignia_icono(parent, tipo, tam_caja=40, tam_icono=19, bg_caja=None, color_icono=None,
                   radio=None, bg_exterior=None):
    """Insignia cuadrada-redondeada con un icono centrado (usada en encabezados
    de ventana, alertas y tarjetas de configuracion). Se dibuja como una sola
    imagen PIL antialiased en vez de un Canvas + figuras superpuestas."""
    bg_caja = bg_caja or COLORS["card"]
    color_icono = color_icono or COLORS["accent"]
    radio = radio if radio is not None else int(tam_caja * 0.3)
    esc = 4
    S = tam_caja * esc
    fondo = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(fondo).rounded_rectangle([0, 0, S - 1, S - 1], radius=radio * esc, fill=bg_caja)
    fondo = fondo.resize((tam_caja, tam_caja), Image.LANCZOS)
    icono_img = _icono_pil(tipo, color_icono, tam_icono)
    offset = ((tam_caja - tam_icono) // 2, (tam_caja - tam_icono) // 2)
    fondo.paste(icono_img, offset, icono_img)
    imagen = ctk.CTkImage(light_image=fondo, dark_image=fondo, size=(tam_caja, tam_caja))
    lbl = ctk.CTkLabel(parent, image=imagen, text="", fg_color="transparent",
                       bg_color=(bg_exterior or "transparent"))
    lbl.image = imagen
    return lbl


_CACHE_ISOTIPO_MARCA = {}


def _isotipo_marca_pil(tam):
    """Isotipo real de marca (assets/tray-icon-256-transparent.png: el
    ecualizador de 5 barras, ya en sus colores finales), reescalado con
    LANCZOS y cacheado por tamano. Si el asset no esta disponible (por
    ejemplo corriendo el .py suelto sin la carpeta assets/ completa), cae de
    vuelta al glifo generico anterior para no romper la pantalla."""
    if tam in _CACHE_ISOTIPO_MARCA:
        return _CACHE_ISOTIPO_MARCA[tam]
    ruta = os.path.join(BASE_DIR, "assets", "tray-icon-256-transparent.png")
    try:
        img = Image.open(ruta).convert("RGBA").resize((tam, tam), Image.LANCZOS)
    except Exception:
        img = _icono_pil("phone", COLORS["accent"], tam)
    _CACHE_ISOTIPO_MARCA[tam] = img
    return img


_CACHE_LOGO_HORIZONTAL = {}


def _logo_horizontal_pil(ancho):
    """Logotipo horizontal real de marca (isotipo + wordmark 'MDY CALL
    REMINDER'), recortado a su contenido visible (el PNG trae margen
    transparente) y reescalado a 'ancho' manteniendo proporcion. Cacheado por
    ancho. Devuelve None si el asset no esta disponible."""
    if ancho in _CACHE_LOGO_HORIZONTAL:
        return _CACHE_LOGO_HORIZONTAL[ancho]
    ruta = os.path.join(BASE_DIR, "assets", "logotipo-horizontal.png")
    try:
        img = Image.open(ruta).convert("RGBA")
        img = img.crop(img.getbbox())
        alto = round(ancho * img.height / img.width)
        img = img.resize((ancho, alto), Image.LANCZOS)
    except Exception:
        img = None
    _CACHE_LOGO_HORIZONTAL[ancho] = img
    return img


class BarraProgresoPildora(tk.Canvas):
    """Barra de progreso en forma de pildora (fondo #EDF3EE + relleno del
    color de acento, con las puntas totalmente redondeadas) - calcada del
    mockup de referencia, que la dibuja con border-radius:999px (el
    ttk.Progressbar de antes salia con extremos cuadrados, angulosos,
    distinto de lo pedido). Expone la misma interfaz minima que ya usaba
    el ttk.Progressbar (.configure(maximum=...) y ["value"]=...) para no
    tener que tocar los demas lugares del codigo que la actualizan."""
    def __init__(self, parent, alto=6, color_fondo=None, color_relleno=None, bg_exterior=None):
        bg_exterior = bg_exterior or _bg_efectivo(parent)
        super().__init__(parent, height=alto, highlightthickness=0, bd=0, bg=bg_exterior)
        self._alto = alto
        self._color_fondo = color_fondo or COLORS["bg_alt"]
        self._color_relleno = color_relleno or COLORS["accent"]
        self._maximo = 1
        self._valor = 0
        self.bind("<Configure>", lambda _e: self._redibujar())

    def configure(self, **kwargs):
        if "maximum" in kwargs:
            self._maximo = max(1, kwargs.pop("maximum"))
            self._redibujar()
        if kwargs:
            tk.Canvas.configure(self, **kwargs)

    config = configure

    def __setitem__(self, clave, valor):
        if clave == "value":
            self._valor = valor
            self._redibujar()
        elif clave == "maximum":
            self._maximo = max(1, valor)
            self._redibujar()
        else:
            tk.Canvas.__setitem__(self, clave, valor)

    def __getitem__(self, clave):
        if clave == "value":
            return self._valor
        if clave == "maximum":
            return self._maximo
        return tk.Canvas.__getitem__(self, clave)

    def _redibujar(self):
        self.delete("all")
        ancho = self.winfo_width()
        if ancho <= 1:
            return
        radio = self._alto / 2
        _dibujar_rect_redondeado(self, 0, 0, ancho, self._alto, radio,
                                 fill=self._color_fondo, outline="")
        frac = max(0.0, min(1.0, self._valor / self._maximo))
        ancho_relleno = ancho * frac
        if ancho_relleno <= 0:
            return
        if ancho_relleno < self._alto:
            # Un rectangulo redondeado mas angosto que su propio radio se
            # ve mal (las dos puntas se superponen) - con tan poco avance
            # alcanza con una pastilla chica en su lugar.
            self.create_oval(0, 0, ancho_relleno, self._alto, fill=self._color_relleno, outline="")
        else:
            _dibujar_rect_redondeado(self, 0, 0, ancho_relleno, self._alto, radio,
                                     fill=self._color_relleno, outline="")


class BarraDesplazamiento(tk.Canvas):
    """Barra de desplazamiento delgada calcada del mockup de referencia
    (::-webkit-scrollbar{width:8px}::-webkit-scrollbar-thumb{background:
    #C7D6CB;border-radius:8px}::-webkit-scrollbar-track{background:
    transparent}) - reemplaza el ttk.Scrollbar nativo (grueso, con
    flechas arriba/abajo, look de escritorio antiguo) en toda la app.

    Expone el mismo contrato que un Scrollbar real de Tk para no tener
    que tocar los lugares que ya la usan: .set(lo, hi) (lo llama el
    widget scrolleado via yscrollcommand=...) y, al arrastrarla o hacer
    clic en el riel, llama a command("moveto", frac) / command("scroll",
    n, "pages") - el mismo protocolo que .yview() de un tk.Canvas o un
    ttk.Treeview entienden ambos, asi que sirve para cualquiera de los
    dos sin distinguir casos."""
    GROSOR = 8
    MIN_PULGAR = 24

    def __init__(self, parent, orient="vertical", command=None, bg_exterior=None):
        self._vertical = orient == "vertical"
        bg_exterior = bg_exterior or _bg_efectivo(parent)
        kwargs_tam = {"width": self.GROSOR} if self._vertical else {"height": self.GROSOR}
        super().__init__(parent, highlightthickness=0, bd=0, bg=bg_exterior, **kwargs_tam)
        self._comando = command
        self._lo, self._hi = 0.0, 1.0
        self._arrastrando = False
        self._offset_arrastre = 0
        self.bind("<Configure>", lambda _e: self._redibujar())
        self.bind("<Button-1>", self._al_clic)
        self.bind("<B1-Motion>", self._al_arrastrar)
        self.bind("<ButtonRelease-1>", self._al_soltar)

    def set(self, lo, hi):
        self._lo, self._hi = float(lo), float(hi)
        self._redibujar()

    def get(self):
        return self._lo, self._hi

    def _largo_total(self):
        return self.winfo_height() if self._vertical else self.winfo_width()

    def _geometria_pulgar(self):
        largo_total = self._largo_total()
        largo_pulgar = max(self.MIN_PULGAR, int(largo_total * (self._hi - self._lo)))
        largo_pulgar = min(largo_pulgar, largo_total)
        pos = int(largo_total * self._lo)
        pos = max(0, min(largo_total - largo_pulgar, pos))
        return pos, largo_pulgar

    def _redibujar(self):
        self.delete("pulgar")
        largo_total = self._largo_total()
        if largo_total <= 1:
            return
        pos, largo_pulgar = self._geometria_pulgar()
        radio = self.GROSOR / 2
        if self._vertical:
            _dibujar_rect_redondeado(self, 0, pos, self.GROSOR, pos + largo_pulgar, radio,
                                     fill=COLORS["scrollbar"], outline="", tags="pulgar")
        else:
            _dibujar_rect_redondeado(self, pos, 0, pos + largo_pulgar, self.GROSOR, radio,
                                     fill=COLORS["scrollbar"], outline="", tags="pulgar")

    def _al_clic(self, evento):
        coord = evento.y if self._vertical else evento.x
        pos, largo_pulgar = self._geometria_pulgar()
        if pos <= coord <= pos + largo_pulgar:
            self._arrastrando = True
            self._offset_arrastre = coord - pos
        elif self._comando:
            # Clic en el riel, fuera del pulgar: avanza una "pagina"
            # hacia ese lado (el mismo comportamiento de siempre).
            self._comando("scroll", -1 if coord < pos else 1, "pages")

    def _al_arrastrar(self, evento):
        if not self._arrastrando or not self._comando:
            return
        largo_total = self._largo_total()
        _pos_actual, largo_pulgar = self._geometria_pulgar()
        recorrido = largo_total - largo_pulgar
        if recorrido <= 0:
            return
        coord = evento.y if self._vertical else evento.x
        nueva_pos = max(0, min(recorrido, coord - self._offset_arrastre))
        frac = (nueva_pos / recorrido) * (1 - (self._hi - self._lo))
        self._comando("moveto", frac)

    def _al_soltar(self, _evento):
        self._arrastrando = False


def switch_moderno(parent, variable, bg_exterior=None, on_change=None):
    """Interruptor pill nativo de CustomTkinter (con antialiasing real),
    vinculado a un tk.BooleanVar existente."""
    def _cmd():
        if on_change:
            on_change(bool(variable.get()))
    sw = ctk.CTkSwitch(parent, text="", variable=variable, onvalue=True, offvalue=False,
                       command=_cmd, progress_color=COLORS["accent"],
                       fg_color=COLORS.get("card_alt", "#1A5C38"), button_color=COLORS["text"],
                       button_hover_color=COLORS["text"], width=44, height=24,
                       bg_color=(bg_exterior or "transparent"))
    return sw


def _bg_efectivo(widget):
    """Intenta averiguar el color de fondo 'real' de un widget contenedor,
    sea un tk.Frame clasico (opcion 'bg') o un CTkFrame (fg_color, que
    puede venir como tupla claro/oscuro - la app siempre corre en modo
    claro, asi que se toma el primer valor). Si no se puede determinar
    (o el contenedor es transparente), cae al fondo general de la app en
    vez de romper - se usa para pintar el "hueco" que deja la sombra de
    un boton/tarjeta con bisel, para que combine con lo que ya habia
    detras en vez de un color inventado."""
    try:
        return widget.cget("bg")
    except Exception:
        pass
    try:
        valor = widget.cget("fg_color")
        if isinstance(valor, (tuple, list)):
            valor = valor[0]
        if valor and valor != "transparent":
            return valor
    except Exception:
        pass
    return COLORS["bg"]


_CACHE_SUPERFICIES_BOTON = {}


def _superficie_boton_pil(ancho, alto, radio, color_hex, con_sombra=True, borde=None):
    """Renderiza la 'chapa' completa de un boton como una sola imagen PIL
    antialiased, replicando el box-shadow EXACTO del mockup de referencia:
    sombra suave DEL MISMO COLOR del boton (no gris, con blur real via
    PIL, no un offset duro) + un brillo superior sutil tipo cristal
    ("inset 0 1px 0 rgba(255,255,255,.25)"). Los botones secundarios
    (con_sombra=False) van chatos, con solo un borde sutil, tambien como
    en el mockup - sin sombra ni brillo. Cacheada por (ancho, alto,
    radio, color, con_sombra, borde). Devuelve (imagen, margen):
    'margen' es cuanto crecio el lienzo para que quepa el sangrado del
    blur de la sombra."""
    clave = (ancho, alto, radio, color_hex, con_sombra, borde)
    if clave in _CACHE_SUPERFICIES_BOTON:
        return _CACHE_SUPERFICIES_BOTON[clave]
    esc = 3
    margen = 12 if con_sombra else 2
    w, h = ancho + margen * 2, alto + margen * 2
    W, H = w * esc, h * esc
    r = radio * esc
    x0, y0 = margen * esc, margen * esc
    x1, y1 = x0 + ancho * esc, y0 + alto * esc

    lienzo = Image.new("RGBA", (W, H), (0, 0, 0, 0))

    if con_sombra:
        _hex = color_hex.lstrip("#")
        rgb = tuple(int(_hex[i:i + 2], 16) for i in (0, 2, 4))
        capa_sombra = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(capa_sombra).rounded_rectangle(
            [x0, y0 + 3 * esc, x1, y1 + 3 * esc], radius=r, fill=rgb + (80,))
        capa_sombra = capa_sombra.filter(ImageFilter.GaussianBlur(radius=4 * esc))
        lienzo = Image.alpha_composite(lienzo, capa_sombra)

    cara = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dibujo_cara = ImageDraw.Draw(cara)
    if borde:
        dibujo_cara.rounded_rectangle([x0, y0, x1, y1], radius=r, fill=color_hex,
                                      outline=borde, width=max(1, esc))
    else:
        dibujo_cara.rounded_rectangle([x0, y0, x1, y1], radius=r, fill=color_hex)
    lienzo = Image.alpha_composite(lienzo, cara)

    if con_sombra:
        brillo = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(brillo).rounded_rectangle(
            [x0 + esc, y0 + esc, x1 - esc, y0 + 2 * esc],
            radius=max(1, r - esc), fill=(255, 255, 255, 55))
        lienzo = Image.alpha_composite(lienzo, brillo)

    lienzo = lienzo.resize((w, h), Image.LANCZOS)
    _CACHE_SUPERFICIES_BOTON[clave] = (lienzo, margen)
    return lienzo, margen


def boton_moderno(parent, text, command, primario=True, ancho=24, peligro=False, icono=None):
    """Boton en forma de pildora (corner-radius = mitad del alto) con
    sombra suave DEL MISMO COLOR del boton y un brillo superior sutil
    tipo cristal para los primarios/peligro - replica el box-shadow
    exacto del mockup de referencia (un intento anterior con
    CTkFrame/CTkButton apilados daba un relieve mas marcado y ademas
    tenia bugs de CustomTkinter al redimensionar). Los secundarios van
    chatos, con solo un borde sutil, tambien como en el mockup. Toda la
    "chapa" se dibuja como una sola imagen PIL (evita del todo el
    redibujado nativo de esquinas redondeadas de CTk) y se muestra en un
    tk.Canvas, con el texto/icono dibujados directo encima - sin el
    seam de un Label superpuesto sobre un fondo con degrade."""
    if peligro:
        bg, bg_hover, fg = COLORS["danger"], COLORS["danger_hover"], "#FFFFFF"
        con_sombra, borde = True, None
    elif primario:
        bg, bg_hover, fg = COLORS["accent"], COLORS.get("accent2", COLORS["accent_hover"]), COLORS["on_accent"]
        con_sombra, borde = True, None
    else:
        bg, bg_hover, fg = COLORS["card_alt"], COLORS.get("card_hover", COLORS["border_light"]), COLORS["text"]
        con_sombra, borde = False, COLORS["border"]
    ancho_px = max(110, int(ancho) * 8 + 40)
    alto_px = 40
    radio = alto_px // 2
    margen_actual = 12 if con_sombra else 2
    bg_exterior = _bg_efectivo(parent)

    envoltorio = tk.Canvas(parent, highlightthickness=0, bd=0, bg=bg_exterior, cursor="hand2")
    _piezas = {"ancho_boton": None, "id_chapa": None, "id_texto": None,
              "img_normal": None, "img_hover": None, "img_icono": None}
    _estado = {"habilitado": True}

    def _armar(ancho_boton):
        superficie_normal, _m = _superficie_boton_pil(ancho_boton, alto_px, radio, bg,
                                                       con_sombra=con_sombra, borde=borde)
        superficie_hover, _m = _superficie_boton_pil(ancho_boton, alto_px, radio, bg_hover,
                                                     con_sombra=con_sombra, borde=borde)
        w_total, h_total = superficie_normal.size
        envoltorio.configure(width=w_total, height=h_total)
        envoltorio.delete("all")
        img_normal = ImageTk.PhotoImage(superficie_normal)
        img_hover = ImageTk.PhotoImage(superficie_hover)
        _piezas["id_chapa"] = envoltorio.create_image(0, 0, image=img_normal, anchor="nw")
        cx, cy = w_total / 2, margen_actual + alto_px / 2

        if icono:
            img_icono = ImageTk.PhotoImage(_icono_pil(icono, fg, 16))
            _piezas["img_icono"] = img_icono
            id_txt_temp = envoltorio.create_text(0, 0, text=text, font=FONT_BUTTON, anchor="w")
            bbox_txt = envoltorio.bbox(id_txt_temp)
            ancho_txt = (bbox_txt[2] - bbox_txt[0]) if bbox_txt else 0
            envoltorio.delete(id_txt_temp)
            ancho_grupo = ancho_txt + 16 + 8
            x_izq = cx - ancho_grupo / 2
            envoltorio.create_image(x_izq, cy, image=img_icono, anchor="w")
            _piezas["id_texto"] = envoltorio.create_text(x_izq + 16 + 8, cy, text=text, fill=fg,
                                                          font=FONT_BUTTON, anchor="w")
        else:
            _piezas["id_texto"] = envoltorio.create_text(cx, cy, text=text, fill=fg,
                                                          font=FONT_BUTTON, anchor="center")
        _piezas["ancho_boton"] = ancho_boton
        _piezas["img_normal"], _piezas["img_hover"] = img_normal, img_hover

    _armar(ancho_px)

    def _al_entrar(_e=None):
        if _estado["habilitado"]:
            envoltorio.itemconfigure(_piezas["id_chapa"], image=_piezas["img_hover"])

    def _al_salir(_e=None):
        if _estado["habilitado"]:
            envoltorio.itemconfigure(_piezas["id_chapa"], image=_piezas["img_normal"])

    def _al_clickear(_e=None):
        if _estado["habilitado"]:
            command()

    envoltorio.bind("<Enter>", _al_entrar)
    envoltorio.bind("<Leave>", _al_salir)
    envoltorio.bind("<Button-1>", _al_clickear)

    def _reajustar_ancho(evento):
        # El canvas puede terminar mas ancho que ancho_px si el llamador
        # usa .pack(fill="x") (los botones "Guardar..." del pie de una
        # pantalla, que ocupan todo el ancho disponible) - se vuelve a
        # armar la chapa a ese ancho real. La comparacion es contra
        # ancho_boton (sin el margen del sangrado de la sombra) para no
        # entrar en bucle: el propio envoltorio.configure(width=...) dentro
        # de _armar dispara este mismo evento, pero con el mismo tamano
        # que ya tiene, asi Tk no lo vuelve a disparar.
        nuevo_ancho_boton = max(20, evento.width - margen_actual * 2)
        if nuevo_ancho_boton != _piezas["ancho_boton"]:
            _armar(nuevo_ancho_boton)
            _al_salir()
    envoltorio.bind("<Configure>", _reajustar_ancho)

    def _configure_shim(**kwargs):
        if "state" in kwargs:
            deshabilitar = (kwargs.pop("state") == "disabled")
            _estado["habilitado"] = not deshabilitar
            if deshabilitar:
                superficie_gris, _m = _superficie_boton_pil(
                    _piezas["ancho_boton"], alto_px, radio, COLORS["border_light"], con_sombra=False)
                img_gris = ImageTk.PhotoImage(superficie_gris)
                _piezas["img_deshabilitado"] = img_gris
                envoltorio.itemconfigure(_piezas["id_chapa"], image=img_gris)
                envoltorio.itemconfigure(_piezas["id_texto"], fill=COLORS["text_muted"])
                envoltorio.configure(cursor="arrow")
            else:
                envoltorio.itemconfigure(_piezas["id_chapa"], image=_piezas["img_normal"])
                envoltorio.itemconfigure(_piezas["id_texto"], fill=fg)
                envoltorio.configure(cursor="hand2")
        if kwargs:
            tk.Canvas.configure(envoltorio, **kwargs)

    # Para el unico llamador que necesita deshabilitar el boton despues de
    # armado (ver "Eliminar" en Gestionar agentes): el objeto devuelto es
    # el propio Canvas (sin opcion "state" real), asi que se expone un
    # sustituto minimo via .btn_interno.
    class _BotonInterno:
        configure = staticmethod(_configure_shim)
    envoltorio.btn_interno = _BotonInterno()

    return envoltorio


def tarjeta_redondeada(parent, bg_exterior, bg_tarjeta, radio=20, borde=None, grosor_borde=1, sombra=True):
    """Tarjeta con esquinas redondeadas antialiased (nativo de CustomTkinter).
    Se mantiene la firma (parent, bg_exterior, bg_tarjeta, ...) -> (contenedor, interior)
    para no tener que tocar los ~30 lugares del codigo que ya la usan."""
    contenedor = ctk.CTkFrame(parent, corner_radius=radio, fg_color=bg_tarjeta,
                              border_color=(borde or COLORS["border"]), border_width=grosor_borde,
                              bg_color=bg_exterior)
    interior = ctk.CTkFrame(contenedor, corner_radius=0, fg_color="transparent")
    interior.pack(fill="both", expand=True)
    return contenedor, interior


def fila_borde_solido(parent, fg_color, border_color, border_width=2, bg_exterior=None):
    """Tarjeta de fila con borde de color solido, usando dos tk.Frame anidados
    (exterior = color del borde, interior inset = color de fondo) en vez del
    borde nativo de CTkFrame. Esto es deliberado: en listas que se destruyen
    y recrean seguido dentro de un CTkScrollableFrame (semaforo de pendientes,
    tanto en la vista de agente como de supervisor), el borde+esquinas de
    CTkFrame se corrompia de forma intermitente (el marco se veia bien al
    cargar y luego se 'rompia' con un parpadeo) por un problema de redibujado
    de CustomTkinter al recalcular el ancho. Esta alternativa no depende de
    ningun redibujado con estado cacheado, asi que nunca se rompe - a cambio
    las esquinas quedan en angulo recto en vez de redondeadas, solo en estas
    listas puntuales.
    Devuelve (exterior, interior); empaqueta los hijos dentro de 'interior'."""
    exterior = tk.Frame(parent, bg=border_color)
    interior = tk.Frame(exterior, bg=fg_color)
    interior.pack(fill="both", expand=True, padx=border_width, pady=border_width)
    return exterior, interior


def insignia_pill(parent, text, bg_exterior, bg_pill, fg, borde=None, font=None, ancho=None):
    """Badge de estado tipo pill, nativo de CustomTkinter (esquinas con
    antialiasing real). Mantiene .actualizar(texto, color, fg, borde) para no
    tener que tocar los lugares que ya la usan (ej. status de la llamada)."""
    fuente = font or FONT_BUTTON
    frame = ctk.CTkFrame(parent, corner_radius=17, fg_color=bg_pill,
                        border_color=(borde or bg_pill), border_width=2 if borde else 0,
                        bg_color=bg_exterior, height=34)
    if ancho:
        frame.configure(width=ancho)
    frame.pack_propagate(False)
    lbl = ctk.CTkLabel(frame, text=text, text_color=fg, font=fuente, fg_color="transparent")
    lbl.pack(padx=18, pady=4)
    def _actualizar(texto, color_pill, color_fg, color_borde=None):
        frame.configure(fg_color=color_pill, border_color=(color_borde or color_pill),
                        border_width=2 if color_borde else 0)
        lbl.configure(text=texto, text_color=color_fg)
    frame.actualizar = _actualizar
    return frame


def enlace_texto(parent, text, command):
    lbl = tk.Label(parent, text=text, bg=parent["bg"], fg=COLORS["text_dim"],
                   font=("Archivo", 9, "underline"), cursor="hand2")
    lbl.bind("<Button-1>", lambda _e: command())
    lbl.bind("<Enter>", lambda _e: lbl.config(fg=COLORS["accent"]))
    lbl.bind("<Leave>", lambda _e: lbl.config(fg=COLORS["text_dim"]))
    return lbl


ALTURA_BARRA_TITULO_PROPIA = 34

# Alto del contenido del login (todo dentro de "marco": logo, tarjeta de
# campos, enlaces y version) SIN contar la barra de titulo propia - antes
# era 540, un numero calzado casi al limite exacto de lo que el contenido
# real pide (~541px en este entorno) que dejaba el pie de la pantalla
# (enlaces + version) apiñado/cortado ante la minima diferencia de metricas
# de fuente o escalado de DPI, sin forma de arreglarlo a mano porque la
# ventana no es redimensionable.
ALTURA_LOGIN = 580

# Alto de un pie de ventana ("footer") de fondo solido que contiene UN
# boton_moderno(...) primario (con sombra) empacado con pady=11: el canvas
# real de un boton primario mide 64px (los 40px del boton + 12px de
# sangrado de sombra arriba Y abajo - ver _superficie_boton_pil), asi que
# el pie completo necesita 64 + 11 + 11 = 86px como minimo para no
# cortarle las esquinas redondeadas de abajo al boton. Los pies de
# "Configuracion", "Agentes conectados" y "Aplicar configuracion masiva"
# usaban un height=58 fijo (mas chico que ese minimo real) desde antes de
# que el boton tuviera sombra/sangrado - agrandar la ventana entera no lo
# arreglaba porque el problema era el alto de ESTE frame puntual.
ALTURA_FOOTER_BOTON = 90


def _quitar_barra_titulo_nativa(win):
    """Le saca a la ventana la barra de titulo nativa de Windows (icono,
    texto y los botones min/max/cerrar del sistema), para dibujar una
    propia mas moderna encima - el look de Spotify/Discord/VSCode, barra
    de titulo "embebida" en el diseno de la app. A diferencia de
    tk.overrideredirect (que tira abajo TODA la decoracion nativa y
    obliga a reimplementar a mano el redimensionado desde los bordes),
    esto solo quita la barra de titulo via la API de Windows: la ventana
    sigue siendo una ventana normal para el sistema operativo, con
    Aero Snap, sombra y redimensionado por los bordes intactos.
    Solo tiene efecto en Windows. Si algo de esto falla (plataforma
    distinta, ventana sin handle todavia, version de Windows rara), no
    hace nada y la ventana se queda con su barra de titulo normal en vez
    de romper la app - la barra propia dibujada encima sigue funcionando
    igual (solo quedaria duplicada con la nativa)."""
    if not IS_WINDOWS:
        return False
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32

        GA_ROOT = 2  # GetAncestor: el ventanal raiz real, a diferencia de
        # GetParent (que para una ventana .transient() puede devolver el
        # "owner" en vez del propio hwnd, y fallaba en los dialogos aunque
        # funcionara bien en la ventana principal).
        GWL_STYLE = -16
        WS_CAPTION = 0x00C00000
        WS_SYSMENU = 0x00080000
        SWP_NOMOVE = 0x0002
        SWP_NOSIZE = 0x0001
        SWP_NOZORDER = 0x0004
        SWP_FRAMECHANGED = 0x0020

        # GWL_STYLE es un valor de 32 bits SIEMPRE (aun en Python de 64
        # bits) - hay que usar GetWindowLongW/SetWindowLongW (sin "Ptr") y
        # declarar argtypes/restype a mano. Sin esto, ctypes asume por
        # defecto que devuelven c_int de 32 bits para una funcion que en
        # 64 bits en realidad opera con LONG_PTR (tamano de puntero) -
        # ese desajuste de firma puede truncar/corromper el valor y, peor,
        # corromper la pila de llamada segun la convencion de llamada de
        # Windows x64, lo cual puede terminar tirando abajo el proceso
        # entero mas adelante (visto en produccion: la app se cerraba sola
        # al usar ciertas opciones). Fijar los tipos elimina esa ambiguedad.
        user32.GetAncestor.restype = wintypes.HWND
        user32.GetAncestor.argtypes = [wintypes.HWND, ctypes.c_uint]
        user32.GetWindowLongW.restype = ctypes.c_long
        user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.SetWindowLongW.restype = ctypes.c_long
        user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
        user32.SetWindowPos.restype = wintypes.BOOL
        user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                        ctypes.c_int, ctypes.c_int, ctypes.c_uint]

        win.update_idletasks()
        hijo_hwnd = wintypes.HWND(win.winfo_id())
        hwnd = user32.GetAncestor(hijo_hwnd, GA_ROOT) or hijo_hwnd

        estilo_actual = user32.GetWindowLongW(hwnd, GWL_STYLE)
        user32.SetWindowLongW(hwnd, GWL_STYLE, estilo_actual & ~WS_CAPTION & ~WS_SYSMENU)
        user32.SetWindowPos(hwnd, None, 0, 0, 0, 0,
                           SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED)

        # Esquinas redondeadas (Windows 11): al sacar WS_CAPTION, DWM puede
        # dejar de redondearlas por su cuenta - se piden explicitamente.
        # Silenciosamente no hace nada en Windows 10 o versiones de
        # Windows 11 sin este atributo (DWMWA_WINDOW_CORNER_PREFERENCE
        # solo existe desde 22H2).
        try:
            dwmapi = ctypes.windll.dwmapi
            DWMWA_WINDOW_CORNER_PREFERENCE = 33
            DWMWC_ROUND = 2
            valor = ctypes.c_int(DWMWC_ROUND)
            dwmapi.DwmSetWindowAttribute(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE,
                                        ctypes.byref(valor), ctypes.sizeof(valor))
        except Exception:
            pass
        return True
    except Exception:
        return False


def _agregar_controles_ventana(parent, win, bg, permitir_minimizar=True, on_cerrar=None,
                               arrastrable_en=None, permitir_maximizar=False):
    """Agrega, DENTRO de un frame ya existente (parent), los botones de
    minimizar/maximizar/cerrar de la barra de titulo propia (con iconos
    reales, no texto ASCII) y el arrastre de la ventana con el mouse - la
    mitad reutilizable de _construir_barra_titulo_propia, para pantallas
    que ya tienen su propio header con logo/estado (monitoreo del agente,
    supervision) y solo necesitan sumarle los controles de ventana, sin
    duplicar un segundo header generico encima.

    Orden de izquierda a derecha (como en Windows/la mayoria de las apps):
    minimizar, maximizar/restaurar (si permitir_maximizar), cerrar - el
    ultimo boton empacado queda en el borde real.

    arrastrable_en: lista de widgets (ademas de 'parent') donde tambien se
    habilita el arrastre - normalmente el resto del header existente.

    Si no se pasa on_cerrar, el boton de cerrar respeta lo que la propia
    ventana ya tenga registrado con .protocol("WM_DELETE_WINDOW", ...) -
    la mayoria de los dialogos de la app ya usan eso para su propia
    limpieza (soltar binds globales, grab_release, etc.) antes de
    destruirse. La consulta es al momento del click (no al armar el
    boton), porque ese protocol casi siempre se registra mas adelante en
    la misma funcion que arma el dialogo."""
    der = tk.Frame(parent, bg=bg)
    der.pack(side="right", fill="y")

    def _cerrar():
        if on_cerrar:
            on_cerrar()
            return
        try:
            comando_protocolo = win.protocol("WM_DELETE_WINDOW")
        except Exception:
            comando_protocolo = ""
        if comando_protocolo:
            try:
                win.tk.call(comando_protocolo)
                return
            except Exception:
                pass
        win.destroy()

    def _boton_barra(tipo_icono, comando, peligro=False):
        btn = tk.Frame(der, bg=bg, width=42, cursor="hand2")
        btn.pack(side="left", fill="y")
        btn.pack_propagate(False)
        _img_normal = ctk_icono(tipo_icono, COLORS["text_dim"], 12)
        lbl = ctk.CTkLabel(btn, image=_img_normal, text="", fg_color="transparent", bg_color=bg)
        lbl.image = _img_normal
        lbl.pack(expand=True)
        def _entrar(_e=None):
            nuevo_bg = COLORS["danger"] if peligro else COLORS["card_alt"]
            color_icono = "#FFFFFF" if peligro else COLORS["text"]
            _img = ctk_icono(tipo_icono, color_icono, 12)
            btn.configure(bg=nuevo_bg)
            lbl.configure(image=_img, bg_color=nuevo_bg)
            lbl.image = _img
        def _salir(_e=None):
            _img = ctk_icono(tipo_icono, COLORS["text_dim"], 12)
            btn.configure(bg=bg)
            lbl.configure(image=_img, bg_color=bg)
            lbl.image = _img
        for w_ in (btn, lbl):
            w_.bind("<Enter>", _entrar)
            w_.bind("<Leave>", _salir)
            w_.bind("<Button-1>", lambda _e: comando())
        return btn

    def _minimizar():
        try:
            win.iconify()
        except Exception:
            pass

    _estado_maximizado = {"geometria_previa": None}
    def _alternar_maximizar():
        try:
            if _estado_maximizado["geometria_previa"] is None:
                _estado_maximizado["geometria_previa"] = win.geometry()
                win.state("zoomed")
            else:
                win.state("normal")
                win.geometry(_estado_maximizado["geometria_previa"])
                _estado_maximizado["geometria_previa"] = None
        except Exception:
            pass
        # wm state() puede hacer que Tk vuelva a armar el "wrapper" nativo
        # de la ventana (ver comentario grande mas abajo sobre por que se
        # reintenta _quitar_barra_titulo_nativa) - se vuelve a pedir por
        # las dudas despues de maximizar/restaurar.
        try:
            win.after(30, lambda: _quitar_barra_titulo_nativa(win))
        except Exception:
            pass

    if permitir_minimizar:
        _boton_barra("minimize", _minimizar)
    if permitir_maximizar:
        _boton_barra("expandir", _alternar_maximizar)
    _boton_barra("close", _cerrar, peligro=True)

    # Como ya no hay barra nativa, tampoco hay zona nativa para arrastrar
    # la ventana con el mouse - se reimplementa tomandola desde el header.
    # Doble click alterna maximizar/restaurar, igual que en una barra
    # nativa - solo tiene sentido si esta ventana tiene ese boton.
    _estado_arrastre = {"x": 0, "y": 0}
    def _empezar_arrastre(e):
        _estado_arrastre["x"] = e.x
        _estado_arrastre["y"] = e.y
    def _arrastrar(e):
        try:
            win.geometry(f"+{win.winfo_x() + (e.x - _estado_arrastre['x'])}"
                        f"+{win.winfo_y() + (e.y - _estado_arrastre['y'])}")
        except Exception:
            pass
    for widget in (parent, *(arrastrable_en or [])):
        widget.bind("<ButtonPress-1>", _empezar_arrastre)
        widget.bind("<B1-Motion>", _arrastrar)
        if permitir_maximizar:
            widget.bind("<Double-Button-1>", lambda _e: _alternar_maximizar())

    _quitar_barra_titulo_nativa(win)
    # Casi todos los dialogos de la app llaman .transient()/.grab_set()
    # (y a veces .state()) justo DESPUES de configurar_ventana(), en el
    # mismo bloque de codigo sincronico que arma la ventana. En el puerto
    # de Tk para Windows, esas llamadas de "wm" pueden hacer que Tk vuelva
    # a armar el wrapper nativo de la ventana - lo que le devuelve el
    # WS_CAPTION/WS_SYSMENU que se acaba de quitar arriba. El sintoma:
    # la ventana quedaba con la barra nativa Y la propia dibujada encima,
    # una debajo de la otra. Como la funcion es idempotente, se vuelve a
    # pedir una vez que el bucle de eventos queda libre (despues de que
    # termine todo el codigo sincronico restante de quien armo esta
    # ventana, incluido cualquier transient/grab_set/state posterior),
    # para que esta sea la ultima palabra sobre el estilo de la ventana.
    try:
        win.after(60, lambda: _quitar_barra_titulo_nativa(win))
    except Exception:
        pass
    # Sin barra nativa, algunas ventanas .transient() quedaban tapadas por
    # la ventana principal en vez de al frente (habia que buscarlas en la
    # barra de tareas) - se fuerza a que quede al frente y con foco una
    # vez que termino de armarse.
    try:
        win.after(30, lambda: (win.lift(), win.focus_force()))
    except Exception:
        pass
    return der


def _construir_barra_titulo_propia(win, titulo, bg=None, permitir_minimizar=True, on_cerrar=None):
    """Dibuja una barra de titulo propia completa (isotipo de marca +
    texto + minimizar/cerrar) con los colores de la app, para reemplazar
    visualmente a la barra nativa de Windows que se le quita en paralelo.
    Se empaca PRIMERO (side='top') para quedar arriba de cualquier
    contenido que la ventana arme despues - los llamadores no necesitan
    cambiar nada de como empacan su contenido. Pensada para ventanas que
    todavia no tienen su propio header (dialogos, login, pantalla de
    carga); las que ya tienen uno (monitoreo, supervision) usan
    directamente _agregar_controles_ventana sobre su header existente en
    vez de esto, para no duplicar la marca dos veces."""
    bg = bg or COLORS["bg_header"]
    barra = tk.Frame(win, bg=bg, height=ALTURA_BARRA_TITULO_PROPIA)
    barra.pack(fill="x", side="top")
    barra.pack_propagate(False)

    izq = tk.Frame(barra, bg=bg)
    izq.pack(side="left", fill="y", padx=(10, 0))
    _isotipo_barra = _isotipo_marca_pil(16)
    _isotipo_barra_ctk = ctk.CTkImage(light_image=_isotipo_barra, dark_image=_isotipo_barra, size=(16, 16))
    lbl_isotipo_barra = ctk.CTkLabel(izq, image=_isotipo_barra_ctk, text="", fg_color="transparent", bg_color=bg)
    lbl_isotipo_barra.image = _isotipo_barra_ctk
    lbl_isotipo_barra.pack(side="left", pady=8)
    lbl_titulo_barra = tk.Label(izq, text=titulo, bg=bg, fg=COLORS["text"], font=("Archivo SemiBold", 9))
    lbl_titulo_barra.pack(side="left", padx=(6, 0))

    _agregar_controles_ventana(barra, win, bg, permitir_minimizar=permitir_minimizar,
                               on_cerrar=on_cerrar, arrastrable_en=[izq, lbl_titulo_barra])
    return barra


def configurar_ventana(win, ancho, alto, ancho_min=None, alto_min=None,
                       redimensionable=True, centrar_en=None):
    # La barra de titulo propia (ver _construir_barra_titulo_propia) vive
    # DENTRO del area de cliente, asi que se le suma su alto al alto
    # pedido - si no, el contenido de cada dialogo (ya pensado para el
    # 'alto' original) quedaria con menos espacio real del que se penso.
    alto_total = alto + ALTURA_BARRA_TITULO_PROPIA
    win.resizable(redimensionable, redimensionable)
    win.minsize(ancho_min or int(ancho * 0.8), (alto_min or int(alto * 0.8)) + ALTURA_BARRA_TITULO_PROPIA)
    win.update_idletasks()
    if centrar_en is not None:
        try:
            ref_x = centrar_en.winfo_rootx()
            ref_y = centrar_en.winfo_rooty()
            ref_w = centrar_en.winfo_width()
            ref_h = centrar_en.winfo_height()
            pos_x = ref_x + (ref_w - ancho) // 2
            pos_y = ref_y + (ref_h - alto_total) // 2
        except Exception:
            centrar_en = None
    if centrar_en is None:
        pantalla_w = win.winfo_screenwidth()
        pantalla_h = win.winfo_screenheight()
        pos_x = (pantalla_w - ancho) // 2
        pos_y = (pantalla_h - alto_total) // 2
    pos_x = max(pos_x, 0)
    pos_y = max(pos_y, 0)
    win.geometry(f"{ancho}x{alto_total}+{pos_x}+{pos_y}")
    # bg tomado de lo que el llamador ya haya configurado en la ventana
    # (win.configure(bg=...) casi siempre se llama justo antes que esto),
    # para que la barra combine con el fondo real del dialogo en vez de
    # quedar de un color fijo que puede no coincidir.
    try:
        bg_ventana = win.cget("bg")
    except Exception:
        bg_ventana = None
    _construir_barra_titulo_propia(win, win.title(), bg=bg_ventana)


def _finalizar_tamano_ventana(win, centrar_en=None, ancho_fijo=None):
    """Reajusta la ventana a su tamano REAL de contenido, despues de
    armar TODO (incluidos los botones del pie) - configurar_ventana() fija
    un tamano 'a ojo' ANTES de construir el contenido (lo necesita para
    armar la barra de titulo propia), asi que si el contenido real
    termina pidiendo mas alto que ese numero fijo (una tabla con varias
    columnas, un formulario largo), antes quedaba con los botones de
    abajo cortados o amontonados - y agrandar la ventana a mano no
    arreglaba nada porque el contenido interno seguia empacado igual.

    Pensada para dialogos de contenido "chato" (formularios, tablas con
    ttk.Treeview(height=N) que ya de por si limitan cuanto piden) - NO
    llamar en pantallas con scroll interno propio (un tk.Canvas
    scrolleable de alto variable: Configuracion, Aplicar configuracion
    masiva, Semaforo de campana), porque ahi el "tamano real" del
    contenido es intencionalmente mas alto que la ventana (para eso
    esta el scroll) y esto lo shrinkearia mal.

    ancho_fijo: si se da, no se toca el ancho (solo el alto) - util para
    ventanas cuyo ancho es una eleccion de diseno (ej. el login), no algo
    que deba salir de sumar el ancho de los hijos."""
    try:
        win.update_idletasks()
        ancho_req = ancho_fijo if ancho_fijo is not None else win.winfo_reqwidth()
        alto_req = win.winfo_reqheight()
        pantalla_w = win.winfo_screenwidth()
        pantalla_h = win.winfo_screenheight()
        ancho_final = min(ancho_req, int(pantalla_w * 0.92))
        alto_final = min(alto_req, int(pantalla_h * 0.92))
        if centrar_en is not None:
            ref_x = centrar_en.winfo_rootx()
            ref_y = centrar_en.winfo_rooty()
            ref_w = centrar_en.winfo_width()
            ref_h = centrar_en.winfo_height()
            pos_x = ref_x + (ref_w - ancho_final) // 2
            pos_y = ref_y + (ref_h - alto_final) // 2
        else:
            pos_x = (pantalla_w - ancho_final) // 2
            pos_y = (pantalla_h - alto_final) // 2
        pos_x = max(0, pos_x)
        pos_y = max(0, pos_y)
        win.geometry(f"{ancho_final}x{alto_final}+{pos_x}+{pos_y}")
    except Exception:
        pass


def encabezado_ventana(parent, icono, titulo, subtitulo=None, bg=None):
    """Encabezado estandar para ventanas secundarias: insignia con icono vectorial,
    titulo centrado y subtitulo centrado (opcional). Unifica el estilo de todas
    las pantallas (supervisor, admin, agenda, etc.) en un solo punto."""
    bg = bg or COLORS["bg"]
    cont = tk.Frame(parent, bg=bg)
    cont.pack(fill="x", pady=(16, 4 if subtitulo else 10))
    insignia_icono(cont, icono, tam_caja=40, tam_icono=19, bg_caja=COLORS["card"],
                  color_icono=COLORS["accent"], bg_exterior=bg).pack()
    tk.Label(cont, text=titulo, bg=bg, fg=COLORS["text"], font=FONT_TITLE,
             justify="center").pack(fill="x", padx=18, pady=(6, 0))
    if subtitulo:
        tk.Label(cont, text=subtitulo, bg=bg, fg=COLORS["text_dim"], font=FONT_LABEL,
                 justify="center").pack(fill="x", padx=18, pady=(2, 0))
    return cont


def campo_entry_moderno(parent, ancho=36, sin_borde=False, fondo_blanco=False):
    """sin_borde: campo relleno sin borde visible (fondo #EDF3EE que se
    funde con la tarjeta) - el estilo pedido para el login; el resto de
    la app sigue usando el borde sutil de siempre por defecto.
    fondo_blanco: fondo blanco con borde (en vez de relleno tenido) - el
    estilo exacto de los inputs del mockup para el formulario de "Nuevo/
    Editar agente" (input{border:1px solid #DCE7DE;background implicito
    blanco}), sin cambiar el resto de la app que sigue con el relleno
    tenido de siempre."""
    ancho_px = max(80, int(ancho) * 7)
    e = ctk.CTkEntry(parent, width=ancho_px, height=32, corner_radius=10,
                     fg_color=COLORS["card"] if fondo_blanco else COLORS["bg_alt"],
                     text_color=COLORS["text"],
                     border_width=0 if sin_borde else 1,
                     border_color=COLORS["bg_alt"] if sin_borde else COLORS["border"],
                     font=FONT_SUBTITLE, bg_color="transparent")
    return e


def campo_entry_transparente(parent, fondo_hex, ancho=30):
    ancho_px = max(80, int(ancho) * 7)
    e = ctk.CTkEntry(parent, width=ancho_px, height=32, corner_radius=10,
                     fg_color=fondo_hex, text_color=COLORS["accent"],
                     border_width=1, border_color=fondo_hex,
                     font=FONT_SUBTITLE, bg_color="transparent")
    return e


def campo_texto_transparente(parent, fondo_hex, alto=3, ancho=24):
    """Caja de texto multilinea con esquinas redondeadas: el tk.Text vive dentro
    de un CTkFrame redondeado del mismo color, asi que sus bordes rectos quedan
    ocultos bajo el radio del contenedor. Se sobreescriben grid/pack en la
    instancia para que sigan posicionando el contenedor (no el Text suelto),
    manteniendo intacta la firma/uso existente (.bind, .get, .insert, etc)."""
    try:
        bg_padre = parent.cget("bg")
    except Exception:
        bg_padre = fondo_hex
    contenedor = ctk.CTkFrame(parent, corner_radius=10, fg_color=fondo_hex,
                              bg_color=bg_padre, border_width=0)
    t = tk.Text(contenedor, height=alto, width=ancho, bg=fondo_hex, fg=COLORS["accent"],
                insertbackground=COLORS["accent"], relief="flat",
                font=FONT_LABEL, wrap="word", bd=0, highlightthickness=0,
                padx=6, pady=6)
    t.pack(fill="both", expand=True, padx=3, pady=3)
    t.grid = contenedor.grid
    t.pack = contenedor.pack
    t.grid_forget = contenedor.grid_forget
    t.pack_forget = contenedor.pack_forget
    return t



# =====================================================
# MONITOR DE MICROFONO / DETECCION DE SILENCIO
# =====================================================
class MonitorAudio:
    def __init__(self, cfg, on_estado_cambiado, on_tick_silencio,
                on_mute_cambiado=None, on_mute_tick=None,
                on_nivel_agente=None, on_nivel_cliente=None, on_procesos_mic=None):
        self.cfg = cfg
        self.on_estado_cambiado = on_estado_cambiado
        self.on_tick_silencio = on_tick_silencio
        self.on_mute_cambiado = on_mute_cambiado
        self.on_mute_tick = on_mute_tick
        self.on_nivel_agente = on_nivel_agente
        self.on_nivel_cliente = on_nivel_cliente
        self.on_procesos_mic = on_procesos_mic
        self._stop = threading.Event()
        self._pausado = threading.Event()
        self.segundos_silencio_bruto = 0.0
        self.en_silencio = False
        self.contando_activo = False
        self.en_mute = False
        self.segundos_mute = 0.0
        self.thread = None
        self.thread_audifono = None
        self._stop_audifono = threading.Event()
        # Nivel de salida (audifono/cliente) mas reciente, actualizado desde
        # su propio hilo (ver _loop_audifono) y leido sin bloqueo por _loop.
        self._ultimo_nivel_cliente = 0.0
        self._lock_nivel_cliente = threading.Lock()
        # Ventana en la que se ignora el nivel de salida (ver
        # silenciar_deteccion_cliente): el beep de alerta propio
        # (winsound.Beep) suena por el MISMO dispositivo de salida que este
        # monitor escucha en loopback para detectar al cliente - sin esto,
        # el propio beep se detecta como "el cliente volvio a hablar" y
        # cierra la alerta recien mostrada casi al instante.
        self._ignorar_cliente_hasta = 0.0
        # Cache de interfaces COM del microfono para el chequeo de mute, de
        # uso EXCLUSIVO del hilo de _loop (los objetos COM no se comparten
        # entre hilos) - ver microfono_esta_muteado().
        self._cache_endpoints_mute = {}

    def iniciar(self):
        self._stop.clear()
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()
        self._stop_audifono.clear()
        self.thread_audifono = threading.Thread(target=self._loop_audifono, daemon=True)
        self.thread_audifono.start()

    def detener(self):
        self._stop.set()
        self._stop_audifono.set()

    def pausar(self, valor: bool):
        if valor:
            self._pausado.set()
        else:
            self._pausado.clear()

    def _nivel_cliente_actual(self):
        with self._lock_nivel_cliente:
            return self._ultimo_nivel_cliente

    def silenciar_deteccion_cliente(self, segundos=1.2):
        """Ignora el nivel de salida (cliente) durante 'segundos' - llamar
        justo antes de reproducir un sonido de alerta propio (ver
        _mostrar_popup/_reproducir_sonido en la app), para que ese mismo
        sonido no se autodetecte como "el cliente volvio a hablar"."""
        self._ignorar_cliente_hasta = time.monotonic() + segundos

    def _abrir_stream_audifono(self, bloque_seg):
        """Intenta abrir captura en loopback del dispositivo de salida por
        defecto (lo que se oye por el audifono), para detectar si el cliente
        esta hablando y asi evitar alertas de silencio innecesarias. sounddevice
        no soporta loopback WASAPI, por eso se usa PyAudioWPatch (fork de
        PyAudio hecho para esto) solo para este stream puntual - el resto del
        monitor sigue usando sounddevice normalmente. Devuelve None si no se
        puede (no es un problema - la deteccion de silencio sigue funcionando
        igual, solo sin esta mejora anti-falsos-positivos)."""
        if not (self.cfg.get("usar_deteccion_audifono", True) and PYAUDIO_WPATCH_AVAILABLE):
            return None
        try:
            pa = _pyaudio_wpatch.PyAudio()
            wasapi_info = pa.get_host_api_info_by_type(_pyaudio_wpatch.paWASAPI)
            salida = pa.get_device_info_by_index(wasapi_info["defaultOutputDevice"])
            if not salida.get("isLoopbackDevice", False):
                for loopback in pa.get_loopback_device_info_generator():
                    if salida["name"] in loopback["name"]:
                        salida = loopback
                        break
                else:
                    pa.terminate()
                    return None
            samplerate = int(salida["defaultSampleRate"] or 48000)
            blocksize = int(samplerate * bloque_seg)
            stream = pa.open(format=_pyaudio_wpatch.paInt16, channels=salida["maxInputChannels"],
                             rate=samplerate, frames_per_buffer=blocksize,
                             input=True, input_device_index=salida["index"])
            return (pa, stream, blocksize)
        except Exception:
            return None

    def _loop_audifono(self):
        """Hilo dedicado y totalmente independiente del hilo principal
        (_loop) para leer el audio de salida (lo que escucha el cliente por
        el audifono). La primera lectura de un stream de loopback WASAPI
        puede bloquearse hasta varios segundos (o mas) si el dispositivo de
        salida esta inactivo (nada sonando en ese instante) - si esa lectura
        compartiera el hilo del microfono, cualquier bloqueo ahi congelaria
        TAMBIEN la deteccion de silencio/mute y la onda de voz del agente.
        Por eso corre aparte y solo publica el ultimo nivel leido via
        _nivel_cliente_actual(), sin que el hilo principal espere por el."""
        bloque_seg = 0.1
        stream_audifono = self._abrir_stream_audifono(bloque_seg)
        if stream_audifono is None:
            return
        _pa_out, stream_out, blocksize_out = stream_audifono
        try:
            while not self._stop_audifono.is_set():
                if self._pausado.is_set():
                    time.sleep(0.3)
                    continue
                try:
                    data_out = stream_out.read(blocksize_out, exception_on_overflow=False)
                    muestras_out = np.frombuffer(data_out, dtype=np.int16).astype(np.float32) / 32768.0
                    nivel_salida = float(np.max(np.abs(muestras_out))) if muestras_out.size else 0.0
                except Exception:
                    nivel_salida = 0.0
                    time.sleep(0.2)
                with self._lock_nivel_cliente:
                    self._ultimo_nivel_cliente = nivel_salida
                if self.on_nivel_cliente:
                    self.on_nivel_cliente(nivel_salida)
        finally:
            try:
                stream_out.stop_stream()
                stream_out.close()
                _pa_out.terminate()
            except Exception:
                pass

    def _loop(self):
        # Bloque chico (0.1s = 10 lecturas/seg) para que el visualizador de
        # onda del agente se sienta en tiempo real; el chequeo de mute se
        # sigue limitando a ~1 vez por segundo via pasos_para_chequeo_mute
        # (no hace falta consultarlo mas seguido, y son llamadas COM mas
        # pesadas). El nivel de salida (cliente/audifono) NO se lee aqui -
        # lo publica _loop_audifono en su propio hilo (ver ese metodo) para
        # que un bloqueo ahi nunca congele este hilo.
        bloque_seg = 0.1
        pasos_para_chequeo_mute = 10  # ~1 vez por segundo (bloque_seg * 10)
        # Enumerar sesiones de audio + resolver cada PID con psutil es mas
        # costoso que solo leer el estado de mute, por eso corre mas lento
        # (~5s en vez de ~1s).
        pasos_para_chequeo_proceso_mic = 50
        contador_bloques = 0
        _asegurar_com_inicializado()
        try:
            with sd.InputStream(channels=1, samplerate=16000,
                                blocksize=int(16000 * bloque_seg), callback=None) as stream:
                while not self._stop.is_set():
                    if self._pausado.is_set():
                        time.sleep(0.3)
                        continue
                    data, _ = stream.read(int(16000 * bloque_seg))
                    muestras = data.astype(np.float32)
                    nivel = float(np.max(np.abs(muestras))) if muestras.size else 0.0
                    umbral = self.cfg.get("umbral_silencio", 0.012)
                    umbral_cliente = self.cfg.get("umbral_silencio_cliente", umbral)
                    gracia = self.cfg.get("tiempo_espera_inicio_conteo", 10)
                    if self.on_nivel_agente:
                        self.on_nivel_agente(nivel)

                    nivel_salida = self._nivel_cliente_actual()
                    cliente_hablando = (nivel_salida >= umbral_cliente
                                        and time.monotonic() >= self._ignorar_cliente_hasta)

                    # Mute y silencio son dos estados excluyentes: un mic
                    # muteado siempre mide nivel ~0 (silencio de hardware), asi
                    # que sin este "not self.en_mute" se contarian/alertarian
                    # ambos a la vez. Mientras dure el mute, el bloque 'else'
                    # de abajo cierra cualquier conteo de silencio en curso
                    # (misma ruta que cuando se retoma el habla) y solo corre
                    # el conteo de mute (mas abajo, independiente).
                    if not self.en_mute and nivel < umbral and not cliente_hablando:
                        if not self.en_silencio:
                            self.en_silencio = True
                            self.segundos_silencio_bruto = 0.0
                            self.contando_activo = False
                        self.segundos_silencio_bruto += bloque_seg
                        if not self.contando_activo and self.segundos_silencio_bruto >= gracia:
                            self.contando_activo = True
                        if self.contando_activo:
                            tiempo_contado = self.segundos_silencio_bruto - gracia
                            self.on_tick_silencio(tiempo_contado)
                    else:
                        if self.en_silencio:
                            self.en_silencio = False
                            tiempo_contado_final = (
                                max(0.0, self.segundos_silencio_bruto - gracia)
                                if self.contando_activo else 0.0
                            )
                            self.on_estado_cambiado(False, tiempo_contado_final)
                        self.segundos_silencio_bruto = 0.0
                        self.contando_activo = False

                    contador_bloques += 1
                    if contador_bloques % pasos_para_chequeo_mute == 0:
                        muteado = microfono_esta_muteado(cache_endpoints=self._cache_endpoints_mute)
                        if muteado is True:
                            if not self.en_mute:
                                self.en_mute = True
                                self.segundos_mute = 0.0
                                if self.on_mute_cambiado:
                                    self.on_mute_cambiado(True, 0.0)
                            self.segundos_mute += bloque_seg * pasos_para_chequeo_mute
                            if self.on_mute_tick:
                                self.on_mute_tick(self.segundos_mute)
                        elif muteado is False and self.en_mute:
                            self.en_mute = False
                            if self.on_mute_cambiado:
                                self.on_mute_cambiado(False, self.segundos_mute)
                            self.segundos_mute = 0.0

                    if self.on_procesos_mic and contador_bloques % pasos_para_chequeo_proceso_mic == 0:
                        self.on_procesos_mic(procesos_usando_microfono())
        except Exception as e:
            print("Error en monitor de audio:", e)
        finally:
            self._cache_endpoints_mute.clear()
            if PYCAW_AVAILABLE:
                tid = threading.get_ident()
                if tid in _HILOS_COM_INICIALIZADOS:
                    try:
                        _comtypes.CoUninitialize()
                    except Exception:
                        pass
                    _HILOS_COM_INICIALIZADOS.discard(tid)

# =====================================================
# AGENDA: CONEXION Y CRUD
# =====================================================
AGENDA_HEADERS = [
    "Usuario", "Nombre del agente", "Tipo de seguimiento",
    "Fecha y hora del evento", "Notas del evento",
    "Anticipacion (minutos)", "Fecha de creacion", "Notificado",
    "Status", "Enlace evidencia", "Titulo",
    "Customer ID", "Contacto", "Asunto", "Nro de SOT", "Motivo", "Detalle",
    "Prioridad", "Asignado por",
]


def _col_agenda(worksheet, nombre_columna):
    """Devuelve el numero de columna real de 'nombre_columna' segun el
    encabezado real de la hoja (no por posicion fija en AGENDA_HEADERS). Si no
    existe, la crea al final del encabezado. Esto es necesario porque
    conectar_hoja_agenda solo agrega columnas nuevas al final sin reordenar
    las existentes, asi que su posicion real puede no coincidir con
    AGENDA_HEADERS.index(...)."""
    try:
        primera = [c.strip() for c in worksheet.row_values(1)]
    except Exception:
        return None
    if nombre_columna in primera:
        return primera.index(nombre_columna) + 1
    try:
        worksheet.update_cell(1, len(primera) + 1, nombre_columna)
        return len(primera) + 1
    except Exception as e:
        log_evento(f"AGENDA: no se pudo crear la columna '{nombre_columna}': {e}")
        return None


def titulo_evento(r):
    """Texto para identificar un recordatorio: titulo (si existe) + tipo."""
    t = str(r.get("Titulo", "") or "").strip()
    tipo = str(r.get("Tipo de seguimiento", "") or "").strip()
    return f"{t} ({tipo})" if t else tipo


def es_prioritario(r):
    """True si el pendiente fue agendado por un supervisor como exclusivo
    para el agente (columna 'Prioridad'), se muestra como 'Priorizado'."""
    return str(r.get("Prioridad", "")).strip().lower() in ("si", "sí", "yes", "true")


def _formatear_detalle_recordatorio(r):
    """Arma el bloque de detalle de un recordatorio a partir de los campos
    estructurados por escenario (Customer ID/Contacto/Asunto/Nro de SOT/
    Motivo/Detalle). Si es una fila historica sin esos campos, cae de vuelta
    a 'Notas del evento' para no perder informacion ya guardada."""
    etiquetas = [
        ("Customer ID", "Customer ID"), ("Contacto", "Contacto"),
        ("Asunto", "Asunto"), ("Nro de SOT", "Nro de SOT"),
        ("Motivo", "Motivo"), ("Detalle", "Detalle"),
    ]
    lineas = []
    for clave, etiqueta in etiquetas:
        valor = str(r.get(clave, "") or "").strip()
        if not valor:
            continue
        if clave == "Contacto":
            valor = descifrar_texto(valor)  # el numero de telefono se guarda cifrado, ver cifrar_texto()
        lineas.append(f"{etiqueta}: {valor}")
    if es_prioritario(r):
        asignado_por = str(r.get("Asignado por", "") or "").strip()
        lineas.insert(0, f"★ Priorizado (asignado por {asignado_por})" if asignado_por else "★ Priorizado")
    if lineas:
        return "\n".join(lineas)
    notas = str(r.get("Notas del evento", "") or "").strip()
    return notas or "(sin datos)"


def conectar_hoja_agenda():
    try:
        creds = Credentials.from_service_account_file(JSON_KEY_FILE, scopes=SCOPES)
        gc = gspread.authorize(creds)
        libro = gc.open_by_key(AGENTS_SPREADSHEET_ID)
    except Exception as e:
        log_evento(f"AGENDA: error al conectar: {e}")
        return None
    try:
        worksheet = libro.worksheet("AGENDA")
    except gspread.exceptions.WorksheetNotFound:
        try:
            worksheet = libro.add_worksheet(title="AGENDA", rows=500, cols=len(AGENDA_HEADERS) + 2)
        except Exception as e:
            log_evento(f"AGENDA: no se pudo crear la pestana: {e}")
            return None
    except Exception as e:
        log_evento(f"AGENDA: error al abrir la pestana: {e}")
        return None
    try:
        primera_fila = [c.strip() for c in worksheet.row_values(1)]
        if not primera_fila:
            worksheet.update("A1", [AGENDA_HEADERS])
        elif primera_fila[0].lower() != "usuario":
            worksheet.insert_row(AGENDA_HEADERS, 1)
        else:
            encabezado_act = list(primera_fila)
            for col_nombre in AGENDA_HEADERS:
                if col_nombre not in encabezado_act:
                    encabezado_act.append(col_nombre)
            if encabezado_act != primera_fila:
                worksheet.update("A1", [encabezado_act])
    except Exception as e:
        log_evento(f"AGENDA: no se pudo preparar el encabezado: {e}")
    return worksheet


def crear_recordatorio(worksheet, usuario, nombre_agente, tipo_seguimiento,
                       fecha_hora_evento, anticipacion_min, titulo="",
                       customer_id="", contacto="", asunto="", sot="", motivo="", detalle="",
                       prioridad="", asignado_por=""):
    """Crea un recordatorio. Los campos por escenario (customer_id, contacto,
    asunto, sot, motivo, detalle) se escriben solo si vienen con valor, en la
    columna real que les corresponda (via _col_agenda); "Notas del evento" ya
    no se usa para recordatorios nuevos, se reemplazo por estos campos
    estructurados para no volver a pedir/guardar datos de contacto del
    cliente sin control. prioridad="Si" y asignado_por=<usuario supervisor>
    quedan cuando un supervisor agenda un pendiente exclusivo para un agente
    (se muestra como "Priorizado" en la vista del agente)."""
    if worksheet is None:
        return False
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        res = worksheet.append_row([
            usuario.strip(), nombre_agente.strip(), tipo_seguimiento.strip(),
            fecha_hora_evento.strftime("%Y-%m-%d %H:%M:%S"), "",
            str(int(anticipacion_min)), ahora, "No", "Pendiente", "",
        ])
        rango = (res or {}).get("updates", {}).get("updatedRange", "")
        num_fila = int("".join(ch for ch in rango.split("!")[-1].split(":")[0] if ch.isdigit()) or 0) or None
        if num_fila:
            campos = {
                "Titulo": titulo, "Customer ID": customer_id,
                "Contacto": cifrar_texto(contacto),  # numero de telefono: nunca en claro en la hoja
                "Asunto": asunto, "Nro de SOT": sot, "Motivo": motivo, "Detalle": detalle,
                "Prioridad": prioridad, "Asignado por": asignado_por,
            }
            for nombre_col, valor in campos.items():
                if (valor or "").strip():
                    try:
                        col = _col_agenda(worksheet, nombre_col)
                        if col:
                            worksheet.update_cell(num_fila, col, valor.strip())
                    except Exception as e:
                        log_evento(f"AGENDA: no se pudo escribir '{nombre_col}' del recordatorio: {e}")
        return True
    except Exception as e:
        log_evento(f"AGENDA: error al crear recordatorio: {e}")
        return False


def listar_recordatorios_usuario(worksheet, usuario):
    if worksheet is None:
        return []
    try:
        registros = _leer_con_candado_sheets(worksheet.get_all_records)
    except Exception as e:
        log_evento(f"AGENDA: error al listar recordatorios: {e}")
        return []
    usuario_norm = usuario.strip().lower()
    resultado = []
    for i, r in enumerate(registros):
        if str(r.get("Usuario", "")).strip().lower() != usuario_norm:
            continue
        r["_fila"] = i + 2
        try:
            r["_fecha_dt"] = datetime.strptime(
                str(r.get("Fecha y hora del evento", "")).strip()[:19], "%Y-%m-%d %H:%M:%S"
            )
        except Exception:
            r["_fecha_dt"] = None
        resultado.append(r)
    resultado.sort(key=lambda r: r["_fecha_dt"] or datetime.max)
    return resultado


def listar_recordatorios_todos(worksheet, fecha=None, usuario=None, status=None, usuarios_permitidos=None):
    """Lista recordatorios de TODOS los agentes (para supervisor).
    usuarios_permitidos: si se pasa (set/lista de nombres de usuario), solo se
    devuelven recordatorios de esos usuarios - la agenda no tiene columna
    propia de campana, asi que se filtra por pertenencia de usuario (ver
    listar_agentes(..., campana=...) para obtener ese conjunto)."""
    if worksheet is None:
        return []
    try:
        registros = _leer_con_candado_sheets(worksheet.get_all_records)
    except Exception as e:
        log_evento(f"AGENDA: error al listar todos los recordatorios: {e}")
        return []
    usuario_norm = (usuario or "").strip().lower()
    status_norm = (status or "").strip().lower()
    permitidos_norm = ({u.strip().lower() for u in usuarios_permitidos} if usuarios_permitidos is not None else None)
    resultado = []
    for i, r in enumerate(registros):
        if usuario_norm and str(r.get("Usuario", "")).strip().lower() != usuario_norm:
            continue
        if permitidos_norm is not None and str(r.get("Usuario", "")).strip().lower() not in permitidos_norm:
            continue
        if status_norm and str(r.get("Status", "")).strip().lower() != status_norm:
            continue
        if fecha is not None:
            try:
                fdt = datetime.strptime(
                    str(r.get("Fecha y hora del evento", "")).strip()[:19], "%Y-%m-%d %H:%M:%S"
                ).date()
                if fdt != fecha:
                    continue
            except Exception:
                pass
        r["_fila"] = i + 2
        try:
            r["_fecha_dt"] = datetime.strptime(
                str(r.get("Fecha y hora del evento", "")).strip()[:19], "%Y-%m-%d %H:%M:%S"
            )
        except Exception:
            r["_fecha_dt"] = None
        resultado.append(r)
    resultado.sort(key=lambda r: r["_fecha_dt"] or datetime.max)
    return resultado


def reasignar_recordatorio(worksheet, fila, nuevo_usuario, nuevo_nombre_agente):
    """Reasigna un recordatorio a otro agente (supervisor)."""
    if worksheet is None or fila is None:
        return False
    try:
        worksheet.update_cell(fila, AGENDA_HEADERS.index("Usuario") + 1, nuevo_usuario.strip())
        worksheet.update_cell(fila, AGENDA_HEADERS.index("Nombre del agente") + 1, nuevo_nombre_agente.strip())
        worksheet.update_cell(fila, AGENDA_HEADERS.index("Notificado") + 1, "No")
        worksheet.update_cell(fila, AGENDA_HEADERS.index("Status") + 1, "Pendiente")
        return True
    except Exception as e:
        log_evento(f"AGENDA: error al reasignar: {e}")
        return False


def marcar_recordatorio_notificado(worksheet, fila):
    if worksheet is None or fila is None:
        return False
    try:
        worksheet.update_cell(fila, AGENDA_HEADERS.index("Notificado") + 1, "Si")
        return True
    except Exception as e:
        log_evento(f"AGENDA: error al marcar notificado: {e}")
        return False


def actualizar_status_agenda(worksheet, fila, status, enlace_evidencia=None):
    if worksheet is None or fila is None:
        return False
    try:
        col_status = AGENDA_HEADERS.index("Status") + 1
        worksheet.update_cell(fila, col_status, status)
        if enlace_evidencia is not None:
            col_enlace = AGENDA_HEADERS.index("Enlace evidencia") + 1
            worksheet.update_cell(fila, col_enlace, enlace_evidencia)
        return True
    except Exception as e:
        log_evento(f"AGENDA: error al actualizar status: {e}")
        return False


# =====================================================
# SEGUIMIENTO DE AGENDA (append-only, no modifica el recordatorio original)
# =====================================================
SEGUIMIENTO_HEADERS = ["Fila agenda", "Usuario", "Nombre del agente", "Fecha y hora", "Comentario"]


def conectar_hoja_seguimiento():
    """Pestana 'AGENDA_SEGUIMIENTO' en el mismo libro que AGENDA. Un recordatorio
    ya guardado no se edita ni se borra; en su lugar se agregan filas de
    seguimiento (comentarios de avance) que referencian su numero de fila."""
    try:
        creds = Credentials.from_service_account_file(JSON_KEY_FILE, scopes=SCOPES)
        gc = gspread.authorize(creds)
        libro = gc.open_by_key(AGENTS_SPREADSHEET_ID)
    except Exception as e:
        log_evento(f"SEGUIMIENTO: error al conectar: {e}")
        return None
    try:
        worksheet = libro.worksheet("AGENDA_SEGUIMIENTO")
    except gspread.exceptions.WorksheetNotFound:
        try:
            worksheet = libro.add_worksheet(title="AGENDA_SEGUIMIENTO", rows=1000,
                                            cols=len(SEGUIMIENTO_HEADERS) + 2)
        except Exception as e:
            log_evento(f"SEGUIMIENTO: no se pudo crear la pestana: {e}")
            return None
    except Exception as e:
        log_evento(f"SEGUIMIENTO: error al abrir la pestana: {e}")
        return None
    try:
        primera_fila = [c.strip() for c in worksheet.row_values(1)]
        if [c for c in primera_fila] != SEGUIMIENTO_HEADERS:
            worksheet.update("A1", [SEGUIMIENTO_HEADERS])
    except Exception as e:
        log_evento(f"SEGUIMIENTO: no se pudo preparar el encabezado: {e}")
    return worksheet


def agregar_seguimiento(worksheet, fila_agenda, usuario, nombre_agente, comentario):
    if worksheet is None or not (comentario or "").strip():
        return False
    try:
        ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        worksheet.append_row([str(fila_agenda), usuario or "", nombre_agente or "", ahora, comentario.strip()])
        return True
    except Exception as e:
        log_evento(f"SEGUIMIENTO: error al agregar: {e}")
        return False


def listar_seguimientos(worksheet, fila_agenda):
    if worksheet is None:
        return []
    try:
        registros = _leer_con_candado_sheets(worksheet.get_all_records)
    except Exception as e:
        log_evento(f"SEGUIMIENTO: error al listar: {e}")
        return []
    fila_norm = str(fila_agenda)
    resultado = [r for r in registros if str(r.get("Fila agenda", "")).strip() == fila_norm]
    resultado.sort(key=lambda r: str(r.get("Fecha y hora", "")))
    return resultado


# =====================================================
# ESTADO EN VIVO (mute en tiempo casi-real, para avisar al supervisor)
# =====================================================
ESTADO_EN_VIVO_HEADERS = ["Usuario", "Nombre del agente", "Campana", "En mute",
                          "Ultima actualizacion", "Ultimo latido"]
# Umbral de "conectado ahora": si el ultimo latido de un agente es mas viejo
# que esto, se asume que cerro la app (o crasheo) y se ignora su fila de
# ESTADO_EN_VIVO aunque diga "En mute=Si" - evita agentes fantasma muteados
# para siempre por una fila que quedo sin actualizar. 3x el intervalo de
# latido (ver _latido_estado_en_vivo) para tolerar jitter normal.
UMBRAL_LATIDO_SEG = 60


def conectar_hoja_estado_en_vivo():
    """Pestana 'ESTADO_EN_VIVO' en el mismo libro que AGENDA. Una fila por
    agente (upsert por Usuario, no append-only como agenda/seguimiento, ya
    que es estado efimero que se sobrescribe)."""
    try:
        creds = Credentials.from_service_account_file(JSON_KEY_FILE, scopes=SCOPES)
        gc = gspread.authorize(creds)
        libro = gc.open_by_key(AGENTS_SPREADSHEET_ID)
    except Exception as e:
        log_evento(f"ESTADO_EN_VIVO: error al conectar: {e}")
        return None
    try:
        worksheet = libro.worksheet("ESTADO_EN_VIVO")
    except gspread.exceptions.WorksheetNotFound:
        try:
            worksheet = libro.add_worksheet(title="ESTADO_EN_VIVO", rows=500,
                                            cols=len(ESTADO_EN_VIVO_HEADERS) + 2)
        except Exception as e:
            log_evento(f"ESTADO_EN_VIVO: no se pudo crear la pestana: {e}")
            return None
    except Exception as e:
        log_evento(f"ESTADO_EN_VIVO: error al abrir la pestana: {e}")
        return None
    try:
        primera_fila = [c.strip() for c in worksheet.row_values(1)]
        if primera_fila != ESTADO_EN_VIVO_HEADERS:
            worksheet.update("A1", [ESTADO_EN_VIVO_HEADERS])
    except Exception as e:
        log_evento(f"ESTADO_EN_VIVO: no se pudo preparar el encabezado: {e}")
    return worksheet


def actualizar_estado_en_vivo(worksheet, usuario, nombre_agente, campana, en_mute, solo_latido=False):
    """Upsert por Usuario: si ya existe una fila para ese usuario la
    actualiza, si no la crea. 'Ultima actualizacion' solo se toca cuando el
    estado de mute realmente cambia (marca el INICIO del mute actual, se usa
    para calcular cuanto lleva muteado en el panel del supervisor). Cuando
    solo_latido=True (llamado periodicamente por _latido_estado_en_vivo
    mientras el agente sigue conectado, sin que haya cambiado el mute) unicamente
    se refresca 'Ultimo latido', que es lo que le permite al supervisor
    distinguir un agente realmente muteado ahora de una fila fantasma que
    quedo asi porque el agente cerro la app sin volver a des-mutearse."""
    if worksheet is None:
        return False
    try:
        ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        celdas_usuario = worksheet.col_values(1)
        usuario_norm = (usuario or "").strip().lower()
        fila_existente = None
        for i, valor in enumerate(celdas_usuario):
            if i == 0:
                continue
            if str(valor).strip().lower() == usuario_norm:
                fila_existente = i + 1
                break
        if solo_latido and fila_existente:
            worksheet.update_cell(fila_existente, 6, ahora)
            return True
        valores = [usuario or "", nombre_agente or "", campana or "",
                  "Si" if en_mute else "No", ahora, ahora]
        if fila_existente:
            worksheet.update(f"A{fila_existente}:F{fila_existente}", [valores])
        else:
            worksheet.append_row(valores)
        return True
    except Exception as e:
        log_evento(f"ESTADO_EN_VIVO: error al actualizar: {e}")
        return False


def listar_estado_en_vivo(worksheet, campana=None):
    if worksheet is None:
        return []
    try:
        registros = _leer_con_candado_sheets(worksheet.get_all_records)
    except Exception as e:
        log_evento(f"ESTADO_EN_VIVO: error al listar: {e}")
        return []
    permitidas = _filtro_campanas_normalizado(campana)
    if not permitidas:
        return registros
    return [r for r in registros if str(r.get("Campana", "")).strip().lower() in permitidas]


# =====================================================
# CONFIGURACION REMOTA (aplicar configuracion en masa)
# =====================================================
CONFIG_REMOTA_HEADERS = ["Usuario", "Config JSON", "Aplicado", "Fecha"]


def conectar_hoja_config_remota():
    """Pestana 'CONFIG_REMOTA' en el mismo libro que AGENDA/ESTADO_EN_VIVO:
    canal para que un Supervisor/Ejecutivo/Master empuje configuracion a
    agentes conectados ahora mismo (upsert por Usuario). El agente la
    sondea periodicamente (ver _verificar_config_remota) y, si encuentra
    una fila pendiente para su usuario, aplica solo los campos incluidos
    en el JSON y la marca como aplicada."""
    try:
        creds = Credentials.from_service_account_file(JSON_KEY_FILE, scopes=SCOPES)
        gc = gspread.authorize(creds)
        libro = gc.open_by_key(AGENTS_SPREADSHEET_ID)
    except Exception as e:
        log_evento(f"CONFIG_REMOTA: error al conectar: {e}")
        return None
    try:
        worksheet = libro.worksheet("CONFIG_REMOTA")
    except gspread.exceptions.WorksheetNotFound:
        try:
            worksheet = libro.add_worksheet(title="CONFIG_REMOTA", rows=500,
                                            cols=len(CONFIG_REMOTA_HEADERS) + 2)
        except Exception as e:
            log_evento(f"CONFIG_REMOTA: no se pudo crear la pestana: {e}")
            return None
    except Exception as e:
        log_evento(f"CONFIG_REMOTA: error al abrir la pestana: {e}")
        return None
    try:
        primera_fila = [c.strip() for c in worksheet.row_values(1)]
        if primera_fila != CONFIG_REMOTA_HEADERS:
            worksheet.update("A1", [CONFIG_REMOTA_HEADERS])
    except Exception as e:
        log_evento(f"CONFIG_REMOTA: no se pudo preparar el encabezado: {e}")
    return worksheet


def _fila_usuario_config_remota(worksheet, usuario):
    usuario_norm = (usuario or "").strip().lower()
    celdas_usuario = worksheet.col_values(1)
    for i, valor in enumerate(celdas_usuario):
        if i == 0:
            continue
        if str(valor).strip().lower() == usuario_norm:
            return i + 1
    return None


def enviar_config_remota(worksheet, usuario, config_parcial):
    """Deja pendiente (Aplicado=No) un diccionario PARCIAL de configuracion
    (solo las claves de mdy_config.json que se quieren empujar) para que el
    agente 'usuario' lo aplique en su proximo sondeo."""
    if worksheet is None:
        return False
    try:
        ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        valores = [usuario or "", json.dumps(config_parcial), "No", ahora]
        fila_existente = _fila_usuario_config_remota(worksheet, usuario)
        if fila_existente:
            worksheet.update(f"A{fila_existente}:D{fila_existente}", [valores])
        else:
            worksheet.append_row(valores)
        return True
    except Exception as e:
        log_evento(f"CONFIG_REMOTA: error al enviar: {e}")
        return False


def obtener_config_remota_pendiente(worksheet, usuario):
    """Devuelve (fila, dict) si hay una configuracion pendiente (Aplicado=No)
    para ese usuario, o (None, None) si no hay nada o hubo un error."""
    if worksheet is None:
        return None, None
    try:
        usuario_norm = (usuario or "").strip().lower()
        registros = _leer_con_candado_sheets(worksheet.get_all_records)
    except Exception as e:
        log_evento(f"CONFIG_REMOTA: error al listar: {e}")
        return None, None
    for i, r in enumerate(registros):
        if str(r.get("Usuario", "")).strip().lower() != usuario_norm:
            continue
        if str(r.get("Aplicado", "")).strip().lower() in ("si", "sí", "yes", "true"):
            continue
        try:
            datos = json.loads(r.get("Config JSON", "") or "{}")
        except Exception:
            datos = {}
        return i + 2, datos  # fila 1 = encabezado; get_all_records es 0-based
    return None, None


def marcar_config_remota_aplicada(worksheet, fila):
    if worksheet is None or not fila:
        return
    try:
        worksheet.update_cell(fila, 3, "Si")
    except Exception as e:
        log_evento(f"CONFIG_REMOTA: error al marcar aplicada: {e}")


# =====================================================
# GRAFICOS DONUT (Canvas puro, sin dependencias)
# =====================================================
def dibujar_donut(canvas, datos, centro_x, centro_y, radio_ext, radio_int,
                  color_fondo, color_agujero, texto_central="", color_texto="#FFFFFF"):
    """
    Dibuja un grafico tipo donut en un Canvas de tkinter.
    datos = [(valor, color, etiqueta), ...]
    """
    canvas.delete("donut")
    total = sum(v for v, _, _ in datos)
    canvas.create_oval(
        centro_x - radio_ext, centro_y - radio_ext,
        centro_x + radio_ext, centro_y + radio_ext,
        fill=color_fondo, outline="", tags="donut"
    )
    if total == 0:
        canvas.create_oval(
            centro_x - radio_int, centro_y - radio_int,
            centro_x + radio_int, centro_y + radio_int,
            fill=color_agujero, outline="", tags="donut"
        )
        if texto_central:
            canvas.create_text(centro_x, centro_y, text=texto_central,
                               fill=color_texto, font=("Archivo SemiBold", 10), tags="donut")
        return
    angulo_inicio = 90
    for valor, color, _ in datos:
        if valor <= 0:
            continue
        angulo_extent = (valor / total) * 360
        if angulo_extent >= 359.99:
            canvas.create_oval(
                centro_x - radio_ext, centro_y - radio_ext,
                centro_x + radio_ext, centro_y + radio_ext,
                fill=color, outline="", tags="donut"
            )
        else:
            canvas.create_arc(
                centro_x - radio_ext, centro_y - radio_ext,
                centro_x + radio_ext, centro_y + radio_ext,
                start=angulo_inicio, extent=angulo_extent,
                fill=color, outline="", style="pieslice", tags="donut"
            )
        angulo_inicio += angulo_extent
    canvas.create_oval(
        centro_x - radio_int, centro_y - radio_int,
        centro_x + radio_int, centro_y + radio_int,
        fill=color_agujero, outline="", tags="donut"
    )
    if texto_central:
        canvas.create_text(centro_x, centro_y - 6, text=texto_central,
                           fill=color_texto, font=("Archivo ExtraBold", 11), tags="donut")


def crear_widget_donut(parent, titulo, ancho=260, alto=220):
    """Crea un contenedor con titulo + canvas donut + leyenda."""
    cont = tk.Frame(parent, bg=COLORS["card_dark"])
    tk.Label(cont, text=titulo, bg=COLORS["card_dark"], fg=COLORS["text_muted"],
             font=FONT_BADGE).pack(anchor="w", padx=8, pady=(6, 2))
    canvas = tk.Canvas(cont, width=ancho, height=alto,
                       bg=COLORS["card_dark"], highlightthickness=0, bd=0)
    canvas.pack()
    leyenda = tk.Frame(cont, bg=COLORS["card_dark"])
    leyenda.pack(fill="x", padx=8, pady=(0, 6))

    def actualizar(datos, texto_central=""):
        """datos = [(valor, color, etiqueta), ...]"""
        w = canvas.winfo_width() or ancho
        h = canvas.winfo_height() or alto
        cx, cy = w // 2, h // 2
        radio_ext = min(w, h) // 2 - 4
        radio_int = int(radio_ext * 0.58)
        dibujar_donut(canvas, datos, cx, cy, radio_ext, radio_int,
                      COLORS["card_dark"], COLORS["card_dark"],
                      texto_central, COLORS["text"])
        for w_child in leyenda.winfo_children():
            w_child.destroy()
        total = sum(v for v, _, _ in datos) or 1
        for valor, color, etiqueta in datos:
            fila = tk.Frame(leyenda, bg=COLORS["card_dark"])
            fila.pack(fill="x", pady=1)
            marcador = tk.Frame(fila, bg=color, width=8, height=8)
            marcador.pack(side="left", pady=2)
            marcador.pack_propagate(False)
            tk.Label(fila, text=f" {etiqueta}", bg=COLORS["card_dark"],
                     fg=COLORS["text_dim"], font=FONT_SMALL).pack(side="left")
            pct = (valor / total) * 100 if total else 0
            tk.Label(fila, text=f"{int(valor)} ({pct:.0f}%)",
                     bg=COLORS["card_dark"], fg=COLORS["text"],
                     font=("Archivo SemiBold", 8)).pack(side="right")

    return cont, canvas, leyenda, actualizar


def clasificar_semaforo(fecha_evento_dt, status, cfg):
    """Devuelve (color_hex, etiqueta) segun el semaforo de pendientes."""
    if status and str(status).strip().lower().startswith("atenci"):
        return COLORS["semaforo_gris"], "Atendido"
    if fecha_evento_dt is None:
        return COLORS["semaforo_amarillo"], "Sin fecha"
    ahora = datetime.now()
    diff_min = (fecha_evento_dt - ahora).total_seconds() / 60.0
    verde_min = cfg.get("semaforo_verde_min", 30)
    amarillo_min = cfg.get("semaforo_amarillo_min", 0)
    if diff_min > verde_min:
        return COLORS["semaforo_verde"], f"Faltan {int(diff_min)} min"
    elif diff_min > amarillo_min:
        return COLORS["semaforo_amarillo"], f"Faltan {int(diff_min)} min"
    else:
        return COLORS["semaforo_rojo"], f"Vencido {-int(diff_min)} min"


# =====================================================
# APLICACION PRINCIPAL
# =====================================================
class MDYCallReminderApp:
    def __init__(self):
        self.cfg = cargar_config()
        self.worksheet = None
        self.worksheet_agentes = None
        self.worksheet_campanas = None
        self.worksheet_bitacora = None
        self.worksheet_agenda = None
        self.worksheet_seguimiento = None
        self.worksheet_estado_en_vivo = None
        self.worksheet_config_remota = None
        self.cliente_supabase = None
        self._cache_agenda_todos = {}  # por campana: {clave: {"datos":..., "ts":...}}
        self._conectando_sheets = True
        self.usuario = ""
        self.nombre_agente = ""
        self.campana = ""
        self.campana_seleccionada = None
        self.campanas_asignadas = []
        self._fila_agente_actual = None
        self.rol_actual = ROL_AGENTE
        self.popup_activo = None
        self.alerta_primaria_disparada = False
        self.siguiente_umbral_critico = None
        self.root = tk.Tk()
        self.root.report_callback_exception = self._log_excepcion_callback_tk
        self.root.title("MDY CALL REMINDER")
        # 540 -> ALTURA_LOGIN: el contenido real del login (logo, tarjeta de
        # campos, enlaces y version) pide ~541px en este entorno, practicamente
        # SIN margen contra el 540 declarado - una diferencia minima de
        # metricas de fuente/DPI en Windows alcanza para que se vea apiñado
        # abajo (el reporte original), y como esta ventana no es
        # redimensionable, el usuario no puede arreglarlo a mano.
        self.root.geometry(f"480x{ALTURA_LOGIN + ALTURA_BARRA_TITULO_PROPIA}")
        self.root.resizable(False, False)
        self.root.configure(bg=COLORS["bg"])
        self._configurar_icono_ventana()
        aplicar_estilo_ttk(self.root)
        self.pantalla_completa = False
        # Tamano "ideal" de la vista de agente, pero sin exceder nunca el
        # area util de la pantalla del usuario (portatiles con pantallas
        # chicas) - antes era un tamano fijo ("1200x680") que en varias
        # PCs quedaba mas chico que el contenido real de esa pantalla,
        # obligando a agrandar la ventana a mano para verlo completo.
        _ancho_ideal_mediana, _alto_ideal_mediana = 1220, 760
        _ancho_mediana = min(_ancho_ideal_mediana, max(1140, self.root.winfo_screenwidth() - 60))
        _alto_mediana = min(_alto_ideal_mediana, max(660, self.root.winfo_screenheight() - 90))
        self.geometria_mediana = f"{_ancho_mediana}x{_alto_mediana}"
        self.root.protocol("WM_DELETE_WINDOW", self.solicitar_cierre)
        self.monitor = None
        self._construir_pantalla_carga()
        self._iniciar_conexion_sheets_en_segundo_plano()
        self.tray_icon = None
        if TRAY_AVAILABLE and IS_WINDOWS:
            self._iniciar_bandeja()

    def _log_excepcion_callback_tk(self, tipo, valor, tb):
        """Reemplaza el manejador por defecto de Tkinter para excepciones
        dentro de un callback (click de boton, un after(), un bind, etc.):
        por defecto Tkinter solo las imprime a stderr, invisible en un
        .exe --windowed sin consola - literalmente se pierden. Esto cubre
        cualquier excepcion de callback en TODA la app (no solo las
        pantallas envueltas en _reconstruir_pantalla_segura), dejandola en
        mdy_sheets_log.txt para poder diagnosticar despues."""
        try:
            import traceback
            log_evento("EXCEPCION EN CALLBACK DE TK:\n"
                      + "".join(traceback.format_exception(tipo, valor, tb)))
        except Exception:
            pass

    def _configurar_icono_ventana(self):
        """Icono de la ventana/barra de tareas (isotipo de marca). iconphoto
        funciona en Windows/Linux/Mac; iconbitmap (.ico) se suma solo en
        Windows porque ahi es lo que realmente controla el icono del titulo y
        del Alt+Tab. Si algun asset falta, no rompe el arranque de la app."""
        try:
            ruta_png = os.path.join(BASE_DIR, "assets", "tray-icon-256-transparent.png")
            if os.path.exists(ruta_png):
                self._icono_ventana_img = tk.PhotoImage(file=ruta_png)
                self.root.iconphoto(True, self._icono_ventana_img)
        except Exception:
            pass
        if IS_WINDOWS:
            try:
                ruta_ico = os.path.join(BASE_DIR, "assets", "icon.ico")
                if os.path.exists(ruta_ico):
                    self.root.iconbitmap(ruta_ico)
            except Exception:
                pass

    # -------------------------------------------------
    # PANTALLA DE CARGA (arranque / conexiones en curso)
    # -------------------------------------------------
    def _reconstruir_pantalla_segura(self, nombre_pantalla, funcion_impl):
        """Envoltura comun para las pantallas principales que reconstruyen
        toda la ventana desde cero (destruyen todos los hijos de self.root
        y arman una pantalla nueva encima). Si algo dentro de funcion_impl
        lanza una excepcion no prevista, en vez de dejar la ventana vacia
        sin ninguna pista (un .exe --windowed no tiene consola donde ver el
        traceback) se muestra el error en pantalla con un boton para
        reintentar - mismo patron que ya tenia solo _construir_pantalla_monitoreo,
        generalizado para reusarlo tambien en login y en la pantalla de
        supervision.

        Ademas fuerza un repintado (update_idletasks) despues de armar la
        pantalla: en Windows, destruir y reconstruir de golpe un arbol
        grande de widgets desde un callback (ej. el after(0, ...) que dispara
        la conexion a Sheets en segundo plano, o un boton de cerrar sesion)
        a veces no repinta la ventana hasta que el usuario la toca
        (mover/redimensionar) - se ve "en blanco" aunque los widgets ya
        esten armados. Forzar el repintado aca corrige eso sin tener que
        acordarse de hacerlo en cada pantalla.

        CAUSA RAIZ real del TclError "invalid command name" (confirmada
        leyendo el codigo fuente de CustomTkinter, ctk_base_class.py):
        cuando se crea un widget CTk (CTkFrame, CTkLabel, etc.) usando
        self.root (un tk.Tk/Toplevel plano) como master directo,
        CustomTkinter le PARCHA a self.root los metodos .configure/.config
        con un wrapper propio (para poder propagarle al widget CTk los
        cambios de "bg"), y JAMAS los restaura. Cada widget CTk nuevo que
        se cree sobre self.root encadena su propio wrapper sobre el
        anterior. El problema: la PRIMERA linea de cada pantalla que se
        reconstruye llama a self.root.configure(bg=...) para pintar el
        fondo - eso dispara toda la cadena de wrappers viejos, que
        intentan tocar widgets CTk de la pantalla ANTERIOR que ya se
        destruyeron, y ahi truena con "invalid command name". Se soluciona
        restaurando .configure/.config a los metodos originales de Tk
        antes de reconstruir, para que la cadena vieja no se dispare mas."""
        # Cualquier animacion basada en self.root.after() de la pantalla
        # ANTERIOR (ej. el isotipo animado del login) hay que pararla aca,
        # antes de destruir sus widgets - si no, el siguiente tick
        # programado intentaria reconfigurar una imagen sobre un widget ya
        # destruido.
        if getattr(self, "_login_logo_activo", False):
            self._detener_animacion_login_logo()
        for _attr in ("configure", "config"):
            if _attr in self.root.__dict__:
                try:
                    del self.root.__dict__[_attr]
                except Exception:
                    pass
        try:
            funcion_impl()
            self.root.update_idletasks()
            # Segundo intento mas agresivo: en algunas maquinas Windows
            # update_idletasks() no alcanza para forzar el repintado
            # despues de destruir/reconstruir de golpe un arbol grande de
            # widgets (sospecha: interaccion con el rastreador de escalado
            # de CustomTkinter, que corre en su propio after() y puede
            # quedar pisando un frame a medio pintar). Ocultar y volver a
            # mostrar la ventana obliga a Windows a repintarla entera.
            try:
                self.root.withdraw()
                self.root.deiconify()
                self.root.update_idletasks()
            except Exception:
                pass
        except Exception as e:
            import traceback
            tb_texto = traceback.format_exc()
            traceback.print_exc()
            try:
                log_evento(f"ERROR construyendo {nombre_pantalla}:\n" + tb_texto)
            except Exception:
                pass
            for w in self.root.winfo_children():
                w.destroy()
            self.root.configure(bg=COLORS["bg"])
            self.root.resizable(True, True)
            self.root.minsize(1, 1)
            self.root.geometry("560x420")
            linea_origen = ""
            for l in reversed(tb_texto.strip().splitlines()):
                if l.strip().startswith("File") and "mdy_call_reminder" in l:
                    linea_origen = l.strip()
                    break
            tk.Label(self.root, text=f"No se pudo construir {nombre_pantalla}.\n\n"
                     + type(e).__name__ + ": " + str(e)[:150] + "\n\n" + linea_origen
                     + "\n\nRevisa mdy_sheets_log.txt para el detalle completo.",
                     bg=COLORS["bg"], fg=COLORS["danger"], font=FONT_LABEL,
                     justify="center", wraplength=480).pack(expand=True, pady=40, padx=20)
            boton_moderno(self.root, "Reintentar",
                         lambda: self._reconstruir_pantalla_segura(nombre_pantalla, funcion_impl),
                         primario=True, ancho=18, icono="refresh").pack(pady=10)

    def _construir_pantalla_carga(self):
        for w in self.root.winfo_children():
            w.destroy()
        self.root.configure(bg=COLORS["jade_dark"])
        _construir_barra_titulo_propia(self.root, "MDY Call Reminder", bg=COLORS["jade_dark"],
                                       on_cerrar=self.solicitar_cierre)
        self._carga_activa = True
        self._carga_t0 = time.time()

        cont = tk.Frame(self.root, bg=COLORS["jade_dark"])
        cont.pack(fill="both", expand=True)
        tk.Frame(cont, bg=COLORS["jade_dark"]).pack(expand=True)

        self.lbl_isotipo_carga = ctk.CTkLabel(cont, text="", fg_color="transparent",
                                              bg_color=COLORS["jade_dark"])
        self.lbl_isotipo_carga.pack(pady=(0, 26))

        tk.Label(cont, text="MDY Call Reminder", bg=COLORS["jade_dark"], fg="#FFFFFF",
                 font=("Archivo ExtraBold", 16)).pack()

        fila_subtitulo = tk.Frame(cont, bg=COLORS["jade_dark"])
        fila_subtitulo.pack(pady=(6, 0))
        tk.Label(fila_subtitulo, text="Iniciando conexiones", bg=COLORS["jade_dark"],
                 fg="#C7E4D3", font=("Archivo", 10)).pack(side="left")
        self._lbls_puntos_carga = []
        for _ in range(3):
            lbl = tk.Label(fila_subtitulo, text=".", bg=COLORS["jade_dark"], fg="#C7E4D3",
                           font=("Archivo SemiBold", 10))
            lbl.pack(side="left")
            self._lbls_puntos_carga.append(lbl)

        self._canvas_barra_carga = tk.Canvas(cont, width=220, height=6, bg=COLORS["jade_dark"],
                                             highlightthickness=0)
        self._canvas_barra_carga.pack(pady=(22, 10))

        tk.Label(cont, text="Conectando con Google Sheets y micrófono...", bg=COLORS["jade_dark"],
                 fg="#8FBFA4", font=("Archivo", 8)).pack()
        tk.Frame(cont, bg=COLORS["jade_dark"]).pack(expand=True)

        self._tick_animacion_carga()

    def _fase_eq(self, t, delay, periodo=1.3):
        """Altura relativa (0.45..1.0) de una barra del ecualizador en el
        instante t, replicando el keyframe CSS 'eqPulse' del mockup (sube y
        baja con easing suave tipo coseno, con un desfase 'delay' por barra)."""
        fase = ((t - delay) % periodo) / periodo
        return 0.45 + 0.55 * (0.5 - 0.5 * math.cos(2 * math.pi * fase))

    def _fase_dot(self, t, delay, periodo=1.2):
        """Opacidad relativa (0.25..1.0) de uno de los puntos animados de
        'Iniciando conexiones...', replicando el keyframe CSS 'dotFade'."""
        fase = ((t - delay) % periodo) / periodo
        return 0.25 + 0.75 * (0.5 - 0.5 * math.cos(2 * math.pi * fase))

    def _tick_animacion_carga(self):
        if not getattr(self, "_carga_activa", False):
            return
        try:
            t = time.time() - self._carga_t0
            fases = [self._fase_eq(t, d) for d in (0.3, 0.1, 0.0, 0.2, 0.4)]
            img = _pil_isotipo_carga(fases)
            imagen_ctk = ctk.CTkImage(light_image=img, dark_image=img, size=(120, 120))
            self.lbl_isotipo_carga.configure(image=imagen_ctk)
            self.lbl_isotipo_carga.image = imagen_ctk

            for i, lbl in enumerate(self._lbls_puntos_carga):
                factor = self._fase_dot(t, i * 0.2)
                lbl.configure(fg=_mezclar_color(COLORS["jade_dark"], "#C7E4D3", factor))

            ancho_track, alto_track = 220, 6
            cvs = self._canvas_barra_carga
            cvs.delete("all")
            _dibujar_rect_redondeado(cvs, 0, 1, ancho_track, alto_track - 1, 2,
                                     fill=_mezclar_color(COLORS["jade_dark"], "#FFFFFF", 0.12), outline="")
            ancho_slider = 0.35 * ancho_track
            x1 = (-0.6 + ((t % 1.4) / 1.4) * 2.2) * ancho_track
            _dibujar_rect_redondeado(cvs, x1, 1, x1 + ancho_slider, alto_track - 1, 2,
                                     fill=COLORS["jade_light"], outline="")
        except tk.TclError:
            # La ventana o sus widgets ya no existen (p.ej. la app se cerro
            # mientras esta pantalla estaba activa); simplemente no reprogramar.
            return
        self._despues_animacion_carga = self.root.after(40, self._tick_animacion_carga)

    def _detener_animacion_carga(self):
        self._carga_activa = False
        id_after = getattr(self, "_despues_animacion_carga", None)
        if id_after is not None:
            try:
                self.root.after_cancel(id_after)
            except Exception:
                pass
            self._despues_animacion_carga = None

    def _tick_animacion_login_logo(self):
        """Anima el isotipo chico del login (mismo ecualizador de 5 barras
        que la pantalla de carga, reusando _pil_isotipo_carga/_fase_eq) -
        sube y baja con el mismo easing tipo coseno, a un tick mas lento
        (cada 120ms) porque aca es solo un detalle decorativo, no el foco
        de atencion de la pantalla."""
        if not getattr(self, "_login_logo_activo", False):
            return
        try:
            t = time.time() - self._login_logo_t0
            fases = [self._fase_eq(t, d) for d in (0.3, 0.1, 0.0, 0.2, 0.4)]
            img = _pil_isotipo_carga(fases, tam=54)
            imagen_ctk = ctk.CTkImage(light_image=img, dark_image=img, size=(54, 54))
            self.lbl_isotipo_login.configure(image=imagen_ctk)
            self.lbl_isotipo_login.image = imagen_ctk
        except tk.TclError:
            # La pantalla de login ya no esta (se paso a otra) - no
            # reprogramar el siguiente tick.
            return
        self._despues_animacion_login_logo = self.root.after(120, self._tick_animacion_login_logo)

    def _detener_animacion_login_logo(self):
        self._login_logo_activo = False
        id_after = getattr(self, "_despues_animacion_login_logo", None)
        if id_after is not None:
            try:
                self.root.after_cancel(id_after)
            except Exception:
                pass
            self._despues_animacion_login_logo = None

    def _iniciar_conexion_sheets_en_segundo_plano(self):
        self._conectando_sheets = True
        if hasattr(self, "lbl_estado_conexion") and self.lbl_estado_conexion.winfo_exists():
            self.lbl_estado_conexion.config(text="Conectando con Google Sheets...", fg=COLORS["text_muted"])
        if hasattr(self, "enlace_reintentar_conexion") and self.enlace_reintentar_conexion.winfo_exists():
            self.enlace_reintentar_conexion.pack_forget()

        def trabajo():
            t0 = time.time()
            resultados = {}
            def conectar_y_guardar(nombre, funcion):
                resultados[nombre] = funcion()
            hilos = [
                threading.Thread(target=conectar_y_guardar, args=("ws", conectar_sheets)),
                threading.Thread(target=conectar_y_guardar, args=("ws_agentes", conectar_hoja_agentes)),
                threading.Thread(target=conectar_y_guardar, args=("ws_bitacora", conectar_hoja_bitacora)),
                threading.Thread(target=conectar_y_guardar, args=("ws_agenda", conectar_hoja_agenda)),
            ]
            for h in hilos: h.start()
            for h in hilos: h.join()
            ws = resultados.get("ws")
            ws_agentes = resultados.get("ws_agentes")
            ws_bitacora = resultados.get("ws_bitacora")
            ws_agenda = resultados.get("ws_agenda")
            log_evento(f"Conexion a las 4 hojas completada en {time.time() - t0:.1f}s")
            def aplicar_resultado():
                self.worksheet = ws
                self.worksheet_agentes = ws_agentes
                self.worksheet_bitacora = ws_bitacora
                self.worksheet_agenda = ws_agenda
                self._conectando_sheets = False
                if getattr(self, "_carga_activa", False):
                    self._detener_animacion_carga()
                    self._construir_pantalla_login()
                fallidas = []
                if ws_agentes is None: fallidas.append("agentes")
                if ws is None: fallidas.append("eventos")
                if ws_bitacora is None: fallidas.append("bitacora")
                if ws_agenda is None: fallidas.append("agenda")
                if hasattr(self, "lbl_estado_conexion") and self.lbl_estado_conexion.winfo_exists():
                    if fallidas:
                        self.lbl_estado_conexion.config(
                            text=f"Falló la conexión con: {', '.join(fallidas)}.",
                            fg=COLORS["warning"])
                    else:
                        self.lbl_estado_conexion.config(text="Conectado", fg=COLORS["accent"])
                if hasattr(self, "enlace_reintentar_conexion") and self.enlace_reintentar_conexion.winfo_exists():
                    if fallidas:
                        self.enlace_reintentar_conexion.pack(pady=(2, 0))
                    else:
                        self.enlace_reintentar_conexion.pack_forget()
            self.root.after(0, aplicar_resultado)
        threading.Thread(target=trabajo, daemon=True).start()

    def _reintentar_conexion_sheets(self):
        self._iniciar_conexion_sheets_en_segundo_plano()

    # -------------------------------------------------
    # LOGIN
    # -------------------------------------------------
    def _construir_pantalla_login(self):
        self._reconstruir_pantalla_segura("el login", self._construir_pantalla_login_impl)

    def _construir_pantalla_login_impl(self):
        for w in self.root.winfo_children():
            w.destroy()
        # La pantalla de carga previa deja root en jade_dark - hay que
        # revertirlo aca, si no el login queda con ese fondo por detras de
        # todo lo que no cubre un widget propio.
        self.root.configure(bg=COLORS["bg"])
        _construir_barra_titulo_propia(self.root, "MDY Call Reminder", bg=COLORS["bg"],
                                       on_cerrar=self.solicitar_cierre)

        # Todo el login (logo, subtitulo, tarjeta de campos, enlaces y
        # build) vive dentro de UN solo contenedor con borde sutil, en vez
        # de elementos sueltos directo sobre la ventana - se lee como un
        # unico panel en vez de piezas flotando cada una por su cuenta.
        marco_ext, marco = tarjeta_redondeada(self.root, COLORS["bg"], COLORS["bg"], radio=16)
        marco_ext.pack(padx=18, pady=(12, 10), fill="both", expand=True)

        # Logo chico animado (mismo ecualizador de 5 barras de la pantalla
        # de carga, junto al wordmark "MDY / CALL REMINDER") en vez del
        # logotipo horizontal estatico de antes.
        self._login_logo_activo = True
        self._login_logo_t0 = time.time()
        fila_logo = tk.Frame(marco, bg=COLORS["bg"])
        fila_logo.pack(pady=(24, 4))
        self.lbl_isotipo_login = ctk.CTkLabel(fila_logo, text="", fg_color="transparent",
                                              bg_color=COLORS["bg"])
        self.lbl_isotipo_login.pack(side="left", padx=(0, 12))
        columna_wordmark = tk.Frame(fila_logo, bg=COLORS["bg"])
        columna_wordmark.pack(side="left")
        tk.Label(columna_wordmark, text="MDY", bg=COLORS["bg"], fg=COLORS["text"],
                 font=("Archivo ExtraBold", 22)).pack(anchor="w")
        tk.Label(columna_wordmark, text="CALL REMINDER", bg=COLORS["bg"], fg=COLORS["accent"],
                 font=("Archivo SemiBold", 10)).pack(anchor="w")
        self._tick_animacion_login_logo()

        tk.Label(marco, text="Controla tus tiempos de espera en cada llamada",
                 bg=COLORS["bg"], fg=COLORS["text_muted"], font=("Archivo", 9),
                 justify="center").pack(pady=(6, 20))

        card_ext, card = tarjeta_redondeada(marco, COLORS["bg"], COLORS["card"], radio=14)
        card_ext.pack(padx=36, fill="x")
        interior = tk.Frame(card, bg=COLORS["card"], padx=24, pady=20)
        interior.pack(fill="both", expand=True)

        def etiqueta_campo(etiqueta):
            tk.Label(interior, text=etiqueta, bg=COLORS["card"], fg=COLORS["text_dim"],
                     font=FONT_LABEL_BOLD, anchor="w").pack(fill="x", pady=(6, 3))

        etiqueta_campo("Usuario")
        # Los campos van rellenos (fondo #EDF3EE) y sin borde - el look
        # pedido para el login especificamente (el resto de la app sigue
        # con el borde sutil de siempre).
        self.entry_usuario = campo_entry_moderno(interior, ancho=32, sin_borde=True)
        self.entry_usuario.pack(fill="x", ipady=6)

        etiqueta_campo("Contraseña")
        fila_password = tk.Frame(interior, bg=COLORS["card"])
        fila_password.pack(fill="x")
        self.entry_password = campo_entry_moderno(fila_password, ancho=32, sin_borde=True)
        self.entry_password.configure(show="*")
        self.entry_password.pack(fill="x", ipady=6)
        self._password_login_visible = False
        def _alternar_ver_password():
            self._password_login_visible = not self._password_login_visible
            self.entry_password.configure(show="" if self._password_login_visible else "*")
            _img_ojo = ctk_icono("eye-off" if self._password_login_visible else "eye",
                                 COLORS["text_muted"], 15)
            btn_ver_password.configure(image=_img_ojo)
            btn_ver_password.image = _img_ojo
        # CTkLabel no deja pegar un bind propio de Tk directamente sobre si
        # misma (su .bind() se resuelve distinto por dentro) - el patron
        # que ya funciona en el resto de la app (ver _boton_barra) es
        # envolverla en un tk.Frame con cursor="hand2" y atar el click ahi
        # y en la propia CTkLabel.
        contenedor_ojo = tk.Frame(fila_password, bg=COLORS["bg_alt"], cursor="hand2")
        contenedor_ojo.place(relx=1.0, rely=0.5, x=-8, anchor="e")
        _img_ojo_inicial = ctk_icono("eye", COLORS["text_muted"], 15)
        btn_ver_password = ctk.CTkLabel(contenedor_ojo, text="", image=_img_ojo_inicial,
                                        fg_color="transparent", bg_color=COLORS["bg_alt"], cursor="hand2")
        btn_ver_password.image = _img_ojo_inicial
        btn_ver_password.pack(padx=2, pady=2)
        for _w in (contenedor_ojo, btn_ver_password):
            _w.bind("<Button-1>", lambda _e: _alternar_ver_password())

        boton_moderno(interior, "Iniciar sesión", self.iniciar_sesion, primario=True,
                     ancho=30, icono="check").pack(pady=(18, 2), fill="x")
        # Enter en cualquiera de los 2 campos dispara el login, sin
        # necesidad de ir a clickear el boton a mano.
        self.entry_usuario.bind("<Return>", lambda _e: self.iniciar_sesion())
        self.entry_password.bind("<Return>", lambda _e: self.iniciar_sesion())

        self.lbl_estado_conexion = tk.Label(
            marco,
            text=("Conectando con Google Sheets..." if getattr(self, "_conectando_sheets", True) else "Conectado"),
            bg=COLORS["bg"], fg=COLORS["text_muted"], font=("Archivo", 8)
        )
        self.lbl_estado_conexion.pack(pady=(12, 0))
        self.enlace_reintentar_conexion = enlace_texto(marco, "Reintentar conexión", self._reintentar_conexion_sheets)
        if not getattr(self, "_conectando_sheets", True):
            self.enlace_reintentar_conexion.pack(pady=(2, 0))
        enlace_texto(marco, "Acceso administrador", self.abrir_login_admin).pack(pady=(10, 4))
        # Version/build visible a proposito (chiquito, esquina) para poder
        # confirmar sin ambiguedad si un .exe instalado trae o no un fix
        # puntual, en vez de adivinar por fecha de compilacion.
        tk.Label(marco, text=APP_BUILD, bg=COLORS["bg"], fg=COLORS["text_muted"],
                 font=("Archivo", 7)).pack(pady=(0, 12))

    def iniciar_sesion(self):
        usuario = self.entry_usuario.get().strip()
        password = self.entry_password.get()
        if not usuario or not password:
            messagebox.showwarning("Validación", "Ingrese usuario y contraseña.")
            return
        if getattr(self, "_conectando_sheets", False):
            messagebox.showinfo("Un momento", "Todavía se está estableciendo la conexión con Google Sheets.")
            return
        if self.worksheet_agentes is None:
            messagebox.showerror("Sin conexión", "No se pudo conectar con la hoja de agentes.")
            return
        fila, registro = buscar_agente(self.worksheet_agentes, usuario)
        if registro is None or hash_password(password) != str(registro.get("Contrasena", "")):
            messagebox.showerror("Acceso denegado", "Usuario o contraseña incorrectos.")
            return
        self.usuario = registro.get("Usuario", usuario)
        self.nombre_agente = registro.get("Nombre del Agente", "")
        self.campana = registro.get("Campana", "")
        self.campanas_asignadas = campanas_asignadas_de_registro(registro)
        self._fila_agente_actual = fila
        self.rol_actual = rol_de_registro(registro)
        if clave_pendiente_de_cambio(registro):
            nueva_clave = self._solicitar_cambio_clave_obligatorio()
            if not nueva_clave:
                return
            actualizar_agente(self.worksheet_agentes, fila, password_plano=nueva_clave, debe_cambiar="No")
            self._escribir_agente_supabase_actualizar(self.usuario, password_plano=nueva_clave, debe_cambiar=False)
            messagebox.showinfo("Contraseña actualizada", "Tu nueva contraseña fue guardada correctamente.")
        if self.rol_actual in (ROL_SUPERVISOR, ROL_EJECUTIVO, ROL_MASTER):
            self._construir_pantalla_supervisor()
            return
        self._registrar_evento("INICIO_SESION", 0)
        self._construir_pantalla_monitoreo()
        self._iniciar_monitoreo()
        self._iniciar_ciclo_agenda()

    def _solicitar_cambio_clave_obligatorio(self):
        resultado = {"clave": None}
        ventana = tk.Toplevel(self.root)
        ventana.title("Cambio de contraseña obligatorio")
        ventana.configure(bg=COLORS["bg"])
        configurar_ventana(ventana, 380, 360, centrar_en=self.root)
        ventana.grab_set()
        ventana.transient(self.root)
        encabezado_ventana(ventana, "lock", "Cambio de contraseña obligatorio",
                          "Es tu primer inicio de sesion. Define una nueva contrasena\npersonal para continuar.")
        card = tk.Frame(ventana, bg=COLORS["card"], padx=20, pady=18)
        card.pack(fill="x", padx=24)
        tk.Label(card, text="Nueva contraseña", bg=COLORS["card"], fg=COLORS["text_dim"],
                 font=FONT_LABEL_BOLD, anchor="w").pack(fill="x")
        e_nueva = campo_entry_moderno(card, ancho=26)
        e_nueva.configure(show="*")
        e_nueva.pack(fill="x", ipady=5, pady=(3, 10))
        tk.Label(card, text="Confirmar contraseña", bg=COLORS["card"], fg=COLORS["text_dim"],
                 font=FONT_LABEL_BOLD, anchor="w").pack(fill="x")
        e_confirmar = campo_entry_moderno(card, ancho=26)
        e_confirmar.configure(show="*")
        e_confirmar.pack(fill="x", ipady=5, pady=(3, 4))
        def confirmar():
            nueva = e_nueva.get().strip()
            confirmar_val = e_confirmar.get().strip()
            if len(nueva) < 4:
                messagebox.showwarning("Validación", "La contraseña debe tener al menos 4 caracteres.", parent=ventana)
                return
            if nueva != confirmar_val:
                messagebox.showwarning("Validación", "Las contraseñas no coinciden.", parent=ventana)
                return
            resultado["clave"] = nueva
            ventana.destroy()
        def cancelar_login():
            if messagebox.askyesno("Cancelar inicio de sesión",
                                   "Debes cambiar tu contraseña para continuar. Cancelar?", parent=ventana):
                resultado["clave"] = None
                ventana.destroy()
        boton_moderno(ventana, "GUARDAR Y CONTINUAR", confirmar, primario=True, ancho=28).pack(pady=(16, 6))
        enlace_texto(ventana, "Cancelar inicio de sesión", cancelar_login).pack()
        ventana.protocol("WM_DELETE_WINDOW", cancelar_login)
        _finalizar_tamano_ventana(ventana, centrar_en=self.root)
        self.root.wait_window(ventana)
        return resultado["clave"]

    # -------------------------------------------------
    # MONITOREO (dashboard principal)
    # -------------------------------------------------
    def _construir_pantalla_monitoreo(self):
        self._reconstruir_pantalla_segura("la pantalla principal", self._construir_pantalla_monitoreo_impl)

    def _construir_pantalla_monitoreo_impl(self):
        for w in self.root.winfo_children():
            w.destroy()
        self.root.resizable(True, True)
        self.root.minsize(1140, 660)

        contenedor = tk.Frame(self.root, bg=COLORS["bg"])
        contenedor.pack(fill="both", expand=True)

        # ---------- RAIL LATERAL DE NAVEGACION ----------
        # Sidebar tal cual el mockup: 56px, fondo #16301F (=COLORS["text"],
        # ya en la paleta), sin ninguna insignia/logo propia arriba (el
        # mockup arranca directo con los iconos de navegacion) y los
        # iconos en su color "apagado" (se aproxima con text_muted, el
        # tono mas cercano ya en la paleta a el #7FA88F del mockup) salvo
        # al pasar el mouse, donde se aclaran a blanco.
        rail = tk.Frame(contenedor, bg=COLORS["text"], width=56)
        rail.pack(side="left", fill="y")
        rail.pack_propagate(False)
        tk.Frame(rail, bg=COLORS["text"], height=14).pack()

        def _btn_rail(icono, cmd):
            b = ctk.CTkButton(rail, text="", command=cmd, width=34, height=34, corner_radius=9,
                              fg_color="transparent",
                              hover_color=_mezclar_color(COLORS["text"], "#FFFFFF", 0.08),
                              image=ctk_icono(icono, COLORS["text_muted"], 17),
                              bg_color=COLORS["text"])
            b.pack(pady=3)
            return b
        _btn_rail("phone", lambda: None)
        _btn_rail("chart", self.abrir_mi_bitacora)
        _btn_rail("calendar", self._refrescar_agenda_desde_sheet)
        _btn_rail("clock", self.abrir_registro_esperas)
        # Acceso directo del agente a SU parte de la configuracion (solo
        # sensibilidad de voz), sin pedir credenciales de administrador -
        # a diferencia del icono "settings" de mas abajo, que sigue
        # siendo el acceso administrativo completo vía login Ejecutivo.
        _btn_rail("mic", lambda: self._abrir_panel_configuracion(solo_categoria="voz"))
        tk.Frame(rail, bg=COLORS["text"]).pack(fill="both", expand=True)
        _btn_rail("expandir", self._alternar_pantalla_completa)
        _btn_rail("settings", self.abrir_login_admin)
        _btn_rail("minimize", self.minimizar_app)

        main = tk.Frame(contenedor, bg=COLORS["bg"])
        main.pack(side="left", fill="both", expand=True)

        # ---------- HEADER ----------
        header = tk.Frame(main, bg=COLORS["bg_header"], height=54)
        header.pack(fill="x")
        header.pack_propagate(False)
        # Controles de ventana (minimizar/cerrar) integrados a este mismo
        # header en vez de una barra de titulo generica aparte - se
        # empacan PRIMERO (side="right") para quedar en el borde real, con
        # el avatar/nombre del agente (lado_der, mas abajo) a su izquierda.
        _agregar_controles_ventana(header, self.root, COLORS["bg_header"], on_cerrar=self.solicitar_cierre,
                                   permitir_maximizar=True)
        _logo_header_ctk = ctk.CTkImage(light_image=_isotipo_marca_pil(28), dark_image=_isotipo_marca_pil(28),
                                        size=(28, 28))
        lbl_logo_header = ctk.CTkLabel(header, image=_logo_header_ctk, text="", fg_color="transparent",
                                       bg_color=COLORS["bg_header"])
        lbl_logo_header.image = _logo_header_ctk
        lbl_logo_header.pack(side="left", padx=(16, 8), pady=10)
        tk.Label(header, text="MDY Call Reminder", bg=COLORS["bg_header"], fg=COLORS["text"],
                 font=("Archivo ExtraBold", 13)).pack(side="left", padx=(0, 12), pady=10)
        self.pill_estado_header = insignia_pill(
            header, "Escuchando", COLORS["bg_header"], COLORS["accent_dark"],
            COLORS["accent_dim"], borde=COLORS["accent"], font=("Archivo SemiBold", 9), ancho=150)
        self.pill_estado_header.pack(side="left", pady=11)
        lado_der = tk.Frame(header, bg=COLORS["bg_header"])
        lado_der.pack(side="right", padx=14)
        iniciales = (self.nombre_agente or self.usuario or "A").strip()[:1].upper()
        avatar = ctk.CTkFrame(lado_der, width=34, height=34, corner_radius=17,
                              fg_color=COLORS["accent_dark"], bg_color=COLORS["bg_header"])
        avatar.pack(side="right", padx=(10, 0))
        avatar.pack_propagate(False)
        ctk.CTkLabel(avatar, text=iniciales, text_color=COLORS["accent_dim"],
                     font=("Archivo ExtraBold", 12), fg_color="transparent").place(relx=0.5, rely=0.5, anchor="center")
        tk.Label(lado_der, text=(self.nombre_agente or self.usuario), bg=COLORS["bg_header"],
                 fg=COLORS["text_dim"], font=FONT_LABEL_BOLD).pack(side="right")

        # ---------- CUERPO EN 3 COLUMNAS ----------
        body = tk.Frame(main, bg=COLORS["bg"])
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1, minsize=252)
        body.columnconfigure(1, weight=0, minsize=400)
        body.columnconfigure(2, weight=1, minsize=300)
        body.rowconfigure(0, weight=1)

        if not hasattr(self, "registros_espera"):
            self.registros_espera = []

        # ----- COLUMNA IZQUIERDA: llamadas activas + vista previa -----
        col0 = tk.Frame(body, bg=COLORS["bg"])
        col0.grid(row=0, column=0, sticky="nsew", padx=(10, 0), pady=12)
        card_llam_ext, card_llam = tarjeta_redondeada(col0, COLORS["bg"], COLORS["card"], radio=14)
        card_llam_ext.pack(fill="x", padx=6, pady=(0, 8))
        cab_col0 = tk.Frame(card_llam, bg=COLORS["card"])
        cab_col0.pack(fill="x", padx=12, pady=(12, 6))
        insignia_icono(cab_col0, "phone", tam_caja=22, tam_icono=12, bg_caja=COLORS["card_alt"],
                      color_icono=COLORS["accent"], bg_exterior=COLORS["card"]).pack(side="left")
        tk.Label(cab_col0, text=" Llamadas activas (1)", bg=COLORS["card"],
                 fg=COLORS["text_dim"], font=FONT_LABEL_BOLD).pack(side="left")
        self.entries_sn_llamada = []
        self.entries_customer_id = []

        def _tarjeta_llamada_editable(parent, tiempo, activa=False, critica=False):
            bg = COLORS["card_selected"] if activa else COLORS["card"]
            borde_color = COLORS["accent"] if activa else (COLORS["danger"] if critica else COLORS["border"])
            cont, inner = tarjeta_redondeada(parent, COLORS["card"], bg, radio=14,
                                             borde=borde_color, grosor_borde=2)
            try:
                cont.configure(height=124)
            except Exception:
                pass
            cont.pack(fill="x", padx=10, pady=(0, 12))
            fila = tk.Frame(inner, bg=bg, padx=10, pady=8)
            fila.pack(fill="both", expand=True)
            row1 = tk.Frame(fila, bg=bg)
            row1.pack(fill="x")
            icon_bg = COLORS["accent"] if activa else (COLORS["danger"] if critica else COLORS["card_alt"])
            icon_fg = "#FFFFFF" if (activa or critica) else COLORS["text_dim"]
            insignia_icono(row1, "phone", tam_caja=22, tam_icono=12, bg_caja=icon_bg,
                          color_icono=icon_fg, bg_exterior=bg).pack(side="left")
            tk.Label(row1, text=" SN de llamada", bg=bg, fg=COLORS["text"],
                     font=("Archivo SemiBold", 8)).pack(side="left", padx=2)
            entry_sn = campo_entry_transparente(fila, bg, ancho=16)
            entry_sn.pack(fill="x", pady=(4, 0))
            entry_sn.bind("<KeyRelease>", lambda _e: self._actualizar_vista_previa_bitacora())
            tk.Label(fila, text=" Customer ID", bg=bg, fg=COLORS["text"],
                     font=("Archivo SemiBold", 8)).pack(anchor="w", pady=(6, 0))
            entry_cid = campo_entry_transparente(fila, bg, ancho=16)
            entry_cid.pack(fill="x", pady=(4, 0))
            entry_cid.bind("<KeyRelease>", lambda _e: self._actualizar_vista_previa_bitacora())
            tk.Label(fila, text=tiempo, bg=bg, fg=COLORS["text_muted"],
                     font=FONT_SMALL).pack(anchor="w", pady=(2, 0))
            self.entries_sn_llamada.append(entry_sn)
            self.entries_customer_id.append(entry_cid)
            return entry_sn
        _tarjeta_llamada_editable(card_llam, "On hold", activa=True)

        cab_preview_col0 = tk.Frame(col0, bg=COLORS["bg"])
        cab_preview_col0.pack(fill="x", padx=10, pady=(8, 4))
        insignia_icono(cab_preview_col0, "chart", tam_caja=20, tam_icono=11, bg_caja=COLORS["card_alt"],
                      color_icono=COLORS["accent"], bg_exterior=COLORS["bg"]).pack(side="left")
        tk.Label(cab_preview_col0, text=" Vista previa bitácora",
                 bg=COLORS["bg"], fg=COLORS["text_dim"], font=FONT_LABEL_BOLD).pack(side="left")
        # Sin sombra, mismo motivo que las otras 2 columnas.
        preview_canvas_col0, preview_inner_col0 = tarjeta_redondeada(
            col0, COLORS["bg"], COLORS["card"], radio=14,
            borde=COLORS["border"], grosor_borde=1)
        preview_canvas_col0.pack(fill="both", expand=True, padx=6, pady=(0, 4))
        self.texto_preview_bitacora = tk.Text(
            preview_inner_col0, bg=COLORS["card"], fg=COLORS["text_dim"],
            insertbackground=COLORS["text_dim"], relief="flat", wrap="word",
            font=("Consolas", 8), bd=0, highlightthickness=0, padx=8, pady=8,
            state="disabled", cursor="arrow")
        self.texto_preview_bitacora.pack(fill="both", expand=True)

        # ----- COLUMNA CENTRAL: llamada actual + datos del cliente -----
        col_c_ext = tk.Frame(body, bg=COLORS["bg"])
        col_c_ext.grid(row=0, column=1, sticky="nsew", padx=8, pady=12)
        # Sin sombra: el mockup de referencia muestra esta columna como un
        # panel chato (solo fondo blanco), sin tarjeta flotante - una
        # sombra aca fue un error de una vuelta anterior (se agrego por
        # "prolijidad" propia, sin chequear contra el mockup real).
        col_c_canvas, colc = tarjeta_redondeada(
            col_c_ext, COLORS["bg"], COLORS["card"], radio=14, borde=COLORS["border_light"], grosor_borde=1)
        col_c_canvas.pack(fill="both", expand=True)

        tk.Label(colc, text="LLAMADA ACTUAL", bg=COLORS["card"],
                 fg=COLORS["text_muted"], font=FONT_BADGE).pack(pady=(14, 0))
        self.lbl_estado = tk.Label(colc, text="En espera", bg=COLORS["card"],
                                   fg=COLORS["text"], font=("Archivo ExtraBold", 19))
        self.lbl_estado.pack()
        self.lbl_status_badge = insignia_pill(
            colc, "Escuchando", COLORS["card"], COLORS["accent_dark"],
            COLORS["accent_dim"], borde=COLORS["accent"], font=("Archivo SemiBold", 10), ancho=170)
        self.lbl_status_badge.pack(pady=(6, 0))
        self.lbl_tiempo = tk.Label(colc, text="0:00", bg=COLORS["card"],
                                   fg=COLORS["text"], font=("Archivo ExtraBold", 40))
        self.lbl_tiempo.pack(pady=(4, 0))

        barra_frame = tk.Frame(colc, bg=COLORS["card"], padx=24)
        barra_frame.pack(fill="x", pady=(6, 2))
        # Barra en forma de pildora (puntas totalmente redondeadas, como
        # pide el mockup con border-radius:999px) en vez del
        # ttk.Progressbar de antes, que salia con extremos cuadrados.
        self.barra_tiempo = BarraProgresoPildora(
            barra_frame, alto=6, color_fondo=COLORS["bg_alt"], color_relleno=COLORS["accent"],
            bg_exterior=COLORS["card"])
        self.barra_tiempo.configure(maximum=max(self.cfg.get("tiempo_critico_seg", 60), 1))
        self.barra_tiempo.pack(fill="x")
        self.lbl_recordatorio_barra = tk.Label(
            colc,
            text=f"Recordatorio: retomar llamada pronto  (en <{self.cfg.get('primera_alerta_seg', 30)}s)",
            bg=COLORS["card"], fg=COLORS["text_muted"], font=FONT_SMALL)
        self.lbl_recordatorio_barra.pack(pady=(2, 0))
        fila_metricas = tk.Frame(colc, bg=COLORS["card"])
        fila_metricas.pack(pady=(2, 2))
        tk.Label(fila_metricas, text="Retomar en:", bg=COLORS["card"],
                 fg=COLORS["text_dim"], font=FONT_LABEL).pack(side="left")
        self.lbl_retomar_en = tk.Label(fila_metricas, text=" --s", bg=COLORS["card"],
                                       fg=COLORS["accent"], font=FONT_MED_TIMER)
        self.lbl_retomar_en.pack(side="left")
        tk.Label(fila_metricas, text="      ", bg=COLORS["card"]).pack(side="left")
        self.lbl_tme_valor = tk.Label(fila_metricas, text="TME:  --:--",
                                      bg=COLORS["card"], fg=COLORS["accent"],
                                      font=FONT_MED_TIMER)
        self.lbl_tme_valor.pack(side="left")
        tk.Label(colc, text="TME = promedio de espera del día", bg=COLORS["card"],
                 fg=COLORS["text_muted"], font=("Archivo", 7)).pack()
        self.lbl_proceso_mic = tk.Label(colc, text="Micrófono: detectando...", bg=COLORS["card"],
                                        fg=COLORS["text_muted"], font=("Archivo", 7))
        self.lbl_proceso_mic.pack(pady=(0, 2))

        # Visualizadores de onda (tipo electrocardiograma) de voz cliente/agente
        def _crear_visualizador_onda(parent, titulo):
            cont = tk.Frame(parent, bg=COLORS["card"])
            tk.Label(cont, text=titulo, bg=COLORS["card"], fg=COLORS["text_muted"],
                     font=("Archivo SemiBold", 7), anchor="w").pack(fill="x")
            canvas = tk.Canvas(cont, height=34, bg=COLORS["bg_alt"], highlightthickness=0, bd=0)
            canvas.pack(fill="x")
            return cont, canvas
        fila_ondas = tk.Frame(colc, bg=COLORS["card"])
        fila_ondas.pack(fill="x", padx=12, pady=(6, 2))
        fila_ondas.columnconfigure(0, weight=1)
        fila_ondas.columnconfigure(1, weight=1)
        cont_onda_cliente, self._canvas_onda_cliente = _crear_visualizador_onda(fila_ondas, "Voz cliente")
        cont_onda_cliente.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        cont_onda_agente, self._canvas_onda_agente = _crear_visualizador_onda(fila_ondas, "Voz agente")
        cont_onda_agente.grid(row=0, column=1, sticky="ew", padx=(4, 0))
        self._buffer_onda_cliente = [0.0] * 60
        self._buffer_onda_agente = [0.0] * 60
        self._canvas_onda_cliente.bind("<Configure>", lambda _e: self._redibujar_onda(
            self._canvas_onda_cliente, self._buffer_onda_cliente, COLORS["jade_light"]))
        self._canvas_onda_agente.bind("<Configure>", lambda _e: self._redibujar_onda(
            self._canvas_onda_agente, self._buffer_onda_agente, COLORS["accent"]))

        # Formulario de datos del cliente
        tk.Frame(colc, bg=COLORS["border"], height=1).pack(fill="x", padx=12, pady=(8, 6))
        cab_form = tk.Frame(colc, bg=COLORS["card"])
        cab_form.pack(fill="x", padx=12, pady=(0, 4))
        insignia_icono(cab_form, "user", tam_caja=22, tam_icono=12, bg_caja=COLORS["accent_dark"],
                      color_icono=COLORS["accent"], bg_exterior=COLORS["card"]).pack(side="left")
        tk.Label(cab_form, text=" Datos del cliente", bg=COLORS["card"], fg=COLORS["text"],
                 font=FONT_LABEL_BOLD).pack(side="left")
        form = tk.Frame(colc, bg=COLORS["card"])
        form.pack(fill="x", padx=12)
        form.columnconfigure(0, weight=1)
        form.columnconfigure(1, weight=1)

        def _lbl_campo(texto, fila, col, colspan=1):
            tk.Label(form, text=texto, bg=COLORS["card"], fg=COLORS["text_dim"],
                     font=FONT_LABEL, anchor="w").grid(row=fila, column=col, columnspan=colspan,
                                                       sticky="ew", padx=4, pady=(6, 1))
        _lbl_campo("Cliente", 0, 0)
        _lbl_campo("Motivo de llamada", 0, 1)
        self.entry_cliente = campo_entry_transparente(form, COLORS["bg_alt"], ancho=18)
        self.entry_cliente.grid(row=1, column=0, sticky="ew", padx=4)
        self.entry_motivo = campo_entry_transparente(form, COLORS["bg_alt"], ancho=18)
        self.entry_motivo.grid(row=1, column=1, sticky="ew", padx=4)
        _lbl_campo("Notas de la llamada", 2, 0, 2)
        self.text_notas = campo_texto_transparente(form, COLORS["bg_alt"], alto=3, ancho=24)
        self.text_notas.grid(row=3, column=0, columnspan=2, sticky="ew", padx=4)
        _lbl_campo("Solucion", 4, 0, 2)
        self.text_solucion = campo_texto_transparente(form, COLORS["bg_alt"], alto=2, ancho=24)
        self.text_solucion.grid(row=5, column=0, columnspan=2, sticky="ew", padx=4)
        botones = tk.Frame(colc, bg=COLORS["card"])
        botones.pack(fill="x", padx=12, pady=(10, 2))
        boton_moderno(botones, "Guardar en bitácora", self.guardar_en_bitacora,
                      primario=True, ancho=15, icono="check").pack(side="left", expand=True, fill="x", padx=(0, 5))
        boton_moderno(botones, "Ver mi bitácora", self.abrir_mi_bitacora,
                      primario=False, ancho=13).pack(side="left", expand=True, fill="x", padx=(5, 0))


        # ----- COLUMNA DERECHA: secciones colapsables -----
        col3_outer = tk.Frame(body, bg=COLORS["bg"], padx=10, pady=12)
        col3_outer.grid(row=0, column=2, sticky="nsew")
        # Sin sombra, mismo motivo que la columna central de mas arriba.
        col3_canvas, col3 = tarjeta_redondeada(
            col3_outer, COLORS["bg"], COLORS["card"], radio=14, borde=COLORS["border"], grosor_borde=1)
        col3_canvas.pack(fill="both", expand=True)
        col3 = ctk.CTkScrollableFrame(col3, fg_color=COLORS["card"], corner_radius=16,
                                      scrollbar_button_color=COLORS["border_light"])
        col3.pack(fill="both", expand=True, padx=2, pady=2)

        def _seccion_colapsable(parent, icono, titulo, abierta=True):
            cab = tk.Frame(parent, bg=COLORS["card"])
            cab.pack(fill="x", padx=12, pady=(10, 2))
            insignia_icono(cab, icono, tam_caja=20, tam_icono=11, bg_caja=COLORS["accent_dark"],
                          color_icono=COLORS["accent"], bg_exterior=COLORS["card"]).pack(side="left")
            lbl_titulo = tk.Label(cab, text=" " + titulo, bg=COLORS["card"], fg=COLORS["text"],
                                  font=FONT_LABEL_BOLD)
            lbl_titulo.pack(side="left")
            flecha = tk.Label(cab, text=("v" if abierta else ">"), bg=COLORS["card"],
                              fg=COLORS["accent"], font=("Archivo SemiBold", 10), cursor="hand2")
            flecha.pack(side="right", padx=(6, 0))
            cuerpo = tk.Frame(parent, bg=COLORS["card"])
            estado_sec = {"abierta": abierta}
            if abierta:
                cuerpo.pack(fill="x", padx=4, pady=(0, 2), after=cab)
            def _toggle(_e=None):
                if estado_sec["abierta"]:
                    cuerpo.pack_forget()
                    flecha.config(text=">")
                else:
                    cuerpo.pack(fill="x", padx=4, pady=(0, 2), after=cab)
                    flecha.config(text="v")
                estado_sec["abierta"] = not estado_sec["abierta"]
            flecha.bind("<Button-1>", _toggle)
            cab.bind("<Button-1>", _toggle)
            return cab, cuerpo, lbl_titulo

        # Agenda (colapsable)
        cab_agenda, cuerpo_agenda, _lbl_agenda = _seccion_colapsable(col3, "calendar", "Agenda", abierta=True)
        tk.Label(cab_agenda, text="Clic der. → evento ", bg=COLORS["card"],
                 fg=COLORS["text_muted"], font=("Archivo", 7)).pack(side="right")
        self.frame_lista_agenda = tk.Frame(cuerpo_agenda, bg=COLORS["card"])
        self.frame_lista_agenda.pack(fill="x")
        self._construir_calendario_agenda(self.frame_lista_agenda)

        # Pendientes (colapsable, con semaforo): hoy por defecto, o el dia
        # elegido en el calendario de Agenda (misma tarjeta, mismo formato).
        tk.Frame(col3, bg=COLORS["border"], height=1).pack(fill="x", padx=12, pady=(6, 0))
        cab_pend, cuerpo_pend, self._lbl_titulo_pendientes = _seccion_colapsable(
            col3, "alert", "Pendientes de hoy", abierta=True)
        resumen_hoy = tk.Frame(cab_pend, bg=COLORS["card"])
        resumen_hoy.pack(side="right")
        self._lbls_resumen_hoy = {}
        for clave, color in [("rojo", COLORS["semaforo_rojo"]), ("amarillo", COLORS["semaforo_amarillo"]),
                             ("verde", COLORS["semaforo_verde"])]:
            item = tk.Frame(resumen_hoy, bg=COLORS["card"])
            item.pack(side="right", padx=(6, 0))
            punto = tk.Frame(item, bg=color, width=6, height=6)
            punto.pack(side="left", pady=1)
            punto.pack_propagate(False)
            lbl = tk.Label(item, text="0", bg=COLORS["card"], fg=COLORS["text_dim"],
                          font=("Archivo", 8))
            lbl.pack(side="left", padx=(3, 0))
            self._lbls_resumen_hoy[clave] = lbl
        self._enlace_volver_hoy = tk.Label(cuerpo_pend, text="< Volver a hoy", bg=COLORS["card"],
                                           fg=COLORS["accent"], font=("Archivo", 7, "underline"),
                                           cursor="hand2")
        self._enlace_volver_hoy.bind("<Button-1>", lambda _e: self._renderizar_pendientes_hoy())
        marco_pend = tk.Frame(cuerpo_pend, bg=COLORS["card"], height=124)
        marco_pend.pack(fill="x", padx=4)
        marco_pend.pack_propagate(False)
        self.frame_pendientes_hoy = ctk.CTkScrollableFrame(marco_pend, fg_color=COLORS["card"],
                                                           corner_radius=0)
        self.frame_pendientes_hoy.pack(fill="both", expand=True)

        # Cumplimiento (colapsable, 4 anillos: hoy / semana / mes / dia seleccionado)
        tk.Frame(col3, bg=COLORS["border"], height=1).pack(fill="x", padx=12, pady=(6, 0))
        _cab_cumpl, cuerpo_cumpl, _lbl_cumpl = _seccion_colapsable(col3, "chart", "Cumplimiento", abierta=True)
        self.frame_anillos_cumplimiento = tk.Frame(cuerpo_cumpl, bg=COLORS["card"])
        self.frame_anillos_cumplimiento.pack(fill="x", padx=6, pady=(0, 6))

        # Bindings para vista previa y renders iniciales
        self.entry_cliente.bind("<KeyRelease>", lambda _e: self._actualizar_vista_previa_bitacora())
        self.entry_motivo.bind("<KeyRelease>", lambda _e: self._actualizar_vista_previa_bitacora())
        self.text_notas.bind("<KeyRelease>", lambda _e: self._actualizar_vista_previa_bitacora())
        self.text_solucion.bind("<KeyRelease>", lambda _e: self._actualizar_vista_previa_bitacora())
        self._actualizar_vista_previa_bitacora()
        self._renderizar_registros_espera()
        self._renderizar_pendientes_hoy()
        self._actualizar_donut_asesor_periodo("dia")

        # Tamano final de la ventana: en vez de adivinar un numero de
        # pixeles fijo (que en una PC con otra escala de pantalla o
        # fuente puede quedar mas chico que el contenido real y obligar a
        # agrandar la ventana a mano para verlo completo), se deja que Tk
        # calcule cuanto necesita realmente todo lo que se acaba de armar
        # (winfo_reqwidth/reqheight reflejan el pedido natural del
        # contenido, sin importar el tamano que tuviera la ventana antes
        # de este rearmado) y se acota ese tamano al area util de la
        # pantalla del usuario.
        self.root.update_idletasks()
        ancho_nat = max(self.root.winfo_reqwidth(), 1140)
        alto_nat = max(self.root.winfo_reqheight(), 660)
        ancho_final = min(ancho_nat, self.root.winfo_screenwidth() - 40)
        alto_final = min(alto_nat, self.root.winfo_screenheight() - 80)
        self.geometria_mediana = f"{ancho_final}x{alto_final}"
        self.root.geometry(self.geometria_mediana)
    def _actualizar_badges_estado(self, texto, bg, fg, borde=None):
        """Actualiza a la vez el badge del panel central y el pill del header."""
        for pill in (getattr(self, "lbl_status_badge", None), getattr(self, "pill_estado_header", None)):
            try:
                if pill is not None and pill.winfo_exists():
                    pill.actualizar(texto, bg, fg, borde)
            except Exception:
                pass

    def _actualizar_barra(self, segundos):
        if hasattr(self, "barra_tiempo"):
            maximo = max(self.cfg.get("tiempo_critico_seg", 60), 1)
            self.barra_tiempo.configure(maximum=maximo)
            self.barra_tiempo["value"] = min(segundos, maximo)
        if hasattr(self, "lbl_retomar_en"):
            primera = self.cfg.get("primera_alerta_seg", 30)
            restantes = max(0, primera - int(segundos))
            self.lbl_retomar_en.config(text=f" {restantes}s" if restantes > 0 else " YA!")
        if hasattr(self, "lbl_tiempo"):
            mins = int(segundos) // 60
            segs = int(segundos) % 60
            self.lbl_tiempo.config(text=f"{mins}:{segs:02d}")

    # -------------------------------------------------
    # MONITOREO DE AUDIO
    # -------------------------------------------------
    def _iniciar_monitoreo(self):
        self.alerta_primaria_disparada = False
        self.siguiente_umbral_critico = None
        self.alerta_mute_primaria_disparada = False
        self.siguiente_umbral_critico_mute = None
        self.popup_mute_activo = None
        self._ui_en_mute = False
        self._ui_contando_silencio = False
        self._ui_segundos_silencio = 0.0
        self._ultima_fila_espera = None
        self.monitor = MonitorAudio(self.cfg,
                                    on_estado_cambiado=self._on_estado_cambiado,
                                    on_tick_silencio=self._on_tick_silencio,
                                    on_mute_cambiado=self._on_mute_cambiado,
                                    on_mute_tick=self._on_tick_mute,
                                    on_nivel_agente=self._on_nivel_agente,
                                    on_nivel_cliente=self._on_nivel_cliente,
                                    on_procesos_mic=self._on_procesos_mic_detectados)
        self.monitor.iniciar()
        self._verificar_proceso_periodicamente()
        self._latido_estado_en_vivo()
        self._verificar_config_remota()

    def _latido_estado_en_vivo(self):
        """Se reprograma cada 20s mientras la sesion de agente siga abierta,
        y refresca 'Ultimo latido' en ESTADO_EN_VIVO - es lo que le permite
        al supervisor distinguir un mute real de una fila fantasma que quedo
        con 'En mute=Si' porque el agente cerro la app (o crasheo) sin volver
        a des-mutearse antes. No pisa 'Ultima actualizacion' (el inicio del
        mute actual), solo la columna de latido."""
        if not hasattr(self, "root") or not self.root.winfo_exists() or self.rol_actual != ROL_AGENTE:
            return
        usuario, nombre_agente, campana = self.usuario, self.nombre_agente, self.campana
        en_mute = getattr(self, "_ui_en_mute", False)
        def _trabajo():
            if self.worksheet_estado_en_vivo is None:
                self.worksheet_estado_en_vivo = conectar_hoja_estado_en_vivo()
            if self.worksheet_estado_en_vivo is not None:
                actualizar_estado_en_vivo(self.worksheet_estado_en_vivo, usuario, nombre_agente,
                                          campana, en_mute, solo_latido=True)
            self._escribir_estado_en_vivo_supabase(usuario, nombre_agente, campana, en_mute, solo_latido=True)
        threading.Thread(target=_trabajo, daemon=True).start()
        self.root.after(20000, self._latido_estado_en_vivo)

    def _verificar_config_remota(self):
        """Se reprograma cada 25s mientras la sesion de agente siga abierta:
        sondea si un Supervisor/Ejecutivo/Master le empujo una configuracion
        desde 'Agentes conectados -> Aplicar configuracion' y, si hay una
        pendiente para este usuario, la aplica sola y avisa con un toast
        breve (no bloqueante, se autodestruye solo)."""
        if not hasattr(self, "root") or not self.root.winfo_exists() or self.rol_actual != ROL_AGENTE:
            return
        usuario = self.usuario
        def _trabajo():
            if self.worksheet_config_remota is None:
                self.worksheet_config_remota = conectar_hoja_config_remota()
            if self.worksheet_config_remota is None:
                return
            fila, datos = obtener_config_remota_pendiente(self.worksheet_config_remota, usuario)
            if fila is None or not datos:
                return
            marcar_config_remota_aplicada(self.worksheet_config_remota, fila)
            self._escribir_config_remota_supabase_marcar_aplicada(usuario)
            self.root.after(0, lambda: self._aplicar_config_remota(datos))
        threading.Thread(target=_trabajo, daemon=True).start()
        self.root.after(25000, self._verificar_config_remota)

    def _aplicar_config_remota(self, datos):
        """Aplica en esta sesion (ya en el hilo de la UI) el subconjunto de
        mdy_config.json que llego empujado por un administrador, y muestra
        el aviso. Solo toca claves conocidas del panel de Configuracion -
        cualquier otra cosa en el JSON (por ejemplo de una version futura)
        se ignora en vez de fallar."""
        claves_validas = {
            "primera_alerta_seg", "tiempo_critico_seg", "loop_alerta_critica_seg",
            "tiempo_espera_inicio_conteo", "mute_primera_alerta_seg",
            "mute_tiempo_critico_seg", "mute_loop_alerta_critica_seg",
            "semaforo_verde_min", "semaforo_amarillo_min", "umbral_silencio",
            "umbral_silencio_cliente", "usar_deteccion_audifono", "popup_activado",
            "sonido_activado", "vibracion_activada", "proceso_monitoreado",
            "url_permitida", "autoarranque",
        }
        cambios = {k: v for k, v in datos.items() if k in claves_validas}
        if not cambios:
            return
        self.cfg.update(cambios)
        guardar_config(self.cfg)
        if "autoarranque" in cambios:
            configurar_autoarranque(self.cfg["autoarranque"])
        if self.monitor:
            self.monitor.cfg = self.cfg
        if hasattr(self, "barra_tiempo"):
            self.barra_tiempo.configure(maximum=max(self.cfg["tiempo_critico_seg"], 1))
        self._mostrar_aviso_config_remota(len(cambios))

    def _mostrar_aviso_config_remota(self, cantidad_campos):
        """Toast breve y no bloqueante (se autodestruye solo, mismo patron
        que _mostrar_popup_mute_supervisor pero en tono neutro) para
        avisarle al agente que un administrador le actualizo su
        configuracion."""
        if not hasattr(self, "root") or not self.root.winfo_exists():
            return
        aviso = tk.Toplevel(self.root)
        aviso.title("Configuración actualizada")
        aviso.configure(bg=COLORS["accent_dim"])
        aviso.attributes("-topmost", True)
        ancho_p, alto_p = 320, 110
        pantalla_w = aviso.winfo_screenwidth()
        pantalla_h = aviso.winfo_screenheight()
        aviso.geometry(f"{ancho_p}x{alto_p}+{pantalla_w - ancho_p - 20}+{pantalla_h - alto_p - 60}")
        aviso.overrideredirect(True)
        tk.Frame(aviso, bg=COLORS["accent"], height=5).pack(fill="x")
        contenido = tk.Frame(aviso, bg=COLORS["accent_dim"])
        contenido.pack(fill="both", expand=True, padx=18, pady=14)
        tk.Label(contenido, text="Configuración actualizada", bg=COLORS["accent_dim"], fg="#FFFFFF",
                 font=("Archivo ExtraBold", 12)).pack(anchor="w")
        # "opción" pierde la tilde en plural ("opciones"), no es solo
        # agregar una "s" - se elige la palabra completa en vez de armarla
        # por concatenacion de sufijo.
        palabra_opcion = "opciones" if cantidad_campos != 1 else "opción"
        tk.Label(contenido, text=f"Un administrador actualizó {cantidad_campos} {palabra_opcion} de tu configuración.",
                 bg=COLORS["accent_dim"], fg="#EAF6EF", font=FONT_SMALL, wraplength=280,
                 justify="left").pack(anchor="w", pady=(6, 0))
        self._programar_desvanecimiento(aviso, 6000)

    def _verificar_proceso_periodicamente(self):
        if self.monitor:
            activo = self._evaluar_si_debe_escuchar()
            self.monitor.pausar(not activo)
        self.root.after(3000, self._verificar_proceso_periodicamente)

    def _evaluar_si_debe_escuchar(self):
        """La app solo debe 'escuchar' silencios cuando el microfono de
        hardware esta disponible (reemplaza la vieja heuristica de registro
        de Windows) Y la aplicacion/ventana configurada esta activa (gate ya
        existente, sin cambios)."""
        disponible = microfono_hardware_disponible()
        if disponible is False:
            return False
        return proceso_objetivo_activo(self.cfg)

    def _on_tick_silencio(self, segundos):
        self.root.after(0, lambda: self._actualizar_ui_silencio(segundos))

    def _texto_pill_actual(self):
        """Calcula que debe mostrar el pill de estado (Escuchando / En
        silencio / En espera / Tiempo critico / Muteado). El mute tiene
        prioridad sobre el silencio porque es la informacion mas accionable
        (si esta muteado, el silencio es consecuencia obvia de eso)."""
        if getattr(self, "_ui_en_mute", False):
            return ("Muteado", COLORS["warning_light"], COLORS["warning_dim"], COLORS["warning"])
        if getattr(self, "_ui_contando_silencio", False):
            primera = self.cfg.get("primera_alerta_seg", 30)
            critica = self.cfg.get("tiempo_critico_seg", 60)
            segundos = getattr(self, "_ui_segundos_silencio", 0.0)
            if segundos >= critica:
                return ("Tiempo crítico", COLORS["danger_light"], COLORS["danger_dark"], COLORS["danger"])
            if segundos >= primera:
                return ("En espera", COLORS["warning_light"], COLORS["warning_dim"], COLORS["warning"])
            return ("En silencio", COLORS["card_alt"], COLORS["text_dim"], COLORS["border_light"])
        return ("Escuchando", COLORS["accent_dark"], COLORS["accent_dim"], COLORS["accent"])

    def _refrescar_pill_estado(self):
        if hasattr(self, "lbl_status_badge"):
            texto, bg, fg, borde = self._texto_pill_actual()
            self._actualizar_badges_estado(texto, bg, fg, borde)

    def _actualizar_ui_silencio(self, segundos):
        self._actualizar_barra(segundos)
        primera = self.cfg.get("primera_alerta_seg", 30)
        critica = self.cfg.get("tiempo_critico_seg", 60)
        if hasattr(self, "lbl_estado"):
            if segundos >= critica:
                self.lbl_estado.config(text="Tiempo crítico", fg=COLORS["danger"])
            elif segundos >= primera:
                self.lbl_estado.config(text="En espera", fg=COLORS["warning"])
            else:
                self.lbl_estado.config(text="En llamada", fg=COLORS["text"])
        self._ui_contando_silencio = True
        self._ui_segundos_silencio = segundos
        self._refrescar_pill_estado()
        if self.siguiente_umbral_critico is None:
            self.siguiente_umbral_critico = critica
        if segundos >= self.siguiente_umbral_critico:
            self._mostrar_popup(nivel="critico", segundos=segundos)
            loop_critico = self.cfg.get("loop_alerta_critica_seg", 30)
            self.siguiente_umbral_critico += max(loop_critico, 1)
        elif segundos >= primera and not self.alerta_primaria_disparada:
            self.alerta_primaria_disparada = True
            self._mostrar_popup(nivel="primaria", segundos=segundos)

    def _on_estado_cambiado(self, en_silencio, segundos_totales):
        self.root.after(0, lambda: self._cerrar_silencio(segundos_totales))

    def _cerrar_silencio(self, segundos_totales):
        if hasattr(self, "lbl_tiempo"):
            self.lbl_tiempo.config(text="0:00")
        if hasattr(self, "lbl_estado"):
            self.lbl_estado.config(text="En llamada", fg=COLORS["text"])
        self._ui_contando_silencio = False
        self._ui_segundos_silencio = 0.0
        self._refrescar_pill_estado()
        if hasattr(self, "barra_tiempo"):
            self.barra_tiempo["value"] = 0
        if hasattr(self, "lbl_retomar_en"):
            primera = self.cfg.get("primera_alerta_seg", 30)
            self.lbl_retomar_en.config(text=f" {primera}s")
        if segundos_totales >= 1:
            fila_espera = self._registrar_evento("ESPERA", round(segundos_totales, 1))
            self._ultima_fila_espera = fila_espera
            self._agregar_registro_espera(segundos_totales)
        self.alerta_primaria_disparada = False
        self.siguiente_umbral_critico = None
        self._cerrar_popup_si_existe()

    def _on_tick_mute(self, segundos):
        self.root.after(0, lambda: self._actualizar_ui_mute(segundos))

    def _actualizar_ui_mute(self, segundos):
        primera = self.cfg.get("mute_primera_alerta_seg", 120)
        critica = self.cfg.get("mute_tiempo_critico_seg", 300)
        if self.siguiente_umbral_critico_mute is None:
            self.siguiente_umbral_critico_mute = critica
        if segundos >= self.siguiente_umbral_critico_mute:
            self._mostrar_popup(nivel="mute", segundos=segundos)
            loop_critico = self.cfg.get("mute_loop_alerta_critica_seg", 15)
            self.siguiente_umbral_critico_mute += max(loop_critico, 1)
        elif segundos >= primera and not self.alerta_mute_primaria_disparada:
            self.alerta_mute_primaria_disparada = True
            self._mostrar_popup(nivel="mute", segundos=segundos)

    def _on_mute_cambiado(self, esta_muteado, segundos):
        self.root.after(0, lambda: self._cambiar_estado_mute(esta_muteado, segundos))

    def _on_procesos_mic_detectados(self, procesos):
        self.root.after(0, lambda: self._actualizar_ui_procesos_mic(procesos))

    def _actualizar_ui_procesos_mic(self, procesos):
        """Actualiza la etiqueta que muestra que proceso tiene el microfono
        abierto en este momento (ver procesos_usando_microfono()). Prioriza
        mostrar un proceso con sesion activa (transmitiendo audio ahora); si
        ninguno esta activo, muestra el primero detectado como referencia."""
        if not hasattr(self, "lbl_proceso_mic"):
            return
        if not procesos:
            self.lbl_proceso_mic.config(text="Micrófono: sin procesos detectados")
            return
        activos = [p for p in procesos if p.get("activo")]
        elegido = (activos or procesos)[0]
        sufijo = "" if activos else " (en segundo plano)"
        texto = f"Micrófono en uso por: {elegido['nombre']}{sufijo}"
        if len(procesos) > 1:
            texto += f"  (+{len(procesos) - 1} mas)"
        self.lbl_proceso_mic.config(text=texto)

    def _cambiar_estado_mute(self, esta_muteado, segundos):
        if not esta_muteado:
            self.alerta_mute_primaria_disparada = False
            self.siguiente_umbral_critico_mute = None
            self._cerrar_popup_mute_si_existe()
            if segundos >= 1:
                self._registrar_evento("MUTEO", round(segundos, 1))
        self._ui_en_mute = esta_muteado
        self._refrescar_pill_estado()
        self._reportar_estado_mute_en_vivo(esta_muteado)

    def _reportar_estado_mute_en_vivo(self, esta_muteado):
        """Escribe el estado de mute en la hoja ESTADO_EN_VIVO para que el
        supervisor lo vea casi en tiempo real. Se llama solo en transiciones
        (no en cada tick), y la escritura va en un hilo aparte para no
        congelar la interfaz mientras habla con Google Sheets."""
        usuario, nombre_agente, campana = self.usuario, self.nombre_agente, self.campana
        def _trabajo():
            if self.worksheet_estado_en_vivo is None:
                self.worksheet_estado_en_vivo = conectar_hoja_estado_en_vivo()
            if self.worksheet_estado_en_vivo is not None:
                actualizar_estado_en_vivo(self.worksheet_estado_en_vivo, usuario, nombre_agente,
                                          campana, esta_muteado)
            self._escribir_estado_en_vivo_supabase(usuario, nombre_agente, campana, esta_muteado)
        threading.Thread(target=_trabajo, daemon=True).start()

    # -------------------------------------------------
    # VISUALIZADORES DE ONDA (voz cliente / voz agente)
    # -------------------------------------------------
    def _on_nivel_agente(self, nivel):
        self.root.after(0, lambda: self._actualizar_onda_agente(nivel))

    def _on_nivel_cliente(self, nivel):
        self.root.after(0, lambda: self._actualizar_onda_cliente(nivel))

    def _actualizar_onda_agente(self, nivel):
        if not hasattr(self, "_buffer_onda_agente"):
            return
        # Mientras esta muteado no hay audio real saliendo del mic, asi que
        # la onda debe reflejar eso (linea plana en 0), no quedarse congelada
        # con el ultimo nivel real que ya no es cierto.
        nivel_a_graficar = 0.0 if getattr(self, "_ui_en_mute", False) else nivel
        self._buffer_onda_agente.append(nivel_a_graficar)
        self._buffer_onda_agente.pop(0)
        if hasattr(self, "_canvas_onda_agente") and self._canvas_onda_agente.winfo_exists():
            self._redibujar_onda(self._canvas_onda_agente, self._buffer_onda_agente, COLORS["accent"])

    def _actualizar_onda_cliente(self, nivel):
        if not hasattr(self, "_buffer_onda_cliente"):
            return
        self._buffer_onda_cliente.append(nivel)
        self._buffer_onda_cliente.pop(0)
        if hasattr(self, "_canvas_onda_cliente") and self._canvas_onda_cliente.winfo_exists():
            self._redibujar_onda(self._canvas_onda_cliente, self._buffer_onda_cliente, COLORS["jade_light"])

    def _redibujar_onda(self, canvas, buffer, color):
        """Dibuja el nivel de audio como una linea tipo electrocardiograma:
        cada muestra alterna arriba/abajo de una linea base segun su
        intensidad, dando el efecto de actividad de voz en tiempo real."""
        if not canvas.winfo_exists():
            return
        canvas.delete("onda")
        w = canvas.winfo_width()
        h = canvas.winfo_height()
        if w < 10: w = 140
        if h < 10: h = 34
        centro_y = h / 2
        # Sin linea de base: el mockup dibuja unicamente la polyline
        # punteada, sin ninguna referencia horizontal detras.
        n = len(buffer)
        if n < 2:
            return
        paso_x = w / (n - 1)
        amplitud = (h / 2) * 0.85
        techo_referencia = 0.06
        puntos = []
        for i, nivel in enumerate(buffer):
            x = i * paso_x
            intensidad = max(0.0, min(nivel / techo_referencia, 1.0))
            signo = 1 if i % 2 == 0 else -1
            y = centro_y - intensidad * amplitud * signo
            puntos.extend([x, y])
        # dash=(4,3): calca el "stroke-dasharray:4 3" del mockup (linea
        # punteada en vez de solida).
        canvas.create_line(*puntos, fill=color, width=2, smooth=True, dash=(4, 3), tags="onda")

    # -------------------------------------------------
    # REGISTROS DE ESPERA
    # -------------------------------------------------
    def _agregar_registro_espera(self, segundos):
        if not hasattr(self, "registros_espera"):
            self.registros_espera = []
        self.registros_espera.append({
            "hora": datetime.now().strftime("%H:%M:%S"),
            "segundos": round(segundos, 1),
        })
        self._renderizar_registros_espera()

    def _eliminar_registro_espera(self, indice):
        try:
            del self.registros_espera[indice]
        except (IndexError, AttributeError):
            pass
        self._renderizar_registros_espera()

    def _borrar_todos_los_registros(self):
        self.registros_espera = []
        self._renderizar_registros_espera()

    def _renderizar_registros_espera(self):
        if self.registros_espera:
            promedio = sum(r["segundos"] for r in self.registros_espera) / len(self.registros_espera)
            pm = int(promedio) // 60
            ps = int(promedio) % 60
            texto_tme = f"TME:  {pm}:{ps:02d}"
        else:
            texto_tme = "TME:  --:--"
        if hasattr(self, "lbl_tme_valor") and self.lbl_tme_valor.winfo_exists():
            self.lbl_tme_valor.config(text=texto_tme)
        if hasattr(self, "lbl_tme_valor_popup") and self.lbl_tme_valor_popup.winfo_exists():
            self.lbl_tme_valor_popup.config(text=texto_tme)
        # La lista detallada solo existe mientras la ventana "Registro de
        # esperas" (abrir_registro_esperas) esta abierta.
        if not hasattr(self, "frame_lista_registros") or not self.frame_lista_registros.winfo_exists():
            return
        for w in self.frame_lista_registros.winfo_children():
            w.destroy()
        if not self.registros_espera:
            tk.Label(self.frame_lista_registros, text="Sin registros aún",
                     bg=COLORS["card"], fg=COLORS["text_muted"],
                     font=FONT_SMALL).pack(pady=6, padx=12, anchor="w")
            return
        for i, reg in enumerate(self.registros_espera):
            fila = ctk.CTkFrame(self.frame_lista_registros, corner_radius=8,
                                fg_color=COLORS["card_alt"], bg_color=COLORS["card"])
            fila.pack(fill="x", padx=4, pady=2)
            interior = tk.Frame(fila, bg=COLORS["card_alt"], padx=8, pady=3)
            interior.pack(fill="x")
            mins = int(reg["segundos"]) // 60
            segs = int(reg["segundos"]) % 60
            tk.Label(interior, text=f"{reg['hora']}  -  {mins}:{segs:02d}",
                     bg=COLORS["card_alt"], fg=COLORS["text_dim"], font=FONT_SMALL).pack(side="left")
            btn_x = tk.Button(interior, text="X", command=lambda idx=i: self._eliminar_registro_espera(idx),
                              bg=COLORS["card_alt"], fg=COLORS["danger"], bd=0, relief="flat",
                              activebackground=COLORS["card_alt"], activeforeground=COLORS["danger_hover"],
                              cursor="hand2", font=FONT_SMALL)
            btn_x.pack(side="right")

    def abrir_registro_esperas(self):
        """Ventana emergente con el registro de esperas de la sesion actual,
        analoga a 'Ver mi bitacora': se abre desde el rail, no ocupa espacio
        fijo en el panel principal."""
        win = tk.Toplevel(self.root)
        win.title("Registro de esperas - MDY Call Reminder")
        win.configure(bg=COLORS["bg"])
        configurar_ventana(win, 460, 560, ancho_min=360, alto_min=420, centrar_en=self.root)
        win.grab_set()
        win.transient(self.root)
        encabezado_ventana(win, "clock", "Registro de esperas",
                          "Tiempos de espera registrados en esta sesión")
        cab = tk.Frame(win, bg=COLORS["bg"])
        cab.pack(fill="x", padx=18, pady=(0, 6))
        self.lbl_tme_valor_popup = tk.Label(cab, text="", bg=COLORS["bg"], fg=COLORS["accent"],
                                            font=FONT_MED_TIMER)
        self.lbl_tme_valor_popup.pack(side="left")
        enlace_borrar_todo = tk.Label(cab, text="Borrar todo ", bg=COLORS["bg"],
                                      fg=COLORS["danger"], font=("Archivo", 9, "underline"),
                                      cursor="hand2")
        enlace_borrar_todo.pack(side="right")
        enlace_borrar_todo.bind("<Button-1>", lambda _e: self._borrar_todos_los_registros())
        marco_reg_ext, marco_reg = tarjeta_redondeada(win, COLORS["bg"], COLORS["card"], radio=14,
                                                      borde=COLORS["border"], grosor_borde=1)
        marco_reg_ext.pack(fill="both", expand=True, padx=18, pady=(0, 18))
        self.frame_lista_registros = ctk.CTkScrollableFrame(marco_reg, fg_color=COLORS["card"],
                                                            corner_radius=0)
        self.frame_lista_registros.pack(fill="both", expand=True, padx=6, pady=6)
        self._renderizar_registros_espera()
        # NO se llama _finalizar_tamano_ventana aca a proposito: la lista
        # de registros usa CTkScrollableFrame (contenido potencialmente
        # largo, pensado para scrollear) - auto-ajustar la ventana a su
        # tamano "natural" la dejaria demasiado chica en vez de mostrar un
        # numero razonable de registros de entrada.

    # -------------------------------------------------
    # PENDIENTES con semaforo (vista asesor): hoy por defecto, o el dia
    # elegido en el calendario de Agenda (misma tarjeta y formato).
    # -------------------------------------------------
    def _renderizar_pendientes_hoy(self, fecha=None):
        if not hasattr(self, "frame_pendientes_hoy") or not self.frame_pendientes_hoy.winfo_exists():
            return
        fecha = fecha or date.today()
        es_hoy = (fecha == date.today())
        if hasattr(self, "_lbl_titulo_pendientes") and self._lbl_titulo_pendientes.winfo_exists():
            titulo = "Pendientes de hoy" if es_hoy else f"Pendientes - {fecha.strftime('%d/%m/%Y')}"
            self._lbl_titulo_pendientes.config(text=" " + titulo)
        if hasattr(self, "_enlace_volver_hoy") and self._enlace_volver_hoy.winfo_exists():
            if es_hoy:
                self._enlace_volver_hoy.pack_forget()
            else:
                self._enlace_volver_hoy.pack(anchor="w", padx=8, pady=(0, 2))
        for w in self.frame_pendientes_hoy.winfo_children():
            w.destroy()
        pendientes = [r for r in getattr(self, "recordatorios_cache", [])
                      if r.get("_fecha_dt") and r.get("_fecha_dt").date() == fecha]
        conteo = {"verde": 0, "amarillo": 0, "rojo": 0, "gris": 0}
        for r in pendientes:
            color, _ = clasificar_semaforo(r.get("_fecha_dt"), r.get("Status"), self.cfg)
            if color == COLORS["semaforo_verde"]: conteo["verde"] += 1
            elif color == COLORS["semaforo_amarillo"]: conteo["amarillo"] += 1
            elif color == COLORS["semaforo_rojo"]: conteo["rojo"] += 1
            else: conteo["gris"] += 1
        if hasattr(self, "_lbls_resumen_hoy") and self._lbls_resumen_hoy:
            try:
                self._lbls_resumen_hoy["rojo"].config(text=str(conteo["rojo"]))
                self._lbls_resumen_hoy["amarillo"].config(text=str(conteo["amarillo"]))
                self._lbls_resumen_hoy["verde"].config(text=str(conteo["verde"]))
            except Exception:
                pass
        if not pendientes:
            texto_vacio = "Sin pendientes para hoy" if es_hoy else "Sin pendientes para este día"
            tk.Label(self.frame_pendientes_hoy, text=texto_vacio,
                     bg=COLORS["card"], fg=COLORS["text_muted"],
                     font=FONT_SMALL).pack(pady=6, padx=8, anchor="w")
            return
        def orden_semaforo(r):
            color, _ = clasificar_semaforo(r.get("_fecha_dt"), r.get("Status"), self.cfg)
            orden = {COLORS["semaforo_rojo"]: 0, COLORS["semaforo_amarillo"]: 1,
                     COLORS["semaforo_verde"]: 2, COLORS["semaforo_gris"]: 3}
            return (0 if es_prioritario(r) else 1, orden.get(color, 4), r.get("_fecha_dt") or datetime.max)
        pendientes.sort(key=orden_semaforo)
        for r in pendientes:
            color, etiqueta = clasificar_semaforo(r.get("_fecha_dt"), r.get("Status"), self.cfg)
            fdt = r.get("_fecha_dt")
            hora_txt = fdt.strftime("%H:%M") if fdt else "??"
            tipo = titulo_evento(r)[:18]
            fila_ext, fila = fila_borde_solido(self.frame_pendientes_hoy, COLORS["card_alt"], color, border_width=2)
            fila_ext.pack(fill="x", padx=4, pady=2)
            interior = tk.Frame(fila, bg=COLORS["card_alt"], padx=6, pady=4)
            interior.pack(fill="both", expand=True)
            info = tk.Frame(interior, bg=COLORS["card_alt"])
            info.pack(side="left", fill="x", expand=True)
            if es_prioritario(r):
                tk.Label(info, text="★ Priorizado por supervisor", bg=COLORS["card_alt"],
                         fg=COLORS["warning_dim"], font=("Archivo SemiBold", 7), anchor="w").pack(fill="x")
            tk.Label(info, text=f"{hora_txt}  -  {tipo}", bg=COLORS["card_alt"],
                     fg=COLORS["text"], font=("Archivo SemiBold", 8), anchor="w").pack(fill="x")
            tk.Label(info, text=etiqueta, bg=COLORS["card_alt"], fg=color,
                     font=("Archivo SemiBold", 7), anchor="w").pack(fill="x")
            acciones = tk.Frame(info, bg=COLORS["card_alt"])
            acciones.pack(anchor="w")
            lbl_seg = tk.Label(acciones, text="ver / seguimiento", bg=COLORS["card_alt"], fg=COLORS["accent"],
                               font=("Archivo", 7, "underline"), cursor="hand2")
            lbl_seg.pack(side="left")
            lbl_seg.bind("<Button-1>", lambda _ev, reg=r: self.abrir_detalle_seguimiento(reg))
            if str(r.get("Status", "")).strip().lower().startswith("atenci"):
                tk.Label(interior, text="OK", bg=COLORS["card_alt"], fg=COLORS["semaforo_gris"],
                         font=("Archivo SemiBold", 10)).pack(side="right", padx=4)
            else:
                btn = tk.Button(interior, text="OK", command=lambda reg=r: self._dialogo_confirmar_atencion(reg),
                                bg=COLORS["card_alt"], fg=COLORS["accent"], bd=0, relief="flat",
                                activebackground=COLORS["card_alt"], cursor="hand2",
                                font=("Archivo SemiBold", 10))
                btn.pack(side="right", padx=4)

    # -------------------------------------------------
    # PANTALLA COMPLETA
    # -------------------------------------------------
    def _alternar_pantalla_completa(self):
        self.pantalla_completa = not self.pantalla_completa
        try:
            self.root.attributes("-fullscreen", self.pantalla_completa)
        except Exception:
            pass
        if not self.pantalla_completa:
            self.root.geometry(self.geometria_mediana)

    # -------------------------------------------------
    # BITACORA
    # -------------------------------------------------
    def _primer_valor_no_vacio(self, nombre_lista_entries):
        for e in getattr(self, nombre_lista_entries, None) or []:
            if e.get().strip():
                return e.get().strip()
        return ""

    def _actualizar_vista_previa_bitacora(self):
        if not hasattr(self, "texto_preview_bitacora") or not self.texto_preview_bitacora.winfo_exists():
            return
        sn_llamada = self._primer_valor_no_vacio("entries_sn_llamada")
        customer_id = self._primer_valor_no_vacio("entries_customer_id")
        cliente = self.entry_cliente.get().strip() if hasattr(self, "entry_cliente") else ""
        motivo = self.entry_motivo.get().strip() if hasattr(self, "entry_motivo") else ""
        notas = self.text_notas.get("1.0", "end").strip() if hasattr(self, "text_notas") else ""
        solucion = self.text_solucion.get("1.0", "end").strip() if hasattr(self, "text_solucion") else ""
        bloque = (
            f"SN de llamada: {sn_llamada or '(sin dato)'}\n"
            f"Customer ID: {customer_id or '(sin dato)'}\n"
            f"Fecha y hora de guardado: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"Cliente: {cliente or '(sin dato)'}\n"
            f"Asunto o motivo de llamada: {motivo or '(sin dato)'}\n"
            f"Notas de llamada: {notas or '(sin dato)'}\n"
            f"Remedio o solucion: {solucion or '(sin dato)'}\n"
            f"{'-' * 40}\n"
        )
        self.texto_preview_bitacora.config(state="normal")
        self.texto_preview_bitacora.delete("1.0", "end")
        self.texto_preview_bitacora.insert("1.0", bloque)
        self.texto_preview_bitacora.config(state="disabled")

    def guardar_en_bitacora(self):
        sn_llamada = self._primer_valor_no_vacio("entries_sn_llamada")
        customer_id = self._primer_valor_no_vacio("entries_customer_id")
        cliente = self.entry_cliente.get().strip() if hasattr(self, "entry_cliente") else ""
        motivo = self.entry_motivo.get().strip() if hasattr(self, "entry_motivo") else ""
        notas = self.text_notas.get("1.0", "end").strip() if hasattr(self, "text_notas") else ""
        solucion = self.text_solucion.get("1.0", "end").strip() if hasattr(self, "text_solucion") else ""
        if not any([sn_llamada, customer_id, cliente, motivo, notas, solucion]):
            messagebox.showwarning("Bitácora", "No hay datos para guardar todavía.")
            return
        if self.worksheet_bitacora is None:
            self.worksheet_bitacora = conectar_hoja_bitacora()
        # Guarda UNICAMENTE en Google Sheets - ya no escribe una copia en
        # texto plano sin cifrar en el Escritorio del usuario (vulneraba
        # el protocolo de seguridad: datos de clientes en un archivo
        # local sin cifrar, fuera del control de acceso de la hoja).
        ok_sheets = agregar_bloque_bitacora(
            sn_llamada, customer_id, cliente, motivo, notas, solucion,
            worksheet_bitacora=self.worksheet_bitacora,
            usuario=self.usuario, nombre_agente=self.nombre_agente)
        if ok_sheets:
            self._escribir_bitacora_supabase_crear(sn_llamada, customer_id, cliente, motivo, notas,
                                                   solucion, self.usuario, self.nombre_agente)
            messagebox.showinfo("Bitácora", "Datos guardados en Google Sheets.")
            self._actualizar_vista_previa_bitacora()
        else:
            messagebox.showerror("Bitácora", "No se pudo guardar la bitácora. Verifica la conexion e intenta de nuevo.")

    # -------------------------------------------------
    # POP-UP DE ALERTA
    # -------------------------------------------------
    def _mostrar_popup(self, nivel, segundos):
        """nivel: 'primaria'/'critico' (silencio) o 'mute' (microfono
        muteado). Los popups de mute usan su propio singleton
        (popup_mute_activo) para no pisar un popup de silencio ya visible,
        ya que ambas condiciones pueden darse al mismo tiempo."""
        if not self.cfg.get("popup_activado", True):
            return
        es_mute = nivel == "mute"
        if es_mute:
            self._cerrar_popup_mute_si_existe()
        else:
            self._cerrar_popup_si_existe()
        es_critico = nivel == "critico"
        # El mockup (popup de alerta) pinta el cuerpo SIEMPRE blanco: el
        # color de severidad queda reducido a la franja superior de 4px
        # (border-top), el icono y el boton principal - antes se tenia
        # todo el fondo del popup, algo que el mockup no hace en ningun
        # caso. "Nota" no tiene demo propia en el mockup (solo crítica/
        # normal), pero sigue el mismo patron: acento fuerte + tinte
        # clarito del mismo diccionario de colores (no un hex inventado).
        if es_mute:
            color_acento, color_icono_bg = COLORS["warning"], COLORS["warning_light"]
        elif es_critico:
            color_acento, color_icono_bg = COLORS["danger"], COLORS["danger_light"]
        else:
            color_acento, color_icono_bg = COLORS["accent"], COLORS["card_alt"]
        color_franja = color_acento
        color_fondo = COLORS["card"]
        popup = tk.Toplevel(self.root)
        popup.title("MDY Call Reminder")
        ancho_p, alto_p = (360, 190) if es_critico else (340, 170)
        pantalla_w = popup.winfo_screenwidth()
        pantalla_h = popup.winfo_screenheight()
        pos_x = (pantalla_w - ancho_p) // 2
        pos_y = (pantalla_h - alto_p) // 2
        popup.geometry(f"{ancho_p}x{alto_p}+{pos_x}+{pos_y}")
        popup.attributes("-topmost", True)
        popup.configure(bg=color_fondo)
        popup.overrideredirect(True)
        popup.update_idletasks()
        popup.lift()
        popup.focus_force()
        grosor_borde = 4 if es_critico else 0
        if grosor_borde:
            popup.configure(highlightthickness=grosor_borde, highlightbackground="#FFD166",
                            highlightcolor="#FFD166")
        tk.Frame(popup, bg=color_franja, height=6 if es_critico else 5).pack(fill="x")
        contenido = tk.Frame(popup, bg=color_fondo)
        contenido.pack(fill="both", expand=True, padx=22, pady=16)
        # Con el cuerpo ahora siempre blanco (calcando el mockup), el
        # texto es siempre oscuro - antes el caso critico tenia el fondo
        # tenido de rojo y por eso necesitaba texto blanco/rosado.
        color_texto_principal = COLORS["text"]
        color_texto_secundario = COLORS["text_dim"]
        if es_mute:
            mensaje = "Micrófono en mute"
        elif es_critico:
            mensaje = "TIEMPO CRÍTICO DE ESPERA!"
        else:
            mensaje = "Recuerda retomar la llamada"
        fila_top = tk.Frame(contenido, bg=color_fondo)
        fila_top.pack(fill="x")
        insignia_icono(fila_top, "alert" if (es_critico or es_mute) else "bell", tam_caja=30, tam_icono=15,
                      bg_caja=color_icono_bg, color_icono=color_acento,
                      bg_exterior=color_fondo).pack(side="left", padx=(0, 10))
        tk.Label(fila_top, text=mensaje, bg=color_fondo, fg=color_texto_principal,
                 font=("Archivo ExtraBold", 14 if es_critico else 13),
                 wraplength=220, justify="left").pack(side="left")
        etiqueta_tiempo = "en mute" if es_mute else "en espera"
        tk.Label(contenido, text=f"{int(segundos)} segundos {etiqueta_tiempo}", bg=color_fondo,
                 fg=color_texto_secundario, font=("Archivo", 9)).pack(anchor="w", pady=(10, 14))
        boton_moderno(contenido, "Entendido", popup.destroy,
                      primario=not es_critico, peligro=es_critico, ancho=14).pack(anchor="e")
        if es_mute:
            self.popup_mute_activo = popup
        else:
            self.popup_activo = popup
        if self.cfg.get("sonido_activado", True):
            # El beep suena por el mismo dispositivo de salida que el
            # monitor escucha en loopback para detectar al cliente - sin
            # esto, el propio beep se autodetecta como "el cliente volvio
            # a hablar" y cierra esta misma alerta casi al instante.
            if hasattr(self, "monitor") and self.monitor is not None:
                self.monitor.silenciar_deteccion_cliente()
            self._reproducir_sonido(critico=es_critico)
        if self.cfg.get("vibracion_activada", True) and nivel == "critico":
            self._vibrar_ventana(popup, pos_x, pos_y)
            self._destellar_borde(popup, color_franja)
        self._programar_desvanecimiento(popup, 8000)

    def _cerrar_popup_si_existe(self):
        if self.popup_activo is not None:
            try:
                self.popup_activo.destroy()
            except Exception:
                pass
            self.popup_activo = None

    def _cerrar_popup_mute_si_existe(self):
        if getattr(self, "popup_mute_activo", None) is not None:
            try:
                self.popup_mute_activo.destroy()
            except Exception:
                pass
            self.popup_mute_activo = None

    def _programar_desvanecimiento(self, popup, ms_restantes, paso=200):
        if not popup.winfo_exists():
            return
        if ms_restantes <= 0:
            try:
                alpha = popup.attributes("-alpha")
                alpha = max(0.0, alpha - 0.08)
                popup.attributes("-alpha", alpha)
                if alpha <= 0:
                    popup.destroy()
                    if self.popup_activo is popup:
                        self.popup_activo = None
                    return
            except Exception:
                popup.destroy()
                return
            popup.after(paso, lambda: self._programar_desvanecimiento(popup, 0, paso))
        else:
            popup.after(paso, lambda: self._programar_desvanecimiento(popup, ms_restantes - paso, paso))

    def _reproducir_sonido(self, critico=False):
        try:
            if IS_WINDOWS:
                import winsound
                frecuencia = 1200 if critico else 900
                duracion = 350 if critico else 200
                winsound.Beep(frecuencia, duracion)
                if critico:
                    winsound.Beep(1500, 250)
            else:
                print("\a")
        except Exception as e:
            print("No se pudo reproducir sonido:", e)

    def _vibrar_ventana(self, ventana, x, y, veces=10, desplazamiento=10):
        def paso(i, dx):
            if not ventana.winfo_exists():
                return
            if i <= 0:
                ventana.geometry(f"+{x}+{y}")
                return
            ventana.geometry(f"+{x + dx}+{y}")
            ventana.after(35, lambda: paso(i - 1, -dx))
        paso(veces, desplazamiento)

    def _destellar_borde(self, ventana, color_normal, veces=6):
        colores = ["#FFD166", color_normal]
        def paso(i):
            if not ventana.winfo_exists():
                return
            try:
                ventana.configure(highlightbackground=colores[i % 2], highlightcolor=colores[i % 2])
            except Exception:
                return
            if i <= 0:
                return
            ventana.after(220, lambda: paso(i - 1))
        paso(veces)

    # -------------------------------------------------
    # REGISTRO EN GOOGLE SHEETS
    # -------------------------------------------------
    def _registrar_evento(self, tipo_evento, duracion_seg):
        if self.worksheet is None:
            return None
        fecha_hora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        estado_inicial = "PENDIENTE" if tipo_evento == "ESPERA" else ""
        try:
            self.worksheet.append_row([
                self.usuario, self.nombre_agente, self.campana, fecha_hora,
                tipo_evento, duracion_seg, estado_inicial, "",
            ])
            self._escribir_evento_supabase(self.usuario, self.nombre_agente, self.campana,
                                           tipo_evento, duracion_seg)
            try:
                todas = self.worksheet.get_all_values()
                return len(todas)
            except Exception:
                return None
        except Exception as e:
            print("Error al registrar en Google Sheets:", e)
            return None

    # -------------------------------------------------
    # ADMIN
    # -------------------------------------------------
    def _validar_credenciales_ejecutivo(self, usuario, password, parent=None):
        """Valida usuario/contrasena contra la hoja central de agentes,
        exigiendo que el rol sea Ejecutivo o Master (Master tiene todos los
        poderes de Ejecutivo, mas los propios). No existe ninguna cuenta de
        administrador embebida localmente: sin conexion a la hoja de
        agentes, el acceso queda denegado (fail-closed) en vez de caer a
        un usuario/clave por defecto."""
        parent = parent or self.root
        if self.worksheet_agentes is None:
            self.worksheet_agentes = conectar_hoja_agentes()
        if self.worksheet_agentes is None:
            messagebox.showerror(
                "Sin conexión",
                "No se pudo conectar con la hoja de agentes: el acceso de "
                "administrador requiere validar una cuenta Ejecutivo o Master en línea.",
                parent=parent)
            return False
        _fila, registro = buscar_agente(self.worksheet_agentes, usuario)
        if (registro is None or hash_password(password) != str(registro.get("Contrasena", ""))
                or rol_de_registro(registro) not in (ROL_EJECUTIVO, ROL_MASTER)):
            messagebox.showerror(
                "Acceso denegado",
                "Usuario o contraseña incorrectos, o la cuenta no tiene rol Ejecutivo/Master.",
                parent=parent)
            return False
        return True

    def abrir_login_admin(self):
        usuario = simpledialog.askstring("Acceso administrador", "Usuario (cuenta Ejecutivo):")
        if usuario is None:
            return
        password = simpledialog.askstring("Acceso administrador", "Contraseña:", show="*")
        if password is None:
            return
        if self._validar_credenciales_ejecutivo(usuario, password):
            self._abrir_panel_configuracion()

    def _abrir_panel_configuracion(self, solo_categoria=None):
        """solo_categoria: si se da (ej. "voz"), el panel muestra
        directamente esa categoria sin la grilla de navegacion ni las
        demas - pensado para darle al Agente un acceso propio, sin
        credenciales de administrador, a solo su parte de la
        configuracion (la sensibilidad de deteccion de voz), sin
        exponerle el resto (gestion de agentes, proceso/ventana
        restringidos, etc). None (el uso de siempre, desde el panel de
        administracion) muestra las 6 categorias completas."""
        panel = tk.Toplevel(self.root)
        _titulos_cat_ventana = {"alertas": "alertas", "voz": "voz", "semaforo": "semáforo",
                                "agentes": "agentes", "avisos": "avisos", "sistema": "sistema"}
        panel.title("Configuración - MDY Call Reminder" if not solo_categoria
                   else f"Configuración de {_titulos_cat_ventana.get(solo_categoria, solo_categoria)} - MDY Call Reminder")
        panel.configure(bg=COLORS["bg"])
        # +80px de margen real sobre lo que el contenido pide "justo": en
        # Linux esta ventana calzaba con el pie ("Guardar configuracion")
        # a 0px de sobra (ver _finalizar_tamano_ventana, que a proposito NO
        # se usa aca por el canvas scrolleable) - capturas reales de Windows
        # mostraron el boton cortado, seguramente por una diferencia minima
        # de metricas de fuente/DPI que alcanza para comerse ese margen cero.
        ancho_p, alto_p = (560, 540) if solo_categoria else (560, 780)
        configurar_ventana(panel, ancho_p, alto_p, ancho_min=480, alto_min=440 if solo_categoria else 540,
                          centrar_en=self.root)
        panel.grab_set()
        # La barra de titulo propia (isotipo + "Configuracion - MDY Call
        # Reminder" + cerrar/minimizar) ya la agrega configurar_ventana();
        # antes esta ventana tenia ademas su propio header manual con un
        # segundo boton "X" - quedaba duplicado, se saco.
        body_wrap = tk.Frame(panel, bg=COLORS["bg_panel"])
        body_wrap.pack(fill="both", expand=True)
        canvas_scroll = tk.Canvas(body_wrap, bg=COLORS["bg_panel"], highlightthickness=0)
        scrollbar = BarraDesplazamiento(body_wrap, orient="vertical", command=canvas_scroll.yview,
                                        bg_exterior=COLORS["bg_panel"])
        contenedor = tk.Frame(canvas_scroll, bg=COLORS["bg_panel"])
        contenedor.bind("<Configure>", lambda e: canvas_scroll.configure(scrollregion=canvas_scroll.bbox("all")))
        _id_ventana_canvas = canvas_scroll.create_window((0, 0), window=contenedor, anchor="nw", width=ancho_p - 18)
        canvas_scroll.bind("<Configure>", lambda e: canvas_scroll.itemconfig(_id_ventana_canvas, width=max(e.width - 18, 200)))
        canvas_scroll.configure(yscrollcommand=scrollbar.set)
        canvas_scroll.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        def _rueda_mouse(event):
            canvas_scroll.yview_scroll(int(-1 * (event.delta / 120)), "units")
        canvas_scroll.bind_all("<MouseWheel>", _rueda_mouse)

        # -------------------------------------------------
        # Navegacion tipo tarjetas: una grilla de categorias con
        # vista previa en vivo (se nota de un vistazo que esta
        # activado, sin necesidad de abrirla) y, al tocar una, su
        # vista de detalle con los campos editables de siempre.
        # -------------------------------------------------
        vista_grid = tk.Frame(contenedor, bg=COLORS["bg_panel"])
        vista_detalle = tk.Frame(contenedor, bg=COLORS["bg_panel"])

        def tarjeta(parent):
            """Tarjeta blanca con borde sutil para agrupar los campos de una
            categoria. El mockup no le pone NINGUN encabezado interno
            (icono+titulo) a estas cajas - ese rol ya lo cumple el titulo
            de la pantalla (icono+nombre de categoria, justo arriba de la
            tarjeta via barra_volver) - antes cada tarjeta repetia su
            propio icono+titulo adentro, algo que el mockup no hace en
            ningun caso."""
            wrap = tk.Frame(parent, bg=COLORS["bg_panel"])
            wrap.pack(fill="x", padx=18, pady=(6, 4))
            card_ext, card = tarjeta_redondeada(wrap, COLORS["bg_panel"], COLORS["card"], radio=14)
            card_ext.pack(fill="x")
            interior = tk.Frame(card, bg=COLORS["card"], padx=16, pady=14)
            interior.pack(fill="x")
            def _fijar_altura(_e=None):
                card.update_idletasks()
                try:
                    card_ext.configure(height=card.winfo_reqheight())
                except Exception:
                    pass
            interior.bind("<Configure>", _fijar_altura)
            return interior
        def divisor(card):
            """Linea fina que separa 2 grupos de campos DENTRO de la misma
            tarjeta (el mockup usa esto, por ejemplo, entre los tiempos de
            alerta normales y los de mute de "Alertas" - antes esos 2
            grupos vivian en 2 tarjetas separadas en vez de una sola)."""
            tk.Frame(card, bg=COLORS["card_alt"], height=1).pack(fill="x", pady=(6, 8))
        def fila_numero(card, etiqueta, valor_actual):
            tk.Label(card, text=etiqueta, bg=COLORS["card"], fg=COLORS["text_dim"],
                     font=FONT_LABEL).pack(anchor="w", pady=(8, 3))
            e = campo_entry_moderno(card, ancho=12)
            e.insert(0, str(valor_actual))
            e.pack(anchor="w", ipady=4)
            return e
        def fila_check(card, etiqueta, valor_actual):
            var = tk.BooleanVar(value=valor_actual)
            fila = tk.Frame(card, bg=COLORS["card"])
            fila.pack(fill="x", pady=6)
            tk.Label(fila, text=etiqueta, bg=COLORS["card"], fg=COLORS["text"],
                     font=FONT_LABEL, anchor="w", justify="left", wraplength=360).pack(side="left", fill="x", expand=True)
            switch_moderno(fila, var, bg_exterior=COLORS["card"]).pack(side="right")
            return var
        def fila_sensibilidad(card, etiqueta, valor_actual, n_barras=10, minimo=0.001, maximo=0.05):
            """Selector de sensibilidad tipo barras de ecualizador (sin
            mostrar el numero crudo del umbral): mas barras encendidas =
            mas sensible = detecta sonidos mas suaves como voz. Internamente
            sigue guardando el mismo umbral RMS de siempre (0.001 a 0.05),
            solo cambia como se elige. Escala logaritmica porque el rango es
            muy amplio (x50) y asi cada barra representa un salto similar."""
            def _valor_a_nivel(v):
                v = max(minimo, min(maximo, v))
                ratio = math.log(v / maximo) / math.log(minimo / maximo)
                return max(1, min(n_barras, round(1 + ratio * (n_barras - 1))))
            def _nivel_a_valor(nivel):
                ratio = (nivel - 1) / (n_barras - 1)
                return maximo * (minimo / maximo) ** ratio
            tk.Label(card, text=etiqueta, bg=COLORS["card"], fg=COLORS["text_dim"],
                     font=FONT_LABEL).pack(anchor="w", pady=(8, 3))
            estado = {"nivel": _valor_a_nivel(valor_actual)}
            fila_barras = tk.Frame(card, bg=COLORS["card"])
            fila_barras.pack(anchor="w", pady=(2, 0))
            barras = []
            def _repintar():
                for i, b in enumerate(barras, start=1):
                    b.configure(bg=COLORS["accent"] if i <= estado["nivel"] else COLORS["border_light"])
            def _elegir(nivel):
                estado["nivel"] = nivel
                _repintar()
            for i in range(1, n_barras + 1):
                alto = 8 + i * 2
                b = tk.Frame(fila_barras, bg=COLORS["border_light"], width=12, height=alto, cursor="hand2")
                b.pack(side="left", padx=1, anchor="s")
                b.pack_propagate(False)
                b.bind("<Button-1>", lambda _e, n=i: _elegir(n))
                barras.append(b)
            etiquetas = tk.Frame(card, bg=COLORS["card"])
            etiquetas.pack(fill="x", pady=(2, 6))
            tk.Label(etiquetas, text="Menos sensible", bg=COLORS["card"],
                     fg=COLORS["text_muted"], font=("Archivo", 7)).pack(side="left")
            tk.Label(etiquetas, text="Más sensible", bg=COLORS["card"],
                     fg=COLORS["text_muted"], font=("Archivo", 7)).pack(side="right")
            _repintar()
            class _ControlBarras:
                def get(self):
                    return _nivel_a_valor(estado["nivel"])
            return _ControlBarras()
        def _nivel_voz_previsualizacion(v, n_barras=5, minimo=0.001, maximo=0.05):
            v = max(minimo, min(maximo, v))
            ratio = math.log(v / maximo) / math.log(minimo / maximo)
            return max(1, min(n_barras, round(1 + ratio * (n_barras - 1))))

        # ---- categoria: ALERTAS ----
        # El mockup muestra esto como UNA sola tarjeta con un divisor fino
        # entre los tiempos normales y los de mute - antes eran 2 tarjetas
        # separadas, cada una con su propio encabezado repetido.
        cat_alertas = tk.Frame(vista_detalle, bg=COLORS["bg_panel"])
        card_tiempos = tarjeta(cat_alertas)
        e_primera = fila_numero(card_tiempos, "Primera alerta (segundos)", self.cfg["primera_alerta_seg"])
        e_critico = fila_numero(card_tiempos, "Tiempo crítico (segundos)", self.cfg["tiempo_critico_seg"])
        e_loop_critico = fila_numero(card_tiempos, "Repetir alerta crítica cada (segundos)",
                                     self.cfg.get("loop_alerta_critica_seg", 30))
        e_gracia = fila_numero(card_tiempos, "Espera antes de empezar a contar (segundos)",
                               self.cfg.get("tiempo_espera_inicio_conteo", 10))
        divisor(card_tiempos)
        e_mute_primera = fila_numero(card_tiempos, "Primera alerta de mute (segundos)",
                                     self.cfg.get("mute_primera_alerta_seg", 120))
        e_mute_critico = fila_numero(card_tiempos, "Tiempo crítico de mute (segundos)",
                                     self.cfg.get("mute_tiempo_critico_seg", 300))
        e_mute_loop = fila_numero(card_tiempos, "Repetir alerta crítica de mute cada (segundos)",
                                  self.cfg.get("mute_loop_alerta_critica_seg", 15))
        if not PYCAW_AVAILABLE:
            tk.Label(card_tiempos, text="Falta instalar pycaw/comtypes: la detección de mute está desactivada.",
                     bg=COLORS["card"], fg=COLORS["warning"], font=("Archivo", 8), wraplength=460).pack(anchor="w", pady=(6, 0))

        # ---- categoria: VOZ ----
        cat_voz = tk.Frame(vista_detalle, bg=COLORS["bg_panel"])
        card_sensibilidad = tarjeta(cat_voz)
        ctrl_sensibilidad_agente = fila_sensibilidad(
            card_sensibilidad, "Sensibilidad de voz del agente (micrófono)",
            self.cfg.get("umbral_silencio", 0.012))
        ctrl_sensibilidad_cliente = fila_sensibilidad(
            card_sensibilidad, "Sensibilidad de voz del cliente (audifono)",
            self.cfg.get("umbral_silencio_cliente", self.cfg.get("umbral_silencio", 0.012)))
        var_deteccion_audifono = fila_check(card_sensibilidad,
                                            "Detectar audifono para evitar falsas alertas (cliente hablando)",
                                            self.cfg.get("usar_deteccion_audifono", True))

        # ---- categoria: SEMAFORO ----
        cat_semaforo = tk.Frame(vista_detalle, bg=COLORS["bg_panel"])
        card_semaforo = tarjeta(cat_semaforo)
        e_verde = fila_numero(card_semaforo, "Verde: falta mas de (minutos)", self.cfg.get("semaforo_verde_min", 30))
        e_amarillo = fila_numero(card_semaforo, "Amarillo: falta mas de (minutos, 0 = solo rojo si vencio)",
                                 self.cfg.get("semaforo_amarillo_min", 0))

        # ---- categoria: AGENTES ----
        cat_agentes = tk.Frame(vista_detalle, bg=COLORS["bg_panel"])
        card_agentes = tarjeta(cat_agentes)
        tk.Label(card_agentes, text="Crea, edita o elimina los usuarios de los agentes.",
                 bg=COLORS["card"], fg=COLORS["text_dim"], font=FONT_LABEL, wraplength=460).pack(anchor="w", pady=(8, 10))
        boton_moderno(card_agentes, "Gestionar agentes", self.abrir_gestion_agentes,
                     primario=True, ancho=28, icono="user").pack(anchor="w", pady=(0, 8))
        if self.worksheet_agentes is None:
            tk.Label(card_agentes, text="Sin conexión a la hoja de agentes.",
                     bg=COLORS["card"], fg=COLORS["warning"], font=("Archivo", 8), wraplength=460).pack(anchor="w")

        # ---- categoria: AVISOS ----
        cat_avisos = tk.Frame(vista_detalle, bg=COLORS["bg_panel"])
        card_notif = tarjeta(cat_avisos)
        var_popup = fila_check(card_notif, "Mensaje pop-up activado", self.cfg["popup_activado"])
        var_sonido = fila_check(card_notif, "Sonido activado", self.cfg["sonido_activado"])
        var_vibracion = fila_check(card_notif, "Vibracion activada", self.cfg["vibracion_activada"])

        # ---- categoria: SISTEMA ----
        # El mockup tambien muestra esto como UNA sola tarjeta (proceso +
        # ventana permitida + inicio automatico apilados, sin divisores
        # entre ellos) - antes eran 3 tarjetas separadas.
        cat_sistema = tk.Frame(vista_detalle, bg=COLORS["bg_panel"])
        card_proceso = tarjeta(cat_sistema)
        tk.Label(card_proceso, text="Selecciona de la lista de procesos en ejecución",
                 bg=COLORS["card"], fg=COLORS["text_dim"], font=FONT_LABEL).pack(anchor="w", pady=(8, 3))
        procesos_disponibles = listar_procesos_activos()
        combo_proceso = combobox_moderno(card_proceso, style="MDY.TCombobox", values=procesos_disponibles, font=FONT_SUBTITLE)
        if self.cfg["proceso_monitoreado"]:
            combo_proceso.set(self.cfg["proceso_monitoreado"])
        combo_proceso.pack(fill="x", pady=(0, 4), ipady=4)
        def refrescar_procesos():
            combo_proceso["values"] = listar_procesos_activos()
        boton_moderno(card_proceso, "Actualizar lista", refrescar_procesos, primario=False, ancho=18).pack(anchor="e", pady=(2, 4))
        def detectar_proceso_por_microfono():
            """Identifica el proceso a partir de quien tiene el microfono
            abierto ahora mismo (via Windows Core Audio), en vez de adivinar
            el nombre a ojo en la lista de procesos en ejecucion. Solo
            funciona con una llamada/captura de audio activa en ese momento."""
            if not (IS_WINDOWS and PYCAW_AVAILABLE and PSUTIL_AVAILABLE):
                messagebox.showwarning(
                    "No disponible",
                    "La detección automática requiere Windows con pycaw/psutil instalados.",
                    parent=panel)
                return
            procesos = procesos_usando_microfono()
            if not procesos:
                messagebox.showinfo(
                    "Sin resultados",
                    "No se detectó ningún proceso usando el micrófono ahora mismo.\n"
                    "Inténtalo mientras una llamada está en curso.",
                    parent=panel)
                return
            procesos.sort(key=lambda p: (not p["activo"], p["nombre"].lower()))
            combo_proceso.set(procesos[0]["nombre"])
            detalle = "\n".join(
                f"- {p['nombre']}" + (" (activo)" if p["activo"] else " (en segundo plano)")
                for p in procesos)
            messagebox.showinfo(
                "Proceso detectado",
                f"Se cargo \"{procesos[0]['nombre']}\" en el campo.\n\n"
                f"Procesos usando el microfono ahora:\n{detalle}",
                parent=panel)
        boton_moderno(card_proceso, "Detectar usando el micrófono ahora",
                     detectar_proceso_por_microfono, primario=True, ancho=30,
                     icono="phone").pack(fill="x", pady=(4, 2))
        card_url = card_proceso
        tk.Label(card_url, text="Selecciona de las ventanas abiertas actualmente",
                 bg=COLORS["card"], fg=COLORS["text_dim"], font=FONT_LABEL).pack(anchor="w", pady=(8, 3))
        ventanas_disponibles = listar_titulos_ventana()
        combo_url = combobox_moderno(card_url, style="MDY.TCombobox", values=ventanas_disponibles, font=FONT_SUBTITLE)
        if self.cfg["url_permitida"]:
            combo_url.set(self.cfg["url_permitida"])
        combo_url.pack(fill="x", pady=(0, 4), ipady=4)
        def refrescar_ventanas():
            combo_url["values"] = listar_titulos_ventana()
        boton_moderno(card_url, "Actualizar lista", refrescar_ventanas, primario=False, ancho=18).pack(anchor="e", pady=(2, 4))
        card_admin = card_proceso
        tk.Label(card_admin, text="El acceso de administrador ya no usa un usuario/clave local: "
                 "se valida contra una cuenta con rol Ejecutivo de la hoja de agentes.",
                 bg=COLORS["card"], fg=COLORS["text_dim"], font=FONT_LABEL, wraplength=460).pack(anchor="w", pady=(8, 6))
        var_autoarranque = fila_check(card_admin, "Iniciar automaticamente con Windows", self.cfg.get("autoarranque", True))

        # -------------------------------------------------
        # Grilla de entrada: 6 tarjetas con vista previa en vivo
        # -------------------------------------------------
        tk.Frame(vista_grid, bg=COLORS["bg_panel"], height=14).pack(fill="x")
        tk.Label(vista_grid, text="Estado actual", bg=COLORS["bg_panel"], fg=COLORS["text"],
                 font=FONT_LABEL_BOLD).pack(anchor="w", padx=18)
        tk.Label(vista_grid, text="Toca una tarjeta para ver o cambiar sus opciones.",
                 bg=COLORS["bg_panel"], fg=COLORS["text_dim"], font=FONT_SMALL).pack(anchor="w", padx=18, pady=(2, 10))
        rejilla = tk.Frame(vista_grid, bg=COLORS["bg_panel"])
        rejilla.pack(fill="x", padx=14, pady=(0, 14))
        rejilla.grid_columnconfigure(0, weight=1, uniform="tile")
        rejilla.grid_columnconfigure(1, weight=1, uniform="tile")

        marcos_categoria = {
            "alertas": cat_alertas, "voz": cat_voz, "semaforo": cat_semaforo,
            "agentes": cat_agentes, "avisos": cat_avisos, "sistema": cat_sistema,
        }
        titulos_categoria = {
            "alertas": "Alertas", "voz": "Detección de voz", "semaforo": "Semáforo de pendientes",
            "agentes": "Agentes", "avisos": "Notificaciones", "sistema": "Sistema",
        }
        # Mismos iconos que ya usa cada tarjeta de la grilla "Estado
        # actual" - el mockup pone este mismo icono, en color de acento y
        # SIN caja, junto al titulo de cada vista de detalle.
        iconos_categoria = {
            "alertas": "clock", "voz": "phone", "semaforo": "alert",
            "agentes": "user", "avisos": "bell", "sistema": "lock",
        }

        def mostrar_grid():
            _actualizar_previsualizaciones()
            vista_detalle.pack_forget()
            vista_grid.pack(fill="both", expand=True)

        def _fijar_titulo_categoria(nombre):
            etiqueta_volver_titulo.configure(text=titulos_categoria[nombre])
            nueva_img = ctk_icono(iconos_categoria[nombre], COLORS["accent"], 16)
            lbl_icono_titulo_cat.configure(image=nueva_img)
            lbl_icono_titulo_cat.image = nueva_img

        def mostrar_categoria(nombre):
            vista_grid.pack_forget()
            for marco in marcos_categoria.values():
                marco.pack_forget()
            _fijar_titulo_categoria(nombre)
            marcos_categoria[nombre].pack(fill="both", expand=True)
            vista_detalle.pack(fill="both", expand=True)
            canvas_scroll.yview_moveto(0)

        # El mockup pone el boton "< Volver" y la fila de icono+titulo de
        # la categoria en 2 filas separadas (una debajo de la otra), no
        # una al lado de la otra como estaban antes.
        barra_volver = tk.Frame(vista_detalle, bg=COLORS["bg_panel"])
        barra_volver.pack(fill="x", padx=18, pady=(14, 6))
        if not solo_categoria:
            # En modo restringido (solo_categoria) no hay grilla a la que
            # volver - esta es la unica categoria visible, asi que no
            # tiene sentido un boton "< Volver" que le mostraria al
            # Agente el resto de las categorias que no deberia ver.
            fila_volver = tk.Frame(barra_volver, bg=COLORS["bg_panel"])
            fila_volver.pack(fill="x", pady=(0, 8))
            boton_moderno(fila_volver, "< Volver", mostrar_grid, primario=False, ancho=10).pack(side="left")
        fila_titulo_cat = tk.Frame(barra_volver, bg=COLORS["bg_panel"])
        fila_titulo_cat.pack(fill="x")
        _icono_titulo_cat_ctk = ctk_icono("settings", COLORS["accent"], 16)
        lbl_icono_titulo_cat = ctk.CTkLabel(fila_titulo_cat, image=_icono_titulo_cat_ctk, text="",
                                            fg_color="transparent", bg_color=COLORS["bg_panel"])
        lbl_icono_titulo_cat.image = _icono_titulo_cat_ctk
        lbl_icono_titulo_cat.pack(side="left", padx=(0, 8))
        etiqueta_volver_titulo = tk.Label(fila_titulo_cat, text="", bg=COLORS["bg_panel"], fg=COLORS["text"],
                                          font=FONT_LABEL_BOLD)
        etiqueta_volver_titulo.pack(side="left")

        def _vincular_click(widget, nombre):
            def _click(_e=None, n=nombre):
                mostrar_categoria(n)
            try:
                widget.configure(cursor="hand2")
            except Exception:
                pass
            widget.bind("<Button-1>", _click)
            for hijo in widget.winfo_children():
                _vincular_click(hijo, nombre)

        def _tile(nombre, titulo, icono, fila, columna):
            """Tarjeta de la grilla de "Estado actual" - replica el mockup
            de referencia exactamente: chata en reposo (solo el borde
            sutil de tarjeta_redondeada, sin sombra ni relieve), y una
            sombra suave aparece SOLO al pasar el mouse por encima
            (equivalente al "box-shadow ... ; style-hover" del mockup -
            una vuelta anterior le habia puesto sombra y bisel
            permanentes, sin chequear contra el mockup real)."""
            alto_tile = 132
            radio_tile = 14
            margen_sombra = 3
            exterior = tk.Frame(rejilla, bg=COLORS["bg_panel"], height=alto_tile)
            exterior.grid(row=fila, column=columna, padx=6, pady=6, sticky="nsew")

            color_sombra = _mezclar_color(COLORS["bg_panel"], "#000000", 0.16)
            sombra = ctk.CTkFrame(exterior, corner_radius=radio_tile, fg_color=color_sombra,
                                  border_width=0, bg_color=COLORS["bg_panel"])
            # La sombra no se coloca todavia - solo se muestra en el hover
            # (mas abajo), como el box-shadow del mockup.

            card_ext, card = tarjeta_redondeada(exterior, COLORS["bg_panel"], COLORS["card"], radio=radio_tile)
            # Sin esto, el tamano de card_ext se recalcula solo a partir de
            # su contenido empacado adentro (el "interior" de
            # tarjeta_redondeada) cada vez que Tk revisa la geometria,
            # pisando por encima cualquier .configure(width=, height=) que
            # se le haga mas abajo - la tarjeta quedaba encogida a su
            # contenido en vez de ocupar toda la celda de la grilla.
            card_ext.pack_propagate(False)
            card_ext.place(x=0, y=0)

            def _reajustar_tile(_evento=None, _exterior=exterior, _sombra=sombra, _card_ext=card_ext):
                # CTkFrame no acepta un tamano relativo (relwidth/relheight)
                # por .place() como los Frame nativos de Tk - hay que
                # reasignarle el tamano a mano via .configure() cada vez
                # que la celda de la grilla cambia de tamano (la ventana de
                # configuracion es redimensionable).
                ancho_total = _exterior.winfo_width()
                alto_total = _exterior.winfo_height()
                if ancho_total <= margen_sombra or alto_total <= margen_sombra + 1:
                    return
                try:
                    _sombra.configure(width=ancho_total - margen_sombra, height=alto_total - (margen_sombra + 1))
                    _card_ext.configure(width=ancho_total, height=alto_total)
                except Exception:
                    pass
            exterior.bind("<Configure>", _reajustar_tile)

            def _al_entrar_tile(_e=None):
                sombra.place(x=margen_sombra, y=margen_sombra + 1)
                card_ext.lift()
            def _al_salir_tile(_e=None):
                sombra.place_forget()

            # El mockup apila el icono, el titulo, el valor y el subtitulo
            # en una sola COLUMNA (display:flex;flex-direction:column;
            # gap:8px) - antes el icono y el titulo iban lado a lado en
            # la misma fila, un layout mas compacto pero distinto al del
            # mockup (esta fue la razon real de que la grilla completa se
            # viera "sin parecido" pese a tener los colores/tamanos ya
            # calcados).
            cab = tk.Frame(card, bg=COLORS["card"])
            cab.pack(fill="x", padx=12, pady=(12, 0))
            # 34px/radio10/fondo card_alt: calca exacto el icono de las
            # tarjetas cfgCards del mockup (antes 24px con fondo accent_dark).
            insignia_icono(cab, icono, tam_caja=34, tam_icono=17, bg_caja=COLORS["card_alt"],
                          color_icono=COLORS["accent"], bg_exterior=COLORS["card"]).pack(side="left")
            tk.Label(card, text=titulo, bg=COLORS["card"], fg=COLORS["text"],
                     font=("Archivo SemiBold", 10)).pack(anchor="w", padx=12, pady=(8, 0))
            contenido = tk.Frame(card, bg=COLORS["card"], padx=12, pady=2)
            contenido.pack(fill="both", expand=True, pady=(4, 10))

            # El hover hay que atarlo a CADA widget de adentro (icono,
            # titulo, contenido y lo que el llamador le agregue despues) -
            # si no, "entrar"/"salir" de un hijo dispara Leave/Enter en el
            # padre y la sombra titila. Se demora un tick para que ya
            # existan los widgets que el llamador agrega a "contenido"
            # DESPUES de que esta funcion retorne.
            def _atar_hover_recursivo():
                def _atar(widget):
                    widget.bind("<Enter>", _al_entrar_tile, add="+")
                    widget.bind("<Leave>", _al_salir_tile, add="+")
                    for hijo in widget.winfo_children():
                        _atar(hijo)
                _atar(card_ext)
            panel.after(80, _atar_hover_recursivo)

            return contenido, card_ext

        # -- tile Alertas --
        cont_alertas, ext_alertas = _tile("alertas", "Alertas", "clock", 0, 0)
        lbl_prev_alertas = tk.Label(cont_alertas, text="", bg=COLORS["card"], fg=COLORS["accent"],
                                    font=("Archivo ExtraBold", 12))
        lbl_prev_alertas.pack(anchor="w")
        tk.Label(cont_alertas, text="1ra alerta → crítico", bg=COLORS["card"],
                 fg=COLORS["text_muted"], font=("Archivo", 8)).pack(anchor="w")

        # -- tile Voz --
        cont_voz, ext_voz = _tile("voz", "Voz", "phone", 0, 1)
        fila_mini_voz = tk.Frame(cont_voz, bg=COLORS["card"])
        fila_mini_voz.pack(anchor="w", pady=(2, 2))
        barras_mini_voz = []
        for _i in range(5):
            b = tk.Frame(fila_mini_voz, bg=COLORS["border_light"], width=8, height=8 + _i * 3)
            b.pack(side="left", padx=1, anchor="s")
            b.pack_propagate(False)
            barras_mini_voz.append(b)
        tk.Label(cont_voz, text="Sensibilidad del agente", bg=COLORS["card"],
                 fg=COLORS["text_muted"], font=("Archivo", 8)).pack(anchor="w")

        # -- tile Semaforo --
        cont_semaforo, ext_semaforo = _tile("semaforo", "Semaforo", "alert", 1, 0)
        fila_puntos_semaforo = tk.Frame(cont_semaforo, bg=COLORS["card"])
        fila_puntos_semaforo.pack(anchor="w", pady=(2, 2))
        for _color in (COLORS["semaforo_verde"], COLORS["semaforo_amarillo"], COLORS["semaforo_rojo"]):
            _punto = tk.Frame(fila_puntos_semaforo, bg=_color, width=14, height=14)
            _punto.pack(side="left", padx=2)
            _punto.pack_propagate(False)
        # El mockup pinta el valor de "Semaforo" en text_dim (#5C8B71), no
        # text_muted (#8AA898) - la unica tarjeta cuyo valueColor no es el
        # verde de acento.
        lbl_prev_semaforo = tk.Label(cont_semaforo, text="", bg=COLORS["card"],
                                     fg=COLORS["text_dim"], font=("Archivo", 8))
        lbl_prev_semaforo.pack(anchor="w")

        # -- tile Agentes --
        cont_agentes, ext_agentes = _tile("agentes", "Agentes", "user", 1, 1)
        lbl_prev_agentes = tk.Label(cont_agentes, text="Gestionar", bg=COLORS["card"], fg=COLORS["accent"],
                                    font=("Archivo ExtraBold", 12))
        lbl_prev_agentes.pack(anchor="w")
        tk.Label(cont_agentes, text="usuarios de agentes", bg=COLORS["card"],
                 fg=COLORS["text_muted"], font=("Archivo", 8)).pack(anchor="w")

        # -- tile Avisos --
        cont_avisos, ext_avisos = _tile("avisos", "Avisos", "bell", 2, 0)
        fila_puntos_avisos = tk.Frame(cont_avisos, bg=COLORS["card"])
        fila_puntos_avisos.pack(anchor="w", pady=(2, 2))
        puntos_avisos = []
        for _etiqueta in ("Pop-up", "Sonido", "Vibra"):
            _columna_punto = tk.Frame(fila_puntos_avisos, bg=COLORS["card"])
            _columna_punto.pack(side="left", padx=(0, 8))
            _punto = tk.Frame(_columna_punto, bg=COLORS["border_light"], width=12, height=12)
            _punto.pack()
            _punto.pack_propagate(False)
            tk.Label(_columna_punto, text=_etiqueta, bg=COLORS["card"], fg=COLORS["text_muted"],
                     font=("Archivo", 7)).pack()
            puntos_avisos.append(_punto)

        # -- tile Sistema --
        cont_sistema, ext_sistema = _tile("sistema", "Sistema", "lock", 2, 1)
        lbl_prev_sistema = tk.Label(cont_sistema, text="", bg=COLORS["card"], fg=COLORS["text_dim"],
                                    font=("Archivo", 8), wraplength=180, justify="left")
        lbl_prev_sistema.pack(anchor="w")

        for _ext, _nombre in ((ext_alertas, "alertas"), (ext_voz, "voz"), (ext_semaforo, "semaforo"),
                               (ext_agentes, "agentes"), (ext_avisos, "avisos"), (ext_sistema, "sistema")):
            _vincular_click(_ext, _nombre)

        def _actualizar_previsualizaciones():
            try:
                lbl_prev_alertas.configure(text=f"{e_primera.get()}s → {e_critico.get()}s")
            except Exception:
                lbl_prev_alertas.configure(text="--")
            nivel_voz = _nivel_voz_previsualizacion(ctrl_sensibilidad_agente.get())
            for i, b in enumerate(barras_mini_voz, start=1):
                b.configure(bg=COLORS["accent"] if i <= nivel_voz else COLORS["border_light"])
            try:
                lbl_prev_semaforo.configure(text=f"{e_verde.get()}min / {e_amarillo.get()}min")
            except Exception:
                lbl_prev_semaforo.configure(text="--")
            for punto, activo in zip(puntos_avisos, (var_popup.get(), var_sonido.get(), var_vibracion.get())):
                punto.configure(bg=COLORS["accent"] if activo else COLORS["border_light"])
            proceso_v = combo_proceso.get().strip()
            url_v = combo_url.get().strip()
            if not proceso_v and not url_v:
                lbl_prev_sistema.configure(text="Sin restricción de proceso ni ventana")
            else:
                partes = []
                if proceso_v:
                    partes.append(f"Proceso: {proceso_v}")
                if url_v:
                    partes.append(f"Ventana: {url_v}")
                lbl_prev_sistema.configure(text=" | ".join(partes))

        def _cargar_conteo_agentes():
            if self.worksheet_agentes is None:
                lbl_prev_agentes.configure(text="Sin conexión")
                return
            try:
                total = len(listar_agentes(self.worksheet_agentes, campana=self._campana_activa()))
                lbl_prev_agentes.configure(text=f"{total} activos")
            except Exception:
                pass
        panel.after(150, _cargar_conteo_agentes)

        # categorias_guardado: que campos toca "Guardar configuración" al
        # apretarlo. En modo restringido (solo_categoria) solo se tocan
        # los campos de esa categoria - el resto de self.cfg queda
        # intacto, aunque sus widgets existan de fondo (nunca se muestran
        # ni se pueden editar, asi que sus valores nunca cambian de
        # todos modos; no tocarlos es ademas mas explicito sobre la
        # intencion de esta pantalla).
        categorias_guardado = ({"alertas", "voz", "semaforo", "avisos", "sistema"}
                               if not solo_categoria else {solo_categoria})

        if solo_categoria:
            _fijar_titulo_categoria(solo_categoria)
            marcos_categoria[solo_categoria].pack(fill="both", expand=True)
            vista_detalle.pack(fill="both", expand=True)
        else:
            _actualizar_previsualizaciones()
            vista_grid.pack(fill="both", expand=True)

        tk.Frame(contenedor, bg=COLORS["bg_panel"], height=18).pack(fill="x")
        def guardar():
            try:
                if "alertas" in categorias_guardado:
                    self.cfg["primera_alerta_seg"] = int(e_primera.get())
                    self.cfg["tiempo_critico_seg"] = int(e_critico.get())
                    self.cfg["loop_alerta_critica_seg"] = int(e_loop_critico.get())
                    self.cfg["tiempo_espera_inicio_conteo"] = int(e_gracia.get())
                    self.cfg["mute_primera_alerta_seg"] = int(e_mute_primera.get())
                    self.cfg["mute_tiempo_critico_seg"] = int(e_mute_critico.get())
                    self.cfg["mute_loop_alerta_critica_seg"] = int(e_mute_loop.get())
                if "semaforo" in categorias_guardado:
                    self.cfg["semaforo_verde_min"] = int(e_verde.get())
                    self.cfg["semaforo_amarillo_min"] = int(e_amarillo.get())
            except ValueError:
                messagebox.showerror("Error", "Los tiempos deben ser números enteros.")
                return
            if "voz" in categorias_guardado:
                self.cfg["umbral_silencio"] = ctrl_sensibilidad_agente.get()
                self.cfg["umbral_silencio_cliente"] = ctrl_sensibilidad_cliente.get()
                self.cfg["usar_deteccion_audifono"] = var_deteccion_audifono.get()
            if "avisos" in categorias_guardado:
                self.cfg["popup_activado"] = var_popup.get()
                self.cfg["sonido_activado"] = var_sonido.get()
                self.cfg["vibracion_activada"] = var_vibracion.get()
            if "sistema" in categorias_guardado:
                self.cfg["proceso_monitoreado"] = combo_proceso.get().strip()
                self.cfg["url_permitida"] = combo_url.get().strip()
                self.cfg["autoarranque"] = var_autoarranque.get()
            guardar_config(self.cfg)
            if "sistema" in categorias_guardado:
                configurar_autoarranque(self.cfg["autoarranque"])
            if self.monitor:
                self.monitor.cfg = self.cfg
            if hasattr(self, "barra_tiempo"):
                self.barra_tiempo.configure(maximum=max(self.cfg["tiempo_critico_seg"], 1))
            messagebox.showinfo("Configuración", "Cambios guardados correctamente.")
            canvas_scroll.unbind_all("<MouseWheel>")
            panel.destroy()
        # El mockup pinta este pie blanco con un borde superior sutil
        # (padding:16px 28px;border-top:1px solid #DCE7DE;background:#fff)
        # - antes tenia fondo #EDF3EE y sin borde. El orden de pack()
        # importa: el footer va primero (queda al borde inferior) y la
        # linea de borde se empaca despues, tambien "bottom", para que
        # quede apilada arriba del footer (su "border-top").
        # ALTURA_FOOTER_BOTON (86 = 64 del canvas del boton -incluye el
        # sangrado de 12px de la sombra arriba/abajo- + 11px de pady arriba
        # y abajo): el footer venia con un height=58 fijo (pack_propagate
        # False) mas chico que eso, asi que SIEMPRE le cortaba las esquinas
        # redondeadas de abajo al boton "Guardar configuracion" - agrandar
        # la ventana entera no lo arreglaba porque el problema era el alto
        # de este frame puntual, no el de la ventana.
        footer = tk.Frame(panel, bg=COLORS["card"], height=ALTURA_FOOTER_BOTON)
        footer.pack(fill="x", side="bottom")
        footer.pack_propagate(False)
        boton_moderno(footer, "Guardar configuración", guardar, primario=True, ancho=30, icono="check").pack(pady=11, padx=20, fill="x")
        tk.Frame(panel, bg=COLORS["border"], height=1).pack(fill="x", side="bottom")
        def _al_cerrar():
            canvas_scroll.unbind_all("<MouseWheel>")
            panel.destroy()
        panel.protocol("WM_DELETE_WINDOW", _al_cerrar)

    # -------------------------------------------------
    # GESTION DE AGENTES
    # -------------------------------------------------
    def _alcance_campana_creacion(self):
        """Determina como debe comportarse el selector de campana al crear/
        editar un agente, segun el rol de quien lo esta haciendo:
        devuelve (campanas_permitidas, bloqueada, valor_por_defecto).
        campanas_permitidas=None significa sin restriccion (Master, o un
        Ejecutivo/Supervisor sin campanas asignadas por el Master)."""
        if self.rol_actual == ROL_SUPERVISOR:
            opciones = self.campanas_asignadas or ([self.campana] if self.campana else [])
            if len(opciones) <= 1:
                return None, True, (opciones[0] if opciones else "")
            return opciones, False, ""
        if self.rol_actual == ROL_EJECUTIVO and self.campanas_asignadas:
            return self.campanas_asignadas, False, ""
        return None, False, ""

    def _construir_selector_campana(self, card, dlg, valor_inicial="", campanas_permitidas=None, bloqueada=False):
        """Campo 'Campana' como seleccionable de la lista maestra (hoja
        'Campanas'), con un boton '+' para dar de alta una campana nueva -
        reemplaza el campo de texto libre para no generar variantes del
        mismo nombre (mayusculas, espacios, tipeos) que despues rompen los
        filtros de la vista de supervisor. Devuelve el StringVar con el
        valor elegido (usar .get().strip() al guardar).

        campanas_permitidas: si se da, el desplegable solo ofrece esas
        campanas (ej. un Ejecutivo restringido a sus campanas asignadas)
        en vez de la lista maestra completa.
        bloqueada: si es True, el campo queda fijo en valor_inicial y no se
        puede cambiar (ej. un Supervisor solo crea/edita en su propia
        campana)."""
        if self.worksheet_campanas is None:
            self.worksheet_campanas = conectar_hoja_campanas()
        tk.Label(card, text="Campaña", bg=COLORS["card"], fg=COLORS["text_dim"],
                 font=FONT_LABEL_BOLD, anchor="w").pack(fill="x", pady=(8, 3))
        fila = tk.Frame(card, bg=COLORS["card"])
        fila.pack(fill="x")
        var_campana = tk.StringVar(value=valor_inicial)
        cb_campana = combobox_moderno(fila, textvariable=var_campana, state="readonly", font=FONT_LABEL,
                                  style="MDY.TCombobox")
        cb_campana.pack(side="left", fill="x", expand=True, ipady=3)

        def _refrescar(seleccionar=None):
            if campanas_permitidas is not None:
                nombres = sorted(campanas_permitidas, key=str.lower)
            else:
                nombres = listar_campanas(self.worksheet_campanas)
            cb_campana["values"] = nombres
            if seleccionar:
                var_campana.set(seleccionar)

        def _nueva_campana():
            if self.rol_actual != ROL_MASTER:
                messagebox.showerror("Permiso denegado", "Solo una cuenta Master puede crear campañas.", parent=dlg)
                return
            if self.worksheet_campanas is None:
                self.worksheet_campanas = conectar_hoja_campanas()
            if self.worksheet_campanas is None:
                messagebox.showerror("Sin conexión", "No se pudo conectar con la hoja de campañas.", parent=dlg)
                return
            nombre = simpledialog.askstring("Nueva campaña", "Nombre de la nueva campaña:", parent=dlg)
            if not nombre or not nombre.strip():
                return
            if crear_campana(self.worksheet_campanas, nombre.strip()):
                self._escribir_campana_supabase(nombre.strip())
                _refrescar(seleccionar=nombre.strip())
            else:
                messagebox.showwarning("Campaña existente",
                                       "Esa campaña ya existe (o no se pudo crear).", parent=dlg)
        btn_nueva_campana = ctk.CTkButton(fila, text="+", width=32, height=32, corner_radius=8,
                                          fg_color=COLORS["accent"], hover_color=COLORS.get("accent2", COLORS["accent_hover"]),
                                          command=_nueva_campana)
        btn_nueva_campana.pack(side="left", padx=(6, 0))
        if self.rol_actual != ROL_MASTER or bloqueada:
            btn_nueva_campana.configure(state="disabled")
        if self.rol_actual != ROL_MASTER:
            tk.Label(card, text="Solo una cuenta Master puede crear campañas nuevas.",
                     bg=COLORS["card"], fg=COLORS["text_muted"], font=("Archivo", 8)).pack(anchor="w", pady=(2, 0))
        if self.worksheet_campanas is None:
            tk.Label(card, text="Sin conexión a la hoja de campañas - el valor actual se conserva tal cual.",
                     bg=COLORS["card"], fg=COLORS["warning"], font=("Archivo", 8), wraplength=300).pack(anchor="w", pady=(2, 0))
        _refrescar()
        if valor_inicial:
            var_campana.set(valor_inicial)
        if bloqueada:
            cb_campana.configure(state="disabled")
            tk.Label(card, text="Solo puedes crear/editar cuentas de esta campaña.",
                     bg=COLORS["card"], fg=COLORS["text_muted"], font=("Archivo", 8)).pack(anchor="w", pady=(2, 0))
        return var_campana

    def _construir_selector_multi_campanas(self, card, valores_iniciales=None):
        """Multi-seleccion de campanas de vista para un Ejecutivo/Supervisor
        especifico - exclusiva del rol Master (el unico que puede llamar a
        esto, ver dialogo_agente). Vacio = sin restriccion, ese usuario ve
        lo de siempre segun su rol (Ejecutivo=todas, Supervisor=la suya).
        Devuelve una funcion sin argumentos que entrega la lista de
        campanas actualmente tildadas."""
        if self.worksheet_campanas is None:
            self.worksheet_campanas = conectar_hoja_campanas()
        nombres = listar_campanas(self.worksheet_campanas)
        iniciales = {c.strip().lower() for c in (valores_iniciales or [])}
        tk.Label(card, text="Campañas de vista asignadas (solo Supervisor/Ejecutivo; vacío = sin restricción)",
                 bg=COLORS["card"], fg=COLORS["text_dim"], font=FONT_LABEL,
                 wraplength=300, justify="left", anchor="w").pack(fill="x", pady=(10, 3))
        marco = tk.Frame(card, bg=COLORS["card_alt"], height=110)
        marco.pack(fill="x")
        marco.pack_propagate(False)
        lista = ctk.CTkScrollableFrame(marco, fg_color=COLORS["card_alt"], corner_radius=8)
        lista.pack(fill="both", expand=True, padx=2, pady=2)
        variables = {}
        for nombre in nombres:
            var = tk.BooleanVar(value=nombre.strip().lower() in iniciales)
            tk.Checkbutton(lista, text=nombre, variable=var, bg=COLORS["card_alt"], fg=COLORS["text"],
                          selectcolor=COLORS["card_alt"], activebackground=COLORS["card_alt"],
                          anchor="w", font=FONT_LABEL).pack(fill="x", anchor="w")
            variables[nombre] = var
        if not nombres:
            tk.Label(lista, text="No hay campañas creadas todavía.", bg=COLORS["card_alt"],
                     fg=COLORS["text_muted"], font=FONT_SMALL).pack(anchor="w", padx=4, pady=4)
        return lambda: [nombre for nombre, var in variables.items() if var.get()]

    def abrir_gestion_agentes(self):
        if self.worksheet_agentes is None:
            messagebox.showerror("Sin conexión", "No se pudo conectar con la hoja de agentes.")
            return
        win = tk.Toplevel(self.root)
        win.title("Gestión de Agentes - MDY Call Reminder")
        win.configure(bg=COLORS["bg"])
        configurar_ventana(win, 760, 520, centrar_en=self.root)
        win.grab_set()
        win.transient(self.root)
        encabezado_ventana(win, "user", "Gestion de agentes", "Usuarios y contraseñas de los agentes")
        style = ttk.Style(win)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("Agentes.Treeview", background=COLORS["card"], fieldbackground=COLORS["card"],
                        foreground=COLORS["text"], rowheight=26, borderwidth=0, font=FONT_LABEL)
        # El mockup pinta el encabezado de tabla con fondo #F4F8F5 (no
        # blanco), texto en mayusculas color text_dim (no el oscuro de
        # siempre) - antes calzaba en tamano/negrita pero no en color/caja.
        style.configure("Agentes.Treeview.Heading", background=COLORS["bg"], foreground=COLORS["text_dim"],
                        font=FONT_LABEL_BOLD, relief="flat")
        style.map("Agentes.Treeview", background=[("selected", COLORS["card_selected"])])
        cols = ("usuario", "nombre", "campana", "fecha", "debe_cambiar", "rol")
        # Borde sutil de 1px alrededor de la tabla, como el mockup
        # (border:1px solid #DCE7DE) - antes la tabla iba sin ningun borde.
        marco_tabla = tk.Frame(win, bg=COLORS["border"])
        marco_tabla.pack(fill="both", expand=True, padx=18, pady=(0, 10))
        interior_tabla = tk.Frame(marco_tabla, bg=COLORS["card"])
        interior_tabla.pack(fill="both", expand=True, padx=1, pady=1)
        tabla = ttk.Treeview(interior_tabla, columns=cols, show="headings", style="Agentes.Treeview", height=14)
        encabezados = {"usuario": "Usuario", "nombre": "Nombre del Agente", "campana": "Campaña",
                       "fecha": "Fecha de Alta", "debe_cambiar": "Debe Cambiar Clave", "rol": "Rol"}
        anchos = {"usuario": 110, "nombre": 160, "campana": 110, "fecha": 130, "debe_cambiar": 100, "rol": 90}
        for c in cols:
            tabla.heading(c, text=encabezados[c].upper())
            tabla.column(c, width=anchos[c], anchor="w")
        tabla.pack(fill="both", expand=True)
        def refrescar_tabla():
            tabla.delete(*tabla.get_children())
            for registro in listar_agentes(self.worksheet_agentes, campana=self._campana_activa()):
                # Un perfil Master solo lo ve/gestiona otra cuenta Master -
                # ni Ejecutivo ni Supervisor pueden verlo en esta tabla,
                # aunque su campana (si tuviera) calzara con el filtro.
                if rol_de_registro(registro) == ROL_MASTER and self.rol_actual != ROL_MASTER:
                    continue
                tabla.insert("", "end", values=(
                    registro.get("Usuario", ""), registro.get("Nombre del Agente", ""),
                    registro.get("Campana", ""), registro.get("Fecha de Alta", ""),
                    registro.get("Debe Cambiar Clave", ""), rol_de_registro(registro)))
        refrescar_tabla()
        def usuario_seleccionado():
            sel = tabla.selection()
            if not sel:
                messagebox.showinfo("Selección requerida", "Selecciona un agente.", parent=win)
                return None
            return tabla.item(sel[0], "values")[0]
        def dialogo_agente(modo, registro=None, fila=None):
            dlg = tk.Toplevel(win)
            dlg.title("Nuevo agente" if modo == "nuevo" else "Editar agente")
            dlg.configure(bg=COLORS["bg"])
            configurar_ventana(dlg, 380, 560, ancho_min=340, alto_min=460, centrar_en=win)
            dlg.grab_set()
            dlg.transient(win)
            card = tk.Frame(dlg, bg=COLORS["card"], padx=20, pady=18)
            card.pack(fill="both", expand=True, padx=16, pady=16)
            def campo(etiqueta, valor="", solo_lectura=False):
                tk.Label(card, text=etiqueta, bg=COLORS["card"], fg=COLORS["text_dim"],
                         font=FONT_LABEL_BOLD, anchor="w").pack(fill="x", pady=(8, 3))
                # fondo_blanco=True: el mockup pinta estos campos blancos
                # con borde (no con el relleno tenido de siempre).
                e = campo_entry_moderno(card, ancho=28, fondo_blanco=True)
                e.insert(0, valor)
                if solo_lectura:
                    e.configure(state="disabled")
                e.pack(fill="x", ipady=5)
                return e
            e_usuario = campo("Usuario", registro.get("Usuario", "") if registro else "",
                              solo_lectura=(modo == "editar"))
            e_nombre = campo("Nombre del Agente", registro.get("Nombre del Agente", "") if registro else "")
            # Alcance de campana segun quien esta creando/editando: un
            # Supervisor solo trabaja dentro de sus campanas (la suya
            # propia, o las que el Master le haya asignado); un Ejecutivo
            # restringido por el Master solo ve sus campanas asignadas en
            # el desplegable; Master no tiene restriccion. Al editar un
            # agente ya existente se muestra su campana actual (la tabla ya
            # garantiza que esta dentro del alcance de quien edita).
            campanas_permitidas, campana_bloqueada, valor_por_defecto = self._alcance_campana_creacion()
            valor_inicial_campana = registro.get("Campana", "") if registro else valor_por_defecto
            var_campana = self._construir_selector_campana(
                card, dlg, valor_inicial_campana,
                campanas_permitidas=campanas_permitidas, bloqueada=campana_bloqueada)
            etiqueta_clave = "Contraseña genérica inicial" if modo == "nuevo" else "Nueva contraseña (opcional)"
            e_clave = campo(etiqueta_clave, "")
            e_clave.configure(show="*")
            tk.Label(card, text="El agente deberá cambiarla en su próximo inicio de sesión.",
                     bg=COLORS["card"], fg=COLORS["text_muted"], font=("Archivo", 8), wraplength=300).pack(anchor="w", pady=(2, 0))
            tk.Label(card, text="Rol", bg=COLORS["card"], fg=COLORS["text_dim"],
                     font=FONT_LABEL_BOLD, anchor="w").pack(fill="x", pady=(10, 3))
            valores_rol = ([ROL_AGENTE, ROL_SUPERVISOR, ROL_EJECUTIVO, ROL_MASTER]
                          if self.rol_actual == ROL_MASTER else [ROL_AGENTE, ROL_SUPERVISOR])
            var_rol = tk.StringVar(value=rol_de_registro(registro) if registro else ROL_AGENTE)
            cb_rol = combobox_moderno(card, textvariable=var_rol, values=valores_rol,
                                  state="readonly", font=FONT_LABEL, style="MDY.TCombobox")
            cb_rol.pack(fill="x", ipady=3)
            obtener_campanas_asignadas = None
            if self.rol_actual == ROL_MASTER:
                obtener_campanas_asignadas = self._construir_selector_multi_campanas(
                    card, campanas_asignadas_de_registro(registro) if registro else [])
            def guardar_dialogo():
                usuario = e_usuario.get().strip()
                nombre = e_nombre.get().strip()
                campana_v = var_campana.get().strip()
                clave = e_clave.get().strip()
                rol_v = var_rol.get()
                if not usuario or not nombre or (rol_v not in (ROL_EJECUTIVO, ROL_MASTER) and not campana_v):
                    messagebox.showwarning("Validación", "Usuario, nombre y campaña son obligatorios.", parent=dlg)
                    return
                if rol_v in (ROL_EJECUTIVO, ROL_MASTER) and self.rol_actual != ROL_MASTER:
                    messagebox.showerror("Permiso denegado",
                                         "Solo una cuenta Master puede crear o editar cuentas Ejecutivo o Master.",
                                         parent=dlg)
                    return
                # Defensa en profundidad: el desplegable ya restringe esto
                # (bloqueado o con opciones limitadas), pero se revalida aca
                # por si acaso.
                if campana_bloqueada and campana_v != valor_por_defecto:
                    messagebox.showerror("Permiso denegado",
                                         "Solo puedes crear/editar cuentas de tu(s) campaña(s) asignada(s).",
                                         parent=dlg)
                    return
                if (campanas_permitidas is not None
                        and campana_v.lower() not in {c.strip().lower() for c in campanas_permitidas}):
                    messagebox.showerror("Permiso denegado",
                                         "Solo puedes crear/editar cuentas de tus campañas asignadas.", parent=dlg)
                    return
                if registro is not None and rol_de_registro(registro) == ROL_MASTER and self.rol_actual != ROL_MASTER:
                    messagebox.showerror("Permiso denegado",
                                         "Solo una cuenta Master puede modificar un perfil Master.", parent=dlg)
                    return
                campanas_asignadas_v = obtener_campanas_asignadas() if obtener_campanas_asignadas else None
                if modo == "nuevo":
                    if not clave:
                        messagebox.showwarning("Validación", "Define una contraseña genérica inicial.", parent=dlg)
                        return
                    fila_existente, _ = buscar_agente(self.worksheet_agentes, usuario)
                    if fila_existente is not None:
                        messagebox.showerror("Usuario existente", "Ya existe un agente con ese usuario.", parent=dlg)
                        return
                    ok = crear_agente(self.worksheet_agentes, usuario, nombre, campana_v, clave, rol=rol_v,
                                      campanas_asignadas=campanas_asignadas_v)
                    if ok:
                        self._escribir_agente_supabase_crear(usuario, nombre, campana_v, clave, rol_v,
                                                             campanas_asignadas_v)
                        messagebox.showinfo("Agente creado",
                                            f"Agente creado.\nUsuario: {usuario}\nContrasena: {clave}\nRol: {rol_v}",
                                            parent=win)
                    else:
                        messagebox.showerror("Error", "No se pudo crear el agente.", parent=dlg)
                else:
                    ok = actualizar_agente(self.worksheet_agentes, fila, nombre=nombre, campana=campana_v,
                                           password_plano=(clave if clave else None),
                                           debe_cambiar=("Si" if clave else None), rol=rol_v,
                                           campanas_asignadas=campanas_asignadas_v)
                    if ok:
                        self._escribir_agente_supabase_actualizar(usuario, nombre=nombre, campana=campana_v,
                                                                  password_plano=(clave if clave else None),
                                                                  debe_cambiar=(True if clave else None),
                                                                  rol=rol_v, campanas_asignadas=campanas_asignadas_v)
                    if ok and clave:
                        messagebox.showinfo("Contraseña restablecida",
                                            f"Nueva contraseña para {usuario}: {clave}", parent=win)
                if ok:
                    refrescar_tabla()
                    dlg.destroy()
                elif modo != "nuevo":
                    messagebox.showerror("Error", "No se pudo actualizar el agente.", parent=dlg)
            # El mockup pone "Cancelar" + el boton principal lado a lado,
            # cada uno ocupando la mitad - antes solo estaba "Guardar" a
            # todo el ancho.
            fila_botones_dlg = tk.Frame(card, bg=COLORS["card"])
            fila_botones_dlg.pack(pady=(16, 0), fill="x")
            boton_moderno(fila_botones_dlg, "Cancelar", dlg.destroy, primario=False, ancho=12).pack(
                side="left", fill="x", expand=True, padx=(0, 5))
            boton_moderno(fila_botones_dlg, "Guardar", guardar_dialogo, primario=True, ancho=12, icono="check").pack(
                side="left", fill="x", expand=True, padx=(5, 0))
            _finalizar_tamano_ventana(dlg, centrar_en=win)
        def nuevo_agente():
            dialogo_agente("nuevo")
        def editar_agente():
            usuario = usuario_seleccionado()
            if not usuario:
                return
            fila, registro = buscar_agente(self.worksheet_agentes, usuario)
            if registro is None:
                messagebox.showerror("Error", "No se encontró el agente.", parent=win)
                return
            if rol_de_registro(registro) == ROL_MASTER and self.rol_actual != ROL_MASTER:
                messagebox.showerror("Permiso denegado",
                                     "Solo una cuenta Master puede ver o modificar un perfil Master.", parent=win)
                return
            dialogo_agente("editar", registro=registro, fila=fila)
        def eliminar_agente_seleccionado():
            if self.rol_actual != ROL_MASTER:
                messagebox.showerror("Permiso denegado", "Solo una cuenta Master puede eliminar usuarios.", parent=win)
                return
            usuario = usuario_seleccionado()
            if not usuario:
                return
            if not messagebox.askyesno("Confirmar eliminación", f"Eliminar al agente '{usuario}'?", parent=win):
                return
            fila, _ = buscar_agente(self.worksheet_agentes, usuario)
            if fila and eliminar_agente(self.worksheet_agentes, fila):
                self._escribir_agente_supabase_eliminar(usuario)
                refrescar_tabla()
            else:
                messagebox.showerror("Error", "No se pudo eliminar el agente.", parent=win)
        botonera = tk.Frame(win, bg=COLORS["bg"])
        botonera.pack(fill="x", padx=18, pady=(0, 16))
        boton_moderno(botonera, "+ Nuevo agente", nuevo_agente, primario=True, ancho=18).pack(side="left", padx=(0, 6))
        boton_moderno(botonera, "Editar / Restablecer clave", editar_agente, primario=False, ancho=24).pack(side="left", padx=6)
        btn_eliminar = boton_moderno(botonera, "Eliminar", eliminar_agente_seleccionado,
                                     primario=False, peligro=True, ancho=14)
        btn_eliminar.pack(side="left", padx=6)
        if self.rol_actual != ROL_MASTER:
            btn_eliminar.btn_interno.configure(state="disabled")
        boton_moderno(botonera, "Refrescar", refrescar_tabla, primario=False, ancho=14, icono="refresh").pack(side="left", padx=6)
        _finalizar_tamano_ventana(win, centrar_en=self.root)

    # -------------------------------------------------
    # AGENTES CONECTADOS / CONFIGURACION MASIVA
    # -------------------------------------------------
    def abrir_agentes_conectados(self):
        """Lista los agentes conectados ahora mismo (latido reciente en
        ESTADO_EN_VIVO, respetando el alcance de campana de quien la abre),
        con casillas de seleccion, para poder aplicarles configuracion en
        masa sin entrar maquina por maquina."""
        if self.worksheet_estado_en_vivo is None:
            self.worksheet_estado_en_vivo = conectar_hoja_estado_en_vivo()
        if self.worksheet_estado_en_vivo is None:
            messagebox.showerror("Sin conexión", "No se pudo conectar con la hoja de estado en vivo.")
            return
        win = tk.Toplevel(self.root)
        win.title("Agentes conectados - MDY Call Reminder")
        win.configure(bg=COLORS["bg"])
        # +80px de margen real - ver comentario analogo en
        # _abrir_panel_configuracion (capturas reales de Windows mostraban
        # el boton "Aplicar configuracion a seleccionados" cortado).
        configurar_ventana(win, 480, 640, ancho_min=420, alto_min=480, centrar_en=self.root)
        win.grab_set()
        win.transient(self.root)
        encabezado_ventana(win, "phone", "Agentes conectados",
                           "Selecciona a quien aplicarle una configuración")

        # El pie (footer con "Aplicar configuracion...") y la botonera
        # (Refrescar + contador) se empacan ANTES que marco_lista (el area
        # con expand=True) - el orden de pack() importa: si el area
        # expandible se empaca primero, en una ventana chica se queda con
        # todo el espacio disponible y deja a estos 2 sin lugar (se ven
        # "mordidos"/sin altura) por mas que uno la agrande despues, porque
        # el contenido interno sigue empacado en el mismo orden. Empacando
        # estos con side="bottom" PRIMERO se les reserva su espacio fijo
        # (siempre visibles), y recien despues el resto de la ventana
        # (marco_lista, expand=True) se queda con lo que sobra.
        # ALTURA_FOOTER_BOTON: ver comentario igual en _abrir_panel_configuracion
        # - un height=58 fijo le cortaba las esquinas de abajo al boton
        # "Aplicar configuracion a seleccionados".
        footer = tk.Frame(win, bg=COLORS["status_bar"], height=ALTURA_FOOTER_BOTON)
        footer.pack(fill="x", side="bottom")
        footer.pack_propagate(False)
        botonera = tk.Frame(win, bg=COLORS["bg"])
        botonera.pack(fill="x", padx=18, pady=(0, 6), side="bottom")

        marco_lista = tk.Frame(win, bg=COLORS["bg"])
        marco_lista.pack(fill="both", expand=True, padx=18, pady=(0, 8))
        # height=1: CTkScrollableFrame por defecto pide 200px propios, lo que
        # en una ventana chica le "roba" espacio al footer de abajo (boton
        # "Aplicar configuracion...") hasta dejarlo cortado - al pedir solo
        # 1px de minimo, sigue creciendo igual con fill="both"+expand=True
        # cuando hay lugar, pero ya no compite por espacio que necesita el footer.
        lista = ctk.CTkScrollableFrame(marco_lista, fg_color=COLORS["card"], corner_radius=14, height=1)
        lista.pack(fill="both", expand=True)

        lbl_vacio = tk.Label(lista, text="Cargando...", bg=COLORS["card"], fg=COLORS["text_muted"],
                             font=FONT_LABEL)
        lbl_vacio.pack(anchor="w", padx=10, pady=10)

        variables_agentes = {}  # usuario -> (BooleanVar, texto para mostrar)
        var_todos = tk.BooleanVar(value=False)

        # lbl_contador va DENTRO de botonera (antes quedaba mal colgado
        # como hijo directo de win, lo que ademas rompia el orden de
        # empacado de arriba) - visualmente sigue yendo al lado de
        # "Refrescar", como siempre.
        lbl_contador = tk.Label(botonera, text="0 seleccionados", bg=COLORS["bg"], fg=COLORS["text_dim"], font=FONT_SMALL)

        def _actualizar_contador():
            total = sum(1 for v, _ in variables_agentes.values() if v.get())
            lbl_contador.configure(text=f"{total} seleccionado(s)")

        def _alternar_todos():
            for v, _ in variables_agentes.values():
                v.set(var_todos.get())
            _actualizar_contador()

        # before=marco_lista: chk_todos_fila se muestra/oculta dinamicamente
        # (pack()/pack_forget() en cargar()) - sin before=, cada vez que se
        # vuelve a mostrar quedaria agregada AL FINAL de la lista de empacado
        # (despues de marco_lista, que ya tiene expand=True), y volveria a
        # competir por espacio con la ventana chica en vez de tener su lugar
        # fijo arriba de la lista, como corresponde visualmente.
        chk_todos_fila = tk.Frame(win, bg=COLORS["bg"])
        chk_todos_fila.pack(fill="x", padx=18, pady=(0, 4), before=marco_lista)
        tk.Checkbutton(chk_todos_fila, text="Seleccionar todos", variable=var_todos, command=_alternar_todos,
                      bg=COLORS["bg"], fg=COLORS["text"], activebackground=COLORS["bg"],
                      selectcolor=COLORS["card"], font=FONT_LABEL).pack(side="left")
        chk_todos_fila.pack_forget()  # se muestra recien cuando hay resultados (ver cargar())

        def cargar():
            for w in lista.winfo_children():
                w.destroy()
            variables_agentes.clear()
            var_todos.set(False)
            campana = self._campana_activa()
            estados = listar_estado_en_vivo(self.worksheet_estado_en_vivo, campana=campana)
            conectados = [e for e in estados if self._agente_conectado_ahora(e)]
            conectados.sort(key=lambda e: str(e.get("Nombre del agente", "") or e.get("Usuario", "")).lower())
            if not conectados:
                chk_todos_fila.pack_forget()
                tk.Label(lista, text="No hay agentes conectados en este momento.", bg=COLORS["card"],
                         fg=COLORS["text_muted"], font=FONT_LABEL, wraplength=380,
                         justify="left").pack(anchor="w", padx=10, pady=10)
                _actualizar_contador()
                return
            chk_todos_fila.pack(fill="x", padx=18, pady=(0, 4), before=marco_lista)
            for e in conectados:
                usuario = str(e.get("Usuario", "")).strip()
                if not usuario:
                    continue
                nombre = e.get("Nombre del agente", "") or usuario
                en_mute = str(e.get("En mute", "")).strip().lower() in ("si", "sí", "yes", "true")
                fila = tk.Frame(lista, bg=COLORS["card"])
                fila.pack(fill="x", padx=4, pady=2)
                var = tk.BooleanVar(value=False)
                tk.Checkbutton(fila, variable=var, command=_actualizar_contador, bg=COLORS["card"],
                              activebackground=COLORS["card"], selectcolor=COLORS["card_alt"]).pack(side="left")
                texto = f"{nombre} ({usuario}) - {e.get('Campana', '')}"
                if en_mute:
                    texto += "  •  en mute"
                tk.Label(fila, text=texto, bg=COLORS["card"], fg=COLORS["text"], font=FONT_LABEL,
                         anchor="w").pack(side="left", fill="x", expand=True, padx=(2, 0))
                variables_agentes[usuario] = (var, texto)
            _actualizar_contador()
        cargar()

        def _aplicar():
            seleccionados = [u for u, (v, _) in variables_agentes.items() if v.get()]
            if not seleccionados:
                messagebox.showwarning("Selección requerida", "Selecciona al menos un agente conectado.", parent=win)
                return
            self._abrir_aplicar_configuracion_masiva(seleccionados, win)

        # botonera/footer ya se empacaron mas arriba (antes de marco_lista,
        # a proposito - ver comentario en su creacion); aca solo se agregan
        # los widgets de contenido adentro.
        boton_moderno(botonera, "Refrescar", cargar, primario=False, ancho=14, icono="refresh").pack(side="left")
        lbl_contador.pack(side="left", padx=10)
        boton_moderno(footer, "Aplicar configuración a seleccionados", _aplicar,
                     primario=True, ancho=30, icono="settings").pack(pady=11, padx=20, fill="x")

    def _abrir_aplicar_configuracion_masiva(self, usuarios, ventana_padre):
        """Dialogo para elegir, CAMPO POR CAMPO, que valores de
        mdy_config.json empujar a los agentes en 'usuarios' (conectados
        ahora). Cada campo tiene su propio checkbox 'incluir' - solo se
        envian los marcados; lo que no se marca queda tal cual estaba en
        cada agente. El valor de partida de cada campo es el de esta misma
        sesion, editable antes de aplicar. El envio en si solo deja la fila
        pendiente en la hoja CONFIG_REMOTA; cada agente la aplica sola en
        su proximo sondeo (ver _verificar_config_remota)."""
        def _campo_incluible_numero(parent, etiqueta, valor_actual):
            fila = tk.Frame(parent, bg=COLORS["card"])
            fila.pack(fill="x", pady=4)
            var_incluir = tk.BooleanVar(value=False)
            tk.Checkbutton(fila, variable=var_incluir, bg=COLORS["card"],
                          activebackground=COLORS["card"], selectcolor=COLORS["card_alt"]).pack(side="left")
            tk.Label(fila, text=etiqueta, bg=COLORS["card"], fg=COLORS["text"], font=FONT_LABEL,
                     anchor="w", wraplength=250, justify="left").pack(side="left", padx=(4, 8), fill="x", expand=True)
            e = campo_entry_moderno(fila, ancho=8)
            e.insert(0, str(valor_actual))
            e.pack(side="right", ipady=3)
            return var_incluir, e

        def _campo_incluible_bool(parent, etiqueta, valor_actual):
            fila = tk.Frame(parent, bg=COLORS["card"])
            fila.pack(fill="x", pady=6)
            var_incluir = tk.BooleanVar(value=False)
            tk.Checkbutton(fila, variable=var_incluir, bg=COLORS["card"],
                          activebackground=COLORS["card"], selectcolor=COLORS["card_alt"]).pack(side="left")
            tk.Label(fila, text=etiqueta, bg=COLORS["card"], fg=COLORS["text"], font=FONT_LABEL,
                     anchor="w", wraplength=250, justify="left").pack(side="left", padx=(4, 8), fill="x", expand=True)
            var_valor = tk.BooleanVar(value=valor_actual)
            switch_moderno(fila, var_valor, bg_exterior=COLORS["card"]).pack(side="right")
            return var_incluir, var_valor

        def _campo_incluible_texto(parent, etiqueta, valor_actual):
            fila = tk.Frame(parent, bg=COLORS["card"])
            fila.pack(fill="x", pady=6)
            var_incluir = tk.BooleanVar(value=False)
            tk.Checkbutton(fila, variable=var_incluir, bg=COLORS["card"],
                          activebackground=COLORS["card"], selectcolor=COLORS["card_alt"]).pack(side="left", anchor="n")
            col = tk.Frame(fila, bg=COLORS["card"])
            col.pack(side="left", fill="x", expand=True, padx=(4, 0))
            tk.Label(col, text=etiqueta, bg=COLORS["card"], fg=COLORS["text"], font=FONT_LABEL,
                     anchor="w").pack(fill="x")
            e = campo_entry_moderno(col, ancho=24)
            e.insert(0, str(valor_actual or ""))
            e.pack(fill="x", ipady=3, pady=(2, 0))
            return var_incluir, e

        def _campo_incluible_sensibilidad(parent, etiqueta, valor_actual, n_barras=10, minimo=0.001, maximo=0.05):
            def _valor_a_nivel(v):
                v = max(minimo, min(maximo, v))
                ratio = math.log(v / maximo) / math.log(minimo / maximo)
                return max(1, min(n_barras, round(1 + ratio * (n_barras - 1))))
            def _nivel_a_valor(nivel):
                ratio = (nivel - 1) / (n_barras - 1)
                return maximo * (minimo / maximo) ** ratio
            bloque = tk.Frame(parent, bg=COLORS["card"])
            bloque.pack(fill="x", pady=6)
            fila_top = tk.Frame(bloque, bg=COLORS["card"])
            fila_top.pack(fill="x")
            var_incluir = tk.BooleanVar(value=False)
            tk.Checkbutton(fila_top, variable=var_incluir, bg=COLORS["card"],
                          activebackground=COLORS["card"], selectcolor=COLORS["card_alt"]).pack(side="left")
            tk.Label(fila_top, text=etiqueta, bg=COLORS["card"], fg=COLORS["text"], font=FONT_LABEL,
                     anchor="w").pack(side="left", padx=(4, 0))
            estado = {"nivel": _valor_a_nivel(valor_actual)}
            fila_barras = tk.Frame(bloque, bg=COLORS["card"])
            fila_barras.pack(anchor="w", pady=(4, 0), padx=(24, 0))
            barras = []
            def _repintar():
                for i, b in enumerate(barras, start=1):
                    b.configure(bg=COLORS["accent"] if i <= estado["nivel"] else COLORS["border_light"])
            def _elegir(nivel):
                estado["nivel"] = nivel
                _repintar()
            for i in range(1, n_barras + 1):
                alto = 7 + i * 2
                b = tk.Frame(fila_barras, bg=COLORS["border_light"], width=11, height=alto, cursor="hand2")
                b.pack(side="left", padx=1, anchor="s")
                b.pack_propagate(False)
                b.bind("<Button-1>", lambda _e, n=i: _elegir(n))
                barras.append(b)
            _repintar()
            class _ControlBarras:
                def get(self):
                    return _nivel_a_valor(estado["nivel"])
            return var_incluir, _ControlBarras()

        dlg = tk.Toplevel(ventana_padre)
        dlg.title(f"Aplicar configuración a {len(usuarios)} agente(s)")
        dlg.configure(bg=COLORS["bg"])
        # +60px de margen real - ver comentario en _abrir_panel_configuracion.
        configurar_ventana(dlg, 460, 700, ancho_min=400, alto_min=500, centrar_en=ventana_padre)
        dlg.grab_set()
        dlg.transient(ventana_padre)
        encabezado_ventana(dlg, "settings", "Aplicar configuración",
                           f"Solo se aplican los campos marcados, a {len(usuarios)} agente(s) conectado(s)")

        # ALTURA_FOOTER_BOTON: ver comentario igual en _abrir_panel_configuracion
        # - un height=58 fijo le cortaba las esquinas de abajo al boton
        # "Aplicar a seleccionados".
        footer = tk.Frame(dlg, bg=COLORS["status_bar"], height=ALTURA_FOOTER_BOTON)
        footer.pack(fill="x", side="bottom")
        footer.pack_propagate(False)

        body_wrap = tk.Frame(dlg, bg=COLORS["bg"])
        body_wrap.pack(fill="both", expand=True)
        canvas_scroll = tk.Canvas(body_wrap, bg=COLORS["bg"], highlightthickness=0)
        scrollbar = BarraDesplazamiento(body_wrap, orient="vertical", command=canvas_scroll.yview,
                                        bg_exterior=COLORS["bg"])
        contenedor = tk.Frame(canvas_scroll, bg=COLORS["bg"])
        contenedor.bind("<Configure>", lambda e: canvas_scroll.configure(scrollregion=canvas_scroll.bbox("all")))
        _id_canvas = canvas_scroll.create_window((0, 0), window=contenedor, anchor="nw")
        canvas_scroll.bind("<Configure>", lambda e: canvas_scroll.itemconfig(_id_canvas, width=e.width))
        canvas_scroll.configure(yscrollcommand=scrollbar.set)
        canvas_scroll.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        def _rueda_mouse(event):
            canvas_scroll.yview_scroll(int(-1 * (event.delta / 120)), "units")
        canvas_scroll.bind_all("<MouseWheel>", _rueda_mouse)

        card_ext, card = tarjeta_redondeada(contenedor, COLORS["bg"], COLORS["card"], radio=16)
        card_ext.pack(fill="x", padx=16, pady=12)
        interior = tk.Frame(card, bg=COLORS["card"], padx=16, pady=12)
        interior.pack(fill="x")
        tk.Label(interior, text="Marca solo los campos que quieres empujar; el resto queda igual en cada agente.",
                 bg=COLORS["card"], fg=COLORS["text_dim"], font=FONT_SMALL, wraplength=380,
                 justify="left").pack(anchor="w", pady=(0, 10))

        inc_primera, e_primera = _campo_incluible_numero(interior, "Primera alerta (segundos)", self.cfg["primera_alerta_seg"])
        inc_critico, e_critico = _campo_incluible_numero(interior, "Tiempo crítico (segundos)", self.cfg["tiempo_critico_seg"])
        inc_loop, e_loop = _campo_incluible_numero(interior, "Repetir alerta crítica cada (segundos)",
                                                   self.cfg.get("loop_alerta_critica_seg", 30))
        inc_gracia, e_gracia = _campo_incluible_numero(interior, "Espera antes de contar (segundos)",
                                                       self.cfg.get("tiempo_espera_inicio_conteo", 10))
        inc_mute_primera, e_mute_primera = _campo_incluible_numero(interior, "Mute - primera alerta (segundos)",
                                                                   self.cfg.get("mute_primera_alerta_seg", 120))
        inc_mute_critico, e_mute_critico = _campo_incluible_numero(interior, "Mute - tiempo crítico (segundos)",
                                                                   self.cfg.get("mute_tiempo_critico_seg", 300))
        inc_mute_loop, e_mute_loop = _campo_incluible_numero(interior, "Mute - repetir crítica cada (segundos)",
                                                             self.cfg.get("mute_loop_alerta_critica_seg", 15))
        inc_verde, e_verde = _campo_incluible_numero(interior, "Semaforo verde (minutos)",
                                                     self.cfg.get("semaforo_verde_min", 30))
        inc_amarillo, e_amarillo = _campo_incluible_numero(interior, "Semaforo amarillo (minutos)",
                                                           self.cfg.get("semaforo_amarillo_min", 0))
        inc_sens_agente, ctrl_sens_agente = _campo_incluible_sensibilidad(
            interior, "Sensibilidad de voz del agente", self.cfg.get("umbral_silencio", 0.012))
        inc_sens_cliente, ctrl_sens_cliente = _campo_incluible_sensibilidad(
            interior, "Sensibilidad de voz del cliente", self.cfg.get("umbral_silencio_cliente", self.cfg.get("umbral_silencio", 0.012)))
        inc_audifono, var_audifono = _campo_incluible_bool(interior, "Detectar audifono (evitar falsas alertas)",
                                                           self.cfg.get("usar_deteccion_audifono", True))
        inc_popup, var_popup = _campo_incluible_bool(interior, "Pop-up activado", self.cfg["popup_activado"])
        inc_sonido, var_sonido = _campo_incluible_bool(interior, "Sonido activado", self.cfg["sonido_activado"])
        inc_vibra, var_vibra = _campo_incluible_bool(interior, "Vibracion activada", self.cfg["vibracion_activada"])
        inc_proceso, e_proceso = _campo_incluible_texto(interior, "Proceso a monitorear", self.cfg["proceso_monitoreado"])
        inc_url, e_url = _campo_incluible_texto(interior, "Ventana/URL permitida", self.cfg["url_permitida"])
        inc_auto, var_auto = _campo_incluible_bool(interior, "Inicio automático con Windows",
                                                   self.cfg.get("autoarranque", True))
        tk.Frame(contenedor, bg=COLORS["bg"], height=14).pack(fill="x")

        def _al_cerrar():
            canvas_scroll.unbind_all("<MouseWheel>")
            dlg.destroy()
        dlg.protocol("WM_DELETE_WINDOW", _al_cerrar)

        def _aplicar():
            cambios = {}
            try:
                if inc_primera.get():
                    cambios["primera_alerta_seg"] = int(e_primera.get())
                if inc_critico.get():
                    cambios["tiempo_critico_seg"] = int(e_critico.get())
                if inc_loop.get():
                    cambios["loop_alerta_critica_seg"] = int(e_loop.get())
                if inc_gracia.get():
                    cambios["tiempo_espera_inicio_conteo"] = int(e_gracia.get())
                if inc_mute_primera.get():
                    cambios["mute_primera_alerta_seg"] = int(e_mute_primera.get())
                if inc_mute_critico.get():
                    cambios["mute_tiempo_critico_seg"] = int(e_mute_critico.get())
                if inc_mute_loop.get():
                    cambios["mute_loop_alerta_critica_seg"] = int(e_mute_loop.get())
                if inc_verde.get():
                    cambios["semaforo_verde_min"] = int(e_verde.get())
                if inc_amarillo.get():
                    cambios["semaforo_amarillo_min"] = int(e_amarillo.get())
            except ValueError:
                messagebox.showerror("Error", "Los tiempos deben ser números enteros.", parent=dlg)
                return
            if inc_sens_agente.get():
                cambios["umbral_silencio"] = ctrl_sens_agente.get()
            if inc_sens_cliente.get():
                cambios["umbral_silencio_cliente"] = ctrl_sens_cliente.get()
            if inc_audifono.get():
                cambios["usar_deteccion_audifono"] = var_audifono.get()
            if inc_popup.get():
                cambios["popup_activado"] = var_popup.get()
            if inc_sonido.get():
                cambios["sonido_activado"] = var_sonido.get()
            if inc_vibra.get():
                cambios["vibracion_activada"] = var_vibra.get()
            if inc_proceso.get():
                cambios["proceso_monitoreado"] = e_proceso.get().strip()
            if inc_url.get():
                cambios["url_permitida"] = e_url.get().strip()
            if inc_auto.get():
                cambios["autoarranque"] = var_auto.get()
            if not cambios:
                messagebox.showwarning("Nada seleccionado", "Marca al menos un campo para aplicar.", parent=dlg)
                return
            if not messagebox.askyesno(
                    "Confirmar",
                    f"Se enviara a {len(usuarios)} agente(s) conectado(s):\n\n"
                    + ", ".join(usuarios)
                    + f"\n\n{len(cambios)} campo(s) seleccionado(s). Cada agente lo aplicará solo en los "
                      "próximos segundos. ¿Continuar?",
                    parent=dlg):
                return
            def _trabajo():
                if self.worksheet_config_remota is None:
                    self.worksheet_config_remota = conectar_hoja_config_remota()
                enviados = 0
                if self.worksheet_config_remota is not None:
                    for u in usuarios:
                        if enviar_config_remota(self.worksheet_config_remota, u, cambios):
                            enviados += 1
                            self._escribir_config_remota_supabase_enviar(u, cambios)
                self.root.after(0, lambda: _terminado(enviados))
            def _terminado(enviados):
                _al_cerrar()
                messagebox.showinfo(
                    "Configuración enviada",
                    f"Se envió a {enviados} de {len(usuarios)} agente(s). Cada uno la aplicará sola "
                    "en los próximos segundos.",
                    parent=ventana_padre)
            threading.Thread(target=_trabajo, daemon=True).start()

        boton_moderno(footer, "Aplicar a seleccionados", _aplicar, primario=True, ancho=30,
                     icono="check").pack(pady=11, padx=20, fill="x")

    # -------------------------------------------------
    # MI BITACORA
    # -------------------------------------------------
    def abrir_mi_bitacora(self):
        if self.worksheet_bitacora is None:
            self.worksheet_bitacora = conectar_hoja_bitacora()
        if self.worksheet_bitacora is None:
            messagebox.showerror("Sin conexión", "No se pudo conectar con la hoja de bitácora.")
            return
        win = tk.Toplevel(self.root)
        win.title("Mi Bitácora - MDY Call Reminder")
        win.configure(bg=COLORS["bg"])
        configurar_ventana(win, 900, 560, ancho_min=700, alto_min=420, centrar_en=self.root)
        win.grab_set()
        win.transient(self.root)
        encabezado_ventana(win, "calendar", "Mi bitácora",
                          f"Registros guardados por: {self.nombre_agente or self.usuario}")
        filtros = tk.Frame(win, bg=COLORS["bg"])
        filtros.pack(fill="x", padx=18, pady=(0, 10))
        hoy = date.today()
        var_filtrar_fecha = tk.BooleanVar(value=False)
        var_dia = tk.StringVar(value=str(hoy.day))
        var_mes = tk.StringVar(value=str(hoy.month))
        var_anio = tk.StringVar(value=str(hoy.year))
        tk.Label(filtros, text="Filtrar por fecha:", bg=COLORS["bg"], fg=COLORS["text_dim"],
                 font=FONT_LABEL_BOLD).grid(row=0, column=0, sticky="w", padx=(0, 8))
        chk_fecha = tk.Checkbutton(filtros, variable=var_filtrar_fecha, bg=COLORS["bg"],
                                   activebackground=COLORS["bg"], selectcolor=COLORS["card"])
        chk_fecha.grid(row=0, column=1, sticky="w")
        dias = [str(d) for d in range(1, 32)]
        meses = [str(m) for m in range(1, 13)]
        anios = [str(a) for a in range(hoy.year - 3, hoy.year + 1)]
        cb_dia = combobox_moderno(filtros, textvariable=var_dia, values=dias, width=4, state="readonly")
        cb_mes = combobox_moderno(filtros, textvariable=var_mes, values=meses, width=4, state="readonly")
        cb_anio = combobox_moderno(filtros, textvariable=var_anio, values=anios, width=6, state="readonly")
        cb_dia.grid(row=0, column=2, padx=(2, 2))
        tk.Label(filtros, text="/", bg=COLORS["bg"], fg=COLORS["text_dim"]).grid(row=0, column=3)
        cb_mes.grid(row=0, column=4, padx=(2, 2))
        tk.Label(filtros, text="/", bg=COLORS["bg"], fg=COLORS["text_dim"]).grid(row=0, column=5)
        cb_anio.grid(row=0, column=6, padx=(2, 10))
        def ajustar_dias_disponibles():
            try:
                _, ultimo_dia = calendar_mod.monthrange(int(var_anio.get()), int(var_mes.get()))
            except Exception:
                ultimo_dia = 31
            cb_dia["values"] = [str(d) for d in range(1, ultimo_dia + 1)]
            if int(var_dia.get() or 1) > ultimo_dia:
                var_dia.set(str(ultimo_dia))
        tk.Label(filtros, text="SN de llamada:", bg=COLORS["bg"], fg=COLORS["text_dim"],
                 font=FONT_LABEL_BOLD).grid(row=0, column=7, sticky="w", padx=(10, 8))
        e_filtro_llamante = campo_entry_moderno(filtros, ancho=16)
        e_filtro_llamante.grid(row=0, column=8, padx=(0, 10))
        style = ttk.Style(win)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("Bitacora.Treeview", background=COLORS["card"], fieldbackground=COLORS["card"],
                        foreground=COLORS["text"], rowheight=26, borderwidth=0, font=FONT_LABEL)
        style.configure("Bitacora.Treeview.Heading", background=COLORS["bg_header"], foreground=COLORS["text"],
                        font=FONT_LABEL_BOLD, relief="flat")
        style.map("Bitacora.Treeview", background=[("selected", COLORS["card_selected"])])
        cols = ("guardado", "modificado", "llamante", "customer_id", "motivo", "notas", "solucion")
        encabezados = {"guardado": "Fecha y hora de guardado", "modificado": "Última modificación",
                       "llamante": "SN de llamada", "customer_id": "Customer ID", "motivo": "Motivo de llamada",
                       "notas": "Notas de la llamada", "solucion": "solución"}
        anchos = {"guardado": 140, "modificado": 140, "llamante": 100, "customer_id": 100,
                  "motivo": 140, "notas": 180, "solucion": 140}
        tabla_frame = tk.Frame(win, bg=COLORS["bg"])
        tabla_frame.pack(fill="both", expand=True, padx=18)
        tabla = ttk.Treeview(tabla_frame, columns=cols, show="headings", style="Bitacora.Treeview", height=14)
        for c in cols:
            tabla.heading(c, text=encabezados[c])
            tabla.column(c, width=anchos[c], anchor="w")
        scroll_y = BarraDesplazamiento(tabla_frame, orient="vertical", command=tabla.yview,
                                       bg_exterior=COLORS["bg"])
        tabla.configure(yscrollcommand=scroll_y.set)
        tabla.pack(side="left", fill="both", expand=True)
        scroll_y.pack(side="right", fill="y")
        lbl_vacio = tk.Label(win, text="No hay registros para los filtros seleccionados.",
                             bg=COLORS["bg"], fg=COLORS["text_muted"], font=FONT_LABEL)
        registros_actuales = {}
        def refrescar_tabla():
            tabla.delete(*tabla.get_children())
            registros_actuales.clear()
            lbl_vacio.pack_forget()
            fecha_filtro = None
            if var_filtrar_fecha.get():
                try:
                    fecha_filtro = date(int(var_anio.get()), int(var_mes.get()), int(var_dia.get()))
                except Exception:
                    messagebox.showwarning("Fecha inválida", "La fecha seleccionada no es válida.", parent=win)
                    return
            sn_filtro = e_filtro_llamante.get().strip()
            registros = listar_bitacora_usuario(self.worksheet_bitacora, self.usuario,
                                                fecha=fecha_filtro, sn_llamada=sn_filtro or None)
            for registro in registros:
                iid = str(registro["_fila"])
                tabla.insert("", "end", iid=iid, values=(
                    registro.get("Fecha y hora de guardado", ""),
                    registro.get("Fecha de ultima modificacion", ""),
                    registro.get("SN de llamada", ""),
                    registro.get("Customer ID", ""),
                    registro.get("Motivo de llamada", ""),
                    registro.get("Notas de la llamada", ""),
                    registro.get("solucion", "")))
                registros_actuales[iid] = registro
            if not registros:
                lbl_vacio.pack(anchor="w", padx=18, pady=(4, 0))
        refrescar_tabla()
        def on_cambio_mes_o_anio(_evt=None):
            ajustar_dias_disponibles()
            refrescar_tabla()
        cb_dia.bind("<<ComboboxSelected>>", lambda _e: refrescar_tabla())
        cb_mes.bind("<<ComboboxSelected>>", on_cambio_mes_o_anio)
        cb_anio.bind("<<ComboboxSelected>>", on_cambio_mes_o_anio)
        chk_fecha.config(command=refrescar_tabla)
        e_filtro_llamante.bind("<KeyRelease>", lambda _e: refrescar_tabla())
        def editar_seleccionado():
            sel = tabla.selection()
            if not sel:
                messagebox.showinfo("Selección requerida", "Selecciona un registro.", parent=win)
                return
            registro = registros_actuales.get(sel[0])
            if registro is None:
                return
            dlg = tk.Toplevel(win)
            dlg.title("Editar registro de bitácora")
            dlg.configure(bg=COLORS["bg"])
            configurar_ventana(dlg, 420, 620, ancho_min=360, alto_min=500, centrar_en=win)
            dlg.grab_set()
            dlg.transient(win)
            card = tk.Frame(dlg, bg=COLORS["card"], padx=20, pady=18)
            card.pack(fill="both", expand=True, padx=16, pady=16)
            tk.Label(card, text=f"Guardado: {registro.get('Fecha y hora de guardado', '')}",
                     bg=COLORS["card"], fg=COLORS["text_muted"], font=FONT_LABEL).pack(anchor="w")
            tk.Label(card, text=f"Última modificación: {registro.get('Fecha de ultima modificacion', '')}",
                     bg=COLORS["card"], fg=COLORS["text_muted"], font=FONT_LABEL).pack(anchor="w", pady=(0, 10))
            def campo_simple(etiqueta, valor=""):
                tk.Label(card, text=etiqueta, bg=COLORS["card"], fg=COLORS["text_dim"],
                         font=FONT_LABEL_BOLD, anchor="w").pack(fill="x", pady=(8, 3))
                e = campo_entry_moderno(card, ancho=32)
                e.insert(0, valor)
                e.pack(fill="x", ipady=5)
                return e
            def campo_multilinea(etiqueta, valor="", alto=4):
                tk.Label(card, text=etiqueta, bg=COLORS["card"], fg=COLORS["text_dim"],
                         font=FONT_LABEL_BOLD, anchor="w").pack(fill="x", pady=(8, 3))
                t = campo_texto_transparente(card, COLORS["card"], alto=alto, ancho=32)
                t.insert("1.0", valor)
                t.pack(fill="x")
                return t
            e_llamante = campo_simple("SN de llamada", registro.get("SN de llamada", ""))
            e_customer_id = campo_simple("Customer ID", registro.get("Customer ID", ""))
            e_motivo = campo_simple("Motivo de llamada", registro.get("Motivo de llamada", ""))
            t_notas = campo_multilinea("Notas de la llamada", registro.get("Notas de la llamada", ""), alto=4)
            t_solucion = campo_multilinea("solucion", registro.get("solucion", ""), alto=3)
            def guardar_edicion():
                ok = actualizar_registro_bitacora(self.worksheet_bitacora, registro["_fila"],
                                                  sn_llamada=e_llamante.get(), customer_id=e_customer_id.get(),
                                                  motivo=e_motivo.get(),
                                                  notas=t_notas.get("1.0", "end").strip(),
                                                  remedio=t_solucion.get("1.0", "end").strip())
                if ok:
                    self._escribir_bitacora_supabase_actualizar(registro["_fila"], motivo=e_motivo.get(),
                                                                notas=t_notas.get("1.0", "end").strip(),
                                                                remedio=t_solucion.get("1.0", "end").strip(),
                                                                sn_llamada=e_llamante.get(),
                                                                customer_id=e_customer_id.get())
                    messagebox.showinfo("Bitácora", "Registro actualizado.", parent=win)
                    dlg.destroy()
                    refrescar_tabla()
                else:
                    messagebox.showerror("Error", "No se pudo actualizar el registro.", parent=dlg)
            boton_moderno(card, "Guardar cambios", guardar_edicion, primario=True, ancho=24, icono="check").pack(pady=(16, 0), fill="x")
            _finalizar_tamano_ventana(dlg, centrar_en=win)
        tabla.bind("<Double-1>", lambda _e: editar_seleccionado())
        botonera = tk.Frame(win, bg=COLORS["bg"])
        botonera.pack(fill="x", padx=18, pady=(12, 16))
        boton_moderno(botonera, "Editar seleccionado", editar_seleccionado, primario=True, ancho=22).pack(side="left", padx=(0, 6))
        boton_moderno(botonera, "Refrescar", refrescar_tabla, primario=False, ancho=14, icono="refresh").pack(side="left", padx=6)
        tk.Label(botonera, text="Doble clic en una fila para editarla",
                 bg=COLORS["bg"], fg=COLORS["text_muted"], font=("Archivo", 8)).pack(side="left", padx=12)
        _finalizar_tamano_ventana(win, centrar_en=self.root)

    # -------------------------------------------------
    # AGENDA
    # -------------------------------------------------
    def _iniciar_ciclo_agenda(self):
        if not hasattr(self, "recordatorios_cache"):
            self.recordatorios_cache = []
        self._refrescar_agenda_desde_sheet()
        self._programar_refresco_agenda()
        self._programar_chequeo_alarmas_agenda()

    def _programar_refresco_agenda(self):
        self.root.after(900000, self._ciclo_refresco_agenda)

    def _ciclo_refresco_agenda(self):
        if not self.usuario or self.rol_actual == ROL_SUPERVISOR:
            return
        self._refrescar_agenda_desde_sheet()
        self._programar_refresco_agenda()

    def _programar_chequeo_alarmas_agenda(self):
        self.root.after(30000, self._ciclo_chequeo_alarmas_agenda)

    def _ciclo_chequeo_alarmas_agenda(self):
        if not self.usuario or self.rol_actual == ROL_SUPERVISOR:
            return
        self._chequear_alarmas_agenda()
        self._programar_chequeo_alarmas_agenda()

    def _refrescar_agenda_desde_sheet(self):
        if self.worksheet_agenda is None:
            self.worksheet_agenda = conectar_hoja_agenda()
        def trabajo():
            datos = listar_recordatorios_usuario(self.worksheet_agenda, self.usuario)
            def aplicar():
                self.recordatorios_cache = datos
                self._renderizar_lista_agenda()
                self._renderizar_pendientes_hoy()
                self._actualizar_donut_asesor_periodo(getattr(self, "_donut_periodo_actual", "dia"))
            self.root.after(0, aplicar)
        threading.Thread(target=trabajo, daemon=True).start()

    def _renderizar_lista_agenda(self):
        if not hasattr(self, "frame_lista_agenda") or not self.frame_lista_agenda.winfo_exists():
            return
        if hasattr(self, "_cal_redibujar"):
            self._cal_redibujar()

    def _construir_calendario_agenda(self, parent):
        BG = COLORS["card"]
        FG = COLORS["text"]
        FG_DIM = COLORS["text_muted"]
        ACCENT = COLORS["accent"]
        BORDER = COLORS["border"]
        hoy = date.today()
        estado = {"anio": hoy.year, "mes": hoy.month, "dia_sel": None}
        nav = tk.Frame(parent, bg=BG)
        nav.pack(fill="x", padx=6, pady=(4, 2))
        lbl_mes_anio = tk.Label(nav, text="", bg=BG, fg=FG, font=("Archivo SemiBold", 9))
        lbl_mes_anio.pack(side="left", padx=(4, 0))
        btn_next = tk.Label(nav, text=">", bg=BG, fg=ACCENT, font=("Archivo ExtraBold", 13), cursor="hand2")
        btn_next.pack(side="right", padx=4)
        btn_prev = tk.Label(nav, text="<", bg=BG, fg=ACCENT, font=("Archivo ExtraBold", 13), cursor="hand2")
        btn_prev.pack(side="right")
        cal_canvas = tk.Canvas(parent, height=160, bg=BG, highlightthickness=0, bd=0)
        cal_canvas.pack(fill="x", padx=6, pady=(0, 4))
        NOMBRES_DIA = ["Lu", "Ma", "Mi", "Ju", "Vi", "Sa", "Do"]
        MESES_ES = ["Enero","Febrero","Marzo","Abril","Mayo","Junio",
                    "Julio","Agosto","Septiembre","Octubre","Noviembre","Diciembre"]
        def _dias_con_evento():
            resultado = {}
            for r in getattr(self, "recordatorios_cache", []):
                fdt = r.get("_fecha_dt")
                if fdt and fdt.year == estado["anio"] and fdt.month == estado["mes"]:
                    d = fdt.date()
                    resultado.setdefault(d, []).append(r)
            return resultado
        def _redibujar():
            cal_canvas.delete("all")
            lbl_mes_anio.config(text=f"{MESES_ES[estado['mes']-1]} {estado['anio']}")
            dias_evento = _dias_con_evento()
            CAL_W = cal_canvas.winfo_width()
            if CAL_W < 14: CAL_W = 182
            CELL_W = CAL_W // 7
            CAL_H = cal_canvas.winfo_height()
            if CAL_H < 14: CAL_H = 160
            CELL_H = CAL_H // 7
            # Encabezado de dias y numeros: el mockup usa un solo color
            # apagado para todos (sin resaltar el fin de semana en rojo).
            for col, nombre in enumerate(NOMBRES_DIA):
                x = col * CELL_W + CELL_W // 2
                y = CELL_H // 2
                cal_canvas.create_text(x, y, text=nombre, font=("Archivo SemiBold", 7), fill=FG_DIM)
            primer_dia = date(estado["anio"], estado["mes"], 1)
            offset = primer_dia.weekday()
            _, total_dias = calendar_mod.monthrange(estado["anio"], estado["mes"])
            for num in range(1, total_dias + 1):
                celda = num - 1 + offset
                fila = celda // 7 + 1
                col = celda % 7
                x0 = col * CELL_W
                y0 = fila * CELL_H
                xc = x0 + CELL_W // 2
                yc = y0 + CELL_H // 2
                d = date(estado["anio"], estado["mes"], num)
                es_hoy = (d == hoy)
                es_sel = (estado["dia_sel"] == d)
                tiene_ev = d in dias_evento
                margen_celda, radio_celda = 2, 6
                x1c, y1c, x2c, y2c = x0 + margen_celda, y0 + margen_celda, x0 + CELL_W - margen_celda, y0 + CELL_H - margen_celda
                # Como en el mockup: hoy = fondo verde solido + texto
                # blanco; con evento = fondo tenue + texto verde oscuro;
                # normal = sin fondo, solo texto apagado. El dia
                # seleccionado (estado propio de la app, sin equivalente
                # en el mockup estatico) se marca aparte con un anillo,
                # para no perder esa funcion real sin inventar un color
                # nuevo fuera de paleta.
                if es_hoy:
                    _dibujar_rect_redondeado(cal_canvas, x1c, y1c, x2c, y2c, radio_celda,
                                             fill=ACCENT, outline="", tags=f"dia_{num}")
                    color_txt, peso = "#FFFFFF", "bold"
                elif tiene_ev:
                    _dibujar_rect_redondeado(cal_canvas, x1c, y1c, x2c, y2c, radio_celda,
                                             fill=COLORS["card_alt"], outline="", tags=f"dia_{num}")
                    color_txt, peso = COLORS["accent_dim"], "bold"
                else:
                    color_txt, peso = FG_DIM, "normal"
                if es_sel:
                    _dibujar_rect_redondeado(cal_canvas, x1c, y1c, x2c, y2c, radio_celda,
                                             fill="", outline=ACCENT, width=2, tags=f"dia_{num}")
                cal_canvas.create_text(xc, yc, text=str(num),
                                       font=("Archivo", 8, peso), fill=color_txt, tags=f"dia_{num}")
        def _dia_desde_xy(x, y):
            w = cal_canvas.winfo_width()
            h = cal_canvas.winfo_height()
            if w < 14: w = 182
            if h < 14: h = 160
            cw = w // 7
            ch = h // 7
            col_c = x // cw
            fila_c = y // ch
            if fila_c == 0:
                return None
            primer_dia = date(estado["anio"], estado["mes"], 1)
            off = primer_dia.weekday()
            _, total = calendar_mod.monthrange(estado["anio"], estado["mes"])
            idx = (fila_c - 1) * 7 + col_c - off + 1
            if 1 <= idx <= total:
                return date(estado["anio"], estado["mes"], idx)
            return None
        def _on_click(event):
            d = _dia_desde_xy(event.x, event.y)
            if d is None: return
            estado["dia_sel"] = d
            self._fecha_dia_sel = d
            _redibujar()
            self._renderizar_pendientes_hoy(fecha=d)
            try:
                self._actualizar_anillos_cumplimiento()
            except Exception:
                pass
        def _on_right_click(event):
            d = _dia_desde_xy(event.x, event.y)
            if d is None: return
            estado["dia_sel"] = d
            self._fecha_dia_sel = d
            _redibujar()
            try:
                self._actualizar_anillos_cumplimiento()
            except Exception:
                pass
            self.abrir_agendar_recordatorio(fecha_inicial=d)
        cal_canvas.bind("<Button-1>", _on_click)
        cal_canvas.bind("<Button-3>", _on_right_click)
        cal_canvas.bind("<Button-2>", _on_right_click)
        cal_canvas.bind("<Configure>", lambda _e: _redibujar())
        self._cal_redibujar = _redibujar
        def _mes_anterior():
            m, a = estado["mes"], estado["anio"]
            if m == 1: estado["mes"], estado["anio"] = 12, a - 1
            else: estado["mes"] = m - 1
            estado["dia_sel"] = None
            self._renderizar_pendientes_hoy()
            _redibujar()
        def _mes_siguiente():
            m, a = estado["mes"], estado["anio"]
            if m == 12: estado["mes"], estado["anio"] = 1, a + 1
            else: estado["mes"] = m + 1
            estado["dia_sel"] = None
            self._renderizar_pendientes_hoy()
            _redibujar()
        btn_prev.bind("<Button-1>", lambda _e: _mes_anterior())
        btn_next.bind("<Button-1>", lambda _e: _mes_siguiente())
        _redibujar()

    def _chequear_alarmas_agenda(self):
        ahora = datetime.now()
        for r in list(self.recordatorios_cache):
            if str(r.get("Notificado", "")).strip().lower() in ("si", "yes", "true"):
                continue
            fecha_evento = r.get("_fecha_dt")
            if fecha_evento is None:
                continue
            try:
                anticipacion = int(float(r.get("Anticipacion (minutos)", 0) or 0))
            except Exception:
                anticipacion = 0
            momento_alerta = fecha_evento - timedelta(minutes=anticipacion)
            if momento_alerta <= ahora <= fecha_evento + timedelta(hours=2):
                self._mostrar_alerta_agenda(r)
                r["Notificado"] = "Si"
                threading.Thread(target=marcar_recordatorio_notificado,
                                 args=(self.worksheet_agenda, r.get("_fila")), daemon=True).start()
                self._escribir_recordatorio_supabase_notificado(r.get("_fila"))

    def _mostrar_alerta_agenda(self, registro):
        if self.cfg.get("sonido_activado", True):
            self._reproducir_sonido(critico=False)
        BG = COLORS["card"]
        popup = tk.Toplevel(self.root)
        popup.title("Recordatorio de agenda")
        popup.configure(bg=BG)
        popup.attributes("-topmost", True)
        configurar_ventana(popup, 400, 320, ancho_min=360, alto_min=280, centrar_en=self.root)
        popup.grab_set()
        popup.protocol("WM_DELETE_WINDOW", lambda: None)
        tk.Frame(popup, bg=COLORS["accent"], height=5).pack(fill="x")
        insignia_icono(popup, "bell", tam_caja=44, tam_icono=20, bg_caja=COLORS["card"],
                      color_icono=COLORS["accent"], bg_exterior=BG).pack(pady=(16, 6))
        tk.Label(popup, text="Recordatorio de agenda", bg=BG, fg=COLORS["accent"],
                 font=("Archivo ExtraBold", 13), justify="center").pack(padx=18)
        fecha_evento = registro.get("_fecha_dt")
        fecha_txt = fecha_evento.strftime("%d/%m/%Y %H:%M") if fecha_evento else "?"
        tk.Label(popup, text=f"{titulo_evento(registro)}  -  {fecha_txt}",
                 bg=BG, fg=COLORS["text"], font=FONT_LABEL_BOLD, wraplength=360,
                 justify="center").pack(padx=18, pady=(4, 0))
        tk.Label(popup, text=_formatear_detalle_recordatorio(registro),
                 bg=BG, fg=COLORS["text_dim"], font=FONT_LABEL, wraplength=360,
                 justify="center").pack(padx=18, pady=(4, 10))
        tk.Frame(popup, bg=COLORS["border"], height=1).pack(fill="x", padx=14, pady=(0, 10))
        OPCIONES_POSPONER = [("1 min", 1), ("5 min", 5), ("10 min", 10),
                             ("15 min", 15), ("30 min", 30), ("1 hora", 60)]
        def _posponer(minutos):
            popup.grab_release()
            popup.destroy()
            nueva_hora = datetime.now() + timedelta(minutes=minutos)
            fila = registro.get("_fila")
            ws = self.worksheet_agenda
            def _actualizar():
                try:
                    if ws and fila:
                        ws.update_cell(fila, AGENDA_HEADERS.index("Fecha y hora del evento") + 1,
                                       nueva_hora.strftime("%Y-%m-%d %H:%M:%S"))
                        ws.update_cell(fila, AGENDA_HEADERS.index("Anticipacion (minutos)") + 1, "0")
                        ws.update_cell(fila, AGENDA_HEADERS.index("Notificado") + 1, "No")
                        ws.update_cell(fila, AGENDA_HEADERS.index("Status") + 1, "Pendiente")
                    registro["_fecha_dt"] = nueva_hora
                    registro["Anticipacion (minutos)"] = 0
                    registro["Notificado"] = "No"
                    registro["Status"] = "Pendiente"
                except Exception as e:
                    log_evento(f"AGENDA: error al posponer: {e}")
            threading.Thread(target=_actualizar, daemon=True).start()
        fila_pos = tk.Frame(popup, bg=BG)
        fila_pos.pack(pady=(0, 12))
        tk.Label(fila_pos, text="Posponer:", bg=BG, fg=COLORS["text_dim"],
                 font=FONT_LABEL_BOLD).pack(side="left", padx=(0, 10))
        var_posponer = tk.StringVar(value="Seleccionar tiempo...")
        cb_posponer = combobox_moderno(fila_pos, textvariable=var_posponer,
                                   values=[t for t, _ in OPCIONES_POSPONER],
                                   state="readonly", font=FONT_LABEL, width=18, justify="center")
        cb_posponer.pack(side="left", ipady=3)
        def _on_posponer(_evt=None):
            sel = var_posponer.get()
            for texto, mins in OPCIONES_POSPONER:
                if sel == texto:
                    _posponer(mins)
                    return
        cb_posponer.bind("<<ComboboxSelected>>", _on_posponer)
        tk.Frame(popup, bg=COLORS["border"], height=1).pack(fill="x", padx=14, pady=(0, 10))
        def _confirmar_atencion():
            popup.grab_release()
            popup.destroy()
            self._dialogo_confirmar_atencion(registro)
        boton_moderno(popup, "Confirmar atención", _confirmar_atencion, primario=True,
                     ancho=24, icono="check").pack(padx=18, pady=(0, 16))
        _finalizar_tamano_ventana(popup, centrar_en=self.root)

    def _dialogo_confirmar_atencion(self, registro):
        BG = COLORS["bg"]
        dlg = tk.Toplevel(self.root)
        dlg.title("Confirmar atención")
        dlg.configure(bg=BG)
        configurar_ventana(dlg, 420, 320, ancho_min=360, alto_min=280, centrar_en=self.root)
        dlg.grab_set()
        dlg.transient(self.root)
        dlg.attributes("-topmost", True)
        badge = insignia_icono(dlg, "check", tam_caja=44, tam_icono=20, bg_caja=COLORS["card"],
                              color_icono=COLORS["accent"], bg_exterior=BG)
        badge.pack(pady=(16, 6))
        tk.Label(dlg, text="Confirmar atención", bg=BG, fg=COLORS["accent"],
                 font=("Archivo ExtraBold", 13)).pack(padx=18)
        fecha_evento = registro.get("_fecha_dt")
        fecha_txt = fecha_evento.strftime("%d/%m/%Y %H:%M") if fecha_evento else "?"
        tk.Label(dlg, text=f"{titulo_evento(registro)}  -  {fecha_txt}",
                 bg=BG, fg=COLORS["text"], font=FONT_LABEL_BOLD, justify="center").pack(padx=18, pady=(2, 10))
        tk.Label(dlg, text="Código de tipificación de seguimiento *:",
                 bg=BG, fg=COLORS["text_dim"], font=FONT_LABEL_BOLD).pack(anchor="w", padx=18)
        e_tipificacion = campo_entry_moderno(dlg, ancho=38)
        e_tipificacion.pack(fill="x", padx=18, ipady=5, pady=(4, 4))
        tk.Label(dlg, text="Ingresa el código de tipificación asignado a esta atención.",
                 bg=BG, fg=COLORS["text_muted"], font=("Archivo", 8)).pack(anchor="w", padx=18, pady=(0, 12))
        lbl_estado = tk.Label(dlg, text="", bg=BG, fg=COLORS["text_dim"], font=FONT_LABEL)
        lbl_estado.pack(anchor="w", padx=18)
        def _guardar():
            cod_tipificacion = e_tipificacion.get().strip()
            if not cod_tipificacion:
                messagebox.showwarning("Tipificación requerida",
                    "Debes ingresar el código de tipificación.", parent=dlg)
                return
            lbl_estado.config(text="Confirmando atención...", fg=COLORS["accent"])
            dlg.update_idletasks()
            fila = registro.get("_fila")
            ws = self.worksheet_agenda
            status = "Atencion confirmada"
            enlace_tipificacion = f"Tipificación: {cod_tipificacion}"
            def _sheets():
                try:
                    if ws and fila:
                        actualizar_status_agenda(ws, fila, status, enlace_tipificacion)
                        ws.update_cell(fila, AGENDA_HEADERS.index("Notificado") + 1, "Si")
                        self._escribir_recordatorio_supabase_status(fila, status, enlace_tipificacion)
                        self._escribir_recordatorio_supabase_notificado(fila)
                except Exception as e:
                    log_evento(f"AGENDA: error al confirmar atencion: {e}")
            threading.Thread(target=_sheets, daemon=True).start()
            registro["Status"] = status
            registro["Enlace evidencia"] = enlace_tipificacion
            registro["Notificado"] = "Si"
            lbl_estado.config(text="Atención confirmada.", fg=COLORS["accent"])
            dlg.update_idletasks()
            self.root.after(300, lambda: (self._renderizar_pendientes_hoy(),
                                          self._actualizar_donut_asesor_periodo(getattr(self, "_donut_periodo_actual", "dia"))))
            dlg.after(1200, dlg.destroy)
        boton_moderno(dlg, "Confirmar atención", _guardar, primario=True,
                     ancho=24, icono="check").pack(padx=18, pady=(0, 16))
        _finalizar_tamano_ventana(dlg, centrar_en=self.root)

    def abrir_agendar_recordatorio(self, fecha_inicial=None, modo_supervisor=False, callback_refrescar=None):
        """Crea un recordatorio nuevo. Ya guardado, un recordatorio no se
        puede editar ni borrar (ver abrir_detalle_seguimiento) - por eso este
        dialogo ya no recibe un 'registro' existente.
        modo_supervisor=True agrega un selector de agente y marca el
        recordatorio como prioritario/exclusivo para ese agente (se ve como
        "Priorizado" en la vista del agente)."""
        dlg = tk.Toplevel(self.root)
        dlg.title("Agendar pendiente para agente" if modo_supervisor else "Nuevo recordatorio")
        dlg.configure(bg=COLORS["bg"])
        configurar_ventana(dlg, 400, 740, ancho_min=360, alto_min=560, centrar_en=self.root)
        dlg.grab_set()
        dlg.transient(self.root)
        encabezado_ventana(dlg, "calendar",
                          "Agendar pendiente para agente" if modo_supervisor else "Nuevo recordatorio")
        card = tk.Frame(dlg, bg=COLORS["card"], padx=20, pady=18)
        card.pack(fill="both", expand=True, padx=16)
        var_agente_destino = None
        mapa_agentes = {}
        if modo_supervisor:
            if self.worksheet_agentes is None:
                self.worksheet_agentes = conectar_hoja_agentes()
            agentes = listar_agentes(self.worksheet_agentes, campana=self._campana_activa()) if self.worksheet_agentes else []
            agentes_validos = [a for a in agentes if rol_de_registro(a) == ROL_AGENTE]
            mapa_agentes = {f"{a.get('Usuario', '')} - {a.get('Nombre del Agente', '')}": a for a in agentes_validos}
            tk.Label(card, text="Agente *", bg=COLORS["card"], fg=COLORS["text_dim"],
                     font=FONT_LABEL_BOLD, anchor="w").pack(fill="x", pady=(0, 3))
            var_agente_destino = tk.StringVar(value="")
            cb_agente = combobox_moderno(card, textvariable=var_agente_destino, state="readonly",
                                     values=list(mapa_agentes.keys()), font=FONT_LABEL)
            cb_agente.pack(fill="x", ipady=4, pady=(0, 12))
            tk.Label(card, text="Este pendiente se verá como \"Priorizado\" en la vista del agente.",
                     bg=COLORS["card"], fg=COLORS["text_muted"], font=("Archivo", 8),
                     wraplength=340, justify="left").pack(fill="x", pady=(0, 8))
        tk.Label(card, text="Título del recordatorio *", bg=COLORS["card"], fg=COLORS["text_dim"],
                 font=FONT_LABEL_BOLD, anchor="w").pack(fill="x", pady=(0, 3))
        e_titulo = campo_entry_moderno(card, ancho=30)
        e_titulo.pack(fill="x", ipady=4, pady=(0, 12))
        tk.Label(card, text="Tipo de seguimiento *", bg=COLORS["card"], fg=COLORS["text_dim"],
                 font=FONT_LABEL_BOLD, anchor="w").pack(fill="x", pady=(0, 3))
        var_tipo = tk.StringVar(value="Llamada")
        cb_tipo = combobox_moderno(card, textvariable=var_tipo, state="readonly",
                               values=["Llamada", "Correo", "Visita", "Mensaje", "Otro"], font=FONT_LABEL)
        cb_tipo.pack(fill="x", ipady=4, pady=(0, 12))
        tk.Label(card, text="Fecha y hora del recordatorio", bg=COLORS["card"], fg=COLORS["text_dim"],
                 font=FONT_LABEL_BOLD, anchor="w").pack(fill="x", pady=(0, 3))
        if fecha_inicial is not None and isinstance(fecha_inicial, date):
            _now = datetime.now()
            fecha_inicial = datetime(fecha_inicial.year, fecha_inicial.month,
                                     fecha_inicial.day, _now.hour, 0)
        else:
            fecha_inicial = datetime.now()
        fila_fecha = tk.Frame(card, bg=COLORS["card"])
        fila_fecha.pack(fill="x", pady=(0, 4))
        var_dia = tk.StringVar(value=str(fecha_inicial.day))
        var_mes = tk.StringVar(value=str(fecha_inicial.month))
        var_anio = tk.StringVar(value=str(fecha_inicial.year))
        cb_dia = combobox_moderno(fila_fecha, textvariable=var_dia, values=[str(d) for d in range(1, 32)],
                              width=4, state="readonly")
        cb_mes = combobox_moderno(fila_fecha, textvariable=var_mes, values=[str(m) for m in range(1, 13)],
                              width=4, state="readonly")
        cb_anio = combobox_moderno(fila_fecha, textvariable=var_anio,
                               values=[str(a) for a in range(date.today().year, date.today().year + 3)],
                               width=6, state="readonly")
        cb_dia.pack(side="left")
        tk.Label(fila_fecha, text="/", bg=COLORS["card"], fg=COLORS["text_dim"]).pack(side="left", padx=2)
        cb_mes.pack(side="left")
        tk.Label(fila_fecha, text="/", bg=COLORS["card"], fg=COLORS["text_dim"]).pack(side="left", padx=2)
        cb_anio.pack(side="left", padx=(0, 14))
        var_hora = tk.StringVar(value=f"{fecha_inicial.hour:02d}")
        var_min = tk.StringVar(value=f"{fecha_inicial.minute:02d}")
        cb_hora = combobox_moderno(fila_fecha, textvariable=var_hora, values=[f"{h:02d}" for h in range(24)],
                               width=4, state="readonly")
        cb_min = combobox_moderno(fila_fecha, textvariable=var_min, values=[f"{m:02d}" for m in range(0, 60, 5)],
                              width=4, state="readonly")
        cb_hora.pack(side="left")
        tk.Label(fila_fecha, text=":", bg=COLORS["card"], fg=COLORS["text_dim"]).pack(side="left", padx=2)
        cb_min.pack(side="left")

        # Campos especificos por tipo de recordatorio (se reconstruyen al
        # cambiar el combo de Tipo). Reemplazan al viejo campo libre "Notas
        # del evento" para no volver a pedir/guardar datos sin control.
        frame_campos_tipo = tk.Frame(card, bg=COLORS["card"])
        frame_campos_tipo.pack(fill="x", pady=(8, 0))
        campos_widgets = {}

        def _campo_entry(clave, etiqueta, ancho=30):
            tk.Label(frame_campos_tipo, text=etiqueta, bg=COLORS["card"], fg=COLORS["text_dim"],
                     font=FONT_LABEL_BOLD, anchor="w").pack(fill="x", pady=(0, 3))
            e = campo_entry_moderno(frame_campos_tipo, ancho=ancho)
            e.pack(fill="x", ipady=4, pady=(0, 10))
            campos_widgets[clave] = e

        def _campo_multilinea(clave, etiqueta, alto=4):
            tk.Label(frame_campos_tipo, text=etiqueta, bg=COLORS["card"], fg=COLORS["text_dim"],
                     font=FONT_LABEL_BOLD, anchor="w").pack(fill="x", pady=(0, 3))
            t = campo_texto_transparente(frame_campos_tipo, COLORS["bg_alt"], alto=alto, ancho=30)
            t.pack(fill="x", pady=(0, 10))
            campos_widgets[clave] = t

        def _reconstruir_campos_tipo(_evt=None):
            for w in frame_campos_tipo.winfo_children():
                w.destroy()
            campos_widgets.clear()
            tipo = var_tipo.get()
            if tipo in ("Llamada", "Mensaje"):
                _campo_entry("customer_id", "Customer ID (10 digitos numericos) *", ancho=16)
                _campo_entry("contacto", "Contacto (30 digitos numericos) *", ancho=30)
                _campo_entry("motivo", "Motivo *")
            elif tipo == "Correo":
                _campo_entry("asunto", "Asunto *")
                _campo_entry("motivo", "Motivo *")
            elif tipo == "Visita":
                _campo_entry("sot", "Nro de SOT (10 caracteres) *", ancho=16)
                _campo_entry("motivo", "Motivo *")
            else:  # Otro
                _campo_entry("motivo", "Motivo *")
                _campo_multilinea("detalle", "Detalle (max. 500 caracteres)", alto=5)
        cb_tipo.bind("<<ComboboxSelected>>", _reconstruir_campos_tipo)
        _reconstruir_campos_tipo()

        tk.Label(card, text="Anticipación (minutos antes para avisar)", bg=COLORS["card"], fg=COLORS["text_dim"],
                 font=FONT_LABEL_BOLD, anchor="w").pack(fill="x", pady=(0, 3))
        e_anticipacion = campo_entry_moderno(card, ancho=10)
        e_anticipacion.insert(0, "15")
        e_anticipacion.pack(anchor="w", ipady=4)

        def _valor_campo(clave):
            w = campos_widgets.get(clave)
            if w is None:
                return ""
            if isinstance(w, tk.Text):
                return w.get("1.0", "end").strip()
            return w.get().strip()

        def guardar():
            tipo = var_tipo.get().strip()
            titulo = e_titulo.get().strip()
            agente_sel = None
            if modo_supervisor:
                agente_sel = mapa_agentes.get(var_agente_destino.get())
                if not agente_sel:
                    messagebox.showwarning("Validación", "Selecciona el agente para el que agendas este pendiente.", parent=dlg)
                    return
            if not titulo:
                messagebox.showwarning("Validación", "Escribe un título para identificar el recordatorio.", parent=dlg)
                return
            if not tipo:
                messagebox.showwarning("Validación", "Selecciona un tipo de seguimiento.", parent=dlg)
                return
            try:
                fecha_evento = datetime(int(var_anio.get()), int(var_mes.get()), int(var_dia.get()),
                                        int(var_hora.get()), int(var_min.get()))
            except Exception:
                messagebox.showwarning("Validación", "La fecha/hora no es válida.", parent=dlg)
                return
            try:
                anticipacion = int(e_anticipacion.get().strip())
                if anticipacion < 0: raise ValueError
            except ValueError:
                messagebox.showwarning("Validación", "La anticipación debe ser un entero.", parent=dlg)
                return
            customer_id = _valor_campo("customer_id")
            contacto = _valor_campo("contacto")
            asunto = _valor_campo("asunto")
            sot = _valor_campo("sot")
            motivo = _valor_campo("motivo")
            detalle = _valor_campo("detalle")
            if tipo in ("Llamada", "Mensaje"):
                if not (customer_id.isdigit() and len(customer_id) <= 10):
                    messagebox.showwarning("Validación", "Customer ID debe ser solo dígitos (máximo 10).", parent=dlg)
                    return
                if not (contacto.isdigit() and len(contacto) <= 30):
                    messagebox.showwarning("Validación", "Contacto debe ser solo dígitos (máximo 30).", parent=dlg)
                    return
                if not motivo:
                    messagebox.showwarning("Validación", "Escribe el motivo.", parent=dlg)
                    return
            elif tipo == "Correo":
                if not asunto:
                    messagebox.showwarning("Validación", "Escribe el asunto.", parent=dlg)
                    return
                if not motivo:
                    messagebox.showwarning("Validación", "Escribe el motivo.", parent=dlg)
                    return
            elif tipo == "Visita":
                if not sot or len(sot) > 10:
                    messagebox.showwarning("Validación", "El número de SOT debe tener máximo 10 caracteres.", parent=dlg)
                    return
                if not motivo:
                    messagebox.showwarning("Validación", "Escribe el motivo.", parent=dlg)
                    return
            else:  # Otro
                if not motivo:
                    messagebox.showwarning("Validación", "Escribe el motivo.", parent=dlg)
                    return
                if len(detalle) > 500:
                    messagebox.showwarning("Validación", "El detalle no puede superar 500 caracteres.", parent=dlg)
                    return
            if self.worksheet_agenda is None:
                self.worksheet_agenda = conectar_hoja_agenda()
            if self.worksheet_agenda is None:
                messagebox.showerror("Sin conexión", "No se pudo conectar con la hoja de agenda.", parent=dlg)
                return
            if modo_supervisor:
                usuario_destino = agente_sel.get("Usuario", "")
                nombre_destino = agente_sel.get("Nombre del Agente", "")
                prioridad, asignado_por = "Si", self.usuario
            else:
                usuario_destino = self.usuario
                nombre_destino = self.nombre_agente
                prioridad, asignado_por = "", ""
            ok = crear_recordatorio(self.worksheet_agenda, usuario_destino, nombre_destino,
                                    tipo, fecha_evento, anticipacion, titulo=titulo,
                                    customer_id=customer_id, contacto=contacto, asunto=asunto,
                                    sot=sot, motivo=motivo, detalle=detalle,
                                    prioridad=prioridad, asignado_por=asignado_por)
            if ok:
                self._escribir_recordatorio_supabase_crear(usuario_destino, nombre_destino, tipo,
                                                           fecha_evento, anticipacion, titulo,
                                                           customer_id, contacto, asunto, sot,
                                                           motivo, detalle, prioridad, asignado_por)
                dlg.destroy()
                if modo_supervisor:
                    self._cache_agenda_todos.clear()
                    if callback_refrescar:
                        callback_refrescar()
                else:
                    self._refrescar_agenda_desde_sheet()
            else:
                messagebox.showerror("Error", "No se pudo guardar el recordatorio.", parent=dlg)
        boton_moderno(card, "Guardar recordatorio", guardar, primario=True, ancho=26, icono="check").pack(pady=(16, 0), fill="x")
        _finalizar_tamano_ventana(dlg, centrar_en=self.root)

    def abrir_detalle_seguimiento(self, registro):
        """Muestra un recordatorio ya guardado en modo solo lectura y permite
        agregar comentarios de seguimiento (avance), sin modificar nunca los
        datos originales ni poder borrar el registro."""
        fila = registro.get("_fila")
        win = tk.Toplevel(self.root)
        win.title("Seguimiento del recordatorio")
        win.configure(bg=COLORS["bg"])
        # +60px de margen real - ver comentario en _abrir_panel_configuracion.
        configurar_ventana(win, 460, 680, ancho_min=380, alto_min=540, centrar_en=self.root)
        win.grab_set()
        win.transient(self.root)
        encabezado_ventana(win, "calendar", titulo_evento(registro), "Datos originales (solo lectura)")
        # pie_win se empaca ANTES que marco_lista_ext (expand=True) - mismo
        # motivo que en abrir_agentes_conectados: si el campo de texto y el
        # boton "Agregar seguimiento" se empacan despues de un area con
        # expand=True, en una ventana chica se quedan sin espacio (se ven
        # cortados) y agrandar la ventana despues no lo arregla.
        pie_win = tk.Frame(win, bg=COLORS["bg"])
        pie_win.pack(fill="x", side="bottom")
        card_ext, card = tarjeta_redondeada(win, COLORS["bg"], COLORS["card"], radio=14,
                                            borde=COLORS["border"], grosor_borde=1)
        card_ext.pack(fill="x", padx=18)
        interior = tk.Frame(card, bg=COLORS["card"], padx=14, pady=12)
        interior.pack(fill="x")
        fdt = registro.get("_fecha_dt")
        fecha_txt = fdt.strftime("%d/%m/%Y %H:%M") if fdt else "?"
        tk.Label(interior, text=f"Fecha y hora: {fecha_txt}", bg=COLORS["card"], fg=COLORS["text"],
                 font=FONT_LABEL_BOLD, anchor="w", justify="left").pack(fill="x")
        tk.Label(interior, text=_formatear_detalle_recordatorio(registro), bg=COLORS["card"],
                 fg=COLORS["text_dim"], font=FONT_LABEL, anchor="w", justify="left",
                 wraplength=380).pack(fill="x", pady=(6, 0))
        tk.Label(win, text="Seguimiento (comentarios de avance)", bg=COLORS["bg"], fg=COLORS["text_dim"],
                 font=FONT_LABEL_BOLD, anchor="w").pack(fill="x", padx=18, pady=(14, 4))
        marco_lista_ext, marco_lista = tarjeta_redondeada(win, COLORS["bg"], COLORS["card"], radio=14,
                                                          borde=COLORS["border"], grosor_borde=1)
        marco_lista_ext.pack(fill="both", expand=True, padx=18)
        # height=1: ver comentario analogo en abrir_agentes_conectados - sin
        # esto, el minimo de 200px que pide CTkScrollableFrame por defecto
        # le gana el espacio al campo de texto y al boton "Agregar
        # seguimiento" de abajo en una ventana chica, dejandolos cortados.
        frame_lista = ctk.CTkScrollableFrame(marco_lista, fg_color=COLORS["card"], corner_radius=0, height=1)
        frame_lista.pack(fill="both", expand=True, padx=6, pady=6)
        ws_seguimiento_holder = {"ws": getattr(self, "worksheet_seguimiento", None)}
        def _refrescar_seguimientos():
            for w in frame_lista.winfo_children():
                w.destroy()
            if ws_seguimiento_holder["ws"] is None:
                ws_seguimiento_holder["ws"] = conectar_hoja_seguimiento()
                self.worksheet_seguimiento = ws_seguimiento_holder["ws"]
            if ws_seguimiento_holder["ws"] is None:
                tk.Label(frame_lista, text="Sin conexión con el seguimiento.", bg=COLORS["card"],
                         fg=COLORS["text_muted"], font=FONT_SMALL).pack(anchor="w", padx=4, pady=4)
                return
            seguimientos = listar_seguimientos(ws_seguimiento_holder["ws"], fila)
            if not seguimientos:
                tk.Label(frame_lista, text="Sin seguimientos aún.", bg=COLORS["card"],
                         fg=COLORS["text_muted"], font=FONT_SMALL).pack(anchor="w", padx=4, pady=4)
                return
            for s in seguimientos:
                fila_s = tk.Frame(frame_lista, bg=COLORS["card"])
                fila_s.pack(fill="x", padx=4, pady=3)
                tk.Label(fila_s, text=f"{s.get('Fecha y hora', '')} - {s.get('Nombre del agente', '') or s.get('Usuario', '')}",
                         bg=COLORS["card"], fg=COLORS["text_dim"], font=("Archivo SemiBold", 7),
                         anchor="w").pack(fill="x")
                tk.Label(fila_s, text=s.get("Comentario", ""), bg=COLORS["card"], fg=COLORS["text"],
                         font=FONT_LABEL, anchor="w", justify="left", wraplength=380).pack(fill="x")
        _refrescar_seguimientos()
        cab_nuevo = tk.Frame(pie_win, bg=COLORS["bg"])
        cab_nuevo.pack(fill="x", padx=18, pady=(12, 4))
        tk.Label(cab_nuevo, text="Agregar seguimiento", bg=COLORS["bg"], fg=COLORS["text_dim"],
                 font=FONT_LABEL_BOLD, anchor="w").pack(side="left")
        t_nuevo = campo_texto_transparente(pie_win, COLORS["bg_alt"], alto=3, ancho=30)
        t_nuevo.pack(fill="x", padx=18)
        def _agregar():
            comentario = t_nuevo.get("1.0", "end").strip()
            if not comentario:
                messagebox.showwarning("Validación", "Escribe un comentario de seguimiento.", parent=win)
                return
            if ws_seguimiento_holder["ws"] is None:
                ws_seguimiento_holder["ws"] = conectar_hoja_seguimiento()
                self.worksheet_seguimiento = ws_seguimiento_holder["ws"]
            if ws_seguimiento_holder["ws"] is None:
                messagebox.showerror("Sin conexión", "No se pudo conectar con el seguimiento.", parent=win)
                return
            ok = agregar_seguimiento(ws_seguimiento_holder["ws"], fila, self.usuario, self.nombre_agente, comentario)
            if ok:
                self._escribir_seguimiento_supabase_agregar(fila, self.usuario, self.nombre_agente, comentario)
                t_nuevo.delete("1.0", "end")
                _refrescar_seguimientos()
            else:
                messagebox.showerror("Error", "No se pudo guardar el seguimiento.", parent=win)
        boton_moderno(pie_win, "Agregar seguimiento", _agregar, primario=True, ancho=22, icono="check").pack(
            padx=18, pady=(8, 16), anchor="e")

    # -------------------------------------------------
    # DONUT ASESOR (dia/semana/mes)
    # -------------------------------------------------
    def _actualizar_donut_asesor_periodo(self, periodo="dia"):
        """Compatibilidad con el codigo existente: el cumplimiento ahora se
        muestra con 4 anillos (hoy / semana / mes / dia seleccionado)."""
        self._donut_periodo_actual = periodo
        self._actualizar_anillos_cumplimiento()

    def _pct_rango_cumplimiento(self, fecha_ini, fecha_fin):
        atendidos = 0
        pendientes = 0
        for r in getattr(self, "recordatorios_cache", []):
            fdt = r.get("_fecha_dt")
            if fdt and fecha_ini <= fdt < fecha_fin:
                if str(r.get("Status", "")).strip().lower().startswith("atenci"):
                    atendidos += 1
                else:
                    pendientes += 1
        total = atendidos + pendientes
        pct = (atendidos * 100.0 / total) if total else 0.0
        return pct, atendidos, pendientes

    def _actualizar_anillos_cumplimiento(self):
        cont = getattr(self, "frame_anillos_cumplimiento", None)
        if cont is None or not cont.winfo_exists():
            return
        for w in cont.winfo_children():
            w.destroy()
        ahora = datetime.now()
        hoy0 = datetime(ahora.year, ahora.month, ahora.day)
        sem0 = hoy0 - timedelta(days=ahora.weekday())
        mes0 = datetime(ahora.year, ahora.month, 1)
        mes1 = datetime(ahora.year + 1, 1, 1) if ahora.month == 12 else datetime(ahora.year, ahora.month + 1, 1)
        dia_sel = getattr(self, "_fecha_dia_sel", None) or date.today()
        sel0 = datetime(dia_sel.year, dia_sel.month, dia_sel.day)
        # El mockup (complianceRingsAgent) alterna los 2 tonos jade en los 4
        # anillos: Hoy/Mes en #188A5C (accent), Semana/Dia en #2FA876
        # (jade_light) - no usa warning ni accent_dim para ninguno de los 4.
        rangos = [
            ("Hoy", hoy0, hoy0 + timedelta(days=1), COLORS["accent"]),
            ("Semana", sem0, sem0 + timedelta(days=7), COLORS["jade_light"]),
            ("Mes", mes0, mes1, COLORS["accent"]),
            (sel0.strftime("Día %d/%m"), sel0, sel0 + timedelta(days=1), COLORS["jade_light"]),
        ]
        cont.columnconfigure(0, weight=1)
        cont.columnconfigure(1, weight=1)
        at_hoy = pe_hoy = 0
        for i, (titulo, f_ini, f_fin, color) in enumerate(rangos):
            pct, at, pe = self._pct_rango_cumplimiento(f_ini, f_fin)
            if i == 0:
                at_hoy, pe_hoy = at, pe
            # tam=52 calca el diametro exacto del mockup (52px con un anillo
            # interior de 38px, o sea 7px de grosor - que ya es el default).
            anillo_widget(cont, pct, color, tam=52, titulo=titulo,
                          bg=COLORS["card"]).grid(row=i // 2, column=i % 2, padx=4, pady=4)
        tk.Label(cont, text=f"Hoy: {at_hoy} atendidos - {pe_hoy} pendientes",
                 bg=COLORS["card"], fg=COLORS["text_muted"],
                 font=FONT_SMALL).grid(row=2, column=0, columnspan=2, pady=(2, 4))

    # -------------------------------------------------
    # SUPERVISOR
    # -------------------------------------------------
    def _construir_pantalla_supervisor(self):
        self._reconstruir_pantalla_segura("el panel de supervision", self._construir_pantalla_supervisor_impl)

    def _construir_pantalla_supervisor_impl(self):
        for w in self.root.winfo_children():
            w.destroy()
        self.root.geometry("1160x720")
        self.root.resizable(True, True)
        self.root.minsize(960, 600)

        cascaron = tk.Frame(self.root, bg=COLORS["bg"])
        cascaron.pack(fill="both", expand=True)

        sidebar = tk.Frame(cascaron, bg=COLORS["card"], width=60)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)
        tk.Frame(cascaron, bg=COLORS["border"], width=1).pack(side="left", fill="y")

        contenido_wrap = tk.Frame(cascaron, bg=COLORS["bg"])
        contenido_wrap.pack(side="left", fill="both", expand=True)

        # ---------- HEADER DE MARCA ----------
        # Igual que en la pantalla de monitoreo del agente (isotipo real +
        # nombre de la app): antes esta pantalla (Supervisor/Ejecutivo/
        # Master) no tenia ningun elemento de marca, solo la barra lateral
        # con un icono generico.
        header_marca = tk.Frame(contenido_wrap, bg=COLORS["bg_header"], height=48)
        header_marca.pack(fill="x", side="top")
        header_marca.pack_propagate(False)
        # Controles de ventana (minimizar/cerrar) integrados a este mismo
        # header, empacados PRIMERO (side="right") para quedar en el
        # borde real, con el nombre/rol del usuario (lado_der_marca, mas
        # abajo) a su izquierda.
        _agregar_controles_ventana(header_marca, self.root, COLORS["bg_header"], on_cerrar=self.solicitar_cierre,
                                   permitir_maximizar=True)
        _logo_header_sup_ctk = ctk.CTkImage(light_image=_isotipo_marca_pil(26), dark_image=_isotipo_marca_pil(26),
                                            size=(26, 26))
        lbl_logo_header_sup = ctk.CTkLabel(header_marca, image=_logo_header_sup_ctk, text="",
                                           fg_color="transparent", bg_color=COLORS["bg_header"])
        lbl_logo_header_sup.image = _logo_header_sup_ctk
        lbl_logo_header_sup.pack(side="left", padx=(16, 8), pady=8)
        tk.Label(header_marca, text="MDY Call Reminder", bg=COLORS["bg_header"], fg=COLORS["text"],
                 font=("Archivo ExtraBold", 12)).pack(side="left", pady=8)
        lado_der_marca = tk.Frame(header_marca, bg=COLORS["bg_header"])
        lado_der_marca.pack(side="right", padx=14)
        iniciales_marca = (self.nombre_agente or self.usuario or "A").strip()[:1].upper()
        avatar_marca = ctk.CTkFrame(lado_der_marca, width=30, height=30, corner_radius=15,
                                    fg_color=COLORS["accent_dark"], bg_color=COLORS["bg_header"])
        avatar_marca.pack(side="right", padx=(8, 0))
        avatar_marca.pack_propagate(False)
        ctk.CTkLabel(avatar_marca, text=iniciales_marca, text_color=COLORS["accent_dim"],
                     font=("Archivo ExtraBold", 11), fg_color="transparent").place(relx=0.5, rely=0.5, anchor="center")
        tk.Label(lado_der_marca, text=f"{self.nombre_agente or self.usuario} · {self.rol_actual}",
                 bg=COLORS["bg_header"], fg=COLORS["text_dim"], font=FONT_LABEL_BOLD).pack(side="right")
        tk.Frame(contenido_wrap, bg=COLORS["border"], height=1).pack(fill="x", side="top")

        mostrar_selector_campana = (
            self.rol_actual == ROL_MASTER
            or self.rol_actual == ROL_EJECUTIVO
            or (self.rol_actual == ROL_SUPERVISOR and len(self.campanas_asignadas) > 1)
        )
        if mostrar_selector_campana:
            barra_campana = tk.Frame(contenido_wrap, bg=COLORS["bg_header"], height=44)
            barra_campana.pack(fill="x", side="top")
            barra_campana.pack_propagate(False)
            tk.Label(barra_campana, text="Campaña:", bg=COLORS["bg_header"], fg=COLORS["text_dim"],
                     font=FONT_LABEL_BOLD).pack(side="left", padx=(16, 8))
            sin_restriccion = self.rol_actual == ROL_MASTER or not self.campanas_asignadas
            if sin_restriccion:
                agentes_todos = listar_agentes(self.worksheet_agentes) if self.worksheet_agentes else []
                campanas = sorted({str(a.get("Campana", "")).strip() for a in agentes_todos
                                   if str(a.get("Campana", "")).strip()})
            else:
                campanas = sorted(self.campanas_asignadas, key=str.lower)
            var_campana_sel = tk.StringVar(value="Todas agrupadas")
            cb_campana_sel = combobox_moderno(barra_campana, textvariable=var_campana_sel,
                                          state="readonly", values=["Todas agrupadas"] + campanas,
                                          font=FONT_LABEL, width=26)
            cb_campana_sel.pack(side="left", pady=8)
            def _cambiar_campana_sel(_e=None):
                seleccion = var_campana_sel.get()
                self.campana_seleccionada = None if seleccion == "Todas agrupadas" else seleccion
                self._cache_agenda_todos.clear()
                self._mostrar_home_supervisor(contenido)
            cb_campana_sel.bind("<<ComboboxSelected>>", _cambiar_campana_sel)

        contenido = tk.Frame(contenido_wrap, bg=COLORS["bg"])
        contenido.pack(fill="both", expand=True)

        # Isotipo real de marca (el mismo PNG que usan login/carga/monitoreo)
        # en vez de un icono generico de campana, para que esta pantalla
        # tambien quede brandeada.
        _logo_sidebar_sup_ctk = ctk.CTkImage(light_image=_isotipo_marca_pil(30), dark_image=_isotipo_marca_pil(30),
                                             size=(30, 30))
        lbl_logo_sidebar_sup = ctk.CTkLabel(sidebar, image=_logo_sidebar_sup_ctk, text="",
                                            fg_color="transparent", bg_color=COLORS["card"])
        lbl_logo_sidebar_sup.image = _logo_sidebar_sup_ctk
        lbl_logo_sidebar_sup.pack(pady=(16, 18))

        # iconBtn(active,disabled) del mockup: 36x36, radio 9, activo
        # fondo #EDF3EE (card_alt) + icono #188A5C (accent), inactivo fondo
        # transparente + icono #5C8B71 (text_dim), hover #F4F8F5 (bg). Un
        # solo helper para TODOS los iconos del riel (antes el grupo de
        # abajo usaba otro tamano/radio/color de icono por separado, una
        # inconsistencia propia que no venia del mockup).
        def icono_sidebar(tipo, comando, activo=False, tooltip=""):
            btn = ctk.CTkButton(
                sidebar, text="", command=comando, width=36, height=36, corner_radius=9,
                fg_color=(COLORS["card_alt"] if activo else "transparent"),
                hover_color=COLORS["bg"],
                image=ctk_icono(tipo, COLORS["accent"] if activo else COLORS["text_dim"], 17),
                bg_color=COLORS["card"],
            )
            btn.pack(pady=5)
            return btn

        icono_sidebar("chart", lambda: self._mostrar_home_supervisor(contenido), activo=True)
        icono_sidebar("calendar", self.abrir_agenda_campana)
        icono_sidebar("alert", self.abrir_semaforo_campana)
        icono_sidebar("check", self.abrir_bitacoras_personal)
        icono_sidebar("clock", self.abrir_registros_tme)
        # El mockup pinta este riel como una lista PLANA de iconos, sin
        # ningun submenu oculto detras de un boton "...": antes
        # "Cumplimiento" y "Alta de personal" vivian escondidos ahi y habia
        # que abrir el submenu para encontrarlos. Se aplanan aca mismo, sin
        # sacarles ninguna funcion.
        icono_sidebar("chart", self.abrir_cumplimiento_campana)
        icono_sidebar("plus", self.abrir_alta_personal)

        tk.Frame(sidebar, bg=COLORS["card"]).pack(fill="both", expand=True)
        if self.rol_actual == ROL_SUPERVISOR:
            # Atajo directo a "Gestionar agentes" (ademas de poder llegar
            # ahi mismo desde dentro de Configuracion): la tabla ya se
            # filtra y la campana queda bloqueada segun quien la abre, asi
            # que es seguro darle este atajo al Supervisor.
            icono_sidebar("user", self.abrir_gestion_agentes)
        if self.rol_actual in (ROL_SUPERVISOR, ROL_EJECUTIVO, ROL_MASTER):
            # Atajo permanente a "Agentes conectados" (aplicar configuracion
            # en masa) - antes vivia escondido dentro del submenu "..." y
            # era dificil de encontrar, asi que se paso a un icono siempre
            # visible junto a Configuracion/Gestionar agentes.
            icono_sidebar("phone", self.abrir_agentes_conectados)
        if self.rol_actual in (ROL_SUPERVISOR, ROL_EJECUTIVO, ROL_MASTER):
            # Acceso a "Configuracion" desde esta pantalla para los 3 roles
            # con panel de administracion - antes solo lo tenian Ejecutivo/
            # Master. El Supervisor tambien puede configurar todo (tiempos,
            # sensibilidad, semaforo, notificaciones, proceso/URL, inicio
            # automatico): la unica restriccion que le aplica es de
            # campana, y esa ya la impone _alcance_campana_creacion() /
            # _campana_activa() dentro de "Gestionar agentes", no el acceso
            # al panel en si. Ya esta autenticado en esta sesion, asi que
            # abre el panel directo sin volver a pedir usuario/contrasena.
            icono_sidebar("settings", self._abrir_panel_configuracion)
        icono_sidebar("lock", self._cerrar_sesion_supervisor)

        self._mostrar_home_supervisor(contenido)
        self._iniciar_monitor_mute_supervisor()

    def _iniciar_monitor_mute_supervisor(self):
        """Sondeo casi en tiempo real (cada 7s) del estado de mute de los
        agentes visibles (segun campana activa), con un popup la primera vez
        que un agente entra en mute - no se repite mientras siga muteado."""
        self._agentes_en_mute_notificados = set()
        self._verificar_mute_supervisor()

    def _verificar_mute_supervisor(self):
        if self.rol_actual not in (ROL_SUPERVISOR, ROL_EJECUTIVO, ROL_MASTER):
            return  # se cerro sesion o cambio de pantalla, no seguir sondeando
        campana = self._campana_activa()
        def _trabajo():
            if self.worksheet_estado_en_vivo is None:
                self.worksheet_estado_en_vivo = conectar_hoja_estado_en_vivo()
            estados = (listar_estado_en_vivo(self.worksheet_estado_en_vivo, campana=campana)
                      if self.worksheet_estado_en_vivo else [])
            self.root.after(0, lambda: self._procesar_estados_mute(estados))
        threading.Thread(target=_trabajo, daemon=True).start()
        self.root.after(7000, self._verificar_mute_supervisor)

    def _procesar_estados_mute(self, estados):
        actuales_muteados = set()
        for e in estados:
            usuario = str(e.get("Usuario", "")).strip()
            if not usuario:
                continue
            en_mute = str(e.get("En mute", "")).strip().lower() in ("si", "sí", "yes", "true")
            if en_mute and self._agente_conectado_ahora(e):
                actuales_muteados.add(usuario)
                if usuario not in self._agentes_en_mute_notificados:
                    self._mostrar_popup_mute_supervisor(usuario, e.get("Nombre del agente", ""))
        self._agentes_en_mute_notificados = actuales_muteados
        self._ultimos_estados_mute = estados
        self._pintar_agentes_mute_vivo(estados)

    def _agente_conectado_ahora(self, estado):
        """True si el ultimo latido de este agente (ver _latido_estado_en_vivo)
        es reciente. Una fila de ESTADO_EN_VIVO sin latido reciente (agente
        cerro la app o crasheo mientras estaba muteado, o es una fila vieja
        de antes de que existiera esta columna) se trata como desconectada,
        para no seguir alertando/mostrando un mute que ya no es real."""
        try:
            latido = datetime.strptime(str(estado.get("Ultimo latido", "")).strip(), "%Y-%m-%d %H:%M:%S")
        except Exception:
            return False
        return (datetime.now() - latido).total_seconds() <= UMBRAL_LATIDO_SEG

    def _pintar_agentes_mute_vivo(self, estados):
        """Repinta el bloque 'Agentes en mute (tiempo real)' del home de
        supervisor/ejecutivo si esta visible en este momento (se llama en
        cada sondeo de 7s, sin importar que pantalla de supervisor este
        activa - por eso valida winfo_exists antes de tocar los widgets)."""
        frame = getattr(self, "_frame_mute_vivo", None)
        if frame is None or not frame.winfo_exists():
            return
        for w in frame.winfo_children():
            w.destroy()
        muteados = [e for e in estados
                   if str(e.get("En mute", "")).strip().lower() in ("si", "sí", "yes", "true")
                   and self._agente_conectado_ahora(e)]
        dot = getattr(self, "_dot_mute_vivo", None)
        if dot is not None and dot.winfo_exists():
            try:
                dot.configure(bg=COLORS["danger"] if muteados else COLORS["text_muted"])
            except Exception:
                pass
        if not muteados:
            tk.Label(frame, text="Ningún agente en mute en este momento.",
                     bg=COLORS["card"], fg=COLORS["text_dim"], font=FONT_LABEL).pack(anchor="w", pady=4)
            return
        for e in muteados:
            fila = tk.Frame(frame, bg=COLORS["bg_alt"])
            fila.pack(fill="x", pady=2)
            info = tk.Frame(fila, bg=COLORS["bg_alt"], padx=10, pady=6)
            info.pack(fill="x")
            nombre = e.get("Nombre del agente", "") or e.get("Usuario", "")
            usuario = e.get("Usuario", "")
            tk.Label(info, text=f"{nombre} ({usuario})", bg=COLORS["bg_alt"], fg=COLORS["text"],
                     font=FONT_LABEL_BOLD, anchor="w").pack(fill="x")
            tiempo_txt = self._tiempo_transcurrido_desde(e.get("Ultima actualizacion", ""))
            tk.Label(info, text=f"En mute hace {tiempo_txt}", bg=COLORS["bg_alt"], fg=COLORS["danger"],
                     font=FONT_SMALL, anchor="w").pack(fill="x")

    def _tiempo_transcurrido_desde(self, marca_texto):
        """Convierte una marca de tiempo 'YYYY-MM-DD HH:MM:SS' (la de
        'Ultima actualizacion' en ESTADO_EN_VIVO, que solo se reescribe en
        transiciones - o sea, es el instante en que empezo el mute actual)
        en un texto de duracion transcurrida tipo 'm:ss' o 'h:mm:ss'."""
        try:
            inicio = datetime.strptime(str(marca_texto).strip(), "%Y-%m-%d %H:%M:%S")
        except Exception:
            return "?"
        segundos = max(0, int((datetime.now() - inicio).total_seconds()))
        m, s = divmod(segundos, 60)
        h, m = divmod(m, 60)
        return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"

    def _mostrar_popup_mute_supervisor(self, usuario, nombre_agente):
        popup = tk.Toplevel(self.root)
        popup.title("Agente en mute")
        popup.configure(bg=COLORS["warning_dim"])
        popup.attributes("-topmost", True)
        ancho_p, alto_p = 340, 150
        pantalla_w = popup.winfo_screenwidth()
        pantalla_h = popup.winfo_screenheight()
        popup.geometry(f"{ancho_p}x{alto_p}+{pantalla_w - ancho_p - 20}+{pantalla_h - alto_p - 60}")
        popup.overrideredirect(True)
        tk.Frame(popup, bg=COLORS["warning"], height=5).pack(fill="x")
        contenido = tk.Frame(popup, bg=COLORS["warning_dim"])
        contenido.pack(fill="both", expand=True, padx=18, pady=14)
        tk.Label(contenido, text="Agente en mute", bg=COLORS["warning_dim"], fg="#FFFFFF",
                 font=("Archivo ExtraBold", 12)).pack(anchor="w")
        tk.Label(contenido, text=f"{nombre_agente or usuario} ({usuario})", bg=COLORS["warning_dim"],
                 fg="#FFF3DD", font=FONT_LABEL_BOLD, wraplength=280, justify="left").pack(anchor="w", pady=(6, 10))
        boton_moderno(contenido, "Entendido", popup.destroy, primario=True, ancho=14).pack(anchor="e")
        self._programar_desvanecimiento(popup, 8000)

    def _cliente_supabase(self):
        """Cliente Supabase compartido para los dominios ya migrados (ver
        MIGRACION_SUPABASE.md). Devuelve None sin lanzar error si falta la
        libreria, el archivo datos_supabase.py, o supabase_config.json -
        en ese caso, cada dominio migrado sigue funcionando solo con
        Sheets, exactamente como hasta ahora. Deja un rastro en el log en
        ambos casos (sin conexion / conexion lograda) para poder
        diagnosticar sin adivinar si la doble escritura ni se intento."""
        if not DATOS_SUPABASE_DISPONIBLE:
            log_evento("SUPABASE: no se pudo importar datos_supabase.py (falta el archivo en este build, "
                      "o la libreria 'supabase' no esta instalada) - se sigue usando solo Sheets.")
            return None
        if self.cliente_supabase is not None:
            return self.cliente_supabase
        self.cliente_supabase = _datos_supabase.conectar_supabase()
        if self.cliente_supabase is None:
            log_evento("SUPABASE: conectar_supabase() devolvio None (revisar que exista "
                      "supabase_config.json junto al .exe, bien formado) - se sigue usando solo Sheets.")
        else:
            log_evento("SUPABASE: conexion establecida correctamente.")
        return self.cliente_supabase

    def _escribir_campana_supabase(self, nombre):
        """Doble escritura del dominio Campañas (ver MIGRACION_SUPABASE.md,
        seccion 4, paso 3): Sheets sigue siendo la fuente de lectura y la
        que manda si esto falla - esto es best-effort, nunca bloquea ni
        muestra error al usuario si Supabase no esta disponible o falla."""
        cliente = self._cliente_supabase()
        if cliente is None:
            return
        try:
            _datos_supabase.crear_campana(cliente, nombre)
        except Exception as e:
            log_evento(f"SUPABASE: fallo la doble escritura de la campaña '{nombre}': {e}")

    def _escribir_agente_supabase_crear(self, usuario, nombre, campana, password_plano, rol, campanas_asignadas):
        """Doble escritura del dominio Agentes (2do dominio, ver
        MIGRACION_SUPABASE.md): igual que Campañas, best-effort, nunca
        bloquea ni le muestra un error al usuario. El login y las listas
        de agentes siguen leyendo de Sheets a proposito, hasta el backfill
        y la ventana de verificacion (ver backfill_agentes.py)."""
        cliente = self._cliente_supabase()
        if cliente is None:
            return
        try:
            _datos_supabase.crear_agente(cliente, usuario, nombre, campana, password_plano,
                                         rol=rol, campanas_asignadas=campanas_asignadas)
        except Exception as e:
            log_evento(f"SUPABASE: fallo la doble escritura al crear el agente '{usuario}': {e}")

    def _escribir_agente_supabase_actualizar(self, usuario, nombre=None, campana=None,
                                             password_plano=None, debe_cambiar=None, rol=None,
                                             campanas_asignadas=None):
        """debe_cambiar es un bool (o None), a diferencia de la version de
        Sheets que usa "Si"/"No" - el llamador tiene que convertirlo, ya
        que aca abajo se manda tal cual a una columna boolean de Postgres."""
        cliente = self._cliente_supabase()
        if cliente is None:
            return
        try:
            _datos_supabase.actualizar_agente(cliente, usuario, nombre=nombre, campana=campana,
                                              password_plano=password_plano, debe_cambiar=debe_cambiar,
                                              rol=rol, campanas_asignadas=campanas_asignadas)
        except Exception as e:
            log_evento(f"SUPABASE: fallo la doble escritura al actualizar el agente '{usuario}': {e}")

    def _escribir_agente_supabase_eliminar(self, usuario):
        """Al ser borrado logico del lado de Supabase (activo=false, ver
        MIGRACION_SUPABASE.md), esto NO replica exactamente lo que hace
        eliminar_agente() en Sheets (que borra la fila sin condiciones) -
        es la diferencia de comportamiento ya documentada y aceptada."""
        cliente = self._cliente_supabase()
        if cliente is None:
            return
        try:
            _datos_supabase.eliminar_agente(cliente, usuario)
        except Exception as e:
            log_evento(f"SUPABASE: fallo la doble escritura al eliminar el agente '{usuario}': {e}")

    def _escribir_config_remota_supabase_enviar(self, usuario, config_parcial):
        """Doble escritura del dominio Config remota (3er dominio, ver
        MIGRACION_SUPABASE.md) - un Master empujando configuracion a un
        agente conectado. Best-effort, igual que los demas dominios."""
        cliente = self._cliente_supabase()
        if cliente is None:
            return
        try:
            _datos_supabase.enviar_config_remota(cliente, usuario, config_parcial)
        except Exception as e:
            log_evento(f"SUPABASE: fallo la doble escritura al enviar config remota a '{usuario}': {e}")

    def _escribir_config_remota_supabase_marcar_aplicada(self, usuario):
        """El lado del agente: cuando encuentra una config pendiente en
        Sheets y la marca aplicada, tambien la marca aplicada en Supabase -
        asume que la fila ya existe ahi por la doble escritura de arriba."""
        cliente = self._cliente_supabase()
        if cliente is None:
            return
        try:
            _datos_supabase.marcar_config_remota_aplicada(cliente, usuario)
        except Exception as e:
            log_evento(f"SUPABASE: fallo la doble escritura al marcar config remota aplicada de '{usuario}': {e}")

    def _escribir_estado_en_vivo_supabase(self, usuario, nombre_agente, campana, en_mute, solo_latido=False):
        """Doble escritura del dominio Estado en vivo (4to dominio, ver
        MIGRACION_SUPABASE.md). A diferencia de los dominios anteriores,
        el latido se llama cada 20s mientras dure la sesion - si Supabase
        esta caido, esto puede repetir el mismo mensaje de error cada 20s
        en el log, igual que ya pasa hoy con los errores de Sheets en este
        mismo ciclo (ver ESTADO_EN_VIVO: error al listar)."""
        cliente = self._cliente_supabase()
        if cliente is None:
            return
        try:
            _datos_supabase.actualizar_estado_en_vivo(cliente, usuario, nombre_agente, campana,
                                                       en_mute, solo_latido=solo_latido)
        except Exception as e:
            log_evento(f"SUPABASE: fallo la doble escritura de estado en vivo para '{usuario}': {e}")

    # --- AGENDA + AGENDA_SEGUIMIENTO (5to dominio, ver MIGRACION_SUPABASE.md) ---
    # Unico dominio donde Sheets y Supabase identifican una fila de forma
    # distinta (numero de fila vs id real de Postgres) - por eso, a
    # diferencia de los demas dominios, reasignar/marcar notificado/
    # actualizar status/agregar seguimiento necesitan resolver primero el
    # id real de Supabase a partir del numero de fila de Sheets (columna
    # puente "sheets_fila", ver datos_supabase.py). Si esa resolucion no
    # encuentra nada (ej. el recordatorio se creo antes de esta migracion,
    # o algo fallo en su momento), la operacion se salta en silencio sin
    # loguear error - no es un fallo, es esperable para datos viejos.

    def _escribir_recordatorio_supabase_crear(self, usuario, nombre_agente, tipo_seguimiento,
                                              fecha_hora_evento, anticipacion_min, titulo,
                                              customer_id, contacto, asunto, sot, motivo, detalle,
                                              prioridad, asignado_por):
        """Vuelve a leer la agenda de 'usuario' desde Sheets para encontrar
        el numero de fila del recordatorio recien creado (crear_recordatorio
        de Sheets no lo devuelve, y no vale la pena tocar esa funcion ya
        probada en produccion solo por esto) - la fila con el _fila mas alto
        es la recien agregada, ya que Sheets siempre agrega al final."""
        def _trabajo():
            cliente = self._cliente_supabase()
            if cliente is None:
                return
            propios = listar_recordatorios_usuario(self.worksheet_agenda, usuario)
            fila_sheets = max((r["_fila"] for r in propios), default=None)
            try:
                _datos_supabase.crear_recordatorio(cliente, usuario, nombre_agente, tipo_seguimiento,
                                                   fecha_hora_evento, anticipacion_min, titulo=titulo,
                                                   customer_id=customer_id, contacto=contacto, asunto=asunto,
                                                   sot=sot, motivo=motivo, detalle=detalle,
                                                   prioridad=prioridad, asignado_por=asignado_por,
                                                   sheets_fila=fila_sheets)
            except Exception as e:
                log_evento(f"SUPABASE: fallo la doble escritura al crear un recordatorio para '{usuario}': {e}")
        threading.Thread(target=_trabajo, daemon=True).start()

    def _escribir_recordatorio_supabase_reasignar(self, fila_sheets, nuevo_usuario, nuevo_nombre_agente):
        def _trabajo():
            cliente = self._cliente_supabase()
            if cliente is None:
                return
            id_supabase = _datos_supabase.buscar_id_agenda_por_sheets_fila(cliente, fila_sheets)
            if id_supabase is None:
                return
            try:
                _datos_supabase.reasignar_recordatorio(cliente, id_supabase, nuevo_usuario, nuevo_nombre_agente)
            except Exception as e:
                log_evento(f"SUPABASE: fallo la doble escritura al reasignar el recordatorio (fila {fila_sheets}): {e}")
        threading.Thread(target=_trabajo, daemon=True).start()

    def _escribir_recordatorio_supabase_notificado(self, fila_sheets):
        def _trabajo():
            cliente = self._cliente_supabase()
            if cliente is None:
                return
            id_supabase = _datos_supabase.buscar_id_agenda_por_sheets_fila(cliente, fila_sheets)
            if id_supabase is None:
                return
            try:
                _datos_supabase.marcar_recordatorio_notificado(cliente, id_supabase)
            except Exception as e:
                log_evento(f"SUPABASE: fallo la doble escritura al marcar notificado (fila {fila_sheets}): {e}")
        threading.Thread(target=_trabajo, daemon=True).start()

    def _escribir_recordatorio_supabase_status(self, fila_sheets, status, enlace_evidencia=None):
        def _trabajo():
            cliente = self._cliente_supabase()
            if cliente is None:
                return
            id_supabase = _datos_supabase.buscar_id_agenda_por_sheets_fila(cliente, fila_sheets)
            if id_supabase is None:
                return
            try:
                _datos_supabase.actualizar_status_agenda(cliente, id_supabase, status,
                                                         enlace_evidencia=enlace_evidencia)
            except Exception as e:
                log_evento(f"SUPABASE: fallo la doble escritura al actualizar status (fila {fila_sheets}): {e}")
        threading.Thread(target=_trabajo, daemon=True).start()

    def _escribir_seguimiento_supabase_agregar(self, fila_sheets, usuario, nombre_agente, comentario):
        def _trabajo():
            cliente = self._cliente_supabase()
            if cliente is None:
                return
            id_agenda_supabase = _datos_supabase.buscar_id_agenda_por_sheets_fila(cliente, fila_sheets)
            if id_agenda_supabase is None:
                return
            try:
                _datos_supabase.agregar_seguimiento(cliente, id_agenda_supabase, usuario, nombre_agente, comentario)
            except Exception as e:
                log_evento(f"SUPABASE: fallo la doble escritura al agregar seguimiento (fila {fila_sheets}): {e}")
        threading.Thread(target=_trabajo, daemon=True).start()

    # --- BITACORA (6to dominio, ver MIGRACION_SUPABASE.md) - mismo problema
    # de correlacion fila/id que Agenda, mismo puente "sheets_fila". ---

    def _escribir_bitacora_supabase_crear(self, sn_llamada, customer_id, nombre_cliente, motivo,
                                          notas, remedio, usuario, nombre_agente):
        """Vuelve a leer la bitacora de 'usuario' para encontrar el numero
        de fila recien creado (agregar_bloque_bitacora de Sheets no lo
        devuelve), igual que _escribir_recordatorio_supabase_crear."""
        def _trabajo():
            cliente = self._cliente_supabase()
            if cliente is None:
                return
            propios = listar_bitacora_usuario(self.worksheet_bitacora, usuario)
            fila_sheets = max((r["_fila"] for r in propios), default=None)
            try:
                _datos_supabase.agregar_bloque_bitacora(cliente, sn_llamada, customer_id, nombre_cliente,
                                                        motivo, notas, remedio, usuario=usuario,
                                                        nombre_agente=nombre_agente, sheets_fila=fila_sheets)
            except Exception as e:
                log_evento(f"SUPABASE: fallo la doble escritura al crear bitacora para '{usuario}': {e}")
        threading.Thread(target=_trabajo, daemon=True).start()

    def _escribir_bitacora_supabase_actualizar(self, fila_sheets, motivo=None, notas=None,
                                               remedio=None, sn_llamada=None, customer_id=None):
        def _trabajo():
            cliente = self._cliente_supabase()
            if cliente is None:
                return
            id_supabase = _datos_supabase.buscar_id_bitacora_por_sheets_fila(cliente, fila_sheets)
            if id_supabase is None:
                return
            try:
                _datos_supabase.actualizar_registro_bitacora(cliente, id_supabase, motivo=motivo, notas=notas,
                                                             remedio=remedio, sn_llamada=sn_llamada,
                                                             customer_id=customer_id)
            except Exception as e:
                log_evento(f"SUPABASE: fallo la doble escritura al actualizar bitacora (fila {fila_sheets}): {e}")
        threading.Thread(target=_trabajo, daemon=True).start()

    # --- EVENTOS / TME (7mo y ultimo dominio, ver MIGRACION_SUPABASE.md) ---
    # Append-only, sin operaciones de edicion posteriores (_ultima_fila_
    # espera se guarda pero no se usa en ningun lado, igual que en Sheets)
    # - no hace falta ningun puente sheets_fila/id como en Agenda/Bitacora.

    def _escribir_evento_supabase(self, usuario, nombre_agente, campana, tipo_evento, duracion_seg):
        def _trabajo():
            cliente = self._cliente_supabase()
            if cliente is None:
                return
            try:
                _datos_supabase.registrar_evento(cliente, usuario, nombre_agente, campana,
                                                 tipo_evento, duracion_seg)
            except Exception as e:
                log_evento(f"SUPABASE: fallo la doble escritura de un evento '{tipo_evento}' para '{usuario}': {e}")
        threading.Thread(target=_trabajo, daemon=True).start()

    def _campana_activa(self):
        """Campana(s) por la que se debe filtrar la vista actual:
        - None: sin filtro, ve todo (Master siempre; Ejecutivo/Supervisor
          sin restriccion de campanas asignada por un Master).
        - un string: una sola campana (Supervisor con su campana propia,
          o el filtro puntual elegido en el selector).
        - una tupla de strings: varias campanas asignadas por un Master,
          vistas agrupadas ("Todas agrupadas" para un usuario restringido
          agrupa solo las suyas, no el sistema completo)."""
        if self.rol_actual == ROL_MASTER:
            return None
        if self.rol_actual == ROL_SUPERVISOR:
            if self.campana_seleccionada:
                return self.campana_seleccionada
            if len(self.campanas_asignadas) > 1:
                return tuple(self.campanas_asignadas)
            if self.campanas_asignadas:
                return self.campanas_asignadas[0]
            return self.campana or None
        if self.rol_actual == ROL_EJECUTIVO:
            if self.campana_seleccionada:
                return self.campana_seleccionada
            if self.campanas_asignadas:
                return tuple(self.campanas_asignadas)
            return None
        return None

    def _usuarios_permitidos_activos(self):
        """Conjunto de usuarios de la campana activa, o None si no hay que
        filtrar. La agenda/bitacora no tienen columna propia de campana, asi
        que se filtra por pertenencia de usuario contra la hoja de agentes."""
        campana = self._campana_activa()
        if not campana:
            return None
        if self.worksheet_agentes is None:
            self.worksheet_agentes = conectar_hoja_agentes()
        agentes = listar_agentes(self.worksheet_agentes, campana=campana) if self.worksheet_agentes else []
        return {str(a.get("Usuario", "")).strip() for a in agentes if str(a.get("Usuario", "")).strip()}

    def _obtener_agenda_todos(self, forzar=False, ttl_seg=25):
        """Trae los recordatorios visibles para la campana activa (todos si
        no hay filtro), pero reutiliza el resultado por unos segundos en vez
        de volver a leer la hoja completa cada vez que se abre/refresca una
        pantalla. Esto evita golpear la cuota de la API de Sheets con
        lecturas repetidas en poco tiempo, que es lo que hace que TODA
        conexion con Sheets se sienta lenta. El cache es por campana para que
        cambiar de campana (Ejecutivo) no muestre datos de otra."""
        clave = self._campana_activa() or "__todas__"
        ahora = time.time()
        cache = self._cache_agenda_todos.setdefault(clave, {"datos": None, "ts": 0.0})
        if not forzar and cache["datos"] is not None and (ahora - cache["ts"]) < ttl_seg:
            return cache["datos"]
        try:
            datos = listar_recordatorios_todos(self.worksheet_agenda,
                                               usuarios_permitidos=self._usuarios_permitidos_activos())
        except Exception:
            datos = cache["datos"] or []
        cache["datos"] = datos
        cache["ts"] = ahora
        return datos

    def _mostrar_home_supervisor(self, contenido):
        for w in contenido.winfo_children():
            w.destroy()
        if self.worksheet_agenda is None:
            self.worksheet_agenda = conectar_hoja_agenda()

        fila_dividida = tk.Frame(contenido, bg=COLORS["bg"])
        fila_dividida.pack(fill="both", expand=True)
        fila_dividida.columnconfigure(0, weight=1)
        fila_dividida.columnconfigure(1, weight=0, minsize=270)
        fila_dividida.rowconfigure(0, weight=1)

        scroll = tk.Frame(fila_dividida, bg=COLORS["bg"])
        scroll.grid(row=0, column=0, sticky="nsew", padx=(22, 10), pady=18)

        panel_lateral = tk.Frame(fila_dividida, bg=COLORS["bg"])
        panel_lateral.grid(row=0, column=1, sticky="nsew", padx=(10, 22), pady=18)

        # --- Agentes en mute (tiempo real), columna lateral derecha ---
        # Alimentado por el mismo sondeo de 7s de
        # _verificar_mute_supervisor/_procesar_estados_mute.
        cont_mute_vivo, int_mute_vivo = tarjeta_redondeada(panel_lateral, COLORS["bg"], COLORS["card"], radio=14)
        cont_mute_vivo.pack(fill="both", expand=True)
        cab_mute_vivo = tk.Frame(int_mute_vivo, bg=COLORS["card"])
        cab_mute_vivo.pack(fill="x", padx=14, pady=(14, 4))
        tk.Label(cab_mute_vivo, text="Agentes en mute", bg=COLORS["card"], fg=COLORS["text"],
                 font=FONT_LABEL_BOLD, anchor="w").pack(side="left")
        self._dot_mute_vivo = tk.Frame(cab_mute_vivo, bg=COLORS["text_muted"], width=8, height=8)
        self._dot_mute_vivo.pack(side="right", pady=3)
        tk.Label(int_mute_vivo, text="Tiempo real", bg=COLORS["card"], fg=COLORS["text_muted"],
                 font=FONT_SMALL, anchor="w").pack(fill="x", padx=14, pady=(0, 6))
        self._frame_mute_vivo = tk.Frame(int_mute_vivo, bg=COLORS["card"])
        self._frame_mute_vivo.pack(fill="both", expand=True, padx=12, pady=(0, 14))
        self._pintar_agentes_mute_vivo(getattr(self, "_ultimos_estados_mute", []))

        fila_encabezado = tk.Frame(scroll, bg=COLORS["bg"])
        fila_encabezado.pack(fill="x")
        col_titulos = tk.Frame(fila_encabezado, bg=COLORS["bg"])
        col_titulos.pack(side="left", fill="x", expand=True)
        tk.Label(col_titulos, text=f"Hola, {self.nombre_agente or self.usuario}", bg=COLORS["bg"],
                 fg=COLORS["text"], font=FONT_TITLE, anchor="w").pack(fill="x")
        tk.Label(col_titulos, text="Resumen de casos pendientes", bg=COLORS["bg"],
                 fg=COLORS["text_dim"], font=FONT_LABEL, anchor="w").pack(fill="x", pady=(0, 8))
        col_refrescar = tk.Frame(fila_encabezado, bg=COLORS["bg"])
        col_refrescar.pack(side="right", anchor="ne")
        lbl_ultima_act = tk.Label(col_refrescar, text="", bg=COLORS["bg"],
                                  fg=COLORS["text_muted"], font=FONT_SMALL)
        lbl_ultima_act.pack(anchor="e")
        boton_moderno(col_refrescar, "Actualizar", lambda: cargar(forzar=True),
                     primario=False, ancho=14, icono="refresh").pack(anchor="e", pady=(4, 0))

        fila_filtro = tk.Frame(scroll, bg=COLORS["bg"])
        fila_filtro.pack(fill="x", pady=(0, 8))
        var_periodo_flags = tk.StringVar(value="Día en curso")
        seg_periodo = ctk.CTkSegmentedButton(
            fila_filtro, values=["Día en curso", "Semana en curso", "Mes en curso"], variable=var_periodo_flags,
            fg_color=COLORS["card_alt"], selected_color=COLORS["accent"],
            selected_hover_color=COLORS["accent_hover"], unselected_color=COLORS["card_alt"],
            text_color=COLORS["text"], text_color_disabled=COLORS["text_dim"],
            bg_color=COLORS["bg"], font=FONT_LABEL,
        )
        seg_periodo.pack(anchor="w")

        fila_metricas = tk.Frame(scroll, bg=COLORS["bg"])
        fila_metricas.pack(fill="x", pady=(0, 12))
        fila_metricas.columnconfigure((0, 1, 2), weight=1, uniform="m")

        def tarjeta_metrica(col, titulo, bg_tinte, fg_tinte):
            cont, inner = tarjeta_redondeada(fila_metricas, COLORS["bg"], bg_tinte, radio=12, grosor_borde=0)
            cont.grid(row=0, column=col, sticky="nsew", padx=6)
            try:
                cont.configure(height=64)
            except Exception:
                pass
            lbl_val = tk.Label(inner, text="--", bg=bg_tinte, fg=fg_tinte, font=("Archivo ExtraBold", 17))
            lbl_val.pack(pady=(10, 0))
            tk.Label(inner, text=titulo, bg=bg_tinte, fg=fg_tinte, font=FONT_SMALL).pack()
            return lbl_val

        lbl_pendientes = tarjeta_metrica(0, "Pendientes", COLORS["card_alt"], COLORS["text"])
        lbl_por_vencer = tarjeta_metrica(1, "Por vencer", "#FBF0DA", "#8C5B10")
        lbl_vencidos = tarjeta_metrica(2, "Vencidos", "#FBE7E5", "#8C2E27")

        # --- Atendidos vs pendientes: anillos por periodo + rango personalizado ---
        cont_anillos, int_anillos = tarjeta_redondeada(scroll, COLORS["bg"], COLORS["card"], radio=14)
        cont_anillos.pack(fill="x", pady=(0, 12))
        cab_an = tk.Frame(int_anillos, bg=COLORS["card"])
        cab_an.pack(fill="x", padx=16, pady=(14, 4))
        tk.Label(cab_an, text="Atendidos vs pendientes", bg=COLORS["card"], fg=COLORS["text"],
                 font=FONT_LABEL_BOLD, anchor="w").pack(side="left")
        var_modo = tk.StringVar(value="Estandar")
        seg_modo = ctk.CTkSegmentedButton(
            cab_an, values=["Estandar", "Rango personalizado"], variable=var_modo,
            fg_color=COLORS["card_alt"], selected_color=COLORS["accent"],
            selected_hover_color=COLORS["accent_hover"], unselected_color=COLORS["card_alt"],
            text_color=COLORS["text"], text_color_disabled=COLORS["text_dim"],
            bg_color=COLORS["card"], font=FONT_LABEL,
        )
        seg_modo.pack(side="right")

        fila_anillos_std = tk.Frame(int_anillos, bg=COLORS["card"])
        fila_anillos_std.pack(fill="x", padx=16, pady=(4, 14))
        cont_dia = tk.Frame(fila_anillos_std, bg=COLORS["card"])
        cont_dia.pack(side="left", expand=True)
        cont_sem = tk.Frame(fila_anillos_std, bg=COLORS["card"])
        cont_sem.pack(side="left", expand=True)
        cont_mes = tk.Frame(fila_anillos_std, bg=COLORS["card"])
        cont_mes.pack(side="left", expand=True)

        fila_rango = tk.Frame(int_anillos, bg=COLORS["card"])
        campos_rango = tk.Frame(fila_rango, bg=COLORS["card"])
        campos_rango.pack(fill="x", pady=(0, 10))
        tk.Label(campos_rango, text="Desde (DD/MM/AAAA)", bg=COLORS["card"], fg=COLORS["text_dim"],
                 font=FONT_LABEL).pack(side="left", padx=(0, 6))
        e_desde = campo_entry_moderno(campos_rango, ancho=12)
        e_desde.insert(0, date.today().replace(day=1).strftime("%d/%m/%Y"))
        e_desde.pack(side="left", padx=(0, 14))
        tk.Label(campos_rango, text="Hasta (DD/MM/AAAA)", bg=COLORS["card"], fg=COLORS["text_dim"],
                 font=FONT_LABEL).pack(side="left", padx=(0, 6))
        e_hasta = campo_entry_moderno(campos_rango, ancho=12)
        e_hasta.insert(0, date.today().strftime("%d/%m/%Y"))
        e_hasta.pack(side="left", padx=(0, 14))
        boton_moderno(campos_rango, "Ver", lambda: _calcular_rango(), primario=True, ancho=8).pack(side="left")
        cont_anillo_rango = tk.Frame(fila_rango, bg=COLORS["card"])
        cont_anillo_rango.pack(fill="x", padx=16, pady=(0, 14))

        def _alternar_modo(_valor=None):
            if var_modo.get() == "Rango personalizado":
                fila_anillos_std.pack_forget()
                fila_rango.pack(fill="x", padx=16, pady=(4, 4))
            else:
                fila_rango.pack_forget()
                fila_anillos_std.pack(fill="x", padx=16, pady=(4, 14))
        seg_modo.configure(command=_alternar_modo)

        fila_baja = tk.Frame(scroll, bg=COLORS["bg"])
        fila_baja.pack(fill="both", expand=True)
        cont_cal2 = tk.Frame(fila_baja, bg=COLORS["bg"])
        cont_cal2.pack(side="left", fill="both", padx=(0, 8))
        cont_lista2 = tk.Frame(fila_baja, bg=COLORS["bg"])
        cont_lista2.pack(side="left", fill="both", expand=True, padx=(8, 0))
        cont_cal, int_cal = tarjeta_redondeada(cont_cal2, COLORS["bg"], COLORS["card"], radio=14)
        cont_cal.pack(fill="both")
        cont_cal.configure(width=260)
        cont_lista, lista_int = tarjeta_redondeada(cont_lista2, COLORS["bg"], COLORS["card"], radio=14)
        cont_lista.pack(fill="both", expand=True)

        tk.Label(int_cal, text="Calendario de casos", bg=COLORS["card"], fg=COLORS["text"],
                 font=FONT_LABEL_BOLD, anchor="w").pack(fill="x", padx=14, pady=(12, 4))
        frame_cal_grid = tk.Frame(int_cal, bg=COLORS["card"])
        frame_cal_grid.pack(fill="x", padx=12, pady=(0, 10))
        leyenda = tk.Frame(int_cal, bg=COLORS["card"])
        leyenda.pack(fill="x", padx=14, pady=(0, 12))
        for texto, color in [("A tiempo", COLORS["semaforo_verde"]), ("Por vencer", COLORS["semaforo_amarillo"]),
                             ("Vencido", COLORS["semaforo_rojo"])]:
            fila_ley = tk.Frame(leyenda, bg=COLORS["card"])
            fila_ley.pack(anchor="w")
            tk.Frame(fila_ley, bg=color, width=8, height=8).pack(side="left", pady=2)
            tk.Label(fila_ley, text=" " + texto, bg=COLORS["card"], fg=COLORS["text_dim"],
                     font=FONT_SMALL).pack(side="left")

        cab = tk.Frame(lista_int, bg=COLORS["card"])
        cab.pack(fill="x", padx=16, pady=(14, 6))
        tk.Label(cab, text="Semáforo - casos no atendidos", bg=COLORS["card"], fg=COLORS["text"],
                 font=FONT_LABEL_BOLD, anchor="w").pack(side="left")

        frame_filas = ctk.CTkScrollableFrame(
            lista_int, fg_color=COLORS["card"], bg_color=COLORS["card"],
            scrollbar_button_color=COLORS["border_light"],
            scrollbar_button_hover_color=COLORS["text_muted"],
            corner_radius=0,
        )
        frame_filas.pack(fill="both", expand=True, padx=(12, 4), pady=(0, 12))

        estado_datos = {"todos": [], "periodos": {}}

        def _pct_atendidos(registros):
            if not registros:
                return 0.0
            atendidos = sum(1 for r in registros
                            if clasificar_semaforo(r.get("_fecha_dt"), r.get("Status"), self.cfg)[0]
                            == COLORS["semaforo_gris"])
            return atendidos / len(registros) * 100.0

        def _calcular_rango():
            for w in cont_anillo_rango.winfo_children():
                w.destroy()
            try:
                d1 = datetime.strptime(e_desde.get().strip(), "%d/%m/%Y").date()
                d2 = datetime.strptime(e_hasta.get().strip(), "%d/%m/%Y").date()
            except Exception:
                tk.Label(cont_anillo_rango, text="Formato de fecha inválido (usa DD/MM/AAAA).",
                         bg=COLORS["card"], fg=COLORS["danger"], font=FONT_LABEL).pack()
                return
            en_rango = [r for r in estado_datos["todos"]
                       if r.get("_fecha_dt") and d1 <= r["_fecha_dt"].date() <= d2]
            pct = _pct_atendidos(en_rango)
            fila_r = tk.Frame(cont_anillo_rango, bg=COLORS["card"])
            fila_r.pack()
            anillo_widget(fila_r, pct, COLORS["accent"], titulo="", bg=COLORS["card"]).pack(side="left")
            tk.Label(fila_r, text=f"{int(round(pct))}% atendidos a tiempo\nen el rango ({len(en_rango)} casos)",
                     bg=COLORS["card"], fg=COLORS["text_dim"], font=FONT_LABEL, justify="left").pack(
                     side="left", padx=14)

        def _redibujar_calendario(dias_estado):
            for w in frame_cal_grid.winfo_children():
                w.destroy()
            hoy = date.today()
            _, total_dias = calendar_mod.monthrange(hoy.year, hoy.month)
            offset = date(hoy.year, hoy.month, 1).weekday()
            nombres = ["L", "M", "M", "J", "V", "S", "D"]
            for col, n in enumerate(nombres):
                tk.Label(frame_cal_grid, text=n, bg=COLORS["card"],
                         fg=(COLORS["danger"] if col == 6 else COLORS["text_muted"]),
                         font=("Archivo", 8)).grid(row=0, column=col, padx=1, pady=1)
            for num in range(1, total_dias + 1):
                celda = num - 1 + offset
                fila_n = celda // 7 + 1
                col_n = celda % 7
                d = date(hoy.year, hoy.month, num)
                color_fondo = COLORS["card"]
                color_txt = COLORS["text"]
                if d in dias_estado:
                    peor = dias_estado[d]
                    color_fondo = peor
                    color_txt = "#FFFFFF" if peor != COLORS["semaforo_amarillo"] else "#5A3B08"
                if d == hoy:
                    color_txt = COLORS["accent"]
                tk.Label(frame_cal_grid, text=str(num), bg=color_fondo, fg=color_txt,
                         font=("Archivo", 8, "bold" if d == hoy else "normal"),
                         width=2).grid(row=fila_n, column=col_n, padx=1, pady=1, sticky="nsew")

        CLAVE_PERIODO = {"Día en curso": "dia", "Semana en curso": "semana", "Mes en curso": "mes"}

        def _pintar_periodo(_valor=None):
            clave = CLAVE_PERIODO.get(var_periodo_flags.get(), "dia")
            datos = estado_datos["periodos"].get(clave)
            if datos is None:
                return
            lbl_pendientes.configure(text=str(datos["pendientes"]))
            lbl_por_vencer.configure(text=str(datos["amarillo"]))
            lbl_vencidos.configure(text=str(datos["rojo"]))
            for w in frame_filas.winfo_children():
                w.destroy()
            if not datos["urgentes"]:
                tk.Label(frame_filas, text="No hay casos pendientes sin atender en este periodo.",
                         bg=COLORS["card"], fg=COLORS["text_dim"], font=FONT_LABEL).pack(pady=20)
            for r, color, etiqueta in datos["urgentes"][:150]:
                fila_ext, fila = fila_borde_solido(frame_filas, COLORS["bg_alt"], color, border_width=2)
                fila_ext.pack(fill="x", padx=2, pady=3)
                info = tk.Frame(fila, bg=COLORS["bg_alt"], padx=10, pady=7)
                info.pack(side="left", fill="x", expand=True)
                agente_txt = f"{r.get('Nombre del agente', '') or r.get('Usuario', '')}"
                fdt = r.get("_fecha_dt")
                hora_txt = fdt.strftime("%d/%m %H:%M") if fdt else "??"
                tk.Label(info, text=f"{agente_txt}  -  {hora_txt}", bg=COLORS["bg_alt"],
                         fg=COLORS["text"], font=FONT_LABEL_BOLD, anchor="w").pack(fill="x")
                tk.Label(info, text=f"{etiqueta} - {titulo_evento(r)}",
                         bg=COLORS["bg_alt"], fg=COLORS["text_dim"], font=FONT_SMALL,
                         anchor="w").pack(fill="x")
                boton_moderno(fila, "Reasignar",
                             lambda reg=r: self._dialogo_reasignar_pendiente(
                                 reg, self.root, lambda: cargar(forzar=True)),
                             primario=True, ancho=12, icono="user").pack(side="right", padx=(4, 10), pady=8)
                boton_moderno(fila, "Ver detalle",
                             lambda reg=r: self._dialogo_detalle_pendiente_sup(
                                 reg, self.root, lambda: cargar(forzar=True)),
                             primario=False, ancho=12, icono="chart").pack(side="right", padx=4, pady=8)

        seg_periodo.configure(command=_pintar_periodo)

        def cargar(forzar=False):
            def trabajo():
                todos = self._obtener_agenda_todos(forzar=forzar)
                def pintar():
                    self._procesar_home_supervisor(todos, estado_datos, cont_dia, cont_sem, cont_mes,
                                                   lbl_pendientes, lbl_por_vencer, lbl_vencidos,
                                                   _redibujar_calendario, _pintar_periodo)
                    try:
                        lbl_ultima_act.configure(text=f"Actualizado {datetime.now().strftime('%H:%M:%S')}")
                    except Exception:
                        pass
                self.root.after(0, pintar)
            threading.Thread(target=trabajo, daemon=True).start()
        cargar()

        def _auto_refrescar_home():
            # Se reprograma a si misma cada 60s, pero se detiene sola en cuanto
            # el supervisor navega a otra pantalla (esta se destruye entonces).
            if not scroll.winfo_exists():
                return
            cargar(forzar=True)
            self.root.after(60000, _auto_refrescar_home)
        self.root.after(60000, _auto_refrescar_home)

    def _procesar_home_supervisor(self, todos, estado_datos, cont_dia, cont_sem, cont_mes,
                                  lbl_pendientes, lbl_por_vencer, lbl_vencidos,
                                  _redibujar_calendario, _pintar_periodo):
        """Envoltorio con manejo de errores visible: si algo falla calculando
        las metricas, se muestra un aviso en los anillos en vez de dejarlos
        vacios sin explicacion (que es lo que pasaba antes)."""
        try:
            self._procesar_home_supervisor_impl(
                todos, estado_datos, cont_dia, cont_sem, cont_mes,
                lbl_pendientes, lbl_por_vencer, lbl_vencidos,
                _redibujar_calendario, _pintar_periodo)
        except Exception as e:
            import traceback
            tb_texto = traceback.format_exc()
            traceback.print_exc()
            try:
                log_evento("ERROR home supervisor:\n" + tb_texto)
            except Exception:
                pass
            for c in (cont_dia, cont_sem, cont_mes):
                for w in c.winfo_children():
                    w.destroy()
            ultima_linea = [l for l in tb_texto.strip().splitlines() if l.strip()][-1]
            linea_origen = ""
            for l in reversed(tb_texto.strip().splitlines()):
                if l.strip().startswith("File") and "mdy_call_reminder" in l:
                    linea_origen = l.strip()
                    break
            tk.Label(cont_dia, text="No se pudo calcular\nlas metricas.\n\n"
                     + type(e).__name__ + ": " + str(e)[:120] + "\n\n" + linea_origen,
                     bg=COLORS["card"], fg=COLORS["danger"], font=FONT_SMALL,
                     justify="center", wraplength=160).pack(pady=10)

    def _procesar_home_supervisor_impl(self, todos, estado_datos, cont_dia, cont_sem, cont_mes,
                                  lbl_pendientes, lbl_por_vencer, lbl_vencidos,
                                  _redibujar_calendario, _pintar_periodo):
        """Calcula los 3 periodos (dia/semana/mes) a partir de los datos YA
        descargados y repinta anillos + calendario. No hace ninguna llamada a
        Sheets: separar esto de cargar() es lo que permite que el selector
        Dia/Semana/Mes cambie de vista al instante."""
        estado_datos["todos"] = todos

        def _pct_atendidos(registros):
            if not registros:
                return 0.0
            atendidos = sum(1 for r in registros
                            if clasificar_semaforo(r.get("_fecha_dt"), r.get("Status"), self.cfg)[0]
                            == COLORS["semaforo_gris"])
            return atendidos / len(registros) * 100.0

        hoy = date.today()
        inicio_semana = hoy - timedelta(days=hoy.weekday())
        fin_semana = inicio_semana + timedelta(days=6)
        de_hoy = [r for r in todos if r.get("_fecha_dt") and r["_fecha_dt"].date() == hoy]
        de_semana = [r for r in todos if r.get("_fecha_dt")
                    and inicio_semana <= r["_fecha_dt"].date() <= fin_semana]
        de_mes = [r for r in todos if r.get("_fecha_dt")
                 and r["_fecha_dt"].year == hoy.year and r["_fecha_dt"].month == hoy.month]

        pct_dia = _pct_atendidos(de_hoy)
        pct_semana = _pct_atendidos(de_semana)
        pct_mes = _pct_atendidos(de_mes)

        orden_severidad = {COLORS["semaforo_rojo"]: 2, COLORS["semaforo_amarillo"]: 1,
                           COLORS["semaforo_verde"]: 0}
        dias_estado = {}
        for r in de_mes:
            color, _ = clasificar_semaforo(r.get("_fecha_dt"), r.get("Status"), self.cfg)
            d = r["_fecha_dt"].date()
            if color in orden_severidad:
                if d not in dias_estado or orden_severidad[color] > orden_severidad.get(dias_estado[d], -1):
                    dias_estado[d] = color

        def _clasificar_periodo(registros):
            pendientes = amarillo = rojo = 0
            urgentes = []
            for r in registros:
                color, etiqueta = clasificar_semaforo(r.get("_fecha_dt"), r.get("Status"), self.cfg)
                if color == COLORS["semaforo_gris"]:
                    continue
                pendientes += 1
                if color == COLORS["semaforo_amarillo"]:
                    amarillo += 1
                    urgentes.append((r, color, etiqueta))
                elif color == COLORS["semaforo_rojo"]:
                    rojo += 1
                    urgentes.append((r, color, etiqueta))
            urgentes.sort(key=lambda t: 0 if t[1] == COLORS["semaforo_rojo"] else 1)
            return {"pendientes": pendientes, "amarillo": amarillo, "rojo": rojo, "urgentes": urgentes}

        estado_datos["periodos"] = {
            "dia": _clasificar_periodo(de_hoy),
            "semana": _clasificar_periodo(de_semana),
            "mes": _clasificar_periodo(de_mes),
        }

        for c in (cont_dia, cont_sem, cont_mes):
            for w in c.winfo_children():
                w.destroy()
        # El mockup (complianceRings, panel "Atendidos vs pendientes" de
        # Supervisor) pinta los 3 anillos con el mismo #188A5C (accent) -
        # aca el del medio usaba warning por criterio propio, sin base en
        # el mockup. Tamano/grosor 78px/10px calca el 78px-outer/58px-inner
        # del mockup (diferencia de 20px de diametro = 10px de grosor).
        anillo_widget(cont_dia, pct_dia, COLORS["accent"], tam=78, grosor=10,
                      titulo=f"Diario ({len(de_hoy)} casos)", bg=COLORS["card"]).pack()
        anillo_widget(cont_sem, pct_semana, COLORS["accent"], tam=78, grosor=10,
                      titulo=f"Semanal ({len(de_semana)} casos)", bg=COLORS["card"]).pack()
        anillo_widget(cont_mes, pct_mes, COLORS["accent"], tam=78, grosor=10,
                      titulo=f"Mes en curso ({len(de_mes)} casos)", bg=COLORS["card"]).pack()
        _redibujar_calendario(dias_estado)
        _pintar_periodo()


    def _cerrar_sesion_supervisor(self):
        self.usuario = ""
        self.nombre_agente = ""
        self.campana = ""
        self.campana_seleccionada = None
        self.campanas_asignadas = []
        self.rol_actual = ROL_AGENTE
        # La pantalla de Supervisor/Ejecutivo/Master deja la ventana en
        # 1160x720, redimensionable y con minsize(960, 600); el login se
        # diseno para 480x540 fija (igual que al arrancar la app, ver
        # __init__). Sin resetear el minsize, Tk lo sigue respetando como
        # piso aunque se pida un geometry mas chico: la ventana queda
        # forzada a 960x600 con el formulario de login angosto perdido en
        # una ventana mucho mas grande y casi vacia (se ve "en blanco").
        # Ademas, si el usuario maximizo la ventana (habitual en una
        # pantalla de dashboard redimensionable), Windows la deja en
        # estado "zoomed": mientras siga zoomed, geometry() no tiene
        # efecto real (la ventana se sigue viendo maximizada, con el login
        # angosto perdido adentro) hasta restaurarla primero con state().
        try:
            self.root.state("normal")
            # update_idletasks() solo procesa tareas de redibujado
            # pendientes; el cambio de estado (restaurar de maximizado) es
            # un mensaje de ventana de Windows que necesita un update()
            # completo (procesa TODOS los eventos pendientes, no solo los
            # de idle) para aplicarse antes de pedir un geometry nuevo -
            # si no, el geometry siguiente puede aplicarse sobre el estado
            # viejo (todavia maximizado) y quedar sin efecto.
            self.root.update()
        except Exception:
            pass
        self.root.resizable(False, False)
        self.root.minsize(1, 1)
        self.root.geometry(f"480x{ALTURA_LOGIN + ALTURA_BARRA_TITULO_PROPIA}")
        self._construir_pantalla_login()
        self.root.update_idletasks()
        try:
            log_evento(
                "DIAGNOSTICO cierre de sesion -> login: "
                f"geometry={self.root.winfo_geometry()!r} "
                f"state={self.root.state()!r} "
                f"viewable={self.root.winfo_viewable()!r} "
                f"ismapped={self.root.winfo_ismapped()!r} "
                f"hijos_root={len(self.root.winfo_children())} "
                f"ancho_x_alto_reales={self.root.winfo_width()}x{self.root.winfo_height()}"
            )
        except Exception:
            pass

    # -------------------------------------------------
    # SUPERVISOR: BITACORAS
    # -------------------------------------------------
    def abrir_bitacoras_personal(self):
        if self.worksheet_bitacora is None:
            self.worksheet_bitacora = conectar_hoja_bitacora()
        if self.worksheet_bitacora is None:
            messagebox.showerror("Sin conexión", "No se pudo conectar con la hoja de bitácora.")
            return
        win = tk.Toplevel(self.root)
        win.title("Bitácoras de personal - MDY Call Reminder")
        win.configure(bg=COLORS["bg"])
        configurar_ventana(win, 980, 580, ancho_min=760, alto_min=440, centrar_en=self.root)
        win.grab_set()
        win.transient(self.root)
        encabezado_ventana(win, "chart", "Bitacoras de personal",
                          "Vista de solo lectura de las bitacoras de todos los agentes")
        filtros = tk.Frame(win, bg=COLORS["bg"])
        filtros.pack(fill="x", padx=18, pady=(0, 10))
        hoy = date.today()
        var_filtrar_fecha = tk.BooleanVar(value=False)
        var_dia = tk.StringVar(value=str(hoy.day))
        var_mes = tk.StringVar(value=str(hoy.month))
        var_anio = tk.StringVar(value=str(hoy.year))
        tk.Label(filtros, text="Filtrar por fecha:", bg=COLORS["bg"], fg=COLORS["text_dim"],
                 font=FONT_LABEL_BOLD).grid(row=0, column=0, sticky="w", padx=(0, 8))
        chk_fecha = tk.Checkbutton(filtros, variable=var_filtrar_fecha, bg=COLORS["bg"],
                                   activebackground=COLORS["bg"], selectcolor=COLORS["card"])
        chk_fecha.grid(row=0, column=1, sticky="w")
        dias = [str(d) for d in range(1, 32)]
        meses = [str(m) for m in range(1, 13)]
        anios = [str(a) for a in range(hoy.year - 3, hoy.year + 1)]
        cb_dia = combobox_moderno(filtros, textvariable=var_dia, values=dias, width=4, state="readonly")
        cb_mes = combobox_moderno(filtros, textvariable=var_mes, values=meses, width=4, state="readonly")
        cb_anio = combobox_moderno(filtros, textvariable=var_anio, values=anios, width=6, state="readonly")
        cb_dia.grid(row=0, column=2, padx=2)
        tk.Label(filtros, text="/", bg=COLORS["bg"], fg=COLORS["text_dim"]).grid(row=0, column=3)
        cb_mes.grid(row=0, column=4, padx=2)
        tk.Label(filtros, text="/", bg=COLORS["bg"], fg=COLORS["text_dim"]).grid(row=0, column=5)
        cb_anio.grid(row=0, column=6, padx=(2, 10))
        def ajustar_dias_disponibles():
            try:
                _, ultimo_dia = calendar_mod.monthrange(int(var_anio.get()), int(var_mes.get()))
            except Exception:
                ultimo_dia = 31
            cb_dia["values"] = [str(d) for d in range(1, ultimo_dia + 1)]
            if int(var_dia.get() or 1) > ultimo_dia:
                var_dia.set(str(ultimo_dia))
        tk.Label(filtros, text="Usuario:", bg=COLORS["bg"], fg=COLORS["text_dim"],
                 font=FONT_LABEL_BOLD).grid(row=0, column=7, sticky="w", padx=(10, 8))
        e_filtro_usuario = campo_entry_moderno(filtros, ancho=14)
        e_filtro_usuario.grid(row=0, column=8, padx=(0, 10))
        tk.Label(filtros, text="SN de llamada:", bg=COLORS["bg"], fg=COLORS["text_dim"],
                 font=FONT_LABEL_BOLD).grid(row=0, column=9, sticky="w", padx=(10, 8))
        e_filtro_llamante = campo_entry_moderno(filtros, ancho=14)
        e_filtro_llamante.grid(row=0, column=10, padx=(0, 10))
        style = ttk.Style(win)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("BitacoraSup.Treeview", background=COLORS["card"], fieldbackground=COLORS["card"],
                        foreground=COLORS["text"], rowheight=26, borderwidth=0, font=FONT_LABEL)
        style.configure("BitacoraSup.Treeview.Heading", background=COLORS["bg_header"], foreground=COLORS["text"],
                        font=FONT_LABEL_BOLD, relief="flat")
        style.map("BitacoraSup.Treeview", background=[("selected", COLORS["card_selected"])])
        cols = ("usuario", "guardado", "modificado", "llamante", "customer_id", "motivo", "notas", "solucion")
        encabezados = {"usuario": "Usuario", "guardado": "Fecha de guardado", "modificado": "Ult. modificación",
                       "llamante": "SN de llamada", "customer_id": "Customer ID",
                       "motivo": "Motivo", "notas": "Notas", "solucion": "solución"}
        anchos = {"usuario": 90, "guardado": 130, "modificado": 130, "llamante": 100, "customer_id": 90,
                  "motivo": 130, "notas": 170, "solucion": 130}
        tabla_frame = tk.Frame(win, bg=COLORS["bg"])
        tabla_frame.pack(fill="both", expand=True, padx=18)
        tabla = ttk.Treeview(tabla_frame, columns=cols, show="headings", style="BitacoraSup.Treeview", height=14)
        for c in cols:
            tabla.heading(c, text=encabezados[c])
            tabla.column(c, width=anchos[c], anchor="w")
        scroll_y = BarraDesplazamiento(tabla_frame, orient="vertical", command=tabla.yview,
                                       bg_exterior=COLORS["bg"])
        tabla.configure(yscrollcommand=scroll_y.set)
        tabla.pack(side="left", fill="both", expand=True)
        scroll_y.pack(side="right", fill="y")
        lbl_vacio = tk.Label(win, text="No hay registros para los filtros seleccionados.",
                             bg=COLORS["bg"], fg=COLORS["text_muted"], font=FONT_LABEL)
        def refrescar_tabla():
            tabla.delete(*tabla.get_children())
            lbl_vacio.pack_forget()
            fecha_filtro = None
            if var_filtrar_fecha.get():
                try:
                    fecha_filtro = date(int(var_anio.get()), int(var_mes.get()), int(var_dia.get()))
                except Exception:
                    messagebox.showwarning("Fecha inválida", "La fecha no es válida.", parent=win)
                    return
            registros = listar_bitacora_todos(self.worksheet_bitacora, fecha=fecha_filtro,
                                              usuario=e_filtro_usuario.get().strip() or None,
                                              sn_llamada=e_filtro_llamante.get().strip() or None,
                                              usuarios_permitidos=self._usuarios_permitidos_activos())
            for r in registros:
                tabla.insert("", "end", values=(
                    r.get("Usuario", ""), r.get("Fecha y hora de guardado", ""),
                    r.get("Fecha de ultima modificacion", ""), r.get("SN de llamada", ""),
                    r.get("Customer ID", ""),
                    r.get("Motivo de llamada", ""), r.get("Notas de la llamada", ""),
                    r.get("solucion", "")))
            if not registros:
                lbl_vacio.pack(anchor="w", padx=18, pady=(4, 0))
        refrescar_tabla()
        def on_cambio_mes_o_anio(_evt=None):
            ajustar_dias_disponibles()
            refrescar_tabla()
        cb_dia.bind("<<ComboboxSelected>>", lambda _e: refrescar_tabla())
        cb_mes.bind("<<ComboboxSelected>>", on_cambio_mes_o_anio)
        cb_anio.bind("<<ComboboxSelected>>", on_cambio_mes_o_anio)
        chk_fecha.config(command=refrescar_tabla)
        e_filtro_usuario.bind("<KeyRelease>", lambda _e: refrescar_tabla())
        e_filtro_llamante.bind("<KeyRelease>", lambda _e: refrescar_tabla())
        boton_moderno(win, "Refrescar", refrescar_tabla, primario=False, ancho=14, icono="refresh").pack(anchor="w", padx=18, pady=(8, 16))
        _finalizar_tamano_ventana(win, centrar_en=self.root)

    # -------------------------------------------------
    # SUPERVISOR: TME
    # -------------------------------------------------
    def abrir_registros_tme(self):
        if self.worksheet is None:
            self.worksheet = conectar_sheets()
        if self.worksheet is None:
            messagebox.showerror("Sin conexión", "No se pudo conectar con la hoja de eventos (TME).")
            return
        win = tk.Toplevel(self.root)
        win.title("Registros de TME - MDY Call Reminder")
        win.configure(bg=COLORS["bg"])
        configurar_ventana(win, 820, 580, ancho_min=660, alto_min=440, centrar_en=self.root)
        win.grab_set()
        win.transient(self.root)
        encabezado_ventana(win, "clock", "Registros de TME",
                          "Eventos registrados por todos los agentes (solo lectura)")
        filtros = tk.Frame(win, bg=COLORS["bg"])
        filtros.pack(fill="x", padx=18, pady=(0, 6))
        filtros2 = tk.Frame(win, bg=COLORS["bg"])
        filtros2.pack(fill="x", padx=18, pady=(0, 10))
        hoy = date.today()
        var_filtrar_fecha = tk.BooleanVar(value=False)
        var_dia = tk.StringVar(value=str(hoy.day))
        var_mes = tk.StringVar(value=str(hoy.month))
        var_anio = tk.StringVar(value=str(hoy.year))
        tk.Label(filtros, text="Filtrar por fecha:", bg=COLORS["bg"], fg=COLORS["text_dim"],
                 font=FONT_LABEL_BOLD).grid(row=0, column=0, sticky="w", padx=(0, 8))
        chk_fecha = tk.Checkbutton(filtros, variable=var_filtrar_fecha, bg=COLORS["bg"],
                                   activebackground=COLORS["bg"], selectcolor=COLORS["card"])
        chk_fecha.grid(row=0, column=1, sticky="w")
        dias = [str(d) for d in range(1, 32)]
        meses = [str(m) for m in range(1, 13)]
        anios = [str(a) for a in range(hoy.year - 3, hoy.year + 1)]
        cb_dia = combobox_moderno(filtros, textvariable=var_dia, values=dias, width=4, state="readonly")
        cb_mes = combobox_moderno(filtros, textvariable=var_mes, values=meses, width=4, state="readonly")
        cb_anio = combobox_moderno(filtros, textvariable=var_anio, values=anios, width=6, state="readonly")
        cb_dia.grid(row=0, column=2, padx=2)
        tk.Label(filtros, text="/", bg=COLORS["bg"], fg=COLORS["text_dim"]).grid(row=0, column=3)
        cb_mes.grid(row=0, column=4, padx=2)
        tk.Label(filtros, text="/", bg=COLORS["bg"], fg=COLORS["text_dim"]).grid(row=0, column=5)
        cb_anio.grid(row=0, column=6, padx=(2, 10))
        def ajustar_dias_disponibles():
            try:
                _, ultimo_dia = calendar_mod.monthrange(int(var_anio.get()), int(var_mes.get()))
            except Exception:
                ultimo_dia = 31
            cb_dia["values"] = [str(d) for d in range(1, ultimo_dia + 1)]
            if int(var_dia.get() or 1) > ultimo_dia:
                var_dia.set(str(ultimo_dia))
        tk.Label(filtros, text="Usuario:", bg=COLORS["bg"], fg=COLORS["text_dim"],
                 font=FONT_LABEL_BOLD).grid(row=0, column=7, sticky="w", padx=(10, 8))
        e_filtro_usuario = campo_entry_moderno(filtros, ancho=14)
        e_filtro_usuario.grid(row=0, column=8, padx=(0, 10))
        tk.Label(filtros2, text="Status:", bg=COLORS["bg"], fg=COLORS["text_dim"],
                 font=FONT_LABEL_BOLD).pack(side="left", padx=(0, 8))
        var_status = tk.StringVar(value="Todos")
        cb_status = combobox_moderno(filtros2, textvariable=var_status, values=["Todos"],
                                 width=18, state="readonly")
        cb_status.pack(side="left", padx=(0, 10))
        def refrescar_opciones_status():
            disponibles = listar_status_disponibles(self.worksheet)
            cb_status["values"] = ["Todos"] + disponibles
            if var_status.get() not in (["Todos"] + disponibles):
                var_status.set("Todos")
        refrescar_opciones_status()
        style = ttk.Style(win)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("TmeSup.Treeview", background=COLORS["card"], fieldbackground=COLORS["card"],
                        foreground=COLORS["text"], rowheight=26, borderwidth=0, font=FONT_LABEL)
        style.configure("TmeSup.Treeview.Heading", background=COLORS["bg_header"], foreground=COLORS["text"],
                        font=FONT_LABEL_BOLD, relief="flat")
        style.map("TmeSup.Treeview", background=[("selected", COLORS["card_selected"])])
        cols = ("usuario", "nombre", "campana", "fecha", "status", "tiempo")
        encabezados = {"usuario": "Usuario", "nombre": "Nombre del agente", "campana": "Nombre de la campaña",
                       "fecha": "Fecha_Hora", "status": "Status", "tiempo": "Tiempo en espera (s)"}
        anchos = {"usuario": 95, "nombre": 150, "campana": 130, "fecha": 140, "status": 110, "tiempo": 130}
        tabla_frame = tk.Frame(win, bg=COLORS["bg"])
        tabla_frame.pack(fill="both", expand=True, padx=18)
        tabla = ttk.Treeview(tabla_frame, columns=cols, show="headings", style="TmeSup.Treeview", height=14)
        for c in cols:
            tabla.heading(c, text=encabezados[c])
            tabla.column(c, width=anchos[c], anchor="w")
        scroll_y = BarraDesplazamiento(tabla_frame, orient="vertical", command=tabla.yview,
                                       bg_exterior=COLORS["bg"])
        tabla.configure(yscrollcommand=scroll_y.set)
        tabla.pack(side="left", fill="both", expand=True)
        scroll_y.pack(side="right", fill="y")
        lbl_vacio = tk.Label(win, text="No hay registros para los filtros seleccionados.",
                             bg=COLORS["bg"], fg=COLORS["text_muted"], font=FONT_LABEL)
        lbl_promedio = tk.Label(win, text="", bg=COLORS["bg"], fg=COLORS["text_dim"], font=FONT_LABEL_BOLD)
        def refrescar_tabla():
            tabla.delete(*tabla.get_children())
            lbl_vacio.pack_forget()
            fecha_filtro = None
            if var_filtrar_fecha.get():
                try:
                    fecha_filtro = date(int(var_anio.get()), int(var_mes.get()), int(var_dia.get()))
                except Exception:
                    messagebox.showwarning("Fecha inválida", "La fecha no es válida.", parent=win)
                    return
            fecha_txt = fecha_filtro.strftime("%Y-%m-%d") if fecha_filtro else None
            status_filtro = var_status.get()
            registros = listar_eventos(self.worksheet, fecha=fecha_txt,
                                       usuario=e_filtro_usuario.get().strip() or None,
                                       status=status_filtro if status_filtro != "Todos" else None,
                                       campana=self._campana_activa())
            duraciones = []
            for r in registros:
                tiempo_txt = _valor_evento(r, "tiempo_espera")
                tabla.insert("", "end", values=(
                    _valor_evento(r, "usuario"), _valor_evento(r, "nombre_agente"),
                    _valor_evento(r, "campana"), _valor_evento(r, "fecha_hora"),
                    _valor_evento(r, "status"), tiempo_txt))
                try:
                    if str(_valor_evento(r, "status")).strip().upper() == "ESPERA":
                        duraciones.append(float(tiempo_txt))
                except Exception:
                    pass
            if not registros:
                lbl_vacio.pack(anchor="w", padx=18, pady=(4, 0))
                lbl_promedio.config(text="")
            else:
                promedio = sum(duraciones) / len(duraciones) if duraciones else 0
                texto_promedio = f"Total de registros: {len(registros)}"
                if duraciones:
                    texto_promedio += f"   -   TME promedio (espera): {promedio:.1f}s"
                lbl_promedio.config(text=texto_promedio)
        refrescar_tabla()
        def on_cambio_mes_o_anio(_evt=None):
            ajustar_dias_disponibles()
            refrescar_tabla()
        cb_dia.bind("<<ComboboxSelected>>", lambda _e: refrescar_tabla())
        cb_mes.bind("<<ComboboxSelected>>", on_cambio_mes_o_anio)
        cb_anio.bind("<<ComboboxSelected>>", on_cambio_mes_o_anio)
        chk_fecha.config(command=refrescar_tabla)
        e_filtro_usuario.bind("<KeyRelease>", lambda _e: refrescar_tabla())
        cb_status.bind("<<ComboboxSelected>>", lambda _e: refrescar_tabla())
        e_filtro_titulo.bind("<KeyRelease>", lambda _e: refrescar_tabla())
        lbl_promedio.pack(anchor="w", padx=18, pady=(8, 0))
        botonera_final = tk.Frame(win, bg=COLORS["bg"])
        botonera_final.pack(anchor="w", padx=18, pady=(6, 16))
        boton_moderno(botonera_final, "Refrescar", refrescar_tabla, primario=False, ancho=14, icono="refresh").pack(side="left", padx=(0, 6))
        boton_moderno(botonera_final, "Actualizar opciones de Status",
                      refrescar_opciones_status, primario=False, ancho=24).pack(side="left")
        _finalizar_tamano_ventana(win, centrar_en=self.root)

    # -------------------------------------------------
    # SUPERVISOR: ALTA DE PERSONAL
    # -------------------------------------------------
    def abrir_alta_personal(self):
        if self.worksheet_agentes is None:
            self.worksheet_agentes = conectar_hoja_agentes()
        if self.worksheet_agentes is None:
            messagebox.showerror("Sin conexión", "No se pudo conectar con la hoja de agentes.")
            return
        dlg = tk.Toplevel(self.root)
        dlg.title("Alta de personal - MDY Call Reminder")
        dlg.configure(bg=COLORS["bg"])
        configurar_ventana(dlg, 380, 560, ancho_min=340, alto_min=460, centrar_en=self.root)
        dlg.grab_set()
        dlg.transient(self.root)
        encabezado_ventana(dlg, "plus", "Alta de personal")
        card = tk.Frame(dlg, bg=COLORS["card"], padx=20, pady=18)
        card.pack(fill="both", expand=True, padx=16)
        def campo(etiqueta):
            tk.Label(card, text=etiqueta, bg=COLORS["card"], fg=COLORS["text_dim"],
                     font=FONT_LABEL_BOLD, anchor="w").pack(fill="x", pady=(8, 3))
            # fondo_blanco=True: el mockup pinta estos campos blancos con
            # borde (no con el relleno tenido de siempre).
            e = campo_entry_moderno(card, ancho=28, fondo_blanco=True)
            e.pack(fill="x", ipady=5)
            return e
        e_usuario = campo("Usuario")
        e_nombre = campo("Nombre completo")
        campanas_permitidas, campana_bloqueada, valor_inicial_campana = self._alcance_campana_creacion()
        var_campana = self._construir_selector_campana(
            card, dlg, valor_inicial_campana,
            campanas_permitidas=campanas_permitidas, bloqueada=campana_bloqueada)
        e_clave = campo("Contraseña genérica inicial")
        e_clave.configure(show="*")
        tk.Label(card, text="Deberá cambiarla en su primer inicio de sesión.",
                 bg=COLORS["card"], fg=COLORS["text_muted"], font=("Archivo", 8)).pack(anchor="w", pady=(2, 0))
        tk.Label(card, text="Rol", bg=COLORS["card"], fg=COLORS["text_dim"],
                 font=FONT_LABEL_BOLD, anchor="w").pack(fill="x", pady=(10, 3))
        var_rol = tk.StringVar(value=ROL_AGENTE)
        valores_rol = ([ROL_AGENTE, ROL_SUPERVISOR, ROL_EJECUTIVO, ROL_MASTER]
                      if self.rol_actual == ROL_MASTER else [ROL_AGENTE, ROL_SUPERVISOR])
        cb_rol = combobox_moderno(card, textvariable=var_rol, values=valores_rol,
                              state="readonly", font=FONT_LABEL, style="MDY.TCombobox")
        cb_rol.pack(fill="x", ipady=3)
        obtener_campanas_asignadas = None
        if self.rol_actual == ROL_MASTER:
            obtener_campanas_asignadas = self._construir_selector_multi_campanas(card, [])
        def guardar():
            usuario = e_usuario.get().strip()
            nombre = e_nombre.get().strip()
            campana_v = var_campana.get().strip()
            clave = e_clave.get().strip()
            rol_v = var_rol.get()
            if not usuario or not nombre or not clave or (rol_v not in (ROL_EJECUTIVO, ROL_MASTER) and not campana_v):
                messagebox.showwarning("Validación", "Completa todos los campos.", parent=dlg)
                return
            if rol_v in (ROL_EJECUTIVO, ROL_MASTER) and self.rol_actual != ROL_MASTER:
                messagebox.showerror("Permiso denegado",
                                     "Solo una cuenta Master puede crear cuentas Ejecutivo o Master.",
                                     parent=dlg)
                return
            if campana_bloqueada and campana_v != valor_inicial_campana:
                messagebox.showerror("Permiso denegado",
                                     "Solo puedes crear cuentas de tu(s) campaña(s) asignada(s).", parent=dlg)
                return
            if (campanas_permitidas is not None
                    and campana_v.lower() not in {c.strip().lower() for c in campanas_permitidas}):
                messagebox.showerror("Permiso denegado",
                                     "Solo puedes crear cuentas de tus campañas asignadas.", parent=dlg)
                return
            fila_existente, _ = buscar_agente(self.worksheet_agentes, usuario)
            if fila_existente is not None:
                messagebox.showerror("Usuario existente", "Ya existe una cuenta con ese usuario.", parent=dlg)
                return
            campanas_asignadas_v = obtener_campanas_asignadas() if obtener_campanas_asignadas else None
            ok = crear_agente(self.worksheet_agentes, usuario, nombre, campana_v, clave, rol=rol_v,
                              campanas_asignadas=campanas_asignadas_v)
            if ok:
                self._escribir_agente_supabase_crear(usuario, nombre, campana_v, clave, rol_v,
                                                     campanas_asignadas_v)
                messagebox.showinfo("Personal creado",
                                    f"Cuenta creada.\nUsuario: {usuario}\nContrasena: {clave}\nRol: {rol_v}",
                                    parent=dlg)
                dlg.destroy()
            else:
                messagebox.showerror("Error", "No se pudo crear la cuenta.", parent=dlg)
        fila_botones_alta = tk.Frame(card, bg=COLORS["card"])
        fila_botones_alta.pack(pady=(16, 0), fill="x")
        boton_moderno(fila_botones_alta, "Cancelar", dlg.destroy, primario=False, ancho=12).pack(
            side="left", fill="x", expand=True, padx=(0, 5))
        boton_moderno(fila_botones_alta, "Crear cuenta", guardar, primario=True, ancho=12, icono="plus").pack(
            side="left", fill="x", expand=True, padx=(5, 0))
        _finalizar_tamano_ventana(dlg, centrar_en=self.root)

    # -------------------------------------------------
    # SUPERVISOR: AGENDA DE CAMPAÑA (con reasignacion)
    # -------------------------------------------------
    def abrir_agenda_campana(self):
        if self.worksheet_agenda is None:
            self.worksheet_agenda = conectar_hoja_agenda()
        if self.worksheet_agenda is None:
            messagebox.showerror("Sin conexión", "No se pudo conectar con la hoja de agenda.")
            return
        if self.worksheet_agentes is None:
            self.worksheet_agentes = conectar_hoja_agentes()
        win = tk.Toplevel(self.root)
        win.title("Agenda de campaña - MDY Call Reminder")
        win.configure(bg=COLORS["bg"])
        configurar_ventana(win, 1100, 640, ancho_min=900, alto_min=500, centrar_en=self.root)
        win.grab_set()
        win.transient(self.root)
        encabezado_ventana(win, "calendar", "Agenda de campaña",
                          "Pendientes de todos los agentes. Clic en un pendiente para reasignar.")
        filtros = tk.Frame(win, bg=COLORS["bg"])
        filtros.pack(fill="x", padx=18, pady=(0, 10))
        hoy = date.today()
        var_filtrar_fecha = tk.BooleanVar(value=True)
        var_dia = tk.StringVar(value=str(hoy.day))
        var_mes = tk.StringVar(value=str(hoy.month))
        var_anio = tk.StringVar(value=str(hoy.year))
        tk.Label(filtros, text="Fecha:", bg=COLORS["bg"], fg=COLORS["text_dim"],
                 font=FONT_LABEL_BOLD).grid(row=0, column=0, sticky="w", padx=(0, 8))
        chk_fecha = tk.Checkbutton(filtros, variable=var_filtrar_fecha, bg=COLORS["bg"],
                                   activebackground=COLORS["bg"], selectcolor=COLORS["card"])
        chk_fecha.grid(row=0, column=1, sticky="w")
        dias = [str(d) for d in range(1, 32)]
        meses = [str(m) for m in range(1, 13)]
        anios = [str(a) for a in range(hoy.year - 1, hoy.year + 2)]
        cb_dia = combobox_moderno(filtros, textvariable=var_dia, values=dias, width=4, state="readonly")
        cb_mes = combobox_moderno(filtros, textvariable=var_mes, values=meses, width=4, state="readonly")
        cb_anio = combobox_moderno(filtros, textvariable=var_anio, values=anios, width=6, state="readonly")
        cb_dia.grid(row=0, column=2, padx=2)
        tk.Label(filtros, text="/", bg=COLORS["bg"], fg=COLORS["text_dim"]).grid(row=0, column=3)
        cb_mes.grid(row=0, column=4, padx=2)
        tk.Label(filtros, text="/", bg=COLORS["bg"], fg=COLORS["text_dim"]).grid(row=0, column=5)
        cb_anio.grid(row=0, column=6, padx=(2, 10))
        tk.Label(filtros, text="Agente:", bg=COLORS["bg"], fg=COLORS["text_dim"],
                 font=FONT_LABEL_BOLD).grid(row=0, column=7, sticky="w", padx=(10, 8))
        e_filtro_usuario = campo_entry_moderno(filtros, ancho=14)
        e_filtro_usuario.grid(row=0, column=8, padx=(0, 10))
        tk.Label(filtros, text="Estado:", bg=COLORS["bg"], fg=COLORS["text_dim"],
                 font=FONT_LABEL_BOLD).grid(row=0, column=9, sticky="w", padx=(10, 8))
        var_status = tk.StringVar(value="Todos")
        cb_status = combobox_moderno(filtros, textvariable=var_status,
                                 values=["Todos", "Pendiente", "Atencion confirmada"],
                                 width=18, state="readonly")
        cb_status.grid(row=0, column=10, padx=(0, 10))
        tk.Label(filtros, text="Título:", bg=COLORS["bg"], fg=COLORS["text_dim"],
                 font=FONT_LABEL_BOLD).grid(row=0, column=11, sticky="w", padx=(10, 8))
        e_filtro_titulo = campo_entry_moderno(filtros, ancho=14)
        e_filtro_titulo.grid(row=0, column=12, padx=(0, 10))
        style = ttk.Style(win)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("AgendaSup.Treeview", background=COLORS["card"], fieldbackground=COLORS["card"],
                        foreground=COLORS["text"], rowheight=28, borderwidth=0, font=FONT_LABEL)
        style.configure("AgendaSup.Treeview.Heading", background=COLORS["bg_header"], foreground=COLORS["text"],
                        font=FONT_LABEL_BOLD, relief="flat")
        style.map("AgendaSup.Treeview", background=[("selected", COLORS["card_selected"])])
        cols = ("semaforo", "fecha", "agente", "tipo", "notas", "status")
        encabezados = {"semaforo": "*", "fecha": "Fecha y hora", "agente": "Agente",
                       "tipo": "Título (Tipo)", "notas": "Notas", "status": "Estado"}
        anchos = {"semaforo": 40, "fecha": 140, "agente": 130, "tipo": 160, "notas": 230, "status": 120}
        tabla_frame = tk.Frame(win, bg=COLORS["bg"])
        tabla_frame.pack(fill="both", expand=True, padx=18)
        tabla = ttk.Treeview(tabla_frame, columns=cols, show="headings", style="AgendaSup.Treeview", height=16)
        for c in cols:
            tabla.heading(c, text=encabezados[c])
            tabla.column(c, width=anchos[c], anchor="w")
        scroll_y = BarraDesplazamiento(tabla_frame, orient="vertical", command=tabla.yview,
                                       bg_exterior=COLORS["bg"])
        tabla.configure(yscrollcommand=scroll_y.set)
        tabla.pack(side="left", fill="both", expand=True)
        scroll_y.pack(side="right", fill="y")
        lbl_vacio = tk.Label(win, text="No hay pendientes para los filtros seleccionados.",
                             bg=COLORS["bg"], fg=COLORS["text_muted"], font=FONT_LABEL)
        lbl_resumen = tk.Label(win, text="", bg=COLORS["bg"], fg=COLORS["text_dim"], font=FONT_LABEL_BOLD)
        registros_actuales = {}
        def ajustar_dias_disponibles():
            try:
                _, ultimo_dia = calendar_mod.monthrange(int(var_anio.get()), int(var_mes.get()))
            except Exception:
                ultimo_dia = 31
            cb_dia["values"] = [str(d) for d in range(1, ultimo_dia + 1)]
            if int(var_dia.get() or 1) > ultimo_dia:
                var_dia.set(str(ultimo_dia))
        def refrescar_tabla():
            tabla.delete(*tabla.get_children())
            registros_actuales.clear()
            lbl_vacio.pack_forget()
            fecha_filtro = None
            if var_filtrar_fecha.get():
                try:
                    fecha_filtro = date(int(var_anio.get()), int(var_mes.get()), int(var_dia.get()))
                except Exception:
                    messagebox.showwarning("Fecha inválida", "La fecha no es válida.", parent=win)
                    return
            status_filtro = var_status.get()
            status_param = None if status_filtro == "Todos" else status_filtro
            registros = listar_recordatorios_todos(
                self.worksheet_agenda, fecha=fecha_filtro,
                usuario=e_filtro_usuario.get().strip() or None,
                status=status_param, usuarios_permitidos=self._usuarios_permitidos_activos())
            titulo_filtro = e_filtro_titulo.get().strip().lower()
            if titulo_filtro:
                registros = [r for r in registros if titulo_filtro in titulo_evento(r).lower()]
            conteo = {"verde": 0, "amarillo": 0, "rojo": 0, "gris": 0}
            def orden_semaforo(r):
                color, _ = clasificar_semaforo(r.get("_fecha_dt"), r.get("Status"), self.cfg)
                orden = {COLORS["semaforo_rojo"]: 0, COLORS["semaforo_amarillo"]: 1,
                         COLORS["semaforo_verde"]: 2, COLORS["semaforo_gris"]: 3}
                return (orden.get(color, 4), r.get("_fecha_dt") or datetime.max)
            registros.sort(key=orden_semaforo)
            for r in registros:
                color, etiqueta = clasificar_semaforo(r.get("_fecha_dt"), r.get("Status"), self.cfg)
                if color == COLORS["semaforo_verde"]: conteo["verde"] += 1
                elif color == COLORS["semaforo_amarillo"]: conteo["amarillo"] += 1
                elif color == COLORS["semaforo_rojo"]: conteo["rojo"] += 1
                else: conteo["gris"] += 1
                iid = str(r["_fila"])
                fdt = r.get("_fecha_dt")
                fecha_txt = fdt.strftime("%d/%m/%Y %H:%M") if fdt else "?"
                agente_txt = f"{r.get('Usuario', '')} - {r.get('Nombre del agente', '')}"
                notas_txt = _formatear_detalle_recordatorio(r).replace("\n", " | ")[:60]
                tabla.insert("", "end", iid=iid, values=(
                    "*", fecha_txt, agente_txt,
                    titulo_evento(r),
                    notas_txt, r.get("Status", "Pendiente")))
                registros_actuales[iid] = {"registro": r, "color": color, "etiqueta": etiqueta}
                tabla.tag_configure(iid, foreground=color)
                tabla.item(iid, tags=(iid,))
            if not registros:
                lbl_vacio.pack(anchor="w", padx=18, pady=(4, 0))
                lbl_resumen.config(text="")
            else:
                txt = f"V:{conteo['verde']}  A:{conteo['amarillo']}  R:{conteo['rojo']}  G:{conteo['gris']}  Total: {len(registros)}"
                lbl_resumen.config(text=txt)
        refrescar_tabla()
        def on_cambio(_evt=None):
            ajustar_dias_disponibles()
            refrescar_tabla()
        cb_dia.bind("<<ComboboxSelected>>", lambda _e: refrescar_tabla())
        cb_mes.bind("<<ComboboxSelected>>", on_cambio)
        cb_anio.bind("<<ComboboxSelected>>", on_cambio)
        chk_fecha.config(command=refrescar_tabla)
        e_filtro_usuario.bind("<KeyRelease>", lambda _e: refrescar_tabla())
        cb_status.bind("<<ComboboxSelected>>", lambda _e: refrescar_tabla())
        e_filtro_titulo.bind("<KeyRelease>", lambda _e: refrescar_tabla())
        botonera = tk.Frame(win, bg=COLORS["bg"])
        botonera.pack(fill="x", padx=18, pady=(6, 4))
        def reasignar_seleccionado():
            sel = tabla.selection()
            if not sel:
                messagebox.showinfo("Selección requerida", "Selecciona un pendiente de la lista.", parent=win)
                return
            data = registros_actuales.get(sel[0])
            if data is None:
                return
            r = data["registro"]
            self._dialogo_reasignar_pendiente(r, win, refrescar_tabla)
        def ver_detalle():
            sel = tabla.selection()
            if not sel:
                messagebox.showinfo("Selección requerida", "Selecciona un pendiente.", parent=win)
                return
            data = registros_actuales.get(sel[0])
            if data is None:
                return
            r = data["registro"]
            self._dialogo_detalle_pendiente_sup(r, win, refrescar_tabla)
        boton_moderno(botonera, "Agendar pendiente", lambda: self.abrir_agendar_recordatorio(
                      modo_supervisor=True, callback_refrescar=refrescar_tabla),
                      primario=True, ancho=22, icono="plus").pack(side="left", padx=(0, 6))
        boton_moderno(botonera, "Reasignar seleccionado", reasignar_seleccionado,
                      primario=False, ancho=24, icono="user").pack(side="left", padx=6)
        boton_moderno(botonera, "Ver detalle", ver_detalle, primario=False, ancho=18, icono="chart").pack(side="left", padx=6)
        boton_moderno(botonera, "Refrescar", refrescar_tabla, primario=False, ancho=14, icono="refresh").pack(side="left", padx=6)
        lbl_resumen.pack(anchor="w", padx=18, pady=(4, 10))
        _finalizar_tamano_ventana(win, centrar_en=self.root)

    def _dialogo_reasignar_pendiente(self, registro, parent_win, callback_refrescar):
        """Dialogo para reasignar un pendiente a otro agente."""
        if self.worksheet_agentes is None:
            self.worksheet_agentes = conectar_hoja_agentes()
        agentes = listar_agentes(self.worksheet_agentes, campana=self._campana_activa()) if self.worksheet_agentes else []
        agentes_validos = [a for a in agentes
                           if rol_de_registro(a) == ROL_AGENTE
                           and str(a.get("Usuario", "")).strip().lower() != str(registro.get("Usuario", "")).strip().lower()]
        if not agentes_validos:
            messagebox.showinfo("Sin agentes disponibles",
                                "No hay otros agentes disponibles para reasignar.", parent=parent_win)
            return
        dlg = tk.Toplevel(parent_win)
        dlg.title("Reasignar pendiente")
        dlg.configure(bg=COLORS["bg"])
        configurar_ventana(dlg, 480, 420, ancho_min=420, alto_min=360, centrar_en=parent_win)
        dlg.grab_set()
        dlg.transient(parent_win)
        tk.Label(dlg, text="Reasignar pendiente", bg=COLORS["bg"], fg=COLORS["accent"],
                 font=("Archivo ExtraBold", 13)).pack(anchor="w", padx=18, pady=(16, 4))
        fdt = registro.get("_fecha_dt")
        fecha_txt = fdt.strftime("%d/%m/%Y %H:%M") if fdt else "?"
        tk.Label(dlg, text=f"Pendiente actual: {registro.get('Usuario', '')} - {registro.get('Nombre del agente', '')}",
                 bg=COLORS["bg"], fg=COLORS["text_dim"], font=FONT_LABEL).pack(anchor="w", padx=18)
        tk.Label(dlg, text=f"{titulo_evento(registro)} - {fecha_txt}",
                 bg=COLORS["bg"], fg=COLORS["text"], font=FONT_LABEL_BOLD).pack(anchor="w", padx=18, pady=(4, 10))
        card = tk.Frame(dlg, bg=COLORS["card"], padx=20, pady=18)
        card.pack(fill="x", padx=18)
        tk.Label(card, text="Nuevo agente asignado:", bg=COLORS["card"], fg=COLORS["text_dim"],
                 font=FONT_LABEL_BOLD, anchor="w").pack(fill="x")
        opciones = [f"{a.get('Usuario', '')} - {a.get('Nombre del Agente', '')} ({a.get('Campana', '')})"
                    for a in agentes_validos]
        var_agente = tk.StringVar(value=opciones[0])
        cb = combobox_moderno(card, textvariable=var_agente, values=opciones,
                          state="readonly", font=FONT_LABEL)
        cb.pack(fill="x", ipady=4, pady=(4, 10))
        tk.Label(card, text="Se notificará al nuevo agente en su próxima sincronización (15 min).",
                 bg=COLORS["card"], fg=COLORS["text_muted"], font=("Archivo", 8), wraplength=400).pack(anchor="w")
        def guardar():
            sel_txt = var_agente.get()
            nuevo_usuario = sel_txt.split(" - ")[0].strip()
            nuevo_nombre = ""
            for a in agentes_validos:
                if str(a.get("Usuario", "")).strip() == nuevo_usuario:
                    nuevo_nombre = a.get("Nombre del Agente", "")
                    break
            if not nuevo_usuario:
                messagebox.showerror("Error", "No se pudo identificar al agente.", parent=dlg)
                return
            if not messagebox.askyesno("Confirmar reasignación",
                                       f"Reasignar este pendiente a {nuevo_usuario} ({nuevo_nombre})?",
                                       parent=dlg):
                return
            ok = reasignar_recordatorio(self.worksheet_agenda, registro.get("_fila"),
                                        nuevo_usuario, nuevo_nombre)
            if ok:
                self._escribir_recordatorio_supabase_reasignar(registro.get("_fila"), nuevo_usuario, nuevo_nombre)
                log_evento(f"AGENDA: reasignado de {registro.get('Usuario')} a {nuevo_usuario} (fila {registro.get('_fila')})")
                messagebox.showinfo("Reasignación exitosa",
                                    f"Pendiente reasignado a {nuevo_usuario}.", parent=dlg)
                dlg.destroy()
                self._cache_agenda_todos.clear()
                callback_refrescar()
        boton_moderno(card, "Confirmar reasignación", guardar, primario=True, ancho=26, icono="check").pack(pady=(12, 0), fill="x")
        _finalizar_tamano_ventana(dlg, centrar_en=parent_win)

    def _dialogo_detalle_pendiente_sup(self, registro, parent_win, callback_refrescar):
        """Muestra detalle completo del pendiente, el seguimiento dado por el
        agente, y permite marcar como atendido."""
        dlg = tk.Toplevel(parent_win)
        dlg.title("Detalle del pendiente")
        dlg.configure(bg=COLORS["bg"])
        # +60px de margen real - ver comentario en _abrir_panel_configuracion.
        configurar_ventana(dlg, 480, 700, ancho_min=420, alto_min=560, centrar_en=parent_win)
        dlg.grab_set()
        # pie_dlg se empaca ANTES que card/marco_seg_ext (los 2 con
        # expand=True) - mismo motivo que en abrir_agentes_conectados: si el
        # boton "Marcar como atendido" se empaca despues de areas expand=True,
        # en una ventana chica se queda sin espacio (se corta), y agrandar la
        # ventana despues no lo arregla porque el orden interno no cambia.
        pie_dlg = tk.Frame(dlg, bg=COLORS["bg"])
        pie_dlg.pack(fill="x", side="bottom")
        fdt = registro.get("_fecha_dt")
        fecha_txt = fdt.strftime("%d/%m/%Y %H:%M") if fdt else "?"
        color, etiqueta = clasificar_semaforo(fdt, registro.get("Status"), self.cfg)
        tk.Label(dlg, text="Detalle del pendiente", bg=COLORS["bg"], fg=COLORS["accent"],
                 font=("Archivo ExtraBold", 13)).pack(anchor="w", padx=18, pady=(16, 4))
        card = tk.Frame(dlg, bg=COLORS["card"], padx=20, pady=18)
        card.pack(fill="both", expand=True, padx=18, pady=(0, 12))
        def fila_info(etiqueta_txt, valor):
            f = tk.Frame(card, bg=COLORS["card"])
            f.pack(fill="x", pady=3)
            tk.Label(f, text=etiqueta_txt + ":", bg=COLORS["card"], fg=COLORS["text_muted"],
                     font=FONT_LABEL, anchor="w", width=18).pack(side="left")
            tk.Label(f, text=valor, bg=COLORS["card"], fg=COLORS["text"],
                     font=FONT_LABEL_BOLD, anchor="w", wraplength=280, justify="left").pack(side="left", fill="x", expand=True)
        fila_info("Agente", f"{registro.get('Usuario', '')} - {registro.get('Nombre del agente', '')}")
        fila_info("Título / Tipo", titulo_evento(registro))
        fila_info("Fecha y hora", fecha_txt)
        fila_info("Estado", registro.get("Status", "Pendiente"))
        fila_info("Notificado", registro.get("Notificado", ""))
        fila_info("Anticipación", f"{registro.get('Anticipacion (minutos)', 0)} min")
        fila_info("Detalle", _formatear_detalle_recordatorio(registro))
        fila_info("Evidencia", registro.get("Enlace evidencia", "") or "-")
        f_sem = tk.Frame(card, bg=COLORS["card"])
        f_sem.pack(fill="x", pady=(10, 0))
        tk.Frame(f_sem, bg=color, width=14, height=14).pack(side="left")
        tk.Label(f_sem, text=f"  {etiqueta}", bg=COLORS["card"], fg=color,
                 font=("Archivo SemiBold", 10)).pack(side="left")
        tk.Frame(dlg, bg=COLORS["border"], height=1).pack(fill="x", padx=18, pady=(10, 6))
        tk.Label(dlg, text="Seguimiento (comentarios de avance de los agentes)", bg=COLORS["bg"],
                 fg=COLORS["text_dim"], font=FONT_LABEL_BOLD, anchor="w").pack(fill="x", padx=18)
        marco_seg_ext, marco_seg = tarjeta_redondeada(dlg, COLORS["bg"], COLORS["card"], radio=14,
                                                      borde=COLORS["border"], grosor_borde=1)
        marco_seg_ext.pack(fill="both", expand=True, padx=18, pady=(4, 10))
        # height=1: ver comentario analogo en abrir_agentes_conectados - sin
        # esto, el minimo de 200px que pide CTkScrollableFrame por defecto
        # le gana el espacio al boton "Marcar como atendido" de abajo en una
        # ventana chica, dejandolo cortado.
        frame_seg = ctk.CTkScrollableFrame(marco_seg, fg_color=COLORS["card"], corner_radius=0, height=1)
        frame_seg.pack(fill="both", expand=True, padx=6, pady=6)
        fila_agenda = registro.get("_fila")
        ws_seguimiento = self.worksheet_seguimiento
        if ws_seguimiento is None:
            ws_seguimiento = conectar_hoja_seguimiento()
            self.worksheet_seguimiento = ws_seguimiento
        seguimientos = listar_seguimientos(ws_seguimiento, fila_agenda) if ws_seguimiento and fila_agenda else []
        if not seguimientos:
            tk.Label(frame_seg, text="Sin seguimientos aún.", bg=COLORS["card"],
                     fg=COLORS["text_muted"], font=FONT_SMALL).pack(anchor="w", padx=4, pady=4)
        else:
            for s in seguimientos:
                fila_s = tk.Frame(frame_seg, bg=COLORS["card"])
                fila_s.pack(fill="x", padx=4, pady=3)
                tk.Label(fila_s, text=f"{s.get('Fecha y hora', '')} - {s.get('Nombre del agente', '') or s.get('Usuario', '')}",
                         bg=COLORS["card"], fg=COLORS["text_dim"], font=("Archivo SemiBold", 7),
                         anchor="w").pack(fill="x")
                tk.Label(fila_s, text=s.get("Comentario", ""), bg=COLORS["card"], fg=COLORS["text"],
                         font=FONT_LABEL, anchor="w", justify="left", wraplength=400).pack(fill="x")
        def marcar_atendido():
            if not messagebox.askyesno("Confirmar", "Marcar este pendiente como atendido?", parent=dlg):
                return
            ok = actualizar_status_agenda(self.worksheet_agenda, registro.get("_fila"),
                                          "Atencion confirmada", "Marcado por supervisor")
            if ok:
                self._escribir_recordatorio_supabase_status(registro.get("_fila"), "Atencion confirmada",
                                                            "Marcado por supervisor")
                messagebox.showinfo("OK", "Pendiente marcado como atendido.", parent=dlg)
                dlg.destroy()
                self._cache_agenda_todos.clear()
                callback_refrescar()
            else:
                messagebox.showerror("Error", "No se pudo actualizar.", parent=dlg)
        if not str(registro.get("Status", "")).strip().lower().startswith("atenci"):
            boton_moderno(pie_dlg, "Marcar como atendido", marcar_atendido,
                          primario=True, ancho=24).pack(padx=18, pady=(0, 12), anchor="e")

    # -------------------------------------------------
    # SUPERVISOR: CUMPLIMIENTO DE CAMPAÑA (donut dia/semana/mes)
    # -------------------------------------------------
    def abrir_cumplimiento_campana(self):
        if self.worksheet_agenda is None:
            self.worksheet_agenda = conectar_hoja_agenda()
        if self.worksheet_agenda is None:
            messagebox.showerror("Sin conexión", "No se pudo conectar con la hoja de agenda.")
            return
        win = tk.Toplevel(self.root)
        win.title("Cumplimiento de campaña - MDY Call Reminder")
        win.configure(bg=COLORS["bg"])
        configurar_ventana(win, 1000, 640, ancho_min=860, alto_min=520, centrar_en=self.root)
        win.grab_set()
        encabezado_ventana(win, "chart", "Cumplimiento de campaña",
                          "Pendientes vs atendidos de todos los agentes")
        selector = tk.Frame(win, bg=COLORS["bg"])
        selector.pack(fill="x", padx=18, pady=(0, 10))
        var_periodo = tk.StringVar(value="dia")
        for valor, texto in [("dia", "Día"), ("semana", "Semana"), ("mes", "Mes")]:
            rb = tk.Radiobutton(selector, text=texto, variable=var_periodo, value=valor,
                                bg=COLORS["bg"], fg=COLORS["text"], selectcolor=COLORS["card"],
                                activebackground=COLORS["bg"], activeforeground=COLORS["accent"],
                                font=FONT_LABEL_BOLD, command=lambda: actualizar_todo())
            rb.pack(side="left", padx=(0, 14))
        donuts_frame = tk.Frame(win, bg=COLORS["bg"])
        donuts_frame.pack(fill="both", expand=True, padx=18, pady=(0, 10))
        donuts_frame.columnconfigure((0, 1, 2), weight=1, uniform="donuts")
        donuts_frame.rowconfigure(0, weight=1)
        donut_widgets = []
        for i, (titulo, periodo) in enumerate([("HOY", "dia"), ("SEMANA", "semana"), ("MES", "mes")]):
            cont, canvas, leyenda, actualizar_fn = crear_widget_donut(donuts_frame, f"{titulo}", ancho=280, alto=200)
            cont.grid(row=0, column=i, sticky="nsew", padx=6)
            donut_widgets.append((periodo, actualizar_fn))
        lbl_resumen = tk.Label(win, text="", bg=COLORS["bg"], fg=COLORS["text_dim"], font=FONT_LABEL_BOLD)
        lbl_resumen.pack(anchor="w", padx=18, pady=(4, 10))
        def calcular_periodo(periodo):
            ahora = datetime.now()
            if periodo == "dia":
                fecha_ini = datetime(ahora.year, ahora.month, ahora.day, 0, 0, 0)
                fecha_fin = fecha_ini + timedelta(days=1)
            elif periodo == "semana":
                dias_desde_lunes = ahora.weekday()
                fecha_ini = datetime(ahora.year, ahora.month, ahora.day, 0, 0, 0) - timedelta(days=dias_desde_lunes)
                fecha_fin = fecha_ini + timedelta(days=7)
            else:
                fecha_ini = datetime(ahora.year, ahora.month, 1, 0, 0, 0)
                if ahora.month == 12:
                    fecha_fin = datetime(ahora.year + 1, 1, 1)
                else:
                    fecha_fin = datetime(ahora.year, ahora.month + 1, 1)
            return fecha_ini, fecha_fin
        def actualizar_todo():
            periodo_sel = var_periodo.get()
            total_atendidos = 0
            total_pendientes = 0
            for periodo, actualizar_fn in donut_widgets:
                fecha_ini, fecha_fin = calcular_periodo(periodo)
                def trabajo(p=periodo, fn=actualizar_fn, fi=fecha_ini, ff=fecha_fin):
                    try:
                        todos = self._obtener_agenda_todos()
                    except Exception:
                        todos = []
                    atend = 0
                    pend = 0
                    for r in todos:
                        fdt = r.get("_fecha_dt")
                        if fdt and fi <= fdt < ff:
                            status = str(r.get("Status", "")).strip().lower()
                            if status.startswith("atenci"):
                                atend += 1
                            else:
                                pend += 1
                    datos = [
                        (atend, COLORS["semaforo_verde"], "Atendidos"),
                        (pend, COLORS["semaforo_rojo"], "Pendientes"),
                    ]
                    titulo = {"dia": "HOY", "semana": "SEMANA", "mes": "MES"}.get(p, "")
                    total = atend + pend
                    texto_central = f"{total}\n{titulo}" if total > 0 else f"0\n{titulo}"
                    win.after(0, lambda d=datos, tc=texto_central, f=fn, a=atend, pe=pend, p=p: (f(d, tc),
                               actualizar_resumen_si(p, a, pe)))
                threading.Thread(target=trabajo, daemon=True).start()
            def actualizar_resumen_si(p, a, pe):
                if p == periodo_sel:
                    total = a + pe
                    pct = (a / total * 100) if total > 0 else 0
                    lbl_resumen.config(
                        text=f"Periodo seleccionado: {periodo_sel.upper()}   -   "
                             f"Atendidos: {a}  -  Pendientes: {pe}  -  Cumplimiento: {pct:.1f}%")
        actualizar_todo()
        boton_moderno(win, "Refrescar", actualizar_todo, primario=False, ancho=14, icono="refresh").pack(anchor="w", padx=18, pady=(0, 12))
        _finalizar_tamano_ventana(win, centrar_en=self.root)

    # -------------------------------------------------
    # SUPERVISOR: SEMAFORO DE CAMPAÑA
    # -------------------------------------------------
    def abrir_semaforo_campana(self):
        if self.worksheet_agenda is None:
            self.worksheet_agenda = conectar_hoja_agenda()
        if self.worksheet_agenda is None:
            messagebox.showerror("Sin conexión", "No se pudo conectar con la hoja de agenda.")
            return
        win = tk.Toplevel(self.root)
        win.title("Semáforo de campaña - MDY Call Reminder")
        win.configure(bg=COLORS["bg"])
        # +60px de margen real - ver comentario en _abrir_panel_configuracion.
        configurar_ventana(win, 900, 660, ancho_min=760, alto_min=540, centrar_en=self.root)
        win.grab_set()
        encabezado_ventana(win, "alert", "Semáforo de campaña",
                          "Vista consolidada de todos los pendientes de hoy con semaforo")
        # pie_semaforo (resumen + "Refrescar") se empaca ANTES que
        # contenedor (expand=True) - mismo motivo que en
        # abrir_agentes_conectados: si no, en una ventana chica el area
        # scrolleable le gana el espacio y el boton queda cortado.
        pie_semaforo = tk.Frame(win, bg=COLORS["bg"])
        pie_semaforo.pack(fill="x", side="bottom")
        contenedor = tk.Frame(win, bg=COLORS["bg"])
        contenedor.pack(fill="both", expand=True, padx=18, pady=(0, 10))
        canvas = tk.Canvas(contenedor, bg=COLORS["bg"], highlightthickness=0)
        scrollbar = BarraDesplazamiento(contenedor, orient="vertical", command=canvas.yview,
                                        bg_exterior=COLORS["bg"])
        frame_lista = tk.Frame(canvas, bg=COLORS["bg"])
        frame_lista.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=frame_lista, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        def _rueda(event):
            canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
        canvas.bind_all("<MouseWheel>", _rueda)
        lbl_resumen = tk.Label(pie_semaforo, text="", bg=COLORS["bg"], fg=COLORS["text_dim"], font=FONT_LABEL_BOLD)
        lbl_resumen.pack(anchor="w", padx=18, pady=(0, 10))
        def cargar():
            for w in frame_lista.winfo_children():
                w.destroy()
            def trabajo():
                try:
                    todos = listar_recordatorios_todos(self.worksheet_agenda, fecha=date.today(),
                                                       usuarios_permitidos=self._usuarios_permitidos_activos())
                except Exception:
                    todos = []
                def orden(r):
                    color, _ = clasificar_semaforo(r.get("_fecha_dt"), r.get("Status"), self.cfg)
                    orden = {COLORS["semaforo_rojo"]: 0, COLORS["semaforo_amarillo"]: 1,
                             COLORS["semaforo_verde"]: 2, COLORS["semaforo_gris"]: 3}
                    return (orden.get(color, 4), r.get("_fecha_dt") or datetime.max)
                todos.sort(key=orden)
                conteo = {"verde": 0, "amarillo": 0, "rojo": 0, "gris": 0}
                def pintar():
                    for r in todos:
                        color, etiqueta = clasificar_semaforo(r.get("_fecha_dt"), r.get("Status"), self.cfg)
                        if color == COLORS["semaforo_verde"]: conteo["verde"] += 1
                        elif color == COLORS["semaforo_amarillo"]: conteo["amarillo"] += 1
                        elif color == COLORS["semaforo_rojo"]: conteo["rojo"] += 1
                        else: conteo["gris"] += 1
                        card = tk.Frame(frame_lista, bg=COLORS["card"], padx=10, pady=8)
                        card.pack(fill="x", padx=4, pady=3)
                        tk.Frame(card, bg=color, width=6).pack(side="left", fill="y", padx=(0, 10))
                        info = tk.Frame(card, bg=COLORS["card"])
                        info.pack(side="left", fill="x", expand=True)
                        fdt = r.get("_fecha_dt")
                        hora_txt = fdt.strftime("%H:%M") if fdt else "??"
                        agente_txt = f"{r.get('Usuario', '')} - {r.get('Nombre del agente', '')}"
                        tk.Label(info, text=f"{hora_txt}  -  {titulo_evento(r)}  -  {agente_txt}",
                                 bg=COLORS["card"], fg=COLORS["text"],
                                 font=("Archivo SemiBold", 10), anchor="w").pack(fill="x")
                        notas = _formatear_detalle_recordatorio(r).replace("\n", " | ")[:80]
                        tk.Label(info, text=notas, bg=COLORS["card"], fg=COLORS["text_dim"],
                                 font=FONT_LABEL, anchor="w", justify="left").pack(fill="x")
                        tk.Label(card, text=etiqueta, bg=COLORS["card"], fg=color,
                                 font=("Archivo SemiBold", 9)).pack(side="right", padx=8)
                    txt = f"V:{conteo['verde']}  A:{conteo['amarillo']}  R:{conteo['rojo']}  G:{conteo['gris']}  Total: {len(todos)}"
                    lbl_resumen.config(text=txt)
                win.after(0, pintar)
            threading.Thread(target=trabajo, daemon=True).start()
        cargar()
        def _al_cerrar():
            canvas.unbind_all("<MouseWheel>")
            win.destroy()
        win.protocol("WM_DELETE_WINDOW", _al_cerrar)
        botonera = tk.Frame(pie_semaforo, bg=COLORS["bg"])
        botonera.pack(fill="x", padx=18, pady=(0, 12))
        boton_moderno(botonera, "Refrescar", cargar, primario=False, ancho=14, icono="refresh").pack(side="left")

    # -------------------------------------------------
    # CIERRE
    # -------------------------------------------------
    def solicitar_cierre(self):
        usuario = simpledialog.askstring("Cerrar aplicacion", "Usuario (cuenta Ejecutivo):")
        if usuario is None:
            return
        password = simpledialog.askstring("Cerrar aplicacion", "Contraseña:", show="*")
        if password is None:
            return
        if self._validar_credenciales_ejecutivo(usuario, password):
            self._cerrar_definitivamente()

    def _cerrar_definitivamente(self):
        if self.monitor:
            self.monitor.detener()
        if self.tray_icon:
            try:
                self.tray_icon.stop()
            except Exception:
                pass
        try:
            with open(os.path.join(DATA_DIR, "mdy_close.flag"), "w") as f:
                f.write("authorized_close")
        except Exception:
            pass
        self.root.destroy()
        sys.exit(0)

    # -------------------------------------------------
    # BANDEJA
    # -------------------------------------------------
    def minimizar_app(self):
        self.root.withdraw()

    def _restaurar_ventana(self):
        self.root.deiconify()
        self.root.lift()

    def _iniciar_bandeja(self):
        def crear_imagen():
            ruta = os.path.join(BASE_DIR, "assets", "tray-icon-256-transparent.png")
            try:
                return Image.open(ruta).convert("RGBA")
            except Exception:
                # Respaldo si falta el asset (p.ej. corriendo el .py suelto
                # sin la carpeta assets/ completa).
                img = Image.new("RGB", (64, 64), COLORS["bg"])
                d = ImageDraw.Draw(img)
                d.ellipse((8, 8, 56, 56), fill=COLORS["accent"])
                d.text((20, 24), "MDY", fill="white")
                return img
        def on_restaurar(icon, item):
            self.root.after(0, self._restaurar_ventana)
        def on_salir(icon, item):
            self.root.after(0, self.solicitar_cierre)
        menu = pystray.Menu(
            pystray.MenuItem("Mostrar", on_restaurar, default=True),
            pystray.MenuItem("Cerrar (requiere admin)", on_salir),
        )
        self.tray_icon = pystray.Icon("mdy_call_reminder", crear_imagen(), "MDY Call Reminder", menu)
        threading.Thread(target=self.tray_icon.run, daemon=True).start()

    def _latido_log_crash(self):
        """Ver el comentario largo en activar_diagnostico_de_cierres(): le
        agrega fecha/hora a mdy_crash.log escribiendo una marca cada 15s,
        ya que faulthandler vuelca la pila de hilos sin ningun timestamp
        propio (no se le puede pedir que lo agregue - corre desde un
        manejador de señal de bajo nivel). Con esto, un crash real en el
        archivo queda ubicado entre la ultima marca antes de el y la
        ausencia de la siguiente - 15s (en vez de los 60s de la primera
        version) para que esa ventana quede bien acotada; el costo en
        disco sigue siendo insignificante (una linea corta 4 veces por
        minuto)."""
        try:
            with open(CRASH_LOG_PATH, "a", encoding="utf-8") as f:
                f.write(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] "
                       f"(sigue en ejecucion, PID {os.getpid()})\n")
        except Exception:
            pass
        if hasattr(self, "root") and self.root.winfo_exists():
            self.root.after(15000, self._latido_log_crash)

    def run(self):
        configurar_autoarranque(self.cfg.get("autoarranque", True))
        self._latido_log_crash()
        self.root.mainloop()


if __name__ == "__main__":
    activar_diagnostico_de_cierres()
    _mitigar_crash_com_multihilo()
    activar_dpi_awareness()
    activar_fuente_archivo()
    if not UI_MODERNA_DISPONIBLE:
        _root_err = tk.Tk()
        _root_err.withdraw()
        messagebox.showerror(
            "Falta una dependencia",
            "Esta version de MDY Call Reminder necesita 'customtkinter' y 'Pillow'.\n\n"
            "Instalalas con:\n\n"
            "    pip install customtkinter pillow\n\n"
            f"Detalle tecnico: {_ERROR_UI_MODERNA}"
        )
        sys.exit(1)
    ctk.set_appearance_mode("light")
    app = MDYCallReminderApp()
    app.run()