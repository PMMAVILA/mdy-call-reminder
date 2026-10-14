# =====================================================
# MDY CALL REMINDER - AVISOS DE DESEMPENO PARA EL AGENTE
# =====================================================
# Avisos breves que el app de escritorio le muestra al agente cuando
# refresca su resumen (cada carga de corte del supervisor lo actualiza):
#   - "Tu racha esta en riesgo": hoy (dia en curso) va por debajo del
#     objetivo y tiene una racha de dias que se cortaria si cierra asi.
#   - "Subiste al puesto N": mejoro su puesto en el ranking del mes.
# Las medallas nuevas ya tienen su propia ventana animada
# (kpi_dashboard.mostrar_desbloqueos). Puro: sin UI ni base de datos.
import kpi_calculo as kc
import kpi_rachas as kr

RACHA_MINIMA_RIESGO = 2      # dias de racha desde los que vale la pena avisar
MAX_CLAVES = 60              # avisos ya mostrados que se recuerdan por usuario


def _fmt(k, v):
    if v is None:
        return "--"
    if k == "tnps":
        return f"{v:.1f}"
    s = int(round(v))
    return f"{s // 60}:{s % 60:02d}"


def calcular_avisos(res, estado_prev=None, hoy=None):
    """res: resumen del agente (kpi_dashboard.resumen_agente). estado_prev:
    lo guardado del refresco anterior ({"claves": [...], "puesto": n,
    "mes": "AAAA-MM"}) o None. Devuelve (avisos, estado_nuevo); cada aviso
    es {"clave", "tipo", "titulo", "texto"} y no se repite su clave."""
    hoy = hoy or kr.hoy_real()
    estado_prev = estado_prev or {}
    vistas = list(estado_prev.get("claves", []))
    avisos = []

    def agregar(clave, tipo, titulo, texto):
        if clave in vistas:
            return
        vistas.append(clave)
        avisos.append({"clave": clave, "tipo": tipo, "titulo": titulo, "texto": texto})

    # --- Racha en riesgo (solo con datos del dia en curso)
    ra = res.get("rachas") or {}
    filas_hoy = kc.filtrar_periodo(res.get("filas") or [], hoy, hoy)
    if filas_hoy:
        hoy_acum = kc.acumular(filas_hoy)
        obj_t, obj_m = res["objetivos"].para(res.get("usuario"), hoy)
        for k, nombre, obj in (("tnps", "TNPS", obj_t), ("tmg", "TMG", obj_m)):
            info = ra.get(k) or {}
            dias = info.get("dias") or 0
            if info.get("hoy") is False and dias >= RACHA_MINIMA_RIESGO:
                que = ("subir tu TNPS" if k == "tnps" else "bajar tu TMG")
                agregar(f"riesgo:{k}:{hoy.isoformat()}", "riesgo",
                        f"Tu racha de {nombre} está en riesgo",
                        f"Llevas {dias} días seguidos cumpliendo. Hoy vas en {_fmt(k, hoy_acum[k])} "
                        f"(objetivo {_fmt(k, obj)}): todavía puedes {que} antes de que cierre el día.")

    # --- Subida de puesto en el ranking del mes (maximo un aviso por dia)
    mio = res.get("mio")
    mes = res["ref"].strftime("%Y-%m") if res.get("ref") else None
    puesto_prev = estado_prev.get("puesto") if estado_prev.get("mes") == mes else None
    puesto = mio.get("puesto") if mio else None
    if puesto and puesto_prev and puesto < puesto_prev:
        total = mio.get("total_agentes")
        agregar(f"puesto:{hoy.isoformat()}", "puesto", f"¡Subiste al puesto {puesto}!",
                f"Antes estabas en el {puesto_prev}"
                + (f" de {total}" if total else "") + ". Sigue así: mira el ranking en Mi desempeño.")

    estado = {"claves": vistas[-MAX_CLAVES:], "puesto": puesto or puesto_prev, "mes": mes}
    return avisos, estado
