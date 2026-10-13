# =====================================================
# MDY CALL REMINDER - IMPORTADOR DEL REPORTE DE TRAZABILIDAD (BPO)
# =====================================================
# Lee el Excel "Report De Trazabilidad(BPO)" que exporta la plataforma
# (formato .xls antiguo; tambien acepta .xlsx) y lo convierte en filas
# diarias por agente y direccion, listas para guardarse en kpi_diario.
#
# Formato del reporte (verificado con el cierre de septiembre 2026):
#  - Encabezado libre arriba: "Fecha de Inicio ...", "Fecha de Fin ...",
#    y una fila "BPO <NOMBRE>" (ej. "BPO PREMIUM_MDY") que identifica la
#    campana. La campana del app se obtiene de esa linea via alias
#    (ej. PREMIUM_MDY -> CLARO PREMIUM); la columna CAMPANA de cada fila
#    (Postpago/Hfc/Prepago) se IGNORA a pedido de la operacion.
#  - Una fila de encabezados (fila 13 hoy) con, entre otras, FECHA,
#    SN DE LLAMADA, TIEMPO CONVERSACION, USUARIO AGENTE, NOMBRE AGENTE,
#    RESPUESTA PREGUNTA 1 y DIRECCION INICIAL. Se busca por nombre, no
#    por posicion, para tolerar columnas nuevas o reordenadas.
#
# Reglas:
#  - Cada llamada se identifica por SN DE LLAMADA + FECHA + HORA DE INICIO.
#    Un mismo SN con otra fecha u hora de inicio es OTRA llamada (ej. el
#    cliente transferido al supervisor que vuelve al asesor) y se cuenta,
#    con su nota de TNPS. Solo se descarta la fila identica en SN, fecha y
#    hora (duplicado del reporte). Las filas con SN vacio son llamadas
#    devueltas y se cuentan todas.
#  - Filas sin USUARIO AGENTE (abandonadas en cola) no se atribuyen a
#    nadie: se informan en el resumen, no se guardan por agente.
#  - TNPS: RESPUESTA PREGUNTA 1 (la 2 y la 3 se ignoran).
#  - TMG: TIEMPO CONVERSACION > 0 (las salientes no contestadas, con 0,
#    no cuentan como llamada para el promedio).
import os
from datetime import datetime

import kpi_calculo

COL_FECHA = "FECHA"
COL_SN = "SN DE LLAMADA"
COL_HORA = "HORA DE INICIO"   # opcional: sin ella se compara SN + fecha
COL_CONVERSACION = "TIEMPO CONVERSACION"
COL_USUARIO = "USUARIO AGENTE"
COL_NOMBRE = "NOMBRE AGENTE"
COL_PREGUNTA_1 = "RESPUESTA PREGUNTA 1"
COL_DIRECCION = "DIRECCION INICIAL"
COLUMNAS_REQUERIDAS = (COL_FECHA, COL_SN, COL_CONVERSACION, COL_USUARIO, COL_NOMBRE,
                       COL_PREGUNTA_1, COL_DIRECCION)
VACIOS = ("", "-")


class ErrorReporte(Exception):
    """El archivo no tiene el formato esperado; el mensaje es para el usuario."""


class ResultadoImportacion:
    def __init__(self):
        self.archivo = ""
        self.campana_reporte = ""      # texto de la linea "BPO ..." (ej. PREMIUM_MDY)
        self.filas_reporte = 0         # filas de datos leidas
        self.sn_repetidos = 0          # filas descartadas: mismo SN, fecha y hora de inicio
        self.sin_agente = 0            # filas sin usuario agente (no atribuibles)
        self.filas_diarias = []        # dicts listos para kpi_diario (sin campana)
        self.agentes = {}              # usuario -> nombre
        self.advertencias = []

    @property
    def fechas(self):
        return sorted({f["fecha"] for f in self.filas_diarias})

    def resumen_por_agente(self):
        """Lista de dicts (usuario, nombre, encuestas, tnps, llamadas, tmg) del archivo completo."""
        out = []
        for usuario, fs in kpi_calculo.por_usuario(self.filas_diarias).items():
            a = kpi_calculo.acumular(fs)
            out.append({"usuario": usuario, "nombre": self.agentes.get(usuario, ""),
                        "promotores": a["promotores"], "neutros": a["neutros"],
                        "detractores": a["detractores"], "encuestas": a["encuestas"],
                        "tnps": a["tnps"], "llamadas": a["llamadas"], "tmg": a["tmg"]})
        out.sort(key=lambda r: r["nombre"] or r["usuario"])
        return out


def _texto(v):
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _leer_filas(ruta):
    """Devuelve la hoja como lista de listas de valores (xls o xlsx)."""
    ext = os.path.splitext(ruta)[1].lower()
    if ext == ".xls":
        try:
            import xlrd
        except ImportError:
            raise ErrorReporte("Falta la libreria xlrd para leer archivos .xls (pip install xlrd).")
        try:
            hoja = xlrd.open_workbook(ruta).sheet_by_index(0)
        except Exception as e:
            raise ErrorReporte(f"No se pudo abrir el archivo: {e}")
        return [hoja.row_values(r) for r in range(hoja.nrows)]
    if ext in (".xlsx", ".xlsm"):
        try:
            import openpyxl
        except ImportError:
            raise ErrorReporte("Falta la libreria openpyxl para leer archivos .xlsx (pip install openpyxl).")
        try:
            hoja = openpyxl.load_workbook(ruta, read_only=True, data_only=True).worksheets[0]
        except Exception as e:
            raise ErrorReporte(f"No se pudo abrir el archivo: {e}")
        return [["" if c is None else c for c in fila] for fila in hoja.iter_rows(values_only=True)]
    raise ErrorReporte("Formato no soportado: usa el reporte en .xls o .xlsx.")


def _parsear_fecha(v):
    if hasattr(v, "date"):
        return v.date() if hasattr(v, "hour") else v
    t = _texto(v)
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(t[:10], fmt).date()
        except ValueError:
            pass
    return None


def _segundos(v):
    try:
        return max(0, int(float(_texto(v))))
    except ValueError:
        return 0


def leer_reporte(ruta):
    """Lee y procesa el reporte. Lanza ErrorReporte si no tiene el formato."""
    filas = _leer_filas(ruta)
    res = ResultadoImportacion()
    res.archivo = os.path.basename(ruta)

    # 1) fila de encabezados: la primera (de las 40 de arriba) con SN DE LLAMADA
    fila_hdr = None
    for i, fila in enumerate(filas[:40]):
        if any(_texto(c).upper() == COL_SN for c in fila):
            fila_hdr = i
            break
    if fila_hdr is None:
        raise ErrorReporte("No se encontro la fila de encabezados (columna 'SN DE LLAMADA'). "
                           "¿Es el Report De Trazabilidad(BPO)?")
    hdr = [_texto(c).upper() for c in filas[fila_hdr]]
    faltan = [c for c in COLUMNAS_REQUERIDAS if c not in hdr]
    if faltan:
        raise ErrorReporte("Al reporte le faltan columnas: " + ", ".join(faltan))
    ix = {c: hdr.index(c) for c in COLUMNAS_REQUERIDAS}
    ix_hora = hdr.index(COL_HORA) if COL_HORA in hdr else None

    # 2) campana: linea "BPO <NOMBRE>" del encabezado libre
    for fila in filas[:fila_hdr]:
        for c in fila:
            t = _texto(c)
            if t.upper().startswith("BPO "):
                res.campana_reporte = t[4:].strip()
                break
        if res.campana_reporte:
            break

    # 3) filas de datos -> acumulado por (fecha, usuario, direccion)
    acum = {}
    vistos = set()
    fechas_invalidas = 0
    for fila in filas[fila_hdr + 1:]:
        if len(fila) < len(hdr):
            fila = list(fila) + [""] * (len(hdr) - len(fila))
        if all(_texto(c) in VACIOS for c in fila):
            continue
        res.filas_reporte += 1
        sn = _texto(fila[ix[COL_SN]])
        if sn not in VACIOS:
            llamada = (sn, _texto(fila[ix[COL_FECHA]]),
                       _texto(fila[ix_hora]) if ix_hora is not None else "")
            if llamada in vistos:
                res.sn_repetidos += 1
                continue
            vistos.add(llamada)
        usuario = _texto(fila[ix[COL_USUARIO]])
        if usuario in VACIOS:
            res.sin_agente += 1
            continue
        fecha = _parsear_fecha(fila[ix[COL_FECHA]])
        if fecha is None:
            fechas_invalidas += 1
            continue
        direccion = _texto(fila[ix[COL_DIRECCION]]).capitalize()
        if direccion not in kpi_calculo.DIRECCIONES:
            direccion = "Entrante"
        res.agentes.setdefault(usuario, _texto(fila[ix[COL_NOMBRE]]))
        clave = (fecha, usuario, direccion)
        d = acum.get(clave)
        if d is None:
            d = acum[clave] = {"fecha": fecha, "usuario": usuario, "direccion": direccion,
                               "nombre_agente": res.agentes[usuario], "encuestas": 0, "promotores": 0,
                               "neutros": 0, "detractores": 0, "llamadas": 0, "segundos_conversacion": 0}
        valor = kpi_calculo.nota_a_tnps(fila[ix[COL_PREGUNTA_1]])
        if valor is not None:
            d["encuestas"] += 1
            if valor == 100:
                d["promotores"] += 1
            elif valor == 0:
                d["neutros"] += 1
            else:
                d["detractores"] += 1
        seg = _segundos(fila[ix[COL_CONVERSACION]])
        if seg > 0:
            d["llamadas"] += 1
            d["segundos_conversacion"] += seg

    res.filas_diarias = sorted(acum.values(), key=lambda f: (f["fecha"], f["usuario"], f["direccion"]))
    if res.sn_repetidos:
        res.advertencias.append(f"{res.sn_repetidos} fila(s) duplicada(s) (mismo SN, fecha y hora de inicio): "
                               "se contaron una sola vez.")
    if res.sin_agente:
        res.advertencias.append(f"{res.sin_agente} llamada(s) sin agente (abandonadas en cola): no se atribuyen a nadie.")
    if fechas_invalidas:
        res.advertencias.append(f"{fechas_invalidas} fila(s) con fecha ilegible: se omitieron.")
    if not res.campana_reporte:
        res.advertencias.append("No se encontro la linea 'BPO ...' con la campana en el encabezado del reporte.")
    if not res.filas_diarias:
        raise ErrorReporte("El reporte no tiene llamadas con agente para cargar.")
    return res
