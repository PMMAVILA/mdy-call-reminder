# =====================================================
# MDY CALL REMINDER - CAPA DE DATOS SUPABASE (en migracion)
# =====================================================
# Ver MIGRACION_SUPABASE.md para el plan completo. Este modulo va
# implementando, dominio por dominio, el equivalente a las funciones de
# Sheets que hoy viven en mdy_call_reminder.py (listar_agentes,
# crear_recordatorio, etc.) con la MISMA idea de firma - un "cliente"
# conectado como primer argumento, en vez de un "worksheet" - para que
# el dia que se corte cada dominio, el cambio en mdy_call_reminder.py
# sea acotado (que func llama, no como esta escrita la logica de
# negocio alrededor).
#
# pip install supabase
#
# Credenciales: un archivo supabase_config.json junto al .exe (mismo
# patron que call_reminder_auth.json hoy), con la forma:
#   {"url": "https://<project-ref>.supabase.co", "key": "<anon-key>"}
# NUNCA se sube al repo (.gitignore ya excluye *.json en general).
import os
import json

try:
    from supabase import create_client, Client
    SUPABASE_DISPONIBLE = True
except Exception:
    SUPABASE_DISPONIBLE = False

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SUPABASE_CONFIG_FILE = os.path.join(BASE_DIR, "supabase_config.json")

_cliente_cacheado = None


def conectar_supabase():
    """Devuelve un cliente Supabase compartido (se cachea despues de la
    primera conexion exitosa, como gspread.authorize() de hoy) o None si
    falta la libreria o el archivo de config. Reemplaza a TODOS los
    conectar_hoja_*() de Sheets: un solo cliente sirve para las 8 tablas,
    a diferencia de gspread donde cada pestana necesitaba su propia
    conexion/worksheet."""
    global _cliente_cacheado
    if _cliente_cacheado is not None:
        return _cliente_cacheado
    if not SUPABASE_DISPONIBLE:
        return None
    if not os.path.exists(SUPABASE_CONFIG_FILE):
        return None
    try:
        with open(SUPABASE_CONFIG_FILE, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        _cliente_cacheado = create_client(cfg["url"], cfg["key"])
        return _cliente_cacheado
    except Exception:
        return None


# =====================================================
# CAMPANAS (primer dominio migrado - el mas chico, ver seccion 4 de
# MIGRACION_SUPABASE.md: sirve para validar todo el cableado sin
# arriesgar nada critico)
# =====================================================

def listar_campanas(cliente):
    """Equivalente a listar_campanas(worksheet) de Sheets: devuelve la
    lista de nombres de campana, ordenada alfabeticamente (sin
    distincion de mayusculas), igual que el comportamiento actual."""
    if cliente is None:
        return []
    try:
        resp = cliente.table("campanas").select("nombre").execute()
        nombres = [fila["nombre"] for fila in resp.data if fila.get("nombre")]
        return sorted(nombres, key=str.lower)
    except Exception:
        return []


def crear_campana(cliente, nombre):
    """Equivalente a crear_campana(worksheet, nombre) de Sheets. Idempotente
    (si ya existe, no falla ni duplica) - el 'nombre' es PK en la tabla."""
    nombre = (nombre or "").strip()
    if cliente is None or not nombre:
        return False
    try:
        cliente.table("campanas").upsert({"nombre": nombre}).execute()
        return True
    except Exception:
        return False
