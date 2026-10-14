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
import sys
import base64
import json
import hashlib
import threading
from datetime import datetime

try:
    from supabase import create_client, Client
    from postgrest import ReturnMethod
    SUPABASE_DISPONIBLE = True
except Exception:
    SUPABASE_DISPONIBLE = False

# Mismo calculo de BASE_DIR que mdy_call_reminder.py (no alcanza con
# os.path.dirname(__file__): en un .exe armado con PyInstaller, __file__
# de este modulo apunta a la carpeta temporal de extraccion, no a donde
# esta el .exe real - ahi es donde el usuario pone supabase_config.json,
# junto a call_reminder_auth.json y crypto.key.
if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    _file_path = globals().get("__file__")
    BASE_DIR = os.path.dirname(os.path.abspath(_file_path)) if _file_path else os.getcwd()
SUPABASE_CONFIG_FILE = os.path.join(BASE_DIR, "supabase_config.json")
CRYPTO_KEY_FILE = os.path.join(BASE_DIR, "crypto.key")


def _filtro_campanas_normalizado(filtro):
    """Identico a _filtro_campanas_normalizado() de mdy_call_reminder.py:
    None/vacio -> sin filtro (None); un string -> esa unica campana; una
    lista/tupla/set -> varias campanas a la vez (ej. las asignadas por un
    Master a un Ejecutivo/Supervisor). Se agrega aca porque
    listar_agentes/listar_estado_en_vivo/listar_eventos la necesitan -
    encontrado al implementar Eventos que las 2 funciones ya migradas
    (listar_agentes, listar_estado_en_vivo) solo soportaban un string
    unico, no la lista - corregido de paso."""
    if not filtro:
        return None
    if isinstance(filtro, (list, set, tuple)):
        normalizado = {str(c).strip().lower() for c in filtro if str(c).strip()}
        return normalizado or None
    return {str(filtro).strip().lower()}

ROL_AGENTE = "Agente"


def hash_password(texto):
    """Identico a hash_password() de mdy_call_reminder.py - MISMO algoritmo
    (SHA-256 sin salt), a proposito: para que un hash calculado hoy en
    Sheets siga siendo valido despues de cortar a Supabase, sin tener que
    re-hashear contraseñas existentes."""
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


# Cifrado de datos sensibles (ej. "Contacto" en Agenda) - IDENTICO al de
# mdy_call_reminder.py (misma libreria, mismo crypto.key), para que un
# valor cifrado hoy en Sheets se pueda seguir descifrando despues de
# cortar a Supabase sin volver a cifrar nada.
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
    valor = (valor or "").strip()
    if not valor or not CIFRADO_DISPONIBLE:
        return valor
    return _fernet.encrypt(valor.encode("utf-8")).decode("ascii")


def descifrar_texto(valor):
    valor = str(valor or "").strip()
    if not valor or not CIFRADO_DISPONIBLE:
        return valor
    try:
        return _fernet.decrypt(valor.encode("ascii")).decode("utf-8")
    except (_InvalidToken, ValueError, Exception):
        return valor


def _parsear_fecha(valor):
    """Postgres/Supabase devuelve timestamptz como texto ISO 8601 (ej.
    '2026-09-16T01:00:21.754626+00:00'), a diferencia del
    '%Y-%m-%d %H:%M:%S' que se parseaba desde Sheets. datetime.fromisoformat
    lo entiende directo (Python 3.11+; en 3.10 o anterior no acepta 'Z' pero
    si el offset +00:00 que devuelve Supabase, asi que alcanza)."""
    if not valor:
        return None
    try:
        dt = datetime.fromisoformat(str(valor))
    except Exception:
        return None
    if dt.tzinfo is not None:
        # Supabase siempre devuelve el offset +00:00 (la sesion de Postgres
        # asume UTC por defecto), pero son los mismos digitos "de reloj" que
        # se guardaron con datetime.now() sin zona (ver
        # _fecha_supabase_a_texto_sheets en mdy_call_reminder.py). Se quita
        # el tzinfo para que _fecha_dt sea siempre naive, consistente con el
        # resto de la app (incluyendo el fallback datetime.max.replace(tzinfo=None)
        # que ya usan listar_recordatorios_usuario/listar_recordatorios_todos
        # al ordenar) y evitar TypeError al restar/comparar naive vs aware.
        dt = dt.replace(tzinfo=None)
    return dt


# =====================================================
# CONSULTAS PAGINADAS Y FILTRADAS EN EL SERVIDOR
# =====================================================
# La API de Supabase (PostgREST) devuelve como MAXIMO 1000 filas por
# pedido (configuracion "Max rows" por defecto del proyecto), sin avisar
# que corto. Las funciones listar_* hacian un solo .execute() y despues
# filtraban fecha/campana en Python: con mas de 1000 filas en la tabla,
# los reportes salian incompletos en silencio (y el filtro por fecha se
# aplicaba sobre un recorte arbitrario). Ademas cada consulta descargaba
# la tabla entera, gastando la transferencia mensual (egress) del plan.
#
# Arreglo: (1) _traer_todas() pide de a paginas de 1000 hasta agotar los
# resultados, con un orden fijo (clave primaria) para que las paginas no
# se pisen; (2) los filtros de fecha/campana se mandan al servidor para
# descargar solo lo necesario. Los filtros en Python se mantienen despues
# como red de seguridad (son baratos y garantizan exactamente la misma
# semantica de antes).
_TAM_PAGINA = 1000


def _traer_todas(construir_query, orden):
    """construir_query: funcion sin argumentos que devuelve una consulta
    nueva ya filtrada (sin execute) - hace falta una nueva por pagina
    porque el builder de supabase-py se modifica al encadenar."""
    filas = []
    desde = 0
    while True:
        resp = (construir_query()
                .order(orden)
                .range(desde, desde + _TAM_PAGINA - 1)
                .execute())
        lote = resp.data or []
        filas.extend(lote)
        if len(lote) < _TAM_PAGINA:
            return filas
        desde += _TAM_PAGINA


def _traer_todas_con_respaldo(construir_filtrada, construir_simple, orden):
    """Intenta la consulta con filtros del lado del servidor y, si falla
    (ej. un nombre de campana con caracteres que PostgREST no acepta en
    el filtro), repite sin esos filtros - los filtros en Python que
    aplica cada llamador dejan el resultado igual de correcto, solo que
    descargando mas. Si la consulta simple tambien falla, la excepcion
    sube al llamador (que ya devuelve [] como siempre)."""
    try:
        return _traer_todas(construir_filtrada, orden)
    except Exception:
        return _traer_todas(construir_simple, orden)


def _escapar_valor_postgrest(valor):
    return str(valor).replace("\\", "\\\\").replace('"', '\\"')


def _filtrar_campanas_en_servidor(query, permitidas, columna="campana"):
    """Filtro AMPLIO (ilike "contiene", sin distinguir mayusculas) por
    cada campana permitida: trae un superconjunto de lo que pide el
    filtro exacto de Python (strip().lower() ==), incluidos valores
    historicos con espacios de mas, y el filtro en Python deja despues
    exactamente lo mismo que antes."""
    if not permitidas:
        return query
    condiciones = ",".join(
        f'{columna}.ilike."*{_escapar_valor_postgrest(c)}*"' for c in sorted(permitidas)
    )
    return query.or_(condiciones)


def _rango_del_dia(fecha):
    """(desde, hasta) en texto ISO para filtrar un timestamptz por un dia
    completo. Se mandan SIN zona horaria a proposito: las fechas se guardan
    con datetime.now().isoformat() (tambien sin zona) y Postgres interpreta
    ambos en la zona de la sesion, asi que comparan los mismos digitos de
    reloj que ve la app (ver _parsear_fecha)."""
    from datetime import timedelta
    inicio = datetime(fecha.year, fecha.month, fecha.day)
    return inicio.isoformat(), (inicio + timedelta(days=1)).isoformat()


def _fecha_desde_texto(texto):
    """'YYYY-MM-DD' -> date, o None si no tiene ese formato."""
    try:
        return datetime.strptime(str(texto).strip()[:10], "%Y-%m-%d").date()
    except Exception:
        return None


_cliente_cacheado = None
_lock_cliente = threading.Lock()


def _leer_config():
    with open(SUPABASE_CONFIG_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def clave_es_secreta(key):
    """True si la clave es de servidor (service_role o sb_secret_...). Esa
    clave salta todas las reglas de acceso (RLS): nunca debe ir en el
    supabase_config.json que se instala en las PCs de los agentes."""
    key = str(key or "").strip()
    if key.startswith("sb_secret_"):
        return True
    partes = key.split(".")
    if len(partes) == 3:
        try:
            cuerpo = partes[1] + "=" * (-len(partes[1]) % 4)
            datos = json.loads(base64.urlsafe_b64decode(cuerpo))
            return datos.get("role") not in ("anon", None)
        except Exception:
            return False
    return False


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
    # Al arrancar, varios hilos piden la conexion a la vez: sin el candado
    # cada uno podia quedarse con un cliente distinto, y la sesion de
    # usuario (login) quedaria solo en uno de ellos.
    with _lock_cliente:
        if _cliente_cacheado is not None:
            return _cliente_cacheado
        try:
            cfg = _leer_config()
            if clave_es_secreta(cfg.get("key")):
                # Se niega a arrancar: con esa clave cualquier agente veria y
                # podria cambiar los datos de todos.
                return None
            _cliente_cacheado = create_client(cfg["url"], cfg["key"])
            return _cliente_cacheado
        except Exception:
            return None


# =====================================================
# SESION DE USUARIO (Supabase Auth)
# =====================================================
# Cada usuario del app tiene su cuenta de Supabase Auth (la crea la base
# sola desde la tabla agentes, ver supabase/migrations/20261014_seguridad_*):
#   email    = <usuario en minusculas>@mdycallreminder.app
#   password = hash_password(clave) - el mismo hash de siempre, asi nadie
#              tiene que cambiar su clave.
# Con la sesion iniciada, la base sabe quien pide cada dato y aplica las
# reglas por rol y campana (RLS). Sin sesion no se puede leer nada.
DOMINIO_AUTH = "mdycallreminder.app"


def email_de_usuario(usuario):
    return f"{(usuario or '').strip().lower()}@{DOMINIO_AUTH}"


def _es_error_de_credenciales(e):
    t = str(e).lower()
    return "invalid login credentials" in t or "banned" in t or "invalid_credentials" in t


def iniciar_sesion(cliente, usuario, password_plano):
    """Inicia la sesion del usuario en el cliente compartido. Devuelve
    (True, "") o (False, "credenciales") o (False, <error de red>)."""
    if cliente is None:
        return False, "Sin conexión con la base de datos."
    try:
        cliente.auth.sign_in_with_password({"email": email_de_usuario(usuario),
                                            "password": hash_password(password_plano)})
        return True, ""
    except Exception as e:
        return False, ("credenciales" if _es_error_de_credenciales(e) else str(e))


def cerrar_sesion(cliente):
    """Cierra la sesion solo en esta PC (no las de otras PCs del mismo usuario)."""
    if cliente is None:
        return
    try:
        cliente.auth.sign_out({"scope": "local"})
    except Exception:
        pass


def tokens_sesion(cliente):
    """(access_token, refresh_token) de la sesion actual, o None."""
    try:
        s = cliente.auth.get_session()
        return (s.access_token, s.refresh_token) if s else None
    except Exception:
        return None


def usar_sesion(cliente, tokens):
    """Pone en el cliente la sesion dada (o la cierra si tokens es None)."""
    if cliente is None:
        return False
    if not tokens:
        cerrar_sesion(cliente)
        return True
    try:
        cliente.auth.set_session(tokens[0], tokens[1])
        return True
    except Exception:
        return False


def mantener_sesion(cliente):
    """El token dura 1 hora y el cliente lo renueva solo; si la PC estuvo
    suspendida o sin red cuando tocaba renovarlo, get_session() lo renueva
    al vuelo. Se llama desde los ciclos periodicos (latido, mutes)."""
    try:
        if cliente is not None:
            cliente.auth.get_session()
    except Exception:
        pass


def validar_credenciales_aparte(usuario, password_plano):
    """Valida usuario/clave SIN tocar la sesion del cliente compartido (ej.
    un Ejecutivo que autoriza algo en la PC de un agente). Devuelve
    (registro_del_usuario, tokens) o (None, motivo)."""
    if not SUPABASE_DISPONIBLE or not os.path.exists(SUPABASE_CONFIG_FILE):
        return None, "Sin conexión con la base de datos."
    try:
        from supabase.lib.client_options import SyncClientOptions as _Opciones
    except Exception:
        from supabase import ClientOptions as _Opciones
    try:
        cfg = _leer_config()
        # Sin auto-refresh: este cliente se descarta; si renovara el token
        # por su cuenta invalidaria el que se le pasa al cliente compartido.
        temporal = create_client(cfg["url"], cfg["key"],
                                 options=_Opciones(auto_refresh_token=False, persist_session=False))
        sesion = temporal.auth.sign_in_with_password({"email": email_de_usuario(usuario),
                                                      "password": hash_password(password_plano)}).session
    except Exception as e:
        return None, ("credenciales" if _es_error_de_credenciales(e) else str(e))
    _u, registro = buscar_agente(temporal, usuario)
    if registro is None:
        return None, "credenciales"
    return registro, (sesion.access_token, sesion.refresh_token)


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
#  - Borrado logico: en Sheets, eliminar_agente() borraba la fila sin
#    condiciones. En Postgres, un agente con historial (agenda/bitacora/
#    eventos) no se puede borrar por la clave foranea de esas tablas -
#    ver decision documentada en MIGRACION_SUPABASE.md. Se agrega una
#    columna "activo" (default True): eliminar_agente() la pone en False
#    en vez de borrar la fila, y listar_agentes()/buscar_agente() solo
#    devuelven agentes activos por defecto (mismo efecto visible que un
#    borrado real: el agente deja de aparecer y no puede loguearse), con
#    un parametro para incluir inactivos cuando haga falta a futuro.

# Columnas que el app lee de agentes. NUNCA "*": el hash de la clave no se
# puede leer desde el app (la base lo bloquea; la clave se valida en Auth).
COLUMNAS_AGENTE = ("usuario, nombre_agente, campana, fecha_alta, debe_cambiar_clave, rol, "
                   "campanas_asignadas, activo")


def listar_agentes(cliente, campana=None, incluir_inactivos=False):
    """Igual que listar_agentes(worksheet, campana) de Sheets: campana
    puede ser None (sin filtro), un string (una sola campana) o una
    lista/tupla/set (varias campanas a la vez - ver
    _filtro_campanas_normalizado)."""
    if cliente is None:
        return []
    permitidas = _filtro_campanas_normalizado(campana)

    def _simple():
        query = cliente.table("agentes").select(COLUMNAS_AGENTE)
        if not incluir_inactivos:
            query = query.eq("activo", True)
        return query

    try:
        registros = _traer_todas_con_respaldo(
            lambda: _filtrar_campanas_en_servidor(_simple(), permitidas), _simple, "usuario")
    except Exception:
        return []
    if not permitidas:
        return registros
    return [r for r in registros if str(r.get("campana", "")).strip().lower() in permitidas]


def buscar_agente(cliente, usuario, incluir_inactivos=False):
    """Devuelve (usuario, dict) si existe, o (None, None). El primer
    elemento reemplaza a 'fila' en las llamadas a actualizar_agente()/
    eliminar_agente(). Por defecto no encuentra agentes desactivados
    (mismo efecto que estar borrado, incluido para el login)."""
    usuario = (usuario or "").strip()
    if cliente is None or not usuario:
        return None, None
    try:
        query = cliente.table("agentes").select(COLUMNAS_AGENTE).ilike("usuario", usuario)
        if not incluir_inactivos:
            query = query.eq("activo", True)
        resp = query.limit(1).execute()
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
            "activo": True,
        }, returning=ReturnMethod.minimal).execute()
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
        cliente.table("agentes").update(cambios, returning=ReturnMethod.minimal).eq("usuario", usuario).execute()
        return True
    except Exception:
        return False


def eliminar_agente(cliente, usuario):
    """Borrado logico (ver nota arriba): pone activo=False en vez de
    borrar la fila, para no chocar con la clave foranea de agenda/
    bitacora/estado_en_vivo/config_remota/eventos cuando el agente ya
    tiene historial."""
    if cliente is None or not usuario:
        return False
    try:
        cliente.table("agentes").update({"activo": False}, returning=ReturnMethod.minimal).eq("usuario", usuario).execute()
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
        filas = _traer_todas(lambda: cliente.table("campanas").select("nombre"), "nombre")
        nombres = [fila["nombre"] for fila in filas if fila.get("nombre")]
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


def enviar_config_remota_lote(cliente, usuarios, config_parcial):
    """Igual que enviar_config_remota() pero para varios agentes en UNA sola
    peticion (upsert de N filas). Devuelve cuantos se enviaron (0 si fallo)."""
    usuarios = [u.strip() for u in (usuarios or []) if (u or "").strip()]
    if cliente is None or not usuarios:
        return 0
    try:
        cliente.table("config_remota").upsert(
            [{"usuario": u, "config_json": config_parcial, "aplicado": False} for u in usuarios]
        ).execute()
        return len(usuarios)
    except Exception:
        return 0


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
    mantener_sesion(cliente)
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


def listar_estado_en_vivo(cliente, campana=None, solo_en_mute=False, latido_desde=None):
    """campana: None, un string, o una lista/tupla/set (ver
    _filtro_campanas_normalizado).
    solo_en_mute=True: solo agentes con en_mute=True (lo unico que necesita
    el sondeo de 7s del supervisor - casi siempre vuelve vacio).
    latido_desde: datetime naive; si se pasa, solo filas con ultimo_latido
    igual o posterior (descarta filas fantasma de agentes que cerraron la
    app estando en mute)."""
    mantener_sesion(cliente)
    if cliente is None:
        return []
    permitidas = _filtro_campanas_normalizado(campana)
    # Se consulta cada 7s por supervisor conectado (_verificar_mute_supervisor):
    # filtrar en el servidor es lo que mas transferencia ahorra.
    def _simple():
        query = cliente.table("estado_en_vivo").select("*")
        if solo_en_mute:
            query = query.eq("en_mute", True)
        if latido_desde is not None:
            query = query.gte("ultimo_latido", latido_desde.isoformat())
        return query

    try:
        registros = _traer_todas_con_respaldo(
            lambda: _filtrar_campanas_en_servidor(_simple(), permitidas), _simple, "usuario")
    except Exception:
        return []
    if not permitidas:
        return registros
    return [r for r in registros if str(r.get("campana", "")).strip().lower() in permitidas]


# =====================================================
# AGENDA + AGENDA_SEGUIMIENTO (5to dominio migrado - el que mas cambia de
# contrato: en Sheets "fila" era un numero de fila de hoja de calculo que
# habia que recalcular a mano; aca "fila" (se sigue llamando asi en las
# firmas, por consistencia con el resto de este modulo) es el "id" real
# que Postgres asigna solo al insertar - reasignar_recordatorio,
# marcar_recordatorio_notificado y actualizar_status_agenda lo reciben
# igual que antes, solo que ahora es una clave real en vez de una
# posicion fisica en una hoja.
#
# Puente Sheets<->Supabase (columna "sheets_fila", mientras Agenda siga
# leyendose de Sheets): como durante la doble escritura las lecturas
# siguen siendo de Sheets, cualquier operacion posterior sobre un
# recordatorio (reasignar, marcar notificado, actualizar status, agregar
# seguimiento) llega desde la app con un numero de FILA DE SHEETS, no con
# el id real de Supabase - no hay forma de adivinar ese id sin guardar la
# relacion en algun lado. crear_recordatorio() acepta un "sheets_fila"
# opcional para guardar esa relacion al crear, y
# buscar_id_agenda_por_sheets_fila() la resuelve despues. Esto es
# exclusivo de la fase de doble escritura - el dia que se corten las
# lecturas de Agenda a Supabase, "fila" vuelve a ser directamente el id
# real en todos lados y esta columna deja de hacer falta.
#
# Igual que en Sheets: estas funciones NO descifran "contacto" al leer -
# esa parte queda para el momento de mostrarlo en pantalla
# (_formatear_detalle_recordatorio en mdy_call_reminder.py), no en la capa
# de datos. crear_recordatorio() si cifra "contacto" antes de guardar
# (Customer ID se guarda plano, igual que hoy - no todo dato de agenda
# esta cifrado, solo el numero de contacto).
# =====================================================

def crear_recordatorio(cliente, usuario, nombre_agente, tipo_seguimiento,
                       fecha_hora_evento, anticipacion_min, titulo="",
                       customer_id="", contacto="", asunto="", sot="", motivo="", detalle="",
                       prioridad="", asignado_por="", sheets_fila=None):
    """Devuelve el id real de Postgres del recordatorio creado, o None si
    fallo (antes devolvia True/False - un id es igual de "truthy" para el
    unico llamador que solo revisaba exito/fracaso, asi que no rompe
    nada, y de paso sirve para guardar la relacion con Sheets si hace
    falta en otro lado)."""
    if cliente is None:
        return None
    try:
        datos = {
            "usuario": usuario.strip(),
            "nombre_agente": nombre_agente.strip(),
            "tipo_seguimiento": tipo_seguimiento.strip(),
            "fecha_hora_evento": fecha_hora_evento.isoformat(),
            "notas_evento": "",
            "anticipacion_minutos": int(anticipacion_min),
            "fecha_creacion": datetime.now().isoformat(),
            "notificado": False,
            "status": "Pendiente",
            "enlace_evidencia": "",
            "titulo": titulo or "",
            "customer_id": customer_id or "",
            "contacto": cifrar_texto(contacto),
            "asunto": asunto or "",
            "nro_sot": sot or "",
            "motivo": motivo or "",
            "detalle": detalle or "",
            "prioridad": prioridad or "",
            "asignado_por": asignado_por or "",
        }
        if sheets_fila is not None:
            datos["sheets_fila"] = sheets_fila
        resp = cliente.table("agenda").insert(datos).execute()
        return resp.data[0]["id"] if resp.data else None
    except Exception:
        return None


def buscar_id_agenda_por_sheets_fila(cliente, sheets_fila):
    """Puente Sheets->Supabase (ver comentario de seccion arriba): devuelve
    el id real de Postgres para un numero de fila de Sheets, o None si no
    se encuentra (ej. esa fila se creo antes de que existiera la doble
    escritura, o directo en Sheets sin pasar por la app)."""
    if cliente is None or sheets_fila is None:
        return None
    try:
        resp = (cliente.table("agenda").select("id")
                .eq("sheets_fila", sheets_fila).limit(1).execute())
    except Exception:
        return None
    return resp.data[0]["id"] if resp.data else None


def _enriquecer_recordatorio(r):
    """Agrega las mismas claves auxiliares que Sheets calculaba al vuelo:
    _fila (ahora el id real) y _fecha_dt (datetime ya parseado)."""
    r["_fila"] = r.get("id")
    r["_fecha_dt"] = _parsear_fecha(r.get("fecha_hora_evento"))
    r["_actualizado_en"] = _parsear_fecha_con_zona(r.get("actualizado_en"))
    return r


def _parsear_fecha_con_zona(valor):
    """Como _parsear_fecha pero conservando la zona: 'actualizado_en' lo
    pone Postgres con su propio reloj (trigger agenda_actualizado), y se
    usa tal cual como cursor de la consulta incremental."""
    if not valor:
        return None
    try:
        return datetime.fromisoformat(str(valor))
    except Exception:
        return None


def listar_recordatorios_cambiados(cliente, desde_actualizado, usuario=None, usuarios_permitidos=None):
    """Sincronizacion incremental: solo los recordatorios creados o
    modificados despues de 'desde_actualizado' (datetime con zona, el
    mayor _actualizado_en ya recibido). Incluye los que dejaron de
    pertenecer al usuario/grupo por una reasignacion (usuario_anterior),
    para que el llamador los saque de su cache. Sin filtro de fecha del
    evento: un recordatorio pospuesto fuera de la ventana tambien llega."""
    if cliente is None or desde_actualizado is None:
        return []

    def _query():
        query = (cliente.table("agenda").select("*")
                 .gt("actualizado_en", desde_actualizado.isoformat()))
        if usuario:
            u = _escapar_valor_postgrest(usuario.strip())
            query = query.or_(f'usuario.ilike."{u}",usuario_anterior.ilike."{u}"')
        if usuarios_permitidos is not None:
            lista = ",".join(f'"{_escapar_valor_postgrest(p)}"' for p in sorted(usuarios_permitidos))
            query = query.or_(f"usuario.in.({lista}),usuario_anterior.in.({lista})")
        return query

    if usuarios_permitidos is not None and not usuarios_permitidos:
        return []
    filas = _traer_todas(_query, "id")
    return [_enriquecer_recordatorio(r) for r in filas]


def listar_recordatorios_usuario(cliente, usuario, desde=None, hasta=None,
                                 incluir_sin_notificar=False, lanzar_error=False):
    """desde/hasta: datetime naive opcionales sobre fecha_hora_evento.
    incluir_sin_notificar=True: ademas de la ventana, trae los que siguen
    con notificado=False aunque sean de antes (las alarmas los necesitan).
    lanzar_error=True: propaga la excepcion en vez de devolver [] (la
    sincronizacion incremental necesita distinguir 'vacio' de 'fallo')."""
    usuario = (usuario or "").strip()
    if cliente is None or not usuario:
        return []

    def _query():
        query = cliente.table("agenda").select("*").ilike("usuario", usuario)
        if desde is not None and incluir_sin_notificar and hasta is None:
            query = query.or_(f'fecha_hora_evento.gte."{desde.isoformat()}",notificado.is.false')
        else:
            if desde is not None:
                query = query.gte("fecha_hora_evento", desde.isoformat())
            if hasta is not None:
                query = query.lt("fecha_hora_evento", hasta.isoformat())
        return query

    try:
        filas = _traer_todas(_query, "id")
    except Exception:
        if lanzar_error:
            raise
        return []
    resultado = [_enriquecer_recordatorio(r) for r in filas]
    resultado.sort(key=lambda r: r["_fecha_dt"] or datetime.max.replace(tzinfo=None))
    return resultado


def listar_recordatorios_todos(cliente, fecha=None, usuario=None, status=None, usuarios_permitidos=None,
                               desde=None, lanzar_error=False):
    """desde: datetime naive opcional - solo eventos con fecha_hora_evento
    igual o posterior (ventana de la pantalla de inicio del supervisor)."""
    if cliente is None:
        return []
    permitidos = None
    if usuarios_permitidos is not None:
        permitidos = list(usuarios_permitidos)
        if not permitidos:
            return []

    def _simple():
        query = cliente.table("agenda").select("*")
        if usuario:
            query = query.ilike("usuario", usuario.strip())
        if status:
            query = query.eq("status", status.strip())
        if permitidos is not None:
            query = query.in_("usuario", permitidos)
        if desde is not None:
            query = query.gte("fecha_hora_evento", desde.isoformat())
        return query

    def _filtrada():
        query = _simple()
        if fecha is not None:
            desde, hasta = _rango_del_dia(fecha)
            query = query.gte("fecha_hora_evento", desde).lt("fecha_hora_evento", hasta)
        return query

    try:
        filas = _traer_todas_con_respaldo(_filtrada, _simple, "id")
    except Exception:
        if lanzar_error:
            raise
        return []
    resultado = [_enriquecer_recordatorio(r) for r in filas]
    if desde is not None:
        resultado = [r for r in resultado if r["_fecha_dt"] and r["_fecha_dt"] >= desde]
    if fecha is not None:
        resultado = [r for r in resultado if r["_fecha_dt"] and r["_fecha_dt"].date() == fecha]
    resultado.sort(key=lambda r: r["_fecha_dt"] or datetime.max.replace(tzinfo=None))
    return resultado


def reasignar_recordatorio(cliente, fila, nuevo_usuario, nuevo_nombre_agente):
    if cliente is None or fila is None:
        return False
    try:
        cliente.table("agenda").update({
            "usuario": nuevo_usuario.strip(),
            "nombre_agente": nuevo_nombre_agente.strip(),
            "notificado": False,
            "status": "Pendiente",
        }).eq("id", fila).execute()
        return True
    except Exception:
        return False


def marcar_recordatorio_notificado(cliente, fila):
    if cliente is None or fila is None:
        return False
    try:
        cliente.table("agenda").update({"notificado": True}).eq("id", fila).execute()
        return True
    except Exception:
        return False


def actualizar_status_agenda(cliente, fila, status, enlace_evidencia=None):
    if cliente is None or fila is None:
        return False
    cambios = {"status": status}
    if enlace_evidencia is not None:
        cambios["enlace_evidencia"] = enlace_evidencia
    try:
        cliente.table("agenda").update(cambios).eq("id", fila).execute()
        return True
    except Exception:
        return False


def posponer_recordatorio(cliente, fila, nueva_fecha_hora):
    """Pospone un recordatorio a una nueva fecha/hora, reseteando
    anticipacion/notificado/status como una alerta nueva (mismo
    comportamiento que el "posponer" de la app: 1/5/10/15/30 min o 1h)."""
    if cliente is None or fila is None:
        return False
    try:
        cliente.table("agenda").update({
            "fecha_hora_evento": nueva_fecha_hora.isoformat(),
            "anticipacion_minutos": 0,
            "notificado": False,
            "status": "Pendiente",
        }).eq("id", fila).execute()
        return True
    except Exception:
        return False


def agregar_seguimiento(cliente, fila_agenda, usuario, nombre_agente, comentario):
    if cliente is None or not (comentario or "").strip():
        return False
    try:
        cliente.table("agenda_seguimiento").insert({
            "fila_agenda": fila_agenda,
            "usuario": usuario or "",
            "nombre_agente": nombre_agente or "",
            "fecha_hora": datetime.now().isoformat(),
            "comentario": comentario.strip(),
        }).execute()
        return True
    except Exception:
        return False


def listar_seguimientos(cliente, fila_agenda):
    if cliente is None:
        return []
    try:
        resultado = _traer_todas(
            lambda: cliente.table("agenda_seguimiento").select("*").eq("fila_agenda", fila_agenda), "id")
    except Exception:
        return []
    resultado.sort(key=lambda r: str(r.get("fecha_hora", "")))
    return resultado


# =====================================================
# BITACORA (6to dominio migrado)
# =====================================================
# IMPORTANTE - correccion a una suposicion equivocada del plan original
# (seccion 2 de MIGRACION_SUPABASE.md decia que Bitacora usaba el mismo
# cifrado Fernet que "Contacto" en Agenda): revisando agregar_bloque_
# bitacora() en mdy_call_reminder.py, NINGUN campo de Bitacora pasa por
# cifrar_texto() hoy - sn_llamada, customer_id, motivo, notas y solucion
# se guardan en texto plano en Sheets. Esta version replica ESO (texto
# plano), no lo que el plan original asumia sin haberlo verificado. Si
# se quiere agregar cifrado real a estos campos, es una mejora de
# seguridad a decidir aparte (no algo que se cuela solo, sin que se
# pida, durante una migracion que deberia preservar el comportamiento
# actual tal cual).
#
# Diferencia de firma respecto de Sheets: aca el cliente de Supabase va
# PRIMERO, igual que en el resto de este modulo (en Sheets,
# "worksheet_bitacora" era un kwarg al final, algo inusual que no vale
# la pena replicar tal cual). El parametro "cliente" de la version de
# Sheets (el NOMBRE del cliente que llamo, no la conexion a la base) se
# renombra aca a "nombre_cliente" para no chocar con el nombre de la
# variable "cliente" (conexion a Supabase) en todo el resto de este
# modulo. Se guarda en la columna bitacora.cliente (agregada el 2026-10-14;
# antes el formulario lo pedia pero no se guardaba en ningun lado).

def agregar_bloque_bitacora(cliente, sn_llamada, customer_id, nombre_cliente, motivo, notas, remedio,
                            usuario="", nombre_agente="", sheets_fila=None):
    """Igual que crear_recordatorio() de Agenda: mientras Bitacora siga
    leyendose de Sheets, actualizar_registro_bitacora() necesita resolver
    el id real de Postgres a partir del numero de fila de Sheets - de ahi
    el "sheets_fila" opcional (ver buscar_id_bitacora_por_sheets_fila).
    Devuelve el id real (o None si fallo) en vez de True/False."""
    if cliente is None:
        return None
    ahora = datetime.now().isoformat()
    try:
        datos = {
            "fecha_guardado": ahora,
            "fecha_modificacion": ahora,
            "usuario": usuario or "",
            "nombre_agente": nombre_agente or "",
            "sn_llamada": sn_llamada or "",
            "motivo": motivo or "",
            "notas": notas or "",
            "solucion": remedio or "",
            "customer_id": customer_id or "",
            "cliente": (nombre_cliente or "").strip(),
        }
        if sheets_fila is not None:
            datos["sheets_fila"] = sheets_fila
        resp = cliente.table("bitacora").insert(datos).execute()
        return resp.data[0]["id"] if resp.data else None
    except Exception:
        return None


def buscar_id_bitacora_por_sheets_fila(cliente, sheets_fila):
    """Puente Sheets->Supabase para Bitacora, igual que
    buscar_id_agenda_por_sheets_fila() para Agenda."""
    if cliente is None or sheets_fila is None:
        return None
    try:
        resp = (cliente.table("bitacora").select("id")
                .eq("sheets_fila", sheets_fila).limit(1).execute())
    except Exception:
        return None
    return resp.data[0]["id"] if resp.data else None


def _enriquecer_bitacora(r):
    r["_fila"] = r.get("id")
    return r


def _coincide_filtros_bitacora(registro, fecha, sn_norm):
    if fecha is not None:
        fecha_guardado = _parsear_fecha(registro.get("fecha_guardado"))
        if fecha_guardado is None or fecha_guardado.date() != fecha:
            return False
    if sn_norm and sn_norm not in str(registro.get("sn_llamada", "")).strip().lower():
        return False
    return True


def _filtrar_bitacora_en_servidor(query, fecha, sn_norm):
    if fecha is not None:
        desde, hasta = _rango_del_dia(fecha)
        query = query.gte("fecha_guardado", desde).lt("fecha_guardado", hasta)
    if sn_norm:
        query = query.ilike("sn_llamada", f"*{sn_norm}*")
    return query


def listar_bitacora_usuario(cliente, usuario, fecha=None, sn_llamada=None):
    usuario = (usuario or "").strip()
    if cliente is None or not usuario:
        return []
    sn_norm = (sn_llamada or "").strip().lower()

    def _simple():
        return cliente.table("bitacora").select("*").ilike("usuario", usuario)

    try:
        filas = _traer_todas_con_respaldo(
            lambda: _filtrar_bitacora_en_servidor(_simple(), fecha, sn_norm), _simple, "id")
    except Exception:
        return []
    resultado = [_enriquecer_bitacora(r) for r in filas
                if _coincide_filtros_bitacora(r, fecha, sn_norm)]
    resultado.sort(key=lambda r: str(r.get("fecha_guardado", "")), reverse=True)
    return resultado


def listar_bitacora_todos(cliente, fecha=None, usuario=None, sn_llamada=None, usuarios_permitidos=None):
    if cliente is None:
        return []
    permitidos = None
    if usuarios_permitidos is not None:
        permitidos = list(usuarios_permitidos)
        if not permitidos:
            return []
    sn_norm = (sn_llamada or "").strip().lower()

    def _simple():
        query = cliente.table("bitacora").select("*")
        if usuario:
            query = query.ilike("usuario", usuario.strip())
        if permitidos is not None:
            query = query.in_("usuario", permitidos)
        return query

    try:
        filas = _traer_todas_con_respaldo(
            lambda: _filtrar_bitacora_en_servidor(_simple(), fecha, sn_norm), _simple, "id")
    except Exception:
        return []
    resultado = [_enriquecer_bitacora(r) for r in filas
                if _coincide_filtros_bitacora(r, fecha, sn_norm)]
    resultado.sort(key=lambda r: str(r.get("fecha_guardado", "")), reverse=True)
    return resultado


def actualizar_registro_bitacora(cliente, fila, motivo=None, notas=None,
                                 remedio=None, sn_llamada=None, customer_id=None, nombre_cliente=None):
    if cliente is None or fila is None:
        return False
    cambios = {}
    if sn_llamada is not None:
        cambios["sn_llamada"] = sn_llamada.strip()
    if customer_id is not None:
        cambios["customer_id"] = customer_id.strip()
    if motivo is not None:
        cambios["motivo"] = motivo.strip()
    if notas is not None:
        cambios["notas"] = notas.strip()
    if remedio is not None:
        cambios["solucion"] = remedio.strip()
    if nombre_cliente is not None:
        cambios["cliente"] = nombre_cliente.strip()
    cambios["fecha_modificacion"] = datetime.now().isoformat()
    try:
        cliente.table("bitacora").update(cambios).eq("id", fila).execute()
        return True
    except Exception:
        return False


# =====================================================
# EVENTOS / TME (7mo y ultimo dominio del plan - ver seccion 4 de
# MIGRACION_SUPABASE.md)
# =====================================================
# Diferencias respecto de Sheets:
#  - registrar_evento() reemplaza al metodo App._registrar_evento(): en
#    Sheets ese metodo leia self.usuario/self.nombre_agente/self.campana
#    de la instancia de la app (porque VIVIA en la clase App); aca, al
#    ser una funcion de modulo (no un metodo), esos 3 datos se reciben
#    como parametros explicitos - el llamador (la app) es quien los tiene
#    de todas formas.
#  - Sheets devolvia el numero de fila total de la hoja (via
#    get_all_values() y contando filas) para un "_ultima_fila_espera"
#    que, revisando el codigo actual, no se termina usando en ningun
#    lado (_COL_ESTADO/_COL_SUSTENTO tampoco) - probablemente resto de
#    una funcion vieja. Aca se devuelve el "id" real de Postgres en su
#    lugar (mas util que un numero de fila, por si algo lo llega a
#    necesitar mas adelante) en vez de replicar esa cuenta manual de filas.
#  - listar_eventos() ya no necesita _valor_evento() (el resuelve-alias
#    que en Sheets probaba varios nombres de columna historicos como
#    "Nombre del agente"/"Nombre del Agente") porque el esquema de
#    Postgres es nuevo y limpio, con un solo nombre de columna posible.

def registrar_evento(cliente, usuario, nombre_agente, campana, tipo_evento, duracion_seg):
    """Igual regla que _registrar_evento() de Sheets: 'estado' arranca en
    'PENDIENTE' solo para el tipo ESPERA (los demas tipos - MUTEO,
    INICIO_SESION - no usan ese seguimiento de estado)."""
    if cliente is None:
        return None
    estado_inicial = "PENDIENTE" if tipo_evento == "ESPERA" else ""
    try:
        resp = cliente.table("eventos").insert({
            "usuario": usuario or "",
            "nombre_agente": nombre_agente or "",
            "campana": campana or "",
            "fecha_hora": datetime.now().isoformat(),
            "status": tipo_evento,
            "tiempo_espera": duracion_seg,
            "estado": estado_inicial,
            "sustento_evidencia": "",
        }).execute()
        return resp.data[0]["id"] if resp.data else None
    except Exception:
        return None


def listar_eventos(cliente, fecha=None, usuario=None, status=None, campana=None):
    """fecha: string 'YYYY-MM-DD' (igual formato que ya arma
    abrir_registros_tme en mdy_call_reminder.py) o None. campana: None,
    string, o lista/tupla/set."""
    if cliente is None:
        return []
    permitidas = _filtro_campanas_normalizado(campana)
    fecha_dia = _fecha_desde_texto(fecha) if fecha else None

    def _simple():
        query = cliente.table("eventos").select("*")
        if usuario:
            query = query.ilike("usuario", usuario.strip())
        if status and status.strip().lower() not in ("todos", ""):
            query = query.eq("status", status.strip())
        return query

    def _filtrada():
        query = _filtrar_campanas_en_servidor(_simple(), permitidas)
        if fecha_dia is not None:
            desde, hasta = _rango_del_dia(fecha_dia)
            query = query.gte("fecha_hora", desde).lt("fecha_hora", hasta)
        return query

    try:
        registros = _traer_todas_con_respaldo(_filtrada, _simple, "id")
    except Exception:
        return []
    if permitidas:
        registros = [r for r in registros if str(r.get("campana", "")).strip().lower() in permitidas]
    if fecha:
        registros = [r for r in registros if str(r.get("fecha_hora", "")).startswith(fecha)]
    return registros


def listar_status_disponibles(cliente):
    if cliente is None:
        return []
    # PostgREST no tiene SELECT DISTINCT: se pagina solo la columna status
    # (pocos bytes por fila). Antes se cortaba en 1000 filas y podian
    # faltar status que solo aparecen en eventos mas nuevos.
    try:
        filas = _traer_todas(lambda: cliente.table("eventos").select("status"), "id")
    except Exception:
        return []
    valores = {str(r.get("status", "")).strip() for r in filas}
    valores.discard("")
    return sorted(valores)
