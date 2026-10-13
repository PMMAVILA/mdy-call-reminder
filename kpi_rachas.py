# =====================================================
# MDY CALL REMINDER - RACHAS Y MEDALLAS (TNPS y TMG)
# =====================================================
# Todo es DERIVADO de kpi_diario + kpi_objetivos (no se persiste nada),
# igual que en mdy-taskhub: con equipos chicos el costo es despreciable y
# no hay inconsistencias si el supervisor recarga un dia o corrige un
# objetivo. Solo formulas: sin pantallas ni base de datos.
#
# Reglas:
#  - Dia cumplido TNPS: TNPS del dia >= objetivo de esa semana. TMG: TMG del
#    dia <= objetivo. Un dia SIN DATOS de ese indicador (descanso, o sin
#    encuestas) no suma ni corta la racha.
#  - Racha de dias: dias con datos consecutivos cumpliendo, contando hacia
#    atras desde el ultimo dia con datos.
#  - Racha de semanas / meses: semanas (lunes a domingo) o meses YA
#    CERRADOS cuyo acumulado cumple el objetivo, consecutivos hacia atras.
#    La semana o mes en curso todavia no cuenta.
#  - Objetivos: los fija el supervisor por campana y semana (opcionalmente
#    uno distinto por agente). Una semana sin objetivo cargado hereda el de
#    la semana anterior mas cercana.
from datetime import date, timedelta

import kpi_calculo as kc

# Umbrales de medallas (ajustables)
DIAS_CHISPA = 3          # Chispa / Agil: N dias seguidos
MESES_LEYENDA = 3        # Leyenda MDY: N meses seguidos cumpliendo ambos
PUESTOS_REMONTADA = 5    # Remontada: subir N puestos de una semana a otra

# id, nombre, descripcion, indicador ("tnps", "tmg", "ambos", "ranking")
MEDALLAS = [
    ("tnps_chispa", "Chispa", f"{DIAS_CHISPA} días seguidos cumpliendo el TNPS objetivo", "tnps"),
    ("tnps_llama", "Llama Imparable", "Semana perfecta: todos los días sobre el TNPS objetivo", "tnps"),
    ("tnps_corazon_fuego", "Corazón de Fuego", "Cerrar el mes con el TNPS acumulado sobre el objetivo", "tnps"),
    ("tmg_agil", "Ágil", f"{DIAS_CHISPA} días seguidos con TMG dentro del objetivo", "tmg"),
    ("tmg_relampago", "Relámpago", "Semana perfecta de TMG dentro del objetivo", "tmg"),
    ("tmg_maestro_tiempo", "Maestro del Tiempo", "Cerrar el mes con el TMG acumulado dentro del objetivo", "tmg"),
    ("doble_corona", "Doble Corona", "Semana cumpliendo TNPS y TMG a la vez", "ambos"),
    ("numero_uno", "Número 1", "Primer puesto del ranking del mes", "ranking"),
    ("remontada", "Remontada", f"Subir {PUESTOS_REMONTADA} puestos o más en el ranking de una semana a otra", "ranking"),
    ("leyenda_mdy", "Leyenda MDY", f"{MESES_LEYENDA} meses seguidos cumpliendo TNPS y TMG", "ambos"),
]
MEDALLAS_POR_ID = {m[0]: m for m in MEDALLAS}


class Objetivos:
    """Objetivos semanales. filas: dicts de kpi_objetivos con semana_inicio
    (date), usuario ('' = toda la campana), tnps_objetivo, tmg_objetivo_seg."""

    def __init__(self, filas):
        self._campana = {}
        self._agente = {}
        for f in filas or []:
            destino = self._agente.setdefault(f["usuario"], {}) if f.get("usuario") else self._campana
            destino[f["semana_inicio"]] = (f.get("tnps_objetivo"), f.get("tmg_objetivo_seg"))
        self._semanas_campana = sorted(self._campana)

    def para(self, usuario, fecha):
        """(tnps_objetivo, tmg_objetivo_seg) vigentes para ese agente y dia."""
        lunes = kc.inicio_semana(fecha)
        propio = self._agente.get(usuario, {})
        candidatos = [s for s in propio if s <= lunes]
        if candidatos:
            return propio[max(candidatos)]
        anteriores = [s for s in self._semanas_campana if s <= lunes]
        if anteriores:
            return self._campana[anteriores[-1]]
        return (None, None)


# -----------------------------------------------------
# Cumplimiento por dia, semana y mes
# -----------------------------------------------------

def dias_cumplidos(filas_agente, usuario, objetivos):
    """{fecha: {"tnps": True/False/None, "tmg": ..., "valor_tnps", "valor_tmg"}}"""
    out = {}
    for fecha, fs in sorted(kc.por_dia(filas_agente).items()):
        a = kc.acumular(fs)
        obj_t, obj_m = objetivos.para(usuario, fecha)
        out[fecha] = {"tnps": kc.cumple_tnps(a["tnps"], obj_t), "tmg": kc.cumple_tmg(a["tmg"], obj_m),
                      "valor_tnps": a["tnps"], "valor_tmg": a["tmg"]}
    return out


def _periodos_cerrados(fechas, hoy, tipo):
    """Inicios de semana/mes con datos, ya cerrados antes de hoy, ascendente."""
    if tipo == "semana":
        actual = kc.inicio_semana(hoy)
        return sorted({kc.inicio_semana(f) for f in fechas if kc.inicio_semana(f) < actual})
    actual = kc.inicio_mes(hoy)
    return sorted({kc.inicio_mes(f) for f in fechas if kc.inicio_mes(f) < actual})


def _fin_periodo(inicio, tipo):
    if tipo == "semana":
        return inicio + timedelta(days=6)
    siguiente = date(inicio.year + 1, 1, 1) if inicio.month == 12 else date(inicio.year, inicio.month + 1, 1)
    return siguiente - timedelta(days=1)


def periodos_cumplidos(filas_agente, usuario, objetivos, hoy, tipo):
    """[(inicio, {"tnps": bool/None, "tmg": bool/None, "perfecto_tnps", "perfecto_tmg"})]
    para semanas o meses cerrados. El objetivo de un mes es el vigente en
    su ultimo dia. "perfecto": todos los dias con datos cumplieron."""
    fechas = {f["fecha"] for f in filas_agente}
    diario = dias_cumplidos(filas_agente, usuario, objetivos)
    out = []
    for ini in _periodos_cerrados(fechas, hoy, tipo):
        fin = _fin_periodo(ini, tipo)
        fs = kc.filtrar_periodo(filas_agente, ini, fin)
        a = kc.acumular(fs)
        obj_t, obj_m = objetivos.para(usuario, fin)
        dias = [d for f, d in diario.items() if ini <= f <= fin]
        dias_t = [d["tnps"] for d in dias if d["tnps"] is not None]
        dias_m = [d["tmg"] for d in dias if d["tmg"] is not None]
        out.append((ini, {"tnps": kc.cumple_tnps(a["tnps"], obj_t), "tmg": kc.cumple_tmg(a["tmg"], obj_m),
                          "perfecto_tnps": bool(dias_t) and all(dias_t),
                          "perfecto_tmg": bool(dias_m) and all(dias_m)}))
    return out


def _racha_hacia_atras(valores):
    """valores: lista ascendente de True/False/None. Cuenta Trues seguidos
    desde el final saltando None; se corta en el primer False."""
    n = 0
    for v in reversed(valores):
        if v is None:
            continue
        if not v:
            break
        n += 1
    return n


def rachas(filas_agente, usuario, objetivos, hoy):
    """{"tnps": {"dias", "semanas", "meses"}, "tmg": {...}, "ultimos_dias": [...]}.
    ultimos_dias: los ultimos 7 dias calendario con su estado por indicador
    (True cumplio, False no, None sin datos/descanso), para la tira de la UI."""
    diario = dias_cumplidos([f for f in filas_agente if f["fecha"] <= hoy], usuario, objetivos)
    semanas = periodos_cumplidos(filas_agente, usuario, objetivos, hoy, "semana")
    meses = periodos_cumplidos(filas_agente, usuario, objetivos, hoy, "mes")
    out = {}
    for k in ("tnps", "tmg"):
        out[k] = {"dias": _racha_hacia_atras([d[k] for _, d in sorted(diario.items())]),
                  "semanas": _racha_hacia_atras([p[k] for _, p in semanas]),
                  "meses": _racha_hacia_atras([p[k] for _, p in meses])}
    out["ultimos_dias"] = []
    for i in range(6, -1, -1):
        d = hoy - timedelta(days=i)
        e = diario.get(d, {})
        out["ultimos_dias"].append({"fecha": d, "tnps": e.get("tnps"), "tmg": e.get("tmg")})
    return out


# -----------------------------------------------------
# Medallas
# -----------------------------------------------------

def medallas_agente(filas_agente, usuario, objetivos, hoy):
    """Logros individuales: lista de (medalla_id, fecha_logro), en orden.
    Una medalla se puede ganar varias veces (cada semana perfecta, cada mes)."""
    logros = []
    diario = dias_cumplidos([f for f in filas_agente if f["fecha"] <= hoy], usuario, objetivos)
    # Chispa / Agil: cada vez que una racha de dias llega a DIAS_CHISPA
    for k, mid in (("tnps", "tnps_chispa"), ("tmg", "tmg_agil")):
        n = 0
        for fecha, d in sorted(diario.items()):
            if d[k] is None:
                continue
            n = n + 1 if d[k] else 0
            if n == DIAS_CHISPA:
                logros.append((mid, fecha))
    for ini, p in periodos_cumplidos(filas_agente, usuario, objetivos, hoy, "semana"):
        fin = _fin_periodo(ini, "semana")
        if p["perfecto_tnps"]:
            logros.append(("tnps_llama", fin))
        if p["perfecto_tmg"]:
            logros.append(("tmg_relampago", fin))
        if p["tnps"] and p["tmg"]:
            logros.append(("doble_corona", fin))
    seguidos = 0
    for ini, p in periodos_cumplidos(filas_agente, usuario, objetivos, hoy, "mes"):
        fin = _fin_periodo(ini, "mes")
        if p["tnps"]:
            logros.append(("tnps_corazon_fuego", fin))
        if p["tmg"]:
            logros.append(("tmg_maestro_tiempo", fin))
        seguidos = seguidos + 1 if (p["tnps"] and p["tmg"]) else 0
        if seguidos and seguidos % MESES_LEYENDA == 0:
            logros.append(("leyenda_mdy", fin))
    logros.sort(key=lambda x: x[1])
    return logros


def medallas_ranking(filas_campana, hoy):
    """Logros de ranking de toda la campana: {usuario: [(medalla_id, fecha)]}.
    Numero 1: primer puesto de un mes cerrado. Remontada: subir
    PUESTOS_REMONTADA puestos o mas en el ranking ACUMULADO DEL MES entre el
    cierre de una semana y el de la siguiente (dentro del mismo mes). Se usa
    el acumulado y no el ranking de cada semana suelta porque este ultimo
    salta demasiado con pocos datos: con septiembre 2026 la mitad del equipo
    "remontaba" cada semana y la medalla perdia valor."""
    out = {}
    fechas = {f["fecha"] for f in filas_campana}
    for ini in _periodos_cerrados(fechas, hoy, "mes"):
        fin = _fin_periodo(ini, "mes")
        rk = kc.ranking(kc.filtrar_periodo(filas_campana, ini, fin))
        if rk:
            out.setdefault(rk[0]["usuario"], []).append(("numero_uno", fin))
    previo = None
    for ini in _periodos_cerrados(fechas, hoy, "semana"):
        # Una semana que cruza de mes se evalua al ultimo dia de SU mes (si
        # no, el corte caeria en el mes nuevo, con el acumulado vacio).
        mes_ini = kc.inicio_mes(ini)
        fin = min(_fin_periodo(ini, "semana"), _fin_periodo(mes_ini, "mes"), hoy - timedelta(days=1))
        if previo and previo[0] != mes_ini:
            previo = None   # cambio de mes: el acumulado arranca de cero
        puestos = {r["usuario"]: r["puesto"] for r in kc.ranking(kc.filtrar_periodo(filas_campana, mes_ini, fin))}
        if previo:
            for u, p in puestos.items():
                if u in previo[1] and previo[1][u] - p >= PUESTOS_REMONTADA:
                    out.setdefault(u, []).append(("remontada", fin))
        previo = (mes_ini, puestos)
    return out


def vitrina(logros):
    """{medalla_id: {"veces": n, "ultima": fecha}} para pintar la vitrina."""
    out = {}
    for mid, fecha in logros:
        v = out.setdefault(mid, {"veces": 0, "ultima": None})
        v["veces"] += 1
        v["ultima"] = fecha if v["ultima"] is None or fecha > v["ultima"] else v["ultima"]
    return out
