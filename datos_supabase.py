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
import hashlib
from datetime import datetime

try:
    from supabase import create_client, Client
    SUPABASE_DISPONIBLE = True
except Exception:
    SUPABASE_DISPONIBLE = False

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SUPABASE_CONFIG_FILE = os.path.join(BASE_DIR, "supabase_config.json")

ROL_AGENTE = "Agente"


def hash_password(texto):
    """Identico a hash_password() de mdy_call_reminder.py - MISMO algoritmo
    (SHA-256 sin salt), a proposito: para que un hash calculado hoy en
    Sheets siga siendo valido despues de cortar a Supabase, sin tener que
    re-hashear contraseñas existentes."""
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()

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
# AGENTES (se adelanta en el orden real de migracion, antes que Config
# remota: agenda, estado_en_vivo, config_remota, bitacora y eventos
# tienen una clave foranea a agentes(usuario) - sin al menos un agente
# cargado, insertar en cualquiera de esas tablas falla por integridad
# referencial. Ver MIGRACION_SUPABASE.md, seccion "Estado actual".)
# =====================================================
# Diferencias de contrato respecto de Sheets:
#  - buscar_agente()/crear_agente() etc. usaban un numero de FILA como
#    identificador (necesario para volver a ubicar esa fila despues). Con
#    "usuario" como clave primaria real, todas las funciones que en
#    Sheets recibian "fila" ahora reciben "usuario" directamente - no
#    hace falta buscar la fila a mano.
#  - "campanas_asignadas" era un string separado por comas en Sheets
#    (_campanas_asignadas_a_texto/campanas_asignadas_de_registro). Acá es
#    un array real (text[]) - se pasa y se devuelve como lista de Python,
#    sin parsear/armar texto a mano.

def listar_agentes(cliente, campana=None):
    """Igual que listar_agentes(worksheet, campana) de Sheets: filtra por
    campana si se pasa (comparacion sin distinguir mayusculas)."""
    if cliente is None:
        return []
    try:
        query = cliente.table("agentes").select("*")
        resp = query.execute()
    except Exception:
        return []
    registros = resp.data or []
    if not campana:
        return registros
    campana_norm = campana.strip().lower()
    return [r for r in registros if str(r.get("campana", "")).strip().lower() == campana_norm]


def buscar_agente(cliente, usuario):
    """Devuelve (usuario, dict) si existe, o (None, None). El primer
    elemento reemplaza a 'fila' en las llamadas a actualizar_agente()/
    eliminar_agente()."""
    usuario = (usuario or "").strip()
    if cliente is None or not usuario:
        return None, None
    try:
        resp = cliente.table("agentes").select("*").ilike("usuario", usuario).limit(1).execute()
    except Exception:
        return None, None
    if not resp.data:
        return None, None
    registro = resp.data[0]
    return registro["usuario"], registro


def crear_agente(cliente, usuario, nombre, campana, password_plano, rol=ROL_AGENTE, campanas_asignadas=None):
    if cliente is None:
        return False
    try:
        cliente.table("agentes").insert({
            "usuario": usuario.strip(),
            "nombre_agente": nombre.strip(),
            "campana": campana.strip(),
            "contrasena_hash": hash_password(password_plano),
            "fecha_alta": datetime.now().isoformat(),
            "debe_cambiar_clave": True,
            "rol": rol or ROL_AGENTE,
            "campanas_asignadas": list(campanas_asignadas or []),
        }).execute()
        return True
    except Exception:
        return False


def actualizar_agente(cliente, usuario, nombre=None, campana=None,
                      password_plano=None, debe_cambiar=None, rol=None,
                      campanas_asignadas=None):
    if cliente is None or not usuario:
        return False
    cambios = {}
    if nombre is not None:
        cambios["nombre_agente"] = nombre.strip()
    if campana is not None:
        cambios["campana"] = campana.strip()
    if password_plano is not None:
        cambios["contrasena_hash"] = hash_password(password_plano)
    if debe_cambiar is not None:
        cambios["debe_cambiar_clave"] = debe_cambiar
    if rol is not None:
        cambios["rol"] = rol
    if campanas_asignadas is not None:
        cambios["campanas_asignadas"] = list(campanas_asignadas)
    if not cambios:
        return True
    try:
        cliente.table("agentes").update(cambios).eq("usuario", usuario).execute()
        return True
    except Exception:
        return False


def eliminar_agente(cliente, usuario):
    if cliente is None or not usuario:
        return False
    try:
        cliente.table("agentes").delete().eq("usuario", usuario).execute()
        return True
    except Exception:
        return False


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


# =====================================================
# CONFIG REMOTA (segundo dominio migrado - aislado y ya efimero por
# diseno, ver orden sugerido en la seccion 4 de MIGRACION_SUPABASE.md)
# =====================================================
# Diferencia de contrato respecto de Sheets: alla, obtener_config_remota_
# pendiente() devolvia (fila, dict) porque marcar_config_remota_aplicada()
# necesitaba el NUMERO DE FILA para hacer update_cell(fila, 3, "Si"). Con
# la tabla de Postgres, "usuario" ya es la clave primaria (upsert real, no
# hace falta buscar la fila a mano como hacia _fila_usuario_config_remota
# en Sheets) - asi que estas 2 funciones ahora se pasan "usuario" en vez
# de "fila". Es el unico cambio de firma real de este dominio.

def enviar_config_remota(cliente, usuario, config_parcial):
    """Deja pendiente (aplicado=False) un diccionario PARCIAL de
    configuracion (solo las claves de mdy_config.json que se quieren
    empujar) para que el agente 'usuario' lo aplique en su proximo
    sondeo. Upsert por usuario: si ya habia una pendiente, la reemplaza."""
    usuario = (usuario or "").strip()
    if cliente is None or not usuario:
        return False
    try:
        cliente.table("config_remota").upsert({
            "usuario": usuario,
            "config_json": config_parcial,
            "aplicado": False,
        }).execute()
        return True
    except Exception:
        return False


def obtener_config_remota_pendiente(cliente, usuario):
    """Devuelve (usuario, dict) si hay una configuracion pendiente
    (aplicado=False) para ese usuario, o (None, None) si no hay nada o
    hubo un error. El primer elemento de la tupla (antes 'fila' en
    Sheets) se pasa tal cual a marcar_config_remota_aplicada()."""
    usuario = (usuario or "").strip()
    if cliente is None or not usuario:
        return None, None
    try:
        resp = (cliente.table("config_remota")
                .select("usuario, config_json")
                .eq("usuario", usuario)
                .eq("aplicado", False)
                .limit(1)
                .execute())
    except Exception:
        return None, None
    if not resp.data:
        return None, None
    fila = resp.data[0]
    return fila["usuario"], (fila.get("config_json") or {})


def marcar_config_remota_aplicada(cliente, usuario):
    if cliente is None or not usuario:
        return
    try:
        cliente.table("config_remota").update({"aplicado": True}).eq("usuario", usuario).execute()
    except Exception:
        pass


# =====================================================
# ESTADO EN VIVO (4to dominio migrado - upsert por usuario, igual que
# Config remota; buen candidato para reemplazar el sondeo de 7s/20s por
# Realtime mas adelante, ver seccion 5 de MIGRACION_SUPABASE.md)
# =====================================================

def actualizar_estado_en_vivo(cliente, usuario, nombre_agente, campana, en_mute, solo_latido=False):
    """Upsert por usuario, igual comportamiento que en Sheets:
    solo_latido=True (llamado cada 20s por _latido_estado_en_vivo mientras
    el agente sigue conectado) solo refresca 'ultimo_latido' SI la fila ya
    existe - si no existe todavia (primera vez que este agente reporta
    estado), cae al upsert completo de abajo igual que en Sheets."""
    usuario = (usuario or "").strip()
    if cliente is None or not usuario:
        return False
    ahora = datetime.now().isoformat()
    if solo_latido:
        try:
            resp = (cliente.table("estado_en_vivo")
                    .update({"ultimo_latido": ahora})
                    .eq("usuario", usuario)
                    .execute())
            if resp.data:
                return True
            # no habia fila -> sigue al upsert completo de abajo
        except Exception:
            return False
    try:
        cliente.table("estado_en_vivo").upsert({
            "usuario": usuario,
            "nombre_agente": nombre_agente or "",
            "campana": campana or "",
            "en_mute": bool(en_mute),
            "ultima_actualizacion": ahora,
            "ultimo_latido": ahora,
        }).execute()
        return True
    except Exception:
        return False


def listar_estado_en_vivo(cliente, campana=None):
    if cliente is None:
        return []
    try:
        query = cliente.table("estado_en_vivo").select("*")
        resp = query.execute()
    except Exception:
        return []
    registros = resp.data or []
    if not campana:
        return registros
    campana_norm = campana.strip().lower()
    return [r for r in registros if str(r.get("campana", "")).strip().lower() == campana_norm]
