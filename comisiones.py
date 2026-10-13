# =====================================================
# MDY CALL REMINDER - MOTOR DE COMISIONES
# =====================================================
# Port a Python del motor de la "Calculadora de Comisiones" (app web local
# index.html, agosto 2026), ahora unificado en el app y con las ventas en
# Supabase. Solo calculo: sin pantallas ni base de datos.
#
# Cada tipo de transaccion define como se calcula la comision de UNA venta:
#   flatPercent              monto * tarifa
#   flatAmount               tarifa fija por venta
#   tierByAmount             tramo segun el monto de la venta (S/ fijo o %)
#   tierByQty                tramo segun la cantidad (ej. N.o de plays)
#   tierByMonthlyCount       tramo segun cuantas ventas de ese tipo van en el mes
#   tierByMonthlyCumplimiento  % segun el cumplimiento mensual del tipo
# Las amonestaciones del mes son un DESCUENTO sobre la comision (nunca un
# premio): por defecto 0 amonestaciones = sin descuento y 1 o mas = se
# descuenta el 100 %. Internamente se guarda como factor de pago
# (1 - descuento) en los tipos marcados con aplica_amonestacion.
#
# Todo calculo es REFERENCIAL: la comision se paga solo si la transaccion
# concluye, el equipo es recogido o el contrato queda firmado.
import calendar
from datetime import date, timedelta

TRAMOS_AMONESTACION_DEFECTO = [{"count": 0, "factor": 1}, {"count": 1, "factor": 0}]


def buscar_tramo(tramos, valor):
    """Ultimo tramo cuyo 'min' es <= valor (igual que findTier del JS)."""
    ordenados = sorted(tramos or [], key=lambda t: t.get("min", 0))
    elegido = ordenados[0] if ordenados else {"value": 0}
    for t in ordenados:
        if valor >= t.get("min", 0):
            elegido = t
    return elegido


def factor_amonestacion(amonestaciones, tramos=None):
    """Fraccion de la comision que se PAGA (1 = sin descuento, 0 = se
    descuenta todo). El descuento es 1 - factor."""
    f = 1
    for t in sorted(tramos or TRAMOS_AMONESTACION_DEFECTO, key=lambda t: t["count"]):
        if (amonestaciones or 0) >= t["count"]:
            f = t["factor"]
    return f


def _mes(fecha):
    return (fecha.year, fecha.month)


def comision_venta(tipo, venta, ventas_mes=None, amonestaciones=0, tramos_amonestacion=None):
    """Comision de una venta. tipo: dict de comisiones_tipos. venta: dict con
    monto_plan, cantidad y fecha. ventas_mes: todas las ventas del agente en
    el mes (solo para los modos mensuales)."""
    monto = float(venta.get("monto_plan") or 0)
    cant = int(venta.get("cantidad") or 1)
    factor = factor_amonestacion(amonestaciones, tramos_amonestacion)
    con_amon = factor if tipo.get("aplica_amonestacion") else 1
    modo = tipo.get("calc_mode")
    tarifa = float(tipo.get("tarifa") or 0)
    if modo == "flatPercent":
        return monto * tarifa
    if modo == "flatAmount":
        return tarifa * con_amon
    if modo in ("tierByAmount", "tierByQty"):
        t = buscar_tramo(tipo.get("tramos"), monto if modo == "tierByAmount" else cant)
        val = monto * t["value"] if tipo.get("unidad") == "percent" else t["value"]
        return val * con_amon
    mismas = [v for v in (ventas_mes or []) if v.get("tipo_id") == tipo.get("tipo_id")]
    if modo == "tierByMonthlyCount":
        t = buscar_tramo(tipo.get("tramos"), len(mismas) or 1)
        val = monto * t["value"] if tipo.get("unidad") == "percent" else t["value"]
        return val * factor
    if modo == "tierByMonthlyCumplimiento":
        meta = float(tipo.get("meta_mensual") or 0) or 1
        cumplimiento = sum(float(v.get("monto_plan") or 0) for v in mismas) / meta
        return monto * buscar_tramo(tipo.get("tramos"), cumplimiento)["value"] * factor
    return 0.0


def comisiones_del_mes(tipos, ventas, amonestaciones=0, tramos_amonestacion=None):
    """[(venta, comision)] de las ventas de UN agente en UN mes."""
    por_id = {t["tipo_id"]: t for t in tipos}
    out = []
    for v in ventas:
        t = por_id.get(v["tipo_id"])
        c = comision_venta(t, v, ventas, amonestaciones, tramos_amonestacion) if t else 0.0
        out.append((v, c))
    return out


def desglose_por_tipo(tipos, con_comision):
    """{tipo_id: {"nombre", "total", "ventas"}} ordenable por total."""
    nombres = {t["tipo_id"]: t["nombre"] for t in tipos}
    out = {}
    for v, c in con_comision:
        d = out.setdefault(v["tipo_id"], {"nombre": nombres.get(v["tipo_id"], v["tipo_id"]), "total": 0.0, "ventas": 0})
        d["total"] += c
        d["ventas"] += 1
    return out


# -----------------------------------------------------
# Dias habiles, ritmo y proyeccion de cierre de mes
# -----------------------------------------------------

def dias_habiles(anio, mes, hasta_dia=None, excluir_domingos=True):
    ultimo = calendar.monthrange(anio, mes)[1]
    hasta = min(hasta_dia or ultimo, ultimo)
    return sum(1 for d in range(1, hasta + 1)
               if not (excluir_domingos and date(anio, mes, d).weekday() == 6))


def avance_mes(total, meta, hoy, excluir_domingos=True):
    """Igual que el dashboard de la calculadora: ritmo = acumulado / dias
    habiles transcurridos; proyeccion = ritmo * dias habiles del mes."""
    tot_dh = dias_habiles(hoy.year, hoy.month, None, excluir_domingos)
    trans = dias_habiles(hoy.year, hoy.month, hoy.day, excluir_domingos)
    ritmo = total / trans if trans else 0.0
    proyeccion = ritmo * tot_dh
    faltante = max(0.0, (meta or 0) - total)
    restantes = max(0, tot_dh - trans)
    return {"dias_habiles": tot_dh, "dias_transcurridos": trans, "dias_restantes": restantes,
            "ritmo_diario": ritmo, "proyeccion": proyeccion,
            "avance": (total / meta) if meta else None,
            "avance_proyectado": (proyeccion / meta) if meta else None,
            "meta_diaria": (meta / tot_dh) if (meta and tot_dh) else 0.0,
            "faltante": faltante, "necesario_diario": (faltante / restantes) if restantes else faltante}


def formato_soles(v):
    return f"S/ {v:,.2f}"


# -----------------------------------------------------
# Tablas base (de COMISIONES.xlsx, verificadas en la calculadora original)
# -----------------------------------------------------

def tipos_base():
    """Los 12 tipos de la calculadora original. El supervisor los copia a su
    campana con 'Usar tablas base' y despues los ajusta a la tabla vigente."""
    def tipo(tid, nombre, modo, color, unidad=None, tramos=None, tarifa=None, amon=False, fuente=""):
        return {"tipo_id": tid, "nombre": nombre, "calc_mode": modo, "color": color, "unidad": unidad,
                "tramos": tramos, "tarifa": tarifa, "aplica_amonestacion": amon, "fuente": fuente}
    T = lambda pares: [{"min": a, "max": b, "value": v} for a, b, v in pares]  # noqa: E731
    return [
        tipo("alta-porta-hfc", "Alta y Portabilidad HFC", "tierByAmount", "jade", "percent",
             T([(-999999, 0, 0), (1, 19, 0.04), (20, 40, 0.05), (40, 60, 0.06), (60, 80, 0.07),
                (80, 100, 0.08), (100, 999999, 0.09)]), amon=True,
             fuente="HFC · Tabla de Comisiones (ALTA Y PORTABILIDAD) — % según el monto de la venta"),
        tipo("migra-hfc-tramo", "Migración / Venta HFC (tramo por monto)", "tierByAmount", "blue", "monto",
             T([(-999999, -0.01, 0), (0, 263.99, 0), (264, 351.99, 40), (352, 395.99, 80), (396, 439.99, 125),
                (440, 483.99, 225), (484, 999999, 350)]), fuente="HFC · Escala Comisiones Migra"),
        tipo("renovacion-atc-ft", "Renovación (Asesor Full Time)", "tierByAmount", "violet", "monto",
             T([(0, 34, 0), (35, 44, 3.5), (45, 54, 4), (55, 64, 4.5), (65, 74, 5.5), (75, 84, 6), (85, 999999, 6.5)]),
             fuente="Crosselling ATC · Maquetas — Renovación, Full Time"),
        tipo("renovacion-atc-pt", "Renovación (Asesor Part Time)", "tierByAmount", "violet", "monto",
             T([(0, 17, 0), (18, 22, 3.5), (23, 27, 4), (28, 32, 4.5), (33, 37, 5.5), (38, 42, 6), (43, 999999, 6.5)]),
             fuente="Crosselling ATC · Maquetas — Renovación, Part Time"),
        tipo("migra-atc-ft", "Migración de Pre a Post (Asesor Full Time)", "tierByAmount", "pink", "monto",
             T([(0, 49, 0), (50, 70, 1.5), (71, 90, 1.8), (91, 110, 2.1), (111, 130, 2.4), (131, 150, 2.7),
                (151, 999999, 3)]), fuente="Crosselling ATC · Maquetas — Migración Pre a Post, Full Time"),
        tipo("migra-atc-pt", "Migración de Pre a Post (Asesor Part Time)", "tierByAmount", "pink", "monto",
             T([(0, 24, 0), (25, 35, 1.5), (36, 45, 1.8), (46, 55, 2.1), (56, 65, 2.4), (66, 75, 2.7),
                (76, 999999, 3)]), fuente="Crosselling ATC · Maquetas — Migración Pre a Post, Part Time"),
        tipo("porta-alta-atc-ft", "Portabilidad + Alta (Asesor Full Time)", "tierByAmount", "amber", "monto",
             T([(0, 24, 0), (25, 34, 3), (35, 44, 3.5), (45, 54, 4), (55, 64, 4.5), (65, 74, 5), (75, 999999, 5.5)]),
             fuente="Crosselling ATC · Maquetas — Portabilidad + Alta, Full Time"),
        tipo("porta-alta-atc-pt", "Portabilidad + Alta (Asesor Part Time)", "tierByAmount", "amber", "monto",
             T([(0, 11, 0), (12, 17, 3), (18, 22, 3.5), (23, 27, 4), (28, 32, 4.5), (33, 37, 5), (38, 999999, 5.5)]),
             fuente="Crosselling ATC · Maquetas — Portabilidad + Alta, Part Time"),
        tipo("portabilidad-alta-fija", "Portabilidad + Alta Fija", "tierByQty", "jade", "monto",
             [{"min": 1, "max": 1, "value": 4, "label": "1 Play"}, {"min": 2, "max": 2, "value": 5, "label": "2 Play"},
              {"min": 3, "max": 999999, "value": 7, "label": "3 Play"}],
             fuente="Crosselling ATC · Maquetas — Portabilidad + Alta Fija (S/ según N.º de plays)"),
        tipo("upgrade-movil-fija", "Upgrade Móvil y Fija", "flatAmount", "blue", tarifa=2,
             fuente="Crosselling ATC · Maquetas — Upgrade Móvil y Fija (tarifa única)"),
        tipo("alta-prepago-chip", "Alta Prepago Chip", "flatAmount", "amber", tarifa=1,
             fuente="Crosselling ATC · Maquetas — Alta Prepago Chip (tarifa única)"),
        tipo("servicio-ifi", "Servicio IFI", "flatAmount", "violet", tarifa=3,
             fuente="Crosselling ATC · Maquetas — Servicio IFI (tarifa única)"),
    ]


def inicio_mes(d):
    return date(d.year, d.month, 1)


def fin_mes(d):
    return date(d.year, d.month, calendar.monthrange(d.year, d.month)[1])


def mes_anterior(d):
    return inicio_mes(inicio_mes(d) - timedelta(days=1))


# -----------------------------------------------------
# Resumenes del mes (agente y equipo) y relatos
# -----------------------------------------------------

def resumen_agente(tipos, ventas_mes, meta, amonestaciones, hoy, config=None):
    """Todo lo que muestra 'Mis comisiones' para UN agente en el mes de hoy."""
    config = config or {}
    excl = config.get("excluir_domingos", True)
    tramos_amon = config.get("tramos_amonestacion")
    ventas_mes = [v for v in ventas_mes if inicio_mes(v["fecha"]) == inicio_mes(hoy) and v["fecha"] <= hoy]
    con_com = comisiones_del_mes(tipos, ventas_mes, amonestaciones, tramos_amon)
    total = sum(c for _v, c in con_com)
    return {"con_comision": con_com, "total": total, "ventas": len(ventas_mes),
            "hoy_total": sum(c for v, c in con_com if v["fecha"] == hoy),
            "hoy_ventas": sum(1 for v in ventas_mes if v["fecha"] == hoy),
            "meta": meta or 0.0, "amonestaciones": amonestaciones or 0,
            "factor": factor_amonestacion(amonestaciones, tramos_amon),
            "desglose": desglose_por_tipo(tipos, con_com),
            "avance": avance_mes(total, meta or 0.0, hoy, excl)}


def resumen_equipo(tipos, ventas, metas, hoy, config=None, nombres=None):
    """ventas: del mes de toda la campana. metas: {usuario_minusculas: fila}.
    Devuelve totales, la fila de cada agente y la distribucion por % de meta."""
    nombres = {k.lower(): v for k, v in (nombres or {}).items()}
    por_u = {}
    for v in ventas:
        por_u.setdefault(v["usuario"].lower(), []).append(v)
    usuarios = set(por_u) | set(metas)
    agentes = []
    for u in usuarios:
        m = metas.get(u, {})
        r = resumen_agente(tipos, por_u.get(u, []), m.get("meta_comision") or 0, m.get("amonestaciones") or 0,
                           hoy, config)
        r["usuario"] = m.get("usuario") or (por_u[u][0]["usuario"] if por_u.get(u) else u)
        r["nombre"] = nombres.get(u) or r["usuario"]
        r["pct_proyectado"] = r["avance"]["avance_proyectado"]
        agentes.append(r)
    agentes.sort(key=lambda r: -r["total"])
    for i, r in enumerate(agentes, 1):
        r["puesto"] = i
    con_meta = [r for r in agentes if r["meta"]]
    buckets = [("100 % o más", 1.0, None), ("90 % a 99 %", 0.9, 1.0), ("70 % a 89 %", 0.7, 0.9),
               ("Menos de 70 %", None, 0.7)]
    distribucion = []
    for etq, lo, hi in buckets:
        n = sum(1 for r in con_meta if (lo is None or r["pct_proyectado"] >= lo)
                and (hi is None or r["pct_proyectado"] < hi))
        distribucion.append((etq, n))
    total = sum(r["total"] for r in agentes)
    meta = sum(r["meta"] for r in agentes)
    desglose = {}
    for r in agentes:
        for tid, d in r["desglose"].items():
            x = desglose.setdefault(tid, {"nombre": d["nombre"], "total": 0.0, "ventas": 0})
            x["total"] += d["total"]
            x["ventas"] += d["ventas"]
    excl = (config or {}).get("excluir_domingos", True)
    return {"agentes": agentes, "total": total, "meta": meta,
            "ventas": sum(r["ventas"] for r in agentes),
            "hoy_total": sum(r["hoy_total"] for r in agentes),
            "hoy_ventas": sum(r["hoy_ventas"] for r in agentes),
            "al_ritmo": sum(1 for r in con_meta if r["pct_proyectado"] >= 1), "con_meta": len(con_meta),
            "distribucion": distribucion, "desglose": desglose,
            "amonestados": [r for r in agentes if r["amonestaciones"] and r["factor"] < 1],
            "avance": avance_mes(total, meta, hoy, excl)}


def _pct(v):
    return f"{v * 100:.0f} %"


def _soles0(v):
    return f"S/ {v:,.0f}"


def relato_agente(r):
    a, meta = r["avance"], r["meta"]
    recorrido = a["dias_transcurridos"] / a["dias_habiles"] if a["dias_habiles"] else 0
    if not meta:
        frases = [f"Llevas {_soles0(r['total'])} en comisiones este mes y, a este ritmo, "
                  f"cierras en {_soles0(a['proyeccion'])}.",
                  "Tu supervisor todavía no asignó tu meta del mes."]
    else:
        frases = [f"Vas al {_pct(a['avance'])} de tu meta, con el {_pct(recorrido)} del mes recorrido."]
        if a["proyeccion"] >= meta:
            frases.append(f"A este ritmo cierras en {_soles0(a['proyeccion'])}, "
                          f"{_soles0(a['proyeccion'] - meta)} sobre la meta.")
        elif a["dias_restantes"]:
            frases.append(f"Para llegar necesitas {_soles0(a['necesario_diario'])} por día hábil en los "
                          f"{a['dias_restantes']} que quedan (hoy llevas {_soles0(r['hoy_total'])}).")
    if r["amonestaciones"] and r["factor"] < 1:
        frases.append(f"Tienes {r['amonestaciones']} amonestación(es): se te descuenta el "
                      f"{_pct(1 - r['factor'])} de la comisión en los tipos afectados.")
    return " ".join(frases)


def relato_equipo(e):
    a = e["avance"]
    if not e["agentes"]:
        return "Todavía no hay ventas ni metas registradas este mes."
    frases = [f"El equipo lleva {_soles0(e['total'])}"
              + (f" y proyecta cerrar al {_pct(a['avance_proyectado'])} de la meta." if e["meta"]
                 else f" y proyecta cerrar en {_soles0(a['proyeccion'])}.")]
    if e["con_meta"]:
        frases.append(f"{e['al_ritmo']} de {e['con_meta']} agentes ya van al ritmo de su meta.")
        cerca = sum(n for etq, n in e["distribucion"] if etq in ("90 % a 99 %", "70 % a 89 %"))
        if e["meta"] > a["proyeccion"] and cerca:
            frases.append(f"Faltan {_soles0(e['meta'] - a['proyeccion'])} en la proyección: los {cerca} "
                          f"agentes entre el 70 % y el 99 % son los que más rápido lo cubren.")
    else:
        frases.append("Falta asignar las metas del mes en Configuración > Comisiones.")
    frases.append(f"Hoy se registraron {e['hoy_ventas']} venta{'s' if e['hoy_ventas'] != 1 else ''}.")
    return " ".join(frases)
