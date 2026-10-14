# =====================================================
# MDY CALL REMINDER - EXPORTAR A EXCEL (planilla y gerencia)
# =====================================================
# Dos libros, armados con los mismos calculos que ven las pantallas:
#   - Cierre de comisiones del mes (Comisiones del equipo).
#   - Ranking de TNPS / TMG del mes (Desempeno del equipo).
# Puro: recibe los datos ya cargados y escribe el .xlsx con openpyxl.
from datetime import datetime, timedelta

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

import comisiones as cm
import kpi_calculo as kc
import kpi_rachas as kr

VERDE = "0D5A3C"
VERDE_CLARO = "E3F1E8"
ROJO_CLARO = "FDECEC"
FMT_SOLES = '"S/" #,##0.00'
FMT_PCT = "0%"
FMT_TNPS = "0.0"
FMT_HMS = "[h]:mm:ss"
MESES = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre",
         "Octubre", "Noviembre", "Diciembre"]


def _nombre_mes(d):
    return f"{MESES[d.month - 1]} {d.year}"


def _hoja(wb, titulo, columnas, filas, anchos=None, formatos=None, resaltar=None):
    """Hoja con cabecera verde, filtros, panel fijo y formatos por columna.
    columnas: [(clave, titulo)]; formatos: {clave: number_format};
    resaltar(fila) -> color de fondo o None."""
    ws = wb.create_sheet(titulo)
    for j, (_k, t) in enumerate(columnas, 1):
        c = ws.cell(row=1, column=j, value=t)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor=VERDE)
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for i, f in enumerate(filas, 2):
        color = resaltar(f) if resaltar else None
        for j, (k, _t) in enumerate(columnas, 1):
            c = ws.cell(row=i, column=j, value=f.get(k))
            if formatos and k in formatos:
                c.number_format = formatos[k]
            if color:
                c.fill = PatternFill("solid", fgColor=color)
    ws.freeze_panes = "A2"
    if filas:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(columnas))}{len(filas) + 1}"
    for j, (k, t) in enumerate(columnas, 1):
        ws.column_dimensions[get_column_letter(j)].width = (anchos or {}).get(k, max(12, len(t) + 2))
    ws.row_dimensions[1].height = 30
    return ws


def _resumen(wb, titulo, pares, nota):
    """Primera hoja: titulo grande, pares (etiqueta, valor, formato) y nota."""
    ws = wb.active
    ws.title = "Resumen"
    ws["A1"] = titulo
    ws["A1"].font = Font(bold=True, size=14, color=VERDE)
    for i, (et, val, fmt) in enumerate(pares, 3):
        ws.cell(row=i, column=1, value=et).font = Font(bold=True)
        c = ws.cell(row=i, column=2, value=val)
        if fmt:
            c.number_format = fmt
    fila_nota = len(pares) + 4
    ws.cell(row=fila_nota, column=1, value=nota).font = Font(italic=True, color="7B9188")
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 28
    return ws


def _seg_a_excel(seg):
    """Segundos -> fraccion de dia (formato de hora de Excel)."""
    return None if seg is None else seg / 86400


# -----------------------------------------------------
# Comisiones
# -----------------------------------------------------

def libro_comisiones(ruta, tipos, ventas, metas, hoy, config, nombres, campana, generado_por=""):
    """Cierre (o avance) de comisiones del mes de 'hoy' para la campana.
    Mismos calculos que 'Comisiones del equipo' (cm.resumen_equipo)."""
    e = cm.resumen_equipo(tipos, ventas, metas, hoy, config, nombres)
    cerrado = cm.inicio_mes(hoy) < cm.inicio_mes(datetime.now().date())
    nom_tipo = {t["tipo_id"]: t["nombre"] for t in tipos}
    wb = Workbook()
    a = e["avance"]
    _resumen(wb, f"Comisiones · {campana} · {_nombre_mes(hoy)}", [
        ("Campaña", campana, None),
        ("Mes", _nombre_mes(hoy), None),
        ("Estado", "Mes cerrado" if cerrado else f"En curso (día hábil {a['dias_transcurridos']} de "
                                                 f"{a['dias_habiles']})", None),
        ("Comisión total del equipo", e["total"], FMT_SOLES),
        ("Meta del equipo (suma de metas)", e["meta"], FMT_SOLES),
        ("% de la meta", (e["total"] / e["meta"]) if e["meta"] else None, FMT_PCT),
        ("Proyección de cierre" if not cerrado else "Cierre", a["proyeccion"] if not cerrado else e["total"], FMT_SOLES),
        ("Ventas registradas", e["ventas"], None),
        ("Agentes con meta", e["con_meta"], None),
        ("Cumplieron su meta" if cerrado else "Al ritmo de su meta", e["al_ritmo"] if not cerrado else
         sum(1 for r in e["agentes"] if r["meta"] and r["total"] >= r["meta"]), None),
        ("Agentes con descuento por amonestación", len(e["amonestados"]), None),
        ("Generado", datetime.now().strftime("%d/%m/%Y %H:%M") + (f" por {generado_por}" if generado_por else ""), None),
    ], "Montos referenciales: la comisión se paga solo si la transacción se concluye, el equipo es recogido "
       "o el contrato queda firmado. Las comisiones ya incluyen el descuento por amonestación.")

    filas = []
    for r in e["agentes"]:
        filas.append({"puesto": r["puesto"], "usuario": r["usuario"], "nombre": r["nombre"], "ventas": r["ventas"],
                      "comision": round(r["total"], 2), "meta": r["meta"] or None,
                      "pct": (r["total"] / r["meta"]) if r["meta"] else None,
                      "proyeccion": None if cerrado else round(r["avance"]["proyeccion"], 2),
                      "amon": r["amonestaciones"], "descuento": (1 - r["factor"]) if r["amonestaciones"] else 0,
                      "cumplio": ("Sí" if r["total"] >= r["meta"] else "No") if r["meta"] else "Sin meta"})
    cols = [("puesto", "#"), ("usuario", "Usuario"), ("nombre", "Agente"), ("ventas", "Ventas"),
            ("comision", "Comisión"), ("meta", "Meta"), ("pct", "% de la meta")]
    if not cerrado:
        cols.append(("proyeccion", "Proyección de cierre"))
    cols += [("amon", "Amonestaciones"), ("descuento", "Descuento aplicado"), ("cumplio", "Cumplió la meta")]
    _hoja(wb, "Cierre por agente", cols, filas, {"usuario": 14, "nombre": 34, "puesto": 6},
          {"comision": FMT_SOLES, "meta": FMT_SOLES, "pct": FMT_PCT, "proyeccion": FMT_SOLES, "descuento": FMT_PCT},
          resaltar=lambda f: ROJO_CLARO if f["cumplio"] == "No" else (VERDE_CLARO if f["cumplio"] == "Sí" else None))

    ids = [t["tipo_id"] for t in tipos if any(t["tipo_id"] in r["desglose"] for r in e["agentes"])]
    filas_t = []
    for r in e["agentes"]:
        f = {"usuario": r["usuario"], "nombre": r["nombre"], "total": round(r["total"], 2)}
        for tid in ids:
            f[tid] = round(r["desglose"].get(tid, {}).get("total", 0), 2)
        filas_t.append(f)
    _hoja(wb, "Por tipo de venta", [("usuario", "Usuario"), ("nombre", "Agente")]
          + [(tid, nom_tipo.get(tid, tid)) for tid in ids] + [("total", "Total")], filas_t,
          {"usuario": 14, "nombre": 34, **{tid: 18 for tid in ids}},
          {tid: FMT_SOLES for tid in ids + ["total"]})

    detalle = []
    for r in e["agentes"]:
        for v, c in sorted(r["con_comision"], key=lambda vc: vc[0]["fecha"]):
            detalle.append({"fecha": v["fecha"], "usuario": r["usuario"], "nombre": r["nombre"],
                            "tipo": nom_tipo.get(v["tipo_id"], v["tipo_id"]), "monto": v.get("monto_plan"),
                            "cantidad": v.get("cantidad"), "comision": round(c, 2), "nota": v.get("nota") or ""})
    detalle.sort(key=lambda f: (f["fecha"], f["usuario"]))
    _hoja(wb, "Detalle de ventas", [("fecha", "Fecha"), ("usuario", "Usuario"), ("nombre", "Agente"),
                                    ("tipo", "Tipo de venta"), ("monto", "Monto del plan"), ("cantidad", "Cantidad"),
                                    ("comision", "Comisión"), ("nota", "Nota")], detalle,
          {"usuario": 14, "nombre": 30, "tipo": 34, "nota": 30},
          {"fecha": "dd/mm/yyyy", "monto": FMT_SOLES, "comision": FMT_SOLES})
    wb.save(ruta)
    return ruta


# -----------------------------------------------------
# Ranking TNPS / TMG
# -----------------------------------------------------

def libro_ranking(ruta, filas, objetivos, nombres, campana, ref, generado_por=""):
    """Ranking de TNPS y TMG del mes de 'ref' (acumulado al corte), con las
    rachas y el detalle diario. filas: kpi_diario de la campana (al menos el
    mes, mas historia para las rachas). objetivos: kpi_rachas.Objetivos."""
    mes_ini = kc.inicio_mes(ref)
    fs_mes = kc.filtrar_periodo(filas, mes_ini, ref)
    rk = kc.ranking(fs_mes, nombres)
    camp = kc.acumular(fs_mes)
    obj_t, obj_m = objetivos.para("", ref)
    por_u = kc.por_usuario([f for f in filas if f["fecha"] <= ref])
    wb = Workbook()
    _resumen(wb, f"Ranking TNPS y TMG · {campana} · {_nombre_mes(ref)}", [
        ("Campaña", campana, None),
        ("Mes", _nombre_mes(ref), None),
        ("Datos al", ref, "dd/mm/yyyy"),
        ("TNPS de la campaña", camp["tnps"], FMT_TNPS),
        ("Objetivo TNPS", obj_t, FMT_TNPS),
        ("TMG de la campaña", _seg_a_excel(camp["tmg"]), FMT_HMS),
        ("Objetivo TMG", _seg_a_excel(obj_m), FMT_HMS),
        ("Encuestas", camp["encuestas"], "#,##0"),
        ("Llamadas", camp["llamadas"], "#,##0"),
        ("Agentes en el ranking", len(rk), None),
        ("Generado", datetime.now().strftime("%d/%m/%Y %H:%M") + (f" por {generado_por}" if generado_por else ""), None),
    ], "Puesto general = promedio del puesto en TNPS y en TMG. Compiten primero quienes tienen al menos la "
       "mediana de encuestas (TNPS) o de llamadas (TMG) del equipo. Las rachas cuentan días ya cerrados.")

    out = []
    for r in rk:
        ra = kr.rachas(por_u.get(r["usuario"], []), r["usuario"], objetivos, ref)
        ot, om = objetivos.para(r["usuario"], ref)
        ct, cm_ = kc.cumple_tnps(r["tnps"], ot), kc.cumple_tmg(r["tmg"], om)
        out.append({"puesto": r["puesto"], "nombre": r["nombre"], "usuario": r["usuario"],
                    "p_tnps": r["puesto_tnps"], "tnps": r["tnps"], "encuestas": r["encuestas"],
                    "p_tmg": r["puesto_tmg"], "tmg": _seg_a_excel(r["tmg"]), "llamadas": r["llamadas"],
                    "racha_tnps": ra["tnps"]["dias"], "racha_tmg": ra["tmg"]["dias"],
                    "c_tnps": {True: "Sí", False: "No", None: "--"}[ct], "c_tmg": {True: "Sí", False: "No", None: "--"}[cm_]})
    _hoja(wb, "Ranking del mes", [("puesto", "Puesto"), ("nombre", "Agente"), ("usuario", "Usuario"),
                                  ("p_tnps", "Puesto TNPS"), ("tnps", "TNPS"), ("encuestas", "Encuestas"),
                                  ("p_tmg", "Puesto TMG"), ("tmg", "TMG"), ("llamadas", "Llamadas"),
                                  ("racha_tnps", "Racha TNPS (días)"), ("racha_tmg", "Racha TMG (días)"),
                                  ("c_tnps", "Cumple TNPS"), ("c_tmg", "Cumple TMG")], out,
          {"nombre": 34, "usuario": 14}, {"tnps": FMT_TNPS, "tmg": FMT_HMS},
          resaltar=lambda f: VERDE_CLARO if f["c_tnps"] == "Sí" and f["c_tmg"] == "Sí" else None)

    dias = [mes_ini + timedelta(days=i) for i in range((ref - mes_ini).days + 1)]
    for clave, titulo, conv, fmt in (("tnps", "Diario TNPS", lambda v: v, FMT_TNPS),
                                     ("tmg", "Diario TMG", _seg_a_excel, FMT_HMS)):
        filas_d = []
        for r in rk:
            diario = kc.por_dia(kc.filtrar_periodo(por_u.get(r["usuario"], []), mes_ini, ref))
            f = {"nombre": r["nombre"], "usuario": r["usuario"], "mes": conv(r[clave])}
            for d in dias:
                f[d.isoformat()] = conv(kc.acumular(diario[d])[clave]) if d in diario else None
            filas_d.append(f)
        _hoja(wb, titulo, [("nombre", "Agente"), ("usuario", "Usuario"), ("mes", "Mes")]
              + [(d.isoformat(), f"{d:%d/%m}") for d in dias], filas_d,
              {"nombre": 30, "usuario": 13, **{d.isoformat(): 9 for d in dias}},
              {"mes": fmt, **{d.isoformat(): fmt for d in dias}})
    wb.save(ruta)
    return ruta
