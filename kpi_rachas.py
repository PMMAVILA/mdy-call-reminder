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


def hoy_real():
    """Dia calendario de hoy. Los reportes se cargan por cortes durante el
    dia, asi que el dia de hoy siempre esta EN CURSO (incompleto)."""
    return date.today()


def en_curso(fecha):
    """True si la fecha es el dia en curso (o posterior): sus datos son un
    corte parcial. Se muestra, pero no suma ni corta rachas ni da medallas
    hasta que el dia cierra."""
    return fecha >= hoy_real()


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
        # Dias anteriores al primer objetivo cargado: rige ese primer objetivo
        # (si no, un mes cargado despues de fijar objetivos queda sin evaluar).
        if propio:
            return propio[min(propio)]
        if self._semanas_campana:
            return self._campana[self._semanas_campana[0]]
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
                      "valor_tnps": a["tnps"], "valor_tmg": a["tmg"],
                      "encuestas": a["encuestas"], "llamadas": a["llamadas"]}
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
    (True cumplio, False no, None sin datos/descanso), para la tira de la UI.
    El dia en curso no cuenta para la racha de dias (ni la suma ni la corta):
    va aparte en "hoy" como estado provisional."""
    diario = dias_cumplidos([f for f in filas_agente if f["fecha"] <= hoy], usuario, objetivos)
    cerrados = [d for f, d in sorted(diario.items()) if not en_curso(f)]
    de_hoy = diario.get(hoy_real())
    semanas = periodos_cumplidos(filas_agente, usuario, objetivos, hoy, "semana")
    meses = periodos_cumplidos(filas_agente, usuario, objetivos, hoy, "mes")
    out = {}
    for k in ("tnps", "tmg"):
        out[k] = {"dias": _racha_hacia_atras([d[k] for d in cerrados]),
                  "hoy": de_hoy[k] if de_hoy and hoy >= hoy_real() else None,
                  "semanas": _racha_hacia_atras([p[k] for _, p in semanas]),
                  "meses": _racha_hacia_atras([p[k] for _, p in meses])}
    out["ultimos_dias"] = []
    for i in range(6, -1, -1):
        d = hoy - timedelta(days=i)
        e = diario.get(d, {})
        out["ultimos_dias"].append({"fecha": d, "tnps": e.get("tnps"), "tmg": e.get("tmg"),
                                    "en_curso": en_curso(d)})
    return out


# -----------------------------------------------------
# Medallas
# -----------------------------------------------------

def medallas_agente(filas_agente, usuario, objetivos, hoy):
    """Logros individuales: lista de (medalla_id, fecha_logro), en orden.
    Una medalla se puede ganar varias veces (cada semana perfecta, cada mes)."""
    logros = []
    # el dia en curso no da medallas hasta que cierra
    diario = dias_cumplidos([f for f in filas_agente if f["fecha"] <= hoy and not en_curso(f["fecha"])],
                            usuario, objetivos)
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


# -----------------------------------------------------
# Avance hacia cada medalla (vitrina del agente)
# -----------------------------------------------------

COMO_SE_GANA = {
    "tnps_chispa": f"Cumple el TNPS objetivo {DIAS_CHISPA} días seguidos. Los días sin encuestas "
                   "(descanso) no cortan la racha.",
    "tnps_llama": "En una misma semana (lunes a domingo), todos tus días con encuestas sobre el TNPS objetivo.",
    "tnps_corazon_fuego": "Cierra el mes con tu TNPS acumulado igual o sobre el objetivo.",
    "tmg_agil": f"Mantén tu TMG dentro del objetivo {DIAS_CHISPA} días seguidos. Los días de descanso "
                "no cortan la racha.",
    "tmg_relampago": "En una misma semana, todos tus días con llamadas con TMG dentro del objetivo.",
    "tmg_maestro_tiempo": "Cierra el mes con tu TMG acumulado dentro del objetivo.",
    "doble_corona": "Cierra una semana con TNPS y TMG acumulados cumpliendo el objetivo a la vez.",
    "numero_uno": "Cierra el mes en el primer puesto del ranking de tu campaña.",
    "remontada": f"Sube {PUESTOS_REMONTADA} puestos o más en el ranking del mes de una semana a la otra.",
    "leyenda_mdy": f"Cierra {MESES_LEYENDA} meses seguidos cumpliendo TNPS y TMG a la vez.",
}


def _fmt_tnps(v):
    return "--" if v is None else f"{v:.0f}"


def progreso_medallas(filas_agente, usuario, objetivos, hoy, mio=None):
    """{medalla_id: {"como": texto, "avance": 0..1 o None, "texto": donde va hoy}}.
    hoy: ultimo dia con datos. mio: fila del ranking del mes (puesto,
    total_agentes, puesto_semana_anterior) o None."""
    out = {}
    obj_t, obj_m = objetivos.para(usuario, hoy)
    ra = rachas(filas_agente, usuario, objetivos, hoy)
    for k, mid, nombre_k in (("tnps", "tnps_chispa", "TNPS"), ("tmg", "tmg_agil", "TMG")):
        n = ra[k]["dias"]
        if n >= DIAS_CHISPA:
            texto = (f"Racha actual: {n} días seguidos. Ya la ganaste con esta racha; si se corta, "
                     f"vuelves a ganarla con {DIAS_CHISPA} días seguidos.")
        else:
            restan = DIAS_CHISPA - n
            texto = (f"Llevas {n} de {DIAS_CHISPA} días seguidos con {nombre_k} cumplido: te falta"
                     f"{'n' if restan > 1 else ''} {restan}.")
        if ra[k].get("hoy") is True:
            texto += " Hoy (en curso) vas cumpliendo: si cierras el día así, suma uno más."
        elif ra[k].get("hoy") is False:
            texto += " Hoy (en curso) vas por debajo: todavía puedes recuperarlo antes de que cierre el día."
        out[mid] = {"avance": min(1.0, n / DIAS_CHISPA), "texto": texto}

    # Semana en curso
    lunes = kc.inicio_semana(hoy)
    fs_sem = kc.filtrar_periodo(filas_agente, lunes, hoy)
    a_sem = kc.acumular(fs_sem)
    diario = dias_cumplidos(fs_sem, usuario, objetivos)
    for k, mid, nombre_k in (("tnps", "tnps_llama", "TNPS"), ("tmg", "tmg_relampago", "TMG")):
        dias = [d[k] for d in diario.values() if d[k] is not None]
        ok = sum(1 for d in dias if d)
        if not dias:
            texto, av = "Esta semana todavía no tienes días con datos.", 0.0
        elif ok == len(dias):
            texto, av = f"Vas perfecto: {ok} de {ok} días de esta semana cumplidos. ¡Sigue así hasta el domingo!", 1.0
        else:
            texto, av = (f"Esta semana {len(dias) - ok} día{'s' if len(dias) - ok > 1 else ''} no cumpli"
                         f"{'eron' if len(dias) - ok > 1 else 'ó'}: va para la próxima semana."), ok / len(dias)
        out[mid] = {"avance": av, "texto": texto}
    ok_t = kc.cumple_tnps(a_sem["tnps"], obj_t)
    ok_m = kc.cumple_tmg(a_sem["tmg"], obj_m)
    out["doble_corona"] = {
        "avance": (bool(ok_t) + bool(ok_m)) / 2,
        "texto": (f"Esta semana: TNPS {_fmt_tnps(a_sem['tnps'])} (objetivo {_fmt_tnps(obj_t)}) "
                  f"{'✓' if ok_t else '✗'} · TMG {kc.formato_hms(a_sem['tmg'])} "
                  f"(objetivo {kc.formato_hms(obj_m)}) {'✓' if ok_m else '✗'}")}

    # Mes en curso
    a_mes = kc.acumular(kc.filtrar_periodo(filas_agente, kc.inicio_mes(hoy), hoy))
    ok_t = kc.cumple_tnps(a_mes["tnps"], obj_t)
    ok_m = kc.cumple_tmg(a_mes["tmg"], obj_m)
    if a_mes["tnps"] is None or obj_t is None:
        av_t = 0.0
    else:
        av_t = 1.0 if ok_t else max(0.0, min(1.0, (a_mes["tnps"] + 100) / (obj_t + 100)))
    out["tnps_corazon_fuego"] = {
        "avance": av_t,
        "texto": (f"Tu TNPS del mes va en {_fmt_tnps(a_mes['tnps'])} (objetivo {_fmt_tnps(obj_t)}): "
                  + ("si cierras así, la ganas." if ok_t else
                     f"te faltan {(obj_t or 0) - (a_mes['tnps'] or 0):.0f} puntos." if a_mes["tnps"] is not None
                     else "todavía no tienes encuestas este mes."))}
    if a_mes["tmg"] is None or obj_m is None:
        av_m = 0.0
    else:
        av_m = 1.0 if ok_m else max(0.0, min(1.0, obj_m / a_mes["tmg"]))
    out["tmg_maestro_tiempo"] = {
        "avance": av_m,
        "texto": (f"Tu TMG del mes va en {kc.formato_hms(a_mes['tmg'])} (objetivo {kc.formato_hms(obj_m)}): "
                  + ("si cierras así, la ganas." if ok_m else
                     f"te sobran {int(a_mes['tmg'] - obj_m)} s por llamada." if a_mes["tmg"] is not None
                     and obj_m is not None else "todavía no tienes llamadas este mes."))}
    meses = periodos_cumplidos(filas_agente, usuario, objetivos, hoy, "mes")
    seguidos = _racha_hacia_atras([(p["tnps"] and p["tmg"]) if p["tnps"] is not None else None for _, p in meses])
    actual = seguidos % MESES_LEYENDA
    out["leyenda_mdy"] = {
        "avance": actual / MESES_LEYENDA,
        "texto": (f"Llevas {actual} de {MESES_LEYENDA} meses seguidos cumpliendo ambos. Este mes: "
                  f"TNPS {'✓' if ok_t else '✗'} · TMG {'✓' if ok_m else '✗'}.")}

    # Ranking
    if mio and mio.get("puesto"):
        p, total = mio["puesto"], mio.get("total_agentes") or 0
        out["numero_uno"] = {"avance": 1.0 if p == 1 else max(0.0, 1 - (p - 1) / max(total - 1, 1)),
                             "texto": ("Vas 1.º: mantén el primer puesto hasta el cierre del mes." if p == 1
                                       else f"Vas {p}.º de {total}: te faltan {p - 1} puesto"
                                            f"{'s' if p > 2 else ''} para el primero.")}
        previo = mio.get("puesto_semana_anterior")
        subio = (previo - p) if previo else 0
        out["remontada"] = {"avance": max(0.0, min(1.0, subio / PUESTOS_REMONTADA)),
                            "texto": (f"Desde el cierre de la semana pasada subiste {subio} puesto"
                                      f"{'s' if subio != 1 else ''} (necesitas {PUESTOS_REMONTADA})."
                                      if previo else f"Vas {p}.º. Sube {PUESTOS_REMONTADA} puestos en una "
                                                     "semana para ganarla.")}
    else:
        for mid in ("numero_uno", "remontada"):
            out[mid] = {"avance": None, "texto": "Aparece cuando tu supervisor cargue el reporte del mes."}
    for mid, d in out.items():
        d["como"] = COMO_SE_GANA[mid]
    return out
