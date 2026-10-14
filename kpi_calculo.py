# =====================================================
# MDY CALL REMINDER - CALCULO DE KPIs (TNPS y TMG)
# =====================================================
# Solo formulas: no toca pantallas ni base de datos, asi se puede probar
# aislado (tests/test_kpi.py) y lo usan igual el importador, el dashboard
# del agente y el del supervisor.
#
# Reglas de negocio (confirmadas con la operacion, campana CLARO PREMIUM):
#  - TNPS: nota de "RESPUESTA PREGUNTA 1" (0 a 10) convertida a
#    -100 (0-6, detractor), 0 (7-8, neutro) o 100 (9-10, promotor); el
#    TNPS es el PROMEDIO de esas conversiones, es decir
#    (promotores - detractores) / encuestas * 100.
#  - TMG: "TIEMPO CONVERSACION" en segundos, promedio sobre las llamadas
#    con agente y conversacion > 0, entrantes y salientes juntas (el TMG
#    oficial es el total). Se muestra como hh:mm:ss. Menos es mejor.
#  - Los acumulados (semana, mes) se recalculan sumando encuestas y
#    segundos de todos los dias - NUNCA promediando el TNPS/TMG de cada
#    dia, que daria el mismo peso a un dia de 2 encuestas que a uno de 40.
#  - Ranking: todos los agentes entran, sin minimo de encuestas.
from datetime import date, timedelta

DIRECCIONES = ("Entrante", "Saliente")


def nota_a_tnps(nota):
    """0-6 -> -100, 7-8 -> 0, 9-10 -> 100. None si la nota no es valida."""
    try:
        n = int(float(str(nota).strip()))
    except (TypeError, ValueError):
        return None
    if n < 0 or n > 10:
        return None
    if n <= 6:
        return -100
    if n <= 8:
        return 0
    return 100


def tnps(promotores, detractores, encuestas):
    """TNPS de un conjunto de encuestas, o None si no hay encuestas."""
    if not encuestas:
        return None
    return (promotores - detractores) / encuestas * 100.0


def tmg(segundos, llamadas):
    """TMG en segundos, o None si no hay llamadas."""
    if not llamadas:
        return None
    return segundos / llamadas


def formato_hms(segundos):
    """Segundos -> 'hh:mm:ss'. None -> '--:--:--'."""
    if segundos is None:
        return "--:--:--"
    s = int(round(segundos))
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def formato_tnps(valor):
    return "--" if valor is None else f"{valor:.1f}"


# -----------------------------------------------------
# Acumulados
# -----------------------------------------------------
# Una "fila diaria" es un dict con las claves de la tabla kpi_diario:
# fecha (date), usuario, direccion, encuestas, promotores, neutros,
# detractores, llamadas, segundos_conversacion.

CAMPOS_SUMA = ("encuestas", "promotores", "neutros", "detractores", "llamadas", "segundos_conversacion")


def acumular(filas, direccion=None):
    """Suma las filas (opcionalmente solo una direccion) y calcula los KPIs."""
    tot = {c: 0 for c in CAMPOS_SUMA}
    for f in filas:
        if direccion and f.get("direccion") != direccion:
            continue
        for c in CAMPOS_SUMA:
            tot[c] += int(f.get(c) or 0)
    tot["tnps"] = tnps(tot["promotores"], tot["detractores"], tot["encuestas"])
    tot["tmg"] = tmg(tot["segundos_conversacion"], tot["llamadas"])
    return tot


def inicio_semana(d):
    """Lunes de la semana de d."""
    return d - timedelta(days=d.weekday())


def inicio_mes(d):
    return date(d.year, d.month, 1)


def filtrar_periodo(filas, desde, hasta):
    """Filas con desde <= fecha <= hasta."""
    return [f for f in filas if desde <= f["fecha"] <= hasta]


def por_usuario(filas):
    out = {}
    for f in filas:
        out.setdefault(f["usuario"], []).append(f)
    return out


def por_dia(filas):
    out = {}
    for f in filas:
        out.setdefault(f["fecha"], []).append(f)
    return out


# -----------------------------------------------------
# Objetivos y cumplimiento
# -----------------------------------------------------

def cumple_tnps(valor, objetivo):
    """True/False, o None si no hay dato u objetivo (dia sin encuestas)."""
    if valor is None or objetivo is None:
        return None
    return valor >= objetivo


def cumple_tmg(valor, objetivo_seg):
    """Menos es mejor. None si no hay dato u objetivo."""
    if valor is None or objetivo_seg is None:
        return None
    return valor <= objetivo_seg


# -----------------------------------------------------
# Proyeccion de cierre de semana
# -----------------------------------------------------

def proyeccion_semana(filas_semana, filas_mes, hoy, dias_laborables=7):
    """Proyecta el TNPS y TMG con los que cerraria la semana.

    Supuesto: en los dias que faltan de la semana el agente repite su
    RITMO PROMEDIO DIARIO del mes (encuestas, promotores, detractores,
    llamadas y segundos por dia con datos). Devuelve dict con tnps, tmg y
    dias_restantes. Si no hay historia en el mes, la proyeccion es el
    acumulado actual de la semana.
    """
    sem = acumular(filas_semana)
    lunes = inicio_semana(hoy)
    dias_transcurridos = (hoy - lunes).days + 1
    restantes = max(0, dias_laborables - dias_transcurridos)
    dias_con_datos = len({f["fecha"] for f in filas_mes})
    if not restantes or not dias_con_datos:
        return {"tnps": sem["tnps"], "tmg": sem["tmg"], "dias_restantes": restantes}
    mes = acumular(filas_mes)
    factor = restantes / dias_con_datos
    enc = sem["encuestas"] + mes["encuestas"] * factor
    pro = sem["promotores"] + mes["promotores"] * factor
    det = sem["detractores"] + mes["detractores"] * factor
    lla = sem["llamadas"] + mes["llamadas"] * factor
    seg = sem["segundos_conversacion"] + mes["segundos_conversacion"] * factor
    return {"tnps": tnps(pro, det, enc), "tmg": tmg(seg, lla), "dias_restantes": restantes}


def tmg_necesario(filas_semana, objetivo_seg, llamadas_restantes):
    """TMG promedio que necesita en las llamadas que faltan para cerrar la
    semana en el objetivo. None si ya no hay llamadas por delante o si es
    imposible (resultado <= 0)."""
    if not llamadas_restantes or objetivo_seg is None:
        return None
    sem = acumular(filas_semana)
    total_permitido = objetivo_seg * (sem["llamadas"] + llamadas_restantes)
    necesario = (total_permitido - sem["segundos_conversacion"]) / llamadas_restantes
    return necesario if necesario > 0 else None


# -----------------------------------------------------
# Ranking
# -----------------------------------------------------

def umbral_volumen(valores):
    """Volumen minimo para competir primero en un ranking: la mediana del
    equipo en el periodo (encuestas para TNPS, llamadas para TMG)."""
    v = sorted(x or 0 for x in valores)
    if not v:
        return 0
    m = len(v) // 2
    return v[m] if len(v) % 2 else (v[m - 1] + v[m]) / 2


def ranking(filas_periodo, nombres=None):
    """Ranking de todos los agentes del periodo (todos aparecen).

    TNPS: primero compiten quienes tienen al menos la mediana de encuestas
    del equipo (volumen representativo); entre ellos, mayor TNPS y, a
    igualdad, mas encuestas. Despues, con el mismo criterio, los de menos
    encuestas; al final, sin encuestas.
    TMG: igual con la mediana de llamadas recibidas: menor TMG y, a
    igualdad, mas llamadas.
    Puesto general = promedio del puesto en TNPS y en TMG.
    Devuelve una lista de dicts ordenada: usuario, nombre, tnps, tmg,
    encuestas, llamadas, puesto_tnps, puesto_tmg, puesto.
    """
    nombres = nombres or {}
    filas = []
    for usuario, fs in por_usuario(filas_periodo).items():
        a = acumular(fs)
        nombre = nombres.get(usuario) or next((f.get("nombre_agente") for f in fs if f.get("nombre_agente")), usuario)
        filas.append({"usuario": usuario, "nombre": nombre, "tnps": a["tnps"], "tmg": a["tmg"],
                      "encuestas": a["encuestas"], "llamadas": a["llamadas"]})

    return asignar_puestos(filas)


def asignar_puestos(filas):
    """Pone puesto_tnps, puesto_tmg y puesto (general) a filas con tnps, tmg,
    encuestas y llamadas, con la regla de volumen primero (ver ranking()).
    Sirve tambien para reordenar un ranking ya publicado con la regla
    vigente. Devuelve la lista ordenada por puesto general."""
    for f in filas:
        f["encuestas"] = f.get("encuestas") or 0
        f["llamadas"] = f.get("llamadas") or 0

    def _puestos(clave, mejor_mayor, volumen):
        minimo = umbral_volumen([f[volumen] for f in filas])
        con = [f for f in filas if f.get(clave) is not None]
        sin = [f for f in filas if f.get(clave) is None]
        orden = lambda f: ((-f[clave]) if mejor_mayor else f[clave], -f[volumen])  # noqa: E731
        altos = sorted([f for f in con if f[volumen] >= minimo], key=orden)
        bajos = sorted([f for f in con if f[volumen] < minimo], key=orden)
        for i, f in enumerate(altos):
            f["puesto_" + clave], f["volumen_ok_" + clave] = i + 1, True
        for i, f in enumerate(bajos + sin, start=len(altos)):
            f["puesto_" + clave], f["volumen_ok_" + clave] = i + 1, False

    _puestos("tnps", True, "encuestas")
    _puestos("tmg", False, "llamadas")
    filas.sort(key=lambda f: ((f["puesto_tnps"] + f["puesto_tmg"]) / 2, f["puesto_tnps"], -f["encuestas"]))
    for i, f in enumerate(filas):
        f["puesto"] = i + 1
    return filas


def instantanea_ranking(filas_campana, corte):
    """Ranking acumulado del mes de 'corte' hasta ese dia, con el puesto que
    tenia cada agente al cierre de la semana anterior (si cae en el mismo
    mes). Lista de dicts de ranking() + puesto_semana_anterior."""
    mes = inicio_mes(corte)
    actual = ranking(filtrar_periodo(filas_campana, mes, corte))
    corte_previo = inicio_semana(corte) - timedelta(days=1)
    previos = {}
    if corte_previo >= mes:
        previos = {r["usuario"]: r["puesto"] for r in ranking(filtrar_periodo(filas_campana, mes, corte_previo))}
    for r in actual:
        r["puesto_semana_anterior"] = previos.get(r["usuario"])
    return actual


def resumen_campana_desde_ranking(rk):
    """TNPS y TMG de toda la campana a partir del ranking publicado (lo que
    puede leer un agente). Es el mismo acumulado que ve el supervisor: TNPS
    ponderado por encuestas y TMG por llamadas. rk: filas de kpi_ranking."""
    enc = sum(r.get("encuestas") or 0 for r in rk if r.get("tnps") is not None)
    llam = sum(r.get("llamadas") or 0 for r in rk if r.get("tmg_seg") is not None)
    tnps = (sum(r["tnps"] * (r.get("encuestas") or 0) for r in rk if r.get("tnps") is not None) / enc) if enc else None
    tmg = (sum(r["tmg_seg"] * (r.get("llamadas") or 0) for r in rk if r.get("tmg_seg") is not None) / llam) \
        if llam else None
    return {"tnps": tnps, "tmg": tmg, "encuestas": enc, "llamadas": llam, "agentes": len(rk),
            "corte": max((r.get("corte") for r in rk if r.get("corte")), default=None)}

