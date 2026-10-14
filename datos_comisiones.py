# =====================================================
# MDY CALL REMINDER - CAPA DE DATOS DE COMISIONES
# =====================================================
# Mismo estilo que datos_kpi.py: cliente como primer argumento y listas
# paginadas con _traer_todas. Tablas: supabase/migrations/20261013_comisiones.sql
#   comisiones_tipos   tabla de comision de cada tipo de venta, por campana
#   comisiones_ventas  ventas registradas por los agentes
#   comisiones_metas   meta de comision y amonestaciones de cada agente por mes
#   comisiones_config  dias habiles y factores de amonestacion de la campana
from datetime import date, datetime

import comisiones
from datos_supabase import _traer_todas

_CAMPOS_TIPO = ("tipo_id", "nombre", "color", "icono", "calc_mode", "unidad", "tarifa", "tramos",
                "aplica_amonestacion", "meta_mensual", "fuente", "orden", "activo")


def _a_fecha(v):
    if isinstance(v, date):
        return v
    return datetime.strptime(str(v)[:10], "%Y-%m-%d").date()


# -----------------------------------------------------
# Tipos de venta (tablas de comision)
# -----------------------------------------------------

def listar_tipos(cliente, campana, incluir_inactivos=False):
    if cliente is None or not campana:
        return []

    def _query():
        q = cliente.table("comisiones_tipos").select("*").eq("campana", campana)
        return q if incluir_inactivos else q.eq("activo", True)

    filas = _traer_todas(_query, "tipo_id")
    for f in filas:
        f["tarifa"] = float(f["tarifa"]) if f.get("tarifa") is not None else None
        f["meta_mensual"] = float(f["meta_mensual"]) if f.get("meta_mensual") is not None else None
    filas.sort(key=lambda f: (f.get("orden") or 0, f["nombre"]))
    return filas


def guardar_tipo(cliente, campana, tipo, actualizado_por=""):
    if cliente is None or not campana:
        return False, "Sin conexión con la base de datos."
    r = {k: tipo.get(k) for k in _CAMPOS_TIPO if k in tipo}
    r.update({"campana": campana, "actualizado_por": actualizado_por,
              "actualizado_en": datetime.now().isoformat()})
    try:
        cliente.table("comisiones_tipos").upsert(r).execute()
    except Exception as e:
        return False, f"No se pudo guardar el tipo: {e}"
    return True, "Tipo guardado."


def copiar_tipos_base(cliente, campana, actualizado_por=""):
    """'Usar tablas base': copia los 12 tipos de la calculadora original a la
    campana. No pisa los tipos que la campana ya tenga con el mismo id."""
    if cliente is None or not campana:
        return False, "Sin conexión con la base de datos."
    existentes = {t["tipo_id"] for t in listar_tipos(cliente, campana, incluir_inactivos=True)}
    nuevos = []
    for i, t in enumerate(comisiones.tipos_base()):
        if t["tipo_id"] in existentes:
            continue
        t = dict(t, orden=i, activo=True, campana=campana, actualizado_por=actualizado_por,
                 actualizado_en=datetime.now().isoformat())
        nuevos.append(t)
    if not nuevos:
        return True, "La campaña ya tiene todas las tablas base."
    try:
        cliente.table("comisiones_tipos").insert(nuevos).execute()
    except Exception as e:
        return False, f"No se pudieron copiar las tablas base: {e}"
    return True, f"Se copiaron {len(nuevos)} tipo(s). Revísalos contra la tabla vigente de la campaña."


# -----------------------------------------------------
# Ventas
# -----------------------------------------------------

def _normalizar_venta(v):
    v["fecha"] = _a_fecha(v["fecha"])
    v["monto_plan"] = float(v.get("monto_plan") or 0)
    v["cantidad"] = int(v.get("cantidad") or 1)
    return v


def listar_ventas(cliente, desde, hasta, campana=None, usuario=None):
    """Ventas entre desde y hasta (inclusive) de una campana o de un agente.
    Lanza la excepcion si falla (la UI decide que mostrar)."""
    if cliente is None:
        return []

    def _query():
        q = (cliente.table("comisiones_ventas").select("*")
             .gte("fecha", desde.isoformat()).lte("fecha", hasta.isoformat()))
        if campana:
            q = q.eq("campana", campana)
        if usuario:
            q = q.ilike("usuario", usuario.strip())
        return q

    return [_normalizar_venta(v) for v in _traer_todas(_query, "id")]


def registrar_venta(cliente, usuario, campana, fecha, tipo_id, monto_plan, cantidad=1, nota=""):
    if cliente is None:
        return None, "Sin conexión con la base de datos."
    try:
        resp = cliente.table("comisiones_ventas").insert({
            "usuario": usuario, "campana": campana, "fecha": fecha.isoformat(), "tipo_id": tipo_id,
            "monto_plan": monto_plan, "cantidad": cantidad, "nota": nota or ""}).execute()
    except Exception as e:
        return None, f"No se pudo registrar la venta: {e}"
    venta = resp.data[0] if resp.data else None
    return (_normalizar_venta(venta) if venta else None), "Venta registrada."


def eliminar_venta(cliente, venta_id, usuario):
    """Solo borra si la venta es del usuario (el agente no borra ventas ajenas)."""
    if cliente is None:
        return False
    try:
        cliente.table("comisiones_ventas").delete().eq("id", venta_id).ilike("usuario", usuario.strip()).execute()
        return True
    except Exception:
        return False


# -----------------------------------------------------
# Metas y amonestaciones por agente y mes
# -----------------------------------------------------

def listar_metas(cliente, mes, campana=None, usuario=None):
    """{usuario_en_minusculas: {meta_comision, amonestaciones, ...}} del mes."""
    if cliente is None:
        return {}

    def _query():
        q = cliente.table("comisiones_metas").select("*").eq("mes", mes.isoformat())
        if campana:
            q = q.eq("campana", campana)
        if usuario:
            q = q.ilike("usuario", usuario.strip())
        return q

    out = {}
    for f in _traer_todas(_query, "usuario"):
        f["meta_comision"] = float(f["meta_comision"]) if f.get("meta_comision") is not None else None
        f["amonestaciones"] = int(f.get("amonestaciones") or 0)
        out[f["usuario"].lower()] = f
    return out


def guardar_meta(cliente, usuario, mes, campana, meta_comision, amonestaciones, actualizado_por=""):
    if cliente is None:
        return False
    try:
        cliente.table("comisiones_metas").upsert({
            "usuario": usuario, "mes": mes.isoformat(), "campana": campana,
            "meta_comision": float(meta_comision or 0), "amonestaciones": int(amonestaciones or 0),
            "actualizado_por": actualizado_por, "actualizado_en": datetime.now().isoformat()}).execute()
        return True
    except Exception:
        return False


# -----------------------------------------------------
# Configuracion de la campana
# -----------------------------------------------------

def leer_config(cliente, campana):
    defecto = {"campana": campana, "excluir_domingos": True,
               "tramos_amonestacion": list(comisiones.TRAMOS_AMONESTACION_DEFECTO)}
    if cliente is None or not campana:
        return defecto
    try:
        resp = cliente.table("comisiones_config").select("*").eq("campana", campana).limit(1).execute()
    except Exception:
        return defecto
    if not resp.data:
        return defecto
    cfg = resp.data[0]
    cfg["tramos_amonestacion"] = cfg.get("tramos_amonestacion") or defecto["tramos_amonestacion"]
    return cfg


def guardar_config(cliente, campana, excluir_domingos, tramos_amonestacion=None):
    if cliente is None or not campana:
        return False
    try:
        cliente.table("comisiones_config").upsert({
            "campana": campana, "excluir_domingos": bool(excluir_domingos),
            "tramos_amonestacion": tramos_amonestacion or comisiones.TRAMOS_AMONESTACION_DEFECTO}).execute()
        return True
    except Exception:
        return False
