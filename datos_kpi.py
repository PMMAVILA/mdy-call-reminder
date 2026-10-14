# =====================================================
# MDY CALL REMINDER - CAPA DE DATOS DEL MODULO DE DESEMPENO (TNPS / TMG)
# =====================================================
# Mismo estilo que datos_supabase.py (cliente como primer argumento,
# consultas paginadas con _traer_todas), separado en su propio modulo.
# Tablas: supabase/migrations/20261013_kpi_desempeno.sql
from datetime import date, datetime, timedelta
import kpi_calculo as kc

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


# -----------------------------------------------------
# Ranking y medallas de ranking (se publican al cargar el reporte)
# -----------------------------------------------------

def publicar_ranking(cliente, campana, fechas_cargadas, hoy=None):
    """Despues de guardar un reporte: recalcula el ranking acumulado de cada
    mes tocado y las medallas de ranking (Numero 1, Remontada) y los guarda,
    para que cada agente lea solo su fila. Devuelve (ok, mensaje)."""
    import kpi_calculo as kc
    import kpi_rachas as kr
    if cliente is None or not fechas_cargadas:
        return False, "Nada que publicar."
    hoy = hoy or date.today()
    desde = kc.inicio_mes(min(fechas_cargadas))
    # un mes antes, para que una Remontada o Numero 1 del mes anterior que
    # dependa de los dias recargados tambien se recalcule
    desde = kc.inicio_mes(desde - timedelta(days=1))
    try:
        # 90 dias mas de historia: las rachas de cada agente pueden venir de antes
        filas = listar_kpi(cliente, desde - timedelta(days=90), hoy, campana=campana)
        objetivos = kr.Objetivos(listar_objetivos(cliente, campana))
        por_u = kc.por_usuario(filas)
        meses = sorted({kc.inicio_mes(f) for f in fechas_cargadas})
        for mes in meses:
            fs_mes = [f for f in filas if kc.inicio_mes(f["fecha"]) == mes]
            if not fs_mes:
                continue
            corte = max(f["fecha"] for f in fs_mes)
            rk = kc.instantanea_ranking(filas, corte)
            rachas = {r["usuario"]: kr.rachas([f for f in por_u.get(r["usuario"], []) if f["fecha"] <= corte],
                                              r["usuario"], objetivos, corte) for r in rk}
            registros = [{
                "campana": campana, "mes": mes.isoformat(), "usuario": r["usuario"],
                "nombre_agente": r["nombre"], "puesto": r["puesto"], "puesto_tnps": r["puesto_tnps"],
                "puesto_tmg": r["puesto_tmg"], "tnps": r["tnps"], "tmg_seg": r["tmg"],
                "encuestas": r["encuestas"], "llamadas": r["llamadas"], "total_agentes": len(rk),
                "puesto_semana_anterior": r["puesto_semana_anterior"], "corte": corte.isoformat(),
                "racha_tnps": rachas[r["usuario"]]["tnps"]["dias"], "racha_tmg": rachas[r["usuario"]]["tmg"]["dias"],
                "actualizado_en": datetime.now().isoformat()} for r in rk]
            for i in range(0, len(registros), _LOTE):
                cliente.table("kpi_ranking").upsert(registros[i:i + _LOTE]).execute()
            (cliente.table("kpi_ranking").delete().eq("campana", campana).eq("mes", mes.isoformat())
             .not_.in_("usuario", [r["usuario"] for r in rk]).execute())
        # Medallas de ranking: se recalculan en el rango y reemplazan las previas
        logros = kr.medallas_ranking(filas, hoy)
        (cliente.table("kpi_logros").delete().eq("campana", campana)
         .in_("medalla", ["numero_uno", "remontada"]).gte("fecha", desde.isoformat()).execute())
        nuevos = [{"usuario": u, "medalla": m, "fecha": f.isoformat(), "campana": campana}
                  for u, ls in logros.items() for m, f in ls if f >= desde]
        for i in range(0, len(nuevos), _LOTE):
            cliente.table("kpi_logros").upsert(nuevos[i:i + _LOTE]).execute()
    except Exception as e:
        return False, f"Los datos se guardaron, pero no se pudo actualizar el ranking: {e}"
    return True, "Ranking y medallas actualizados."


def ranking_mes(cliente, campana, mes):
    """Ranking guardado del mes (lista ordenada por puesto)."""
    if cliente is None:
        return []
    filas = _traer_todas(lambda: (cliente.table("kpi_ranking").select("*")
                                  .eq("campana", campana).eq("mes", mes.isoformat())), "usuario")
    for f in filas:
        for c in ("tnps", "tmg_seg"):
            f[c] = float(f[c]) if f.get(c) is not None else None
        f["corte"] = _a_fecha(f["corte"])
    filas.sort(key=lambda f: f["puesto"])
    return filas


def meses_con_ranking(cliente, campana):
    """Meses (date, dia 1) que tienen ranking publicado para la campana,
    del mas reciente al mas viejo. Lo usa el selector de mes."""
    if cliente is None or not campana:
        return []
    filas = _traer_todas(lambda: cliente.table("kpi_ranking").select("mes").eq("campana", campana), "mes")
    return sorted({_a_fecha(f["mes"]) for f in filas}, reverse=True)


def ranking_periodo(cliente, campana, desde, hasta, direccion=None):
    """Totales por agente de la campana entre desde y hasta (funcion
    kpi_ranking_periodo de la base: el agente no puede leer kpi_diario de sus
    companeros, pero si este resumen de su campana). Devuelve dicts con
    usuario, nombre_agente, encuestas, promotores, neutros, detractores,
    llamadas, segundos_conversacion, tnps y tmg."""
    if cliente is None or not campana:
        return []
    r = cliente.rpc("kpi_ranking_periodo", {"p_campana": campana, "p_desde": desde.isoformat(),
                                            "p_hasta": hasta.isoformat(), "p_direccion": direccion}).execute()
    out = []
    for f in r.data or []:
        fila = {"usuario": f["usuario"], "nombre_agente": f.get("nombre_agente")}
        for c in ("encuestas", "promotores", "neutros", "detractores", "llamadas"):
            fila[c] = int(f.get(c) or 0)
        fila["segundos_conversacion"] = int(f.get("segundos") or 0)
        fila["tnps"] = kc.tnps(fila["promotores"], fila["detractores"], fila["encuestas"])
        fila["tmg"] = kc.tmg(fila["segundos_conversacion"], fila["llamadas"])
        out.append(fila)
    return out


def campana_diaria(cliente, campana, desde, hasta):
    """Totales de toda la campana por dia y direccion (funcion
    kpi_campana_diaria): filas con la forma de kpi_diario (fecha, direccion,
    encuestas, promotores, neutros, detractores, llamadas,
    segundos_conversacion), para acumular con kpi_calculo como las propias."""
    if cliente is None or not campana:
        return []
    out = []
    for direccion in kc.DIRECCIONES:
        r = cliente.rpc("kpi_campana_diaria", {"p_campana": campana, "p_desde": desde.isoformat(),
                                               "p_hasta": hasta.isoformat(), "p_direccion": direccion}).execute()
        for f in r.data or []:
            fila = {"fecha": _a_fecha(f["fecha"]), "direccion": direccion}
            for c in ("encuestas", "promotores", "neutros", "detractores", "llamadas"):
                fila[c] = int(f.get(c) or 0)
            fila["segundos_conversacion"] = int(f.get("segundos") or 0)
            out.append(fila)
    return sorted(out, key=lambda f: f["fecha"])


def dias_con_datos(cliente, campana, desde, hasta):
    """Fechas con datos cargados de la campana entre desde y hasta (asc)."""
    if cliente is None or not campana:
        return []
    r = cliente.rpc("kpi_dias_con_datos", {"p_campana": campana, "p_desde": desde.isoformat(),
                                           "p_hasta": hasta.isoformat()}).execute()
    out = []
    for f in r.data or []:
        v = f if not isinstance(f, dict) else next(iter(f.values()))
        out.append(_a_fecha(v))
    return sorted(out)


def puesto_agente(cliente, campana, mes, usuario):
    """Fila de ranking del agente (o None). Una sola fila: lo que lee el
    agente al iniciar sesion para el encabezado."""
    if cliente is None or not usuario:
        return None
    try:
        resp = (cliente.table("kpi_ranking").select("*").eq("campana", campana)
                .eq("mes", mes.isoformat()).ilike("usuario", usuario.strip()).limit(1).execute())
    except Exception:
        return None
    return resp.data[0] if resp.data else None


def logros_ranking(cliente, usuario=None, campana=None):
    """[(medalla, fecha)] de un agente, o {usuario: [...]} de una campana."""
    if cliente is None:
        return [] if usuario else {}

    def _query():
        q = cliente.table("kpi_logros").select("*")
        if usuario:
            q = q.ilike("usuario", usuario.strip())
        if campana:
            q = q.eq("campana", campana)
        return q

    filas = _traer_todas(_query, "fecha")
    if usuario:
        return [(f["medalla"], _a_fecha(f["fecha"])) for f in filas]
    out = {}
    for f in filas:
        out.setdefault(f["usuario"], []).append((f["medalla"], _a_fecha(f["fecha"])))
    return out
