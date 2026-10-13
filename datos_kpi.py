# =====================================================
# MDY CALL REMINDER - CAPA DE DATOS DEL MODULO DE DESEMPENO (TNPS / TMG)
# =====================================================
# Mismo estilo que datos_supabase.py (cliente como primer argumento,
# consultas paginadas con _traer_todas), separado en su propio modulo.
# Tablas: supabase/migrations/20261013_kpi_desempeno.sql
from datetime import date, datetime

from datos_supabase import _traer_todas

_LOTE = 500


def _a_fecha(v):
    if isinstance(v, date):
        return v
    return datetime.strptime(str(v)[:10], "%Y-%m-%d").date()


def _normalizar(fila):
    fila["fecha"] = _a_fecha(fila["fecha"])
    for c in ("encuestas", "promotores", "neutros", "detractores", "llamadas", "segundos_conversacion"):
        fila[c] = int(fila.get(c) or 0)
    return fila


# -----------------------------------------------------
# Campana del reporte
# -----------------------------------------------------

def campana_de_reporte(cliente, nombre_reporte):
    """Campana del app para el texto 'BPO ...' del reporte, o None."""
    if cliente is None or not nombre_reporte:
        return None
    try:
        resp = (cliente.table("kpi_campana_alias").select("campana")
                .eq("reporte", nombre_reporte.strip()).limit(1).execute())
    except Exception:
        return None
    return resp.data[0]["campana"] if resp.data else None


def guardar_alias_campana(cliente, nombre_reporte, campana):
    if cliente is None or not nombre_reporte or not campana:
        return False
    try:
        cliente.table("kpi_campana_alias").upsert({"reporte": nombre_reporte.strip(),
                                                   "campana": campana.strip()}).execute()
        return True
    except Exception:
        return False


# -----------------------------------------------------
# Carga del reporte
# -----------------------------------------------------

def guardar_reporte(cliente, campana, filas_diarias, archivo="", cargado_por=""):
    """Guarda las filas diarias de un reporte. Los dias que trae el archivo
    REEMPLAZAN a los ya cargados para esa campana (volver a cargar el mismo
    dia no duplica). Primero hace upsert de lo nuevo y recien despues borra
    lo que sobraba de esos dias, para que un corte a mitad de camino no deje
    un dia vacio. Devuelve (ok, mensaje)."""
    if cliente is None:
        return False, "Sin conexión con la base de datos."
    if not filas_diarias:
        return False, "El reporte no tiene filas para guardar."
    ahora = datetime.now().isoformat()
    registros = []
    for f in filas_diarias:
        r = {k: f[k] for k in ("usuario", "direccion", "nombre_agente", "encuestas", "promotores",
                               "neutros", "detractores", "llamadas", "segundos_conversacion")}
        r.update({"fecha": f["fecha"].isoformat(), "campana": campana, "cargado_por": cargado_por,
                  "cargado_en": ahora})
        registros.append(r)
    try:
        for i in range(0, len(registros), _LOTE):
            cliente.table("kpi_diario").upsert(registros[i:i + _LOTE]).execute()
        # Borrar, de los dias cargados, los agentes que ya no vienen en el reporte.
        por_fecha = {}
        for r in registros:
            por_fecha.setdefault(r["fecha"], set()).add(r["usuario"])
        for fecha, usuarios in por_fecha.items():
            (cliente.table("kpi_diario").delete()
             .eq("campana", campana).eq("fecha", fecha)
             .not_.in_("usuario", sorted(usuarios)).execute())
        fechas = sorted(por_fecha)
        cliente.table("kpi_cargas").insert({
            "campana": campana, "archivo": archivo, "fecha_desde": fechas[0], "fecha_hasta": fechas[-1],
            "filas": len(registros), "agentes": len({r["usuario"] for r in registros}),
            "cargado_por": cargado_por}).execute()
    except Exception as e:
        return False, f"No se pudo guardar el reporte: {e}"
    return True, f"Se guardaron {len(fechas)} día(s) de {len({r['usuario'] for r in registros})} agente(s)."


def ultimas_cargas(cliente, campana, limite=5):
    if cliente is None:
        return []
    try:
        resp = (cliente.table("kpi_cargas").select("*").eq("campana", campana)
                .order("cargado_en", desc=True).limit(limite).execute())
    except Exception:
        return []
    return resp.data or []


# -----------------------------------------------------
# Lectura
# -----------------------------------------------------

def listar_kpi(cliente, desde, hasta, campana=None, usuario=None):
    """Filas diarias entre desde y hasta (inclusive), de una campana o de un
    solo agente. Lanza la excepcion si falla (la UI decide que mostrar)."""
    if cliente is None:
        return []

    def _query():
        q = (cliente.table("kpi_diario").select("*")
             .gte("fecha", desde.isoformat()).lte("fecha", hasta.isoformat()))
        if campana:
            q = q.eq("campana", campana)
        if usuario:
            q = q.ilike("usuario", usuario.strip())
        return q

    filas = _traer_todas(_query, "fecha")
    return [_normalizar(f) for f in filas]


# -----------------------------------------------------
# Objetivos
# -----------------------------------------------------

def listar_objetivos(cliente, campana):
    if cliente is None or not campana:
        return []
    filas = _traer_todas(lambda: cliente.table("kpi_objetivos").select("*").eq("campana", campana),
                         "semana_inicio")
    for f in filas:
        f["semana_inicio"] = _a_fecha(f["semana_inicio"])
        f["tnps_objetivo"] = float(f["tnps_objetivo"]) if f.get("tnps_objetivo") is not None else None
        f["tmg_objetivo_seg"] = int(f["tmg_objetivo_seg"]) if f.get("tmg_objetivo_seg") is not None else None
    return filas


def guardar_objetivo(cliente, campana, semana_inicio, tnps_objetivo, tmg_objetivo_seg,
                     usuario="", actualizado_por=""):
    if cliente is None or not campana:
        return False
    try:
        cliente.table("kpi_objetivos").upsert({
            "campana": campana, "semana_inicio": semana_inicio.isoformat(), "usuario": usuario or "",
            "tnps_objetivo": tnps_objetivo, "tmg_objetivo_seg": tmg_objetivo_seg,
            "actualizado_por": actualizado_por, "actualizado_en": datetime.now().isoformat()}).execute()
        return True
    except Exception:
        return False
