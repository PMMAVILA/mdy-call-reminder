# =====================================================
# MDY CALL REMINDER - PANTALLAS DEL MODULO DE DESEMPENO (TNPS / TMG)
# =====================================================
# Vistas ADICIONALES: no reemplazan nada de la vista principal (tiempos,
# agenda, bitacora). Se abren como ventanas propias desde la barra lateral:
#   Agente:     Mi desempeno (TNPS/TMG, ranking, rachas y medallas)
#   Supervisor: Cargar reporte, Desempeno del equipo, Rachas del equipo
# y aportan dos agregados chicos a la vista principal del agente
# (etiquetas de racha en el encabezado y la tarjeta "Mis rachas").
#
# Para no importar mdy_call_reminder (que corre como __main__ y se
# importaria dos veces) recibe un "contexto" con los colores, fuentes y
# helpers de estilo del app: ver MDYCallReminderApp._contexto_kpi().
import os
import threading
import tkinter as tk
from datetime import date, timedelta
from tkinter import ttk

import customtkinter as ctk

import datos_kpi
import kpi_calculo as kc
import kpi_importador
import kpi_rachas as kr
import kpi_relatos
import medallas

# Colores propios del modulo (los del app vienen en ctx.C)
FUEGO = "#E8590C"
FUEGO_CLARO = "#FFF1E8"
FUEGO_OSCURO = "#B23F05"
RAYO = "#1D4ED8"
RAYO_CLARO = "#EEF3FF"
RELATO_BG = "#E3F1E8"
RELATO_BORDE = "#BFDCCB"
DIAS_HISTORIA = 120   # dias de historia propia que lee el agente (rachas mensuales)


# -----------------------------------------------------
# Utilidades de UI
# -----------------------------------------------------

def _en_hilo(ctx, trabajo, al_terminar, al_fallar=None):
    """Corre trabajo() en un hilo y entrega el resultado en el hilo de Tk."""
    def _run():
        try:
            res = trabajo()
        except Exception as e:  # noqa: BLE001 - se muestra al usuario
            if al_fallar:
                ctx.root.after(0, lambda e=e: al_fallar(e))
            return
        ctx.root.after(0, lambda: al_terminar(res))
    threading.Thread(target=_run, daemon=True).start()


def _ventana(ctx, titulo, ancho, alto, padre=None):
    """padre: ventana desde la que se abre (si esa ventana tiene grab_set,
    como el panel de Configuracion, la nueva tiene que ser hija suya)."""
    C = ctx.C
    win = tk.Toplevel(padre or ctx.root)
    win.title(f"{titulo} - MDY Call Reminder")
    win.configure(bg=C["bg"])
    ctx.configurar_ventana(win, ancho, alto, centrar_en=ctx.root)
    cuerpo = ctk.CTkScrollableFrame(win, fg_color=C["bg"], corner_radius=0)
    cuerpo.pack(fill="both", expand=True)
    return win, cuerpo


def exportar_a_excel(ctx, win, nombre_sugerido, generar):
    """Pide donde guardar, arma el libro en segundo plano (generar(ruta)) y
    ofrece abrirlo. Lo usan 'Desempeno del equipo' y 'Comisiones del equipo'."""
    ruta = ctx.filedialog.asksaveasfilename(parent=win, title="Exportar a Excel", defaultextension=".xlsx",
                                            initialfile=nombre_sugerido, filetypes=[("Excel", "*.xlsx")])
    if not ruta:
        return

    def listo(_r):
        if not win.winfo_exists():
            return
        if ctx.messagebox.askyesno("Exportado", f"Se guardó el archivo:\n{ruta}\n\n¿Abrirlo ahora?", parent=win):
            try:
                os.startfile(ruta)   # solo Windows
            except Exception:
                pass

    _en_hilo(ctx, lambda: generar(ruta), listo,
             lambda e: win.winfo_exists() and ctx.messagebox.showerror(
                 "Exportar a Excel", f"No se pudo crear el archivo (¿está abierto en Excel?): {e}", parent=win))


def _tarjeta(parent, ctx, bg=None, borde=None, **pack):
    C = ctx.C
    f = ctk.CTkFrame(parent, fg_color=bg or C["card"], corner_radius=14, border_width=1,
                     border_color=borde or C["border"])
    if pack:
        f.pack(**pack)
    return f


def _lbl(parent, texto, ctx, fuente=None, color=None, bg=None, **kw):
    return tk.Label(parent, text=texto, font=fuente or ctx.F["label"], fg=color or ctx.C["text"],
                    bg=bg or ctx.C["card"], **kw)


def _etiqueta_seccion(parent, texto, ctx, bg=None):
    return _lbl(parent, texto.upper(), ctx, ("Archivo SemiBold", 8), ctx.C["text_dim"], bg=bg)


def _relato(parent, ctx, texto):
    caja = _tarjeta(parent, ctx, bg=RELATO_BG, borde=RELATO_BORDE, fill="x", padx=18, pady=(4, 10))
    lbl = tk.Label(caja, text=texto, bg=RELATO_BG, fg=ctx.C["text"], font=("Archivo", 11),
                   justify="left", anchor="w", wraplength=980)
    lbl.pack(fill="x", padx=16, pady=12)
    return lbl


def _cargando(parent, ctx, texto="Cargando datos..."):
    lbl = _lbl(parent, texto, ctx, ("Archivo", 11), ctx.C["text_dim"], bg=ctx.C["bg"])
    lbl.pack(pady=40)
    return lbl


def _segmentado(parent, ctx, valores, inicial, al_cambiar, bg=None):
    C = ctx.C
    seg = ctk.CTkSegmentedButton(parent, values=valores, command=al_cambiar,
                                 fg_color=C["card_alt"], selected_color=C["card"],
                                 selected_hover_color=C["card"], unselected_color=C["card_alt"],
                                 unselected_hover_color=C["card_hover"], text_color=C["text"],
                                 font=("Archivo SemiBold", 10), corner_radius=10, height=32,
                                 bg_color=bg or C["bg"])
    seg.set(inicial)
    return seg


def _grafico_barras(parent, ctx, datos, objetivo, menos_es_mejor, color, color_suave, alto=130, formato=None):
    """datos: [(etiqueta, valor o None)]. Linea punteada en el objetivo."""
    C = ctx.C
    cv = tk.Canvas(parent, height=alto + 34, bg=C["card"], highlightthickness=0)
    cv.pack(fill="x", padx=14, pady=(4, 10))

    def _dibujar(_e=None):
        cv.delete("all")
        w = max(cv.winfo_width(), 200)
        vals = [v for _, v in datos if v is not None] + ([objetivo] if objetivo is not None else [])
        if not datos:
            return
        tope = max(vals) * 1.15 if vals else 1
        base = 0 if not menos_es_mejor else 0
        if not menos_es_mejor and vals and min(vals) < 0:
            base = min(vals) * 1.15
        rango = (tope - base) or 1
        n = len(datos)
        hueco = 6 if n > 12 else 10
        ancho = (w - hueco * (n + 1)) / n
        y0 = alto + 14
        cv.create_line(0, y0, w, y0, fill=C["border"])
        for i, (etq, v) in enumerate(datos):
            x = hueco + i * (ancho + hueco)
            if v is None:
                cv.create_rectangle(x, y0 - 3, x + ancho, y0, fill=C["border"], width=0)
            else:
                h = max(3, (v - base) / rango * alto)
                cumple = (v <= objetivo) if (objetivo is not None and menos_es_mejor) else \
                         (v >= objetivo if objetivo is not None else True)
                cv.create_rectangle(x, y0 - h, x + ancho, y0, fill=color if cumple else color_suave, width=0)
                if n <= 12:
                    cv.create_text(x + ancho / 2, y0 - h - 8, text=formato(v) if formato else f"{v:.0f}",
                                   font=("Archivo SemiBold", 8), fill=C["text"])
            if n <= 12 or i % 3 == 0:
                cv.create_text(x + ancho / 2, y0 + 10, text=etq, font=("Archivo", 8), fill=C["text_dim"])
        if objetivo is not None:
            yo = y0 - (objetivo - base) / rango * alto
            cv.create_line(0, yo, w, yo, fill=C["text"], dash=(4, 3))
    cv.bind("<Configure>", _dibujar)
    return cv


def _barra_progreso(parent, ctx, fraccion, color, bg):
    C = ctx.C
    pb = ctk.CTkProgressBar(parent, height=8, corner_radius=4, progress_color=color,
                            fg_color=C["card_alt"], bg_color=bg)
    pb.set(max(0.0, min(1.0, fraccion)))
    return pb


def _tabla(parent, ctx, columnas, filas, alto=8, resaltar=None, anchos=None):
    """columnas: [(clave, titulo)]. filas: dicts. resaltar(fila)->tag o None."""
    C = ctx.C
    estilo = ttk.Style()
    estilo.configure("KPI.Treeview", background=C["card"], fieldbackground=C["card"], foreground=C["text"],
                     rowheight=28, font=("Archivo", 10), borderwidth=0)
    estilo.configure("KPI.Treeview.Heading", background=C["bg_alt"], foreground=C["text_dim"],
                     font=("Archivo SemiBold", 9), relief="flat")
    marco = tk.Frame(parent, bg=C["card"])
    marco.pack(fill="both", expand=True, padx=14, pady=(0, 12))
    tv = ttk.Treeview(marco, columns=[c for c, _ in columnas], show="headings", height=alto,
                      style="KPI.Treeview")
    for clave, titulo in columnas:
        tv.heading(clave, text=titulo.upper())
        tv.column(clave, width=(anchos or {}).get(clave, 90), anchor="w" if clave in ("nombre", "estado") else "center")
    tv.tag_configure("yo", background=C["accent_dark"], font=("Archivo SemiBold", 10))
    tv.tag_configure("alerta", background=C["warning_light"])
    for f in filas:
        tag = resaltar(f) if resaltar else None
        tv.insert("", "end", values=[f.get(c, "") for c, _ in columnas], tags=(tag,) if tag else ())
    sb = ttk.Scrollbar(marco, orient="vertical", command=tv.yview)
    tv.configure(yscrollcommand=sb.set)
    tv.pack(side="left", fill="both", expand=True)
    sb.pack(side="right", fill="y")
    return tv


_PARTICULAS = {"de", "del", "la", "las", "los", "y"}


def nombre_corto(nombre):
    """'CARLOS JESUS ANDIA MIRANDA' -> 'Carlos Andia'. Los reportes traen
    NOMBRE(S) APELLIDO(S); se ignoran particulas (de, la, del...) y se toma
    el primer nombre y el primer apellido."""
    partes = [p for p in str(nombre or "").split() if p.lower() not in _PARTICULAS]
    if not partes:
        return ""
    if len(partes) >= 4:
        partes = [partes[0], partes[2]]
    elif len(partes) >= 2:
        partes = [partes[0], partes[1]]
    return " ".join(p.capitalize() for p in partes)


MESES_NOMBRE = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre",
                "Octubre", "Noviembre", "Diciembre"]


def _nombre_mes(d):
    return f"{MESES_NOMBRE[d.month - 1]} {d.year}"


def _fin_mes(d):
    ini = kc.inicio_mes(d)
    return (date(ini.year + 1, 1, 1) if ini.month == 12 else date(ini.year, ini.month + 1, 1)) - timedelta(days=1)


def _hasta_para_mes(mes, hoy):
    """Ultimo dia a mirar: hoy si es el mes en curso, fin de mes si es uno pasado."""
    return hoy if mes is None or kc.inicio_mes(mes) >= kc.inicio_mes(hoy) else _fin_mes(mes)


def _selector_mes(ctx, parent, meses, actual, al_elegir, bg):
    """Combobox 'Octubre 2026' con los meses que tienen datos (mas el actual)."""
    meses = sorted(set(meses) | {kc.inicio_mes(actual)}, reverse=True)
    etiquetas = {_nombre_mes(m): m for m in meses}
    _lbl(parent, "Mes", ctx, ctx.F["label_bold"], bg=bg).pack(side="left", padx=(0, 6))
    combo = ctx.combobox_moderno(parent, values=list(etiquetas), state="readonly", width=16)
    combo.set(_nombre_mes(actual))
    combo.pack(side="left", padx=(0, 10))
    combo.bind("<<ComboboxSelected>>", lambda _e: al_elegir(etiquetas[combo.get()]))
    return combo


VISTAS_RANKING = ["General", "TNPS", "TMG", "Racha TNPS", "Racha TMG"]


def _tabla_ranking(ctx, parent, filas, vista, yo=None, alto=8):
    """Ranking en una de sus vistas. filas: dicts con usuario, nombre, puesto,
    puesto_tnps, puesto_tmg, tnps, tmg, encuestas, llamadas, racha_tnps,
    racha_tmg. Devuelve el Treeview (o None si no hay datos para esa vista)."""
    C = ctx.C
    yo = (yo or "").lower()
    if vista in ("Racha TNPS", "Racha TMG"):
        clave = "racha_tnps" if vista == "Racha TNPS" else "racha_tmg"
        if all(f.get(clave) is None for f in filas):
            _lbl(parent, "Las rachas aparecen en el ranking desde la próxima carga del reporte.", ctx,
                 ctx.F["label"], C["text_dim"]).pack(anchor="w", padx=14, pady=(4, 12))
            return None
        orden = sorted(filas, key=lambda f: (-(f.get(clave) or 0), f["puesto"]))
        puestos, previo, pos = {}, None, 0
        for i, f in enumerate(orden, 1):
            if f.get(clave) != previo:
                pos, previo = i, f.get(clave)
            puestos[f["usuario"]] = pos
        cols = [("pos", "#"), ("nombre", "Agente"), ("racha", "Días seguidos"),
                ("valor", "TNPS" if clave == "racha_tnps" else "TMG")]
        datos = [{"pos": puestos[f["usuario"]], "nombre": f["nombre"], "racha": f.get(clave) or 0,
                  "valor": kc.formato_tnps(f["tnps"]) if clave == "racha_tnps" else kc.formato_hms(f["tmg"]),
                  "_u": f["usuario"]} for f in orden]
    else:
        clave = {"General": "puesto", "TNPS": "puesto_tnps", "TMG": "puesto_tmg"}[vista]
        if vista in ("TNPS", "TMG"):
            vol = "encuestas" if vista == "TNPS" else "llamadas"
            minimo = kc.umbral_volumen([f.get(vol) for f in filas])
            _lbl(parent, f"Compiten primero quienes tienen al menos {minimo:g} {vol} (la mediana del equipo); "
                         f"a igualdad, gana quien tiene más {vol}.", ctx, ctx.F["small"], C["text_dim"],
                 wraplength=560, justify="left").pack(anchor="w", padx=14, pady=(0, 4))
        orden = sorted(filas, key=lambda f: (f.get(clave) or 10 ** 6, f["puesto"]))
        if vista == "General":
            cols = [("pos", "#"), ("nombre", "Agente"), ("tnps", "TNPS"), ("tmg", "TMG"), ("encuestas", "Encuestas")]
        elif vista == "TNPS":
            cols = [("pos", "#"), ("nombre", "Agente"), ("tnps", "TNPS"), ("encuestas", "Encuestas")]
        else:
            cols = [("pos", "#"), ("nombre", "Agente"), ("tmg", "TMG"), ("llamadas", "Llamadas")]
        datos = [{"pos": f.get(clave) or "-", "nombre": f["nombre"], "tnps": kc.formato_tnps(f["tnps"]),
                  "tmg": kc.formato_hms(f["tmg"]), "encuestas": f.get("encuestas") or 0,
                  "llamadas": f.get("llamadas") or 0, "_u": f["usuario"]} for f in orden]
    for d in datos:
        if d["_u"].lower() == yo:
            d["nombre"] = "Tú · " + d["nombre"]
    tv = _tabla(parent, ctx, cols, datos, alto=alto, resaltar=lambda d: "yo" if d["_u"].lower() == yo else None,
                anchos={"pos": 50, "nombre": 250, "racha": 110, "valor": 90, "tnps": 80, "tmg": 90,
                        "encuestas": 90, "llamadas": 90})
    for i, (iid, d) in enumerate(zip(tv.get_children(), datos)):
        if d["_u"].lower() == yo and i >= alto - 1:
            # solo se desplaza si la fila propia no entra en lo visible
            tv.after_idle(lambda iid=iid: tv.winfo_exists() and tv.see(iid))
    return tv


DIAS_CORTOS = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]


def _opciones_fecha(periodo, dias):
    """[(etiqueta, fecha)] para elegir el dia o la semana a mirar, del mas
    reciente al mas viejo. Para una semana, la fecha es su ultimo dia con datos."""
    dias = sorted(set(dias), reverse=True)
    if periodo == "Día":
        return [(f"{DIAS_CORTOS[d.weekday()]} {d:%d/%m}", d) for d in dias]
    if periodo == "Semana":
        semanas = {}
        for d in dias:
            semanas.setdefault(kc.inicio_semana(d), d)
        return [(f"Semana del {l:%d/%m}", d) for l, d in semanas.items()]
    return []


def _selector_fecha(ctx, zona, estado, dias, al_cambiar):
    """Combo del dia (o semana) a mirar cuando el periodo es Día o Semana.
    Deja la fecha elegida en estado["fecha"] (None en Mes: rige el corte)."""
    for w in zona.winfo_children():
        w.destroy()
    estado["fecha"] = None
    ops = _opciones_fecha(estado["periodo"], dias)
    if not ops:
        return
    etiquetas, valores = [e for e, _ in ops], dict(ops)
    elegido = estado.setdefault("fecha_eleccion", {}).get(estado["periodo"])
    if elegido not in valores:
        elegido = etiquetas[0]
    estado["fecha"] = valores[elegido]
    cb = ctx.combobox_moderno(zona, values=etiquetas, state="readonly", width=15)
    cb.set(elegido)
    cb.pack(side="left")

    def elegir(_e):
        estado["fecha_eleccion"][estado["periodo"]] = cb.get()
        estado["fecha"] = valores[cb.get()]
        al_cambiar()
    cb.bind("<<ComboboxSelected>>", elegir)


def _filas_ranking_periodo(filas, rk_guardado=()):
    """Totales por agente de un periodo (datos_kpi.ranking_periodo) ->
    formato de _tabla_ranking, con los puestos de la regla vigente. Las
    rachas salen del ranking guardado del mes."""
    rachas = {r["usuario"].lower(): r for r in rk_guardado or []}
    out = []
    for f in filas:
        g = rachas.get(f["usuario"].lower(), {})
        out.append({"usuario": f["usuario"], "nombre": nombre_corto(f.get("nombre_agente")) or f["usuario"],
                    "tnps": f["tnps"], "tmg": f["tmg"], "encuestas": f["encuestas"], "llamadas": f["llamadas"],
                    "racha_tnps": g.get("racha_tnps"), "racha_tmg": g.get("racha_tmg")})
    kc.asignar_puestos(out)
    return out


def _filas_ranking_guardado(rk):
    """kpi_ranking (lo que lee el agente) -> formato de _tabla_ranking."""
    return [{"usuario": r["usuario"], "nombre": nombre_corto(r.get("nombre_agente")) or r["usuario"],
             "puesto": r["puesto"], "puesto_tnps": r.get("puesto_tnps"), "puesto_tmg": r.get("puesto_tmg"),
             "tnps": r.get("tnps"), "tmg": r.get("tmg_seg"), "encuestas": r.get("encuestas"),
             "llamadas": r.get("llamadas"), "racha_tnps": r.get("racha_tnps"), "racha_tmg": r.get("racha_tmg")}
            for r in rk]


def _texto_tnps(v):
    return kc.formato_tnps(v)


def _delta_tnps(v, obj):
    if v is None or obj is None:
        return "", None
    d = v - obj
    return (f"+{d:.1f} vs objetivo" if d >= 0 else f"{d:.1f} vs objetivo"), d >= 0


def _delta_tmg(v, obj):
    if v is None or obj is None:
        return "", None
    d = v - obj
    if d <= 0:
        return f"{int(round(-d))} s dentro del objetivo", True
    return f"+{int(round(d))} s sobre el objetivo", False


def _bloque_numero(parent, ctx, etiqueta, valor, nota="", ok=None, bg=None, nota2=""):
    C = ctx.C
    bg = bg or C["card"]
    f = tk.Frame(parent, bg=bg)
    _etiqueta_seccion(f, etiqueta, ctx, bg=bg).pack(anchor="w")
    _lbl(f, valor, ctx, ("Archivo ExtraBold", 20), bg=bg).pack(anchor="w")
    color = C["text_dim"] if ok is None else (C["accent"] if ok else C["warning_dim"])
    _lbl(f, nota, ctx, ("Archivo SemiBold", 9), color, bg=bg).pack(anchor="w")
    if nota2:
        _lbl(f, nota2, ctx, ("Archivo", 9), C["text_dim"], bg=bg).pack(anchor="w")
    return f


def _periodo_rango(periodo, ref):
    if periodo == "dia":
        return ref, ref
    if periodo == "semana":
        return kc.inicio_semana(ref), kc.inicio_semana(ref) + timedelta(days=6)
    ini = kc.inicio_mes(ref)
    fin = (date(ini.year + 1, 1, 1) if ini.month == 12 else date(ini.year, ini.month + 1, 1)) - timedelta(days=1)
    return ini, fin


def _serie_diaria(filas, desde, hasta, campo):
    """[(etiqueta, valor)] por dia del rango; campo 'tnps' o 'tmg'."""
    dias = kc.por_dia(filas)
    out = []
    d = desde
    nombres = ["Lu", "Ma", "Mi", "Ju", "Vi", "Sá", "Do"]
    while d <= hasta:
        a = kc.acumular(dias.get(d, []))
        etq = nombres[d.weekday()] if (hasta - desde).days <= 7 else str(d.day)
        out.append((etq, a[campo]))
        d += timedelta(days=1)
    return out


# -----------------------------------------------------
# AGENTE: Mi desempeno
# -----------------------------------------------------

def cargar_datos_agente(ctx, hoy=None, mes=None):
    """Lo que necesita el agente, leyendo solo lo suyo: su historia,
    objetivos de su campana, el ranking guardado del mes y sus medallas de
    ranking. mes: date del mes a mirar (None = el mes de los ultimos datos).
    Corre en un hilo."""
    hoy_real = hoy or date.today()
    hasta = _hasta_para_mes(mes, hoy_real)
    cli = ctx.cliente()
    filas = datos_kpi.listar_kpi(cli, hasta - timedelta(days=DIAS_HISTORIA), hasta, usuario=ctx.usuario)
    objetivos = datos_kpi.listar_objetivos(cli, ctx.campana) if ctx.campana else []
    meses = datos_kpi.meses_con_ranking(cli, ctx.campana) if ctx.campana else []
    # Mes a mostrar: el elegido o, por defecto, el ultimo con ranking de la
    # campana (asi un asesor SIN notas propias igual ve el ranking y el
    # resultado de la campana); si no hay ranking, el de sus ultimos datos.
    if mes is not None:
        mes_vista = kc.inicio_mes(mes)
    elif meses:
        mes_vista = meses[0]
    else:
        mes_vista = kc.inicio_mes(max([f["fecha"] for f in filas], default=hasta))
    rk = datos_kpi.ranking_mes(cli, ctx.campana, mes_vista) if ctx.campana else []
    propios = [f["fecha"] for f in filas if kc.inicio_mes(f["fecha"]) == mes_vista]
    corte_rk = max((r["corte"] for r in rk if r.get("corte")), default=None)
    ref = max(propios, default=None) or corte_rk or min(hasta, _fin_mes(mes_vista))
    logros_rk = [l for l in datos_kpi.logros_ranking(cli, usuario=ctx.usuario) if l[1] <= hasta]
    res = resumen_agente(ctx.usuario, [f for f in filas if f["fecha"] <= ref], objetivos, rk, logros_rk,
                         hasta, ref=ref)
    res["meses"] = meses
    res["sin_datos_mes"] = not propios
    try:
        dias = datos_kpi.dias_con_datos(cli, ctx.campana, mes_vista, _fin_mes(mes_vista)) if ctx.campana else []
    except Exception:
        dias = []
    res["dias_campana"] = [d for d in dias if d <= hasta] or sorted(set(propios))
    # Totales diarios de toda la campana (desde el lunes de la semana del dia 1,
    # para que la primera semana del mes salga completa): banda de campana del
    # periodo elegido y graficos cuando el asesor no tiene datos propios.
    try:
        res["campana_filas"] = datos_kpi.campana_diaria(cli, ctx.campana, kc.inicio_semana(mes_vista),
                                                        min(hasta, _fin_mes(mes_vista))) if ctx.campana else []
    except Exception:
        res["campana_filas"] = []
    return res


def reordenar_ranking_guardado(rk):
    """El ranking guardado en kpi_ranking trae los puestos calculados al
    cargar el reporte. Se recalculan aca con la regla vigente (volumen
    primero) a partir de TNPS, TMG, encuestas y llamadas, para que la
    pantalla siempre ordene igual aunque el reporte se haya cargado con una
    version anterior. El puesto de la semana anterior se conserva."""
    if not rk:
        return rk
    filas = [dict(r, tmg=r.get("tmg_seg")) for r in rk]
    kc.asignar_puestos(filas)
    for f in filas:
        f.pop("tmg", None)
    return filas


def resumen_agente(usuario, filas, objetivos_filas, rk, logros_rk, hoy, ref=None):
    """Calculos del agente (puro, sin UI): lo usan la pantalla y la vista principal."""
    obj = kr.Objetivos(objetivos_filas)
    rk = reordenar_ranking_guardado(rk)
    ref = ref or max([f["fecha"] for f in filas], default=hoy)
    mio = next((r for r in rk if r["usuario"].lower() == (usuario or "").lower()), None)
    logros = kr.medallas_agente(filas, usuario, obj, hoy) + list(logros_rk)
    return {"usuario": usuario, "filas": filas, "objetivos": obj, "ref": ref, "hoy": hoy,
            "rachas": kr.rachas(filas, usuario, obj, ref), "ranking": rk, "mio": mio,
            "logros": logros, "vitrina": kr.vitrina(logros),
            "campana_res": kc.resumen_campana_desde_ranking(rk) if rk else None}


def abrir_mi_desempeno(ctx):
    C = ctx.C
    win, cuerpo = _ventana(ctx, "Mi desempeño", 1120, 760)
    estado = {"periodo": "Semana", "direccion": "Total", "res": None, "rk_vista": "General", "mes": None}
    cab = tk.Frame(cuerpo, bg=C["bg"])
    cab.pack(fill="x", padx=18, pady=(14, 6))
    izq = tk.Frame(cab, bg=C["bg"])
    izq.pack(side="left")
    lbl_sub = _lbl(izq, "MI DESEMPEÑO", ctx, ("Archivo SemiBold", 9), C["text_dim"], bg=C["bg"])
    lbl_sub.pack(anchor="w")
    lbl_titulo = _lbl(izq, "TNPS y TMG", ctx, ("Archivo ExtraBold", 18), bg=C["bg"])
    lbl_titulo.pack(anchor="w")
    der = tk.Frame(cab, bg=C["bg"])
    der.pack(side="right")
    contenido = tk.Frame(cuerpo, bg=C["bg"])
    contenido.pack(fill="both", expand=True)
    aviso = _cargando(contenido, ctx)

    def repintar(*_):
        res = estado["res"]
        if res is None:
            return
        for w in contenido.winfo_children():
            w.destroy()
        _pintar_mi_desempeno(ctx, contenido, res, estado, lbl_titulo, lbl_sub)

    _segmentado(der, ctx, ["Total", "Entrante", "Saliente"], "Total",
                lambda v: (estado.update(direccion=v), repintar())).pack(side="right", padx=(8, 0))
    zona_fecha = tk.Frame(der, bg=C["bg"])

    def poner_fecha():
        if estado["res"] is not None:
            _selector_fecha(ctx, zona_fecha, estado, estado["res"].get("dias_campana", []), repintar)

    _segmentado(der, ctx, ["Día", "Semana", "Mes"], "Semana",
                lambda v: (estado.update(periodo=v), poner_fecha(), repintar())).pack(side="right")
    zona_fecha.pack(side="right", padx=(8, 8))
    zona_mes = tk.Frame(der, bg=C["bg"])
    zona_mes.pack(side="right")

    def cargar(mes=None):
        estado["mes"] = mes
        for w in contenido.winfo_children():
            w.destroy()
        aviso = _cargando(contenido, ctx)

        def listo(res):
            if not win.winfo_exists():
                return
            estado["res"] = res
            estado["rk_cache"] = {}
            if not zona_mes.winfo_children():
                _selector_mes(ctx, zona_mes, res.get("meses", []), res["ref"], cargar, C["bg"])
            poner_fecha()
            repintar()

        def fallo(e):
            if win.winfo_exists():
                aviso.configure(text=f"No se pudieron cargar tus datos: {e}")

        _en_hilo(ctx, lambda: cargar_datos_agente(ctx, mes=mes), listo, fallo)

    cargar()


def _pintar_mi_desempeno(ctx, cont, res, estado, lbl_titulo, lbl_sub):
    C = ctx.C
    periodo = {"Día": "dia", "Semana": "semana", "Mes": "mes"}[estado["periodo"]]
    direccion = None if estado["direccion"] == "Total" else estado["direccion"]
    filas = [f for f in res["filas"] if direccion is None or f["direccion"] == direccion]
    ref = res["ref"]
    if periodo != "mes" and estado.get("fecha"):
        ref = estado["fecha"]       # dia o semana elegidos en el selector de fecha
    sin_datos = res.get("sin_datos_mes", not res["filas"])
    if sin_datos and not res["ranking"]:
        _relato(cont, ctx, "Todavía no hay datos de TNPS y TMG de tu campaña. Aparecerán cuando tu "
                           "supervisor cargue el reporte del día.")
        return
    desde, hasta = _periodo_rango(periodo, ref)
    cfilas = [f for f in res.get("campana_filas", []) if direccion is None or f["direccion"] == direccion]
    propio_periodo = kc.acumular(kc.filtrar_periodo(filas, desde, min(hasta, ref)))
    # Sin datos propios en el mes, las tarjetas y graficos muestran la campana.
    de_campana = sin_datos and bool(cfilas)
    if de_campana:
        filas = cfilas
    act = kc.acumular(kc.filtrar_periodo(filas, desde, min(hasta, ref)))
    mes = kc.acumular(kc.filtrar_periodo(filas, kc.inicio_mes(ref), ref))
    obj_t, obj_m = res["objetivos"].para("" if de_campana else res["usuario"], ref)
    proy = None
    if periodo == "semana" and not de_campana:
        proy = kc.proyeccion_semana(kc.filtrar_periodo(filas, desde, ref),
                                    kc.filtrar_periodo(filas, kc.inicio_mes(ref), ref), ref)
    mio = res["mio"]
    sub = {"dia": f"Día {ref:%d/%m}", "semana": f"Semana del {desde:%d/%m} al {hasta:%d/%m}",
           "mes": f"{['Enero','Febrero','Marzo','Abril','Mayo','Junio','Julio','Agosto','Septiembre','Octubre','Noviembre','Diciembre'][ref.month-1]} {ref.year}"}[periodo]
    lbl_titulo.configure(text=sub)
    lbl_sub.configure(text=f"MI DESEMPEÑO · DATOS AL {ref:%d/%m/%Y}" + (f" · {direccion.upper()}S" if direccion else "")
                           + (" · DÍA EN CURSO" if kr.en_curso(ref) else ""))
    if sin_datos:
        _relato(cont, ctx, f"Todavía no tienes notas ni llamadas cargadas en {_nombre_mes(ref).lower()}. "
                           "Igual puedes ver cómo va tu campaña y el ranking del equipo: tus números "
                           "aparecerán cuando tengas atenciones en el reporte.")
    else:
        _relato(cont, ctx, kpi_relatos.relato_agente(periodo, act, obj_t, obj_m, proy,
                                                     mio["puesto"] if mio else None,
                                                     mio.get("puesto_semana_anterior") if mio else None))
    if not de_campana:
        _pintar_resultado_campana(ctx, cont, res, ref, propio_periodo, cfilas, periodo, desde, hasta)

    if not sin_datos or de_campana:
        quien = " de la campaña" if de_campana else ""
        fila_kpi = tk.Frame(cont, bg=C["bg"])
        fila_kpi.pack(fill="x", padx=18)
        fila_kpi.columnconfigure((0, 1), weight=1, uniform="kpi")

        # --- TNPS
        t = _tarjeta(fila_kpi, ctx)
        t.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        cab = tk.Frame(t, bg=C["card"])
        cab.pack(fill="x", padx=14, pady=(12, 4))
        _lbl(cab, "TNPS" + quien, ctx, ("Archivo ExtraBold", 13)).pack(side="left")
        _lbl(cab, f"Objetivo {kc.formato_tnps(obj_t)}" if obj_t is not None else "Sin objetivo",
             ctx, ctx.F["label"], C["text_dim"]).pack(side="right")
        nums = tk.Frame(t, bg=C["card"])
        nums.pack(fill="x", padx=14)
        nota, ok = _delta_tnps(act["tnps"], obj_t)
        _bloque_numero(nums, ctx, estado["periodo"], _texto_tnps(act["tnps"]), nota, ok).pack(side="left", expand=True, anchor="w")
        if proy:
            n2, ok2 = _delta_tnps(proy["tnps"], obj_t)
            _bloque_numero(nums, ctx, "Proyección cierre", _texto_tnps(proy["tnps"]),
                           "cumple" if ok2 else ("no cumple aún" if ok2 is False else ""), ok2).pack(side="left", expand=True, anchor="w")
        _bloque_numero(nums, ctx, "Mes acumulado", _texto_tnps(mes["tnps"]),
                       f"{mes['encuestas']} encuestas").pack(side="left", expand=True, anchor="w")
        detalle = (f"{act['promotores']} promotores · {act['neutros']} neutros · {act['detractores']} detractores "
                   f"({act['encuestas']} encuestas)")
        _lbl(t, detalle, ctx, ctx.F["small"], C["text_dim"]).pack(anchor="w", padx=14, pady=(6, 0))
        serie_desde, serie_hasta = (kc.inicio_semana(ref), kc.inicio_semana(ref) + timedelta(days=6)) \
            if periodo != "mes" else (desde, hasta)
        _grafico_barras(t, ctx, _serie_diaria(filas, serie_desde, min(serie_hasta, ref + timedelta(days=6)), "tnps"),
                        obj_t, False, FUEGO, "#F6C3A4")

        # --- TMG
        m = _tarjeta(fila_kpi, ctx)
        m.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        cab = tk.Frame(m, bg=C["card"])
        cab.pack(fill="x", padx=14, pady=(12, 4))
        _lbl(cab, "TMG" + quien, ctx, ("Archivo ExtraBold", 13)).pack(side="left")
        _lbl(cab, (f"Objetivo {kc.formato_hms(obj_m)} · menos es mejor") if obj_m is not None else "Sin objetivo",
             ctx, ctx.F["label"], C["text_dim"]).pack(side="right")
        nums = tk.Frame(m, bg=C["card"])
        nums.pack(fill="x", padx=14)
        nota, ok = _delta_tmg(act["tmg"], obj_m)
        _bloque_numero(nums, ctx, estado["periodo"], kc.formato_hms(act["tmg"]), nota, ok).pack(side="left", expand=True, anchor="w")
        if proy:
            n2, ok2 = _delta_tmg(proy["tmg"], obj_m)
            _bloque_numero(nums, ctx, "Proyección cierre", kc.formato_hms(proy["tmg"]),
                           "cumple" if ok2 else ("no cumple aún" if ok2 is False else ""), ok2).pack(side="left", expand=True, anchor="w")
        _bloque_numero(nums, ctx, "Mes acumulado", kc.formato_hms(mes["tmg"]),
                       f"{mes['llamadas']} llamadas").pack(side="left", expand=True, anchor="w")
        if periodo == "semana" and obj_m is not None and proy and proy.get("dias_restantes"):
            dias_mes = len({f["fecha"] for f in kc.filtrar_periodo(filas, kc.inicio_mes(ref), ref)}) or 1
            llam_rest = mes["llamadas"] / dias_mes * proy["dias_restantes"]
            nec = kc.tmg_necesario(kc.filtrar_periodo(filas, desde, ref), obj_m, llam_rest)
            txt = (f"Para cumplir: promedio de {kc.formato_hms(nec)} en los próximos {proy['dias_restantes']} días"
                   if nec else "Esta semana ya no alcanza el objetivo de TMG; la próxima arranca de cero.")
        else:
            txt = f"{act['llamadas']} llamadas con conversación"
        _lbl(m, txt, ctx, ctx.F["small"], C["text_dim"]).pack(anchor="w", padx=14, pady=(6, 0))
        _grafico_barras(m, ctx, _serie_diaria(filas, serie_desde, min(serie_hasta, ref + timedelta(days=6)), "tmg"),
                        obj_m, True, RAYO, "#BFD3FF", formato=lambda v: kc.formato_hms(v)[3:])

    # --- Ranking + rachas
    abajo = tk.Frame(cont, bg=C["bg"])
    abajo.pack(fill="x", padx=18, pady=(14, 4))
    abajo.columnconfigure(0, weight=3, uniform="ab")
    abajo.columnconfigure(1, weight=2, uniform="ab")
    r = _tarjeta(abajo, ctx)
    r.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
    rk = res["ranking"]
    # Mes: el ranking publicado. Semana y Dia: se arma del resumen de la
    # campana en ese rango (total entrantes + salientes), con la misma regla.
    rango_rk = None if periodo == "mes" else (desde, min(hasta, ref))
    del_periodo = {"mes": "del mes", "semana": "de la semana", "dia": "del día"}[periodo]
    cab_r = tk.Frame(r, bg=C["card"])
    cab_r.pack(fill="x", padx=14, pady=(12, 2))
    _lbl(cab_r, {"mes": f"Ranking de {_nombre_mes(ref)}", "semana": f"Ranking semana del {desde:%d/%m}",
                 "dia": f"Ranking del {ref:%d/%m}"}[periodo], ctx, ("Archivo ExtraBold", 13)).pack(side="left")
    zona_tabla = tk.Frame(r, bg=C["card"])

    def pintar_ranking(vista):
        estado["rk_vista"] = vista
        if not zona_tabla.winfo_exists():
            return
        for w in zona_tabla.winfo_children():
            w.destroy()
        racha = vista in ("Racha TNPS", "Racha TMG")
        nota = {"General": f"Puesto general {del_periodo} = promedio de tu puesto en TNPS y en TMG",
                "TNPS": f"Mejor TNPS {del_periodo} con más encuestas",
                "TMG": f"Menor TMG {del_periodo} con más llamadas recibidas",
                "Racha TNPS": "Días seguidos cumpliendo el TNPS objetivo, al corte del ranking del mes",
                "Racha TMG": "Días seguidos con TMG dentro del objetivo, al corte del ranking del mes"}[vista]
        _lbl(zona_tabla, nota, ctx, ctx.F["small"], C["text_dim"]).pack(anchor="w", padx=14, pady=(0, 6))
        if rango_rk is None or racha:
            filas_v = _filas_ranking_guardado(rk)
        else:
            cache = estado.setdefault("rk_cache", {})
            if rango_rk not in cache:
                aviso = _lbl(zona_tabla, "Cargando ranking...", ctx, ctx.F["label"], C["text_dim"])
                aviso.pack(anchor="w", padx=14, pady=(4, 12))

                def listo(filas_p):
                    cache[rango_rk] = filas_p
                    pintar_ranking(estado["rk_vista"])

                _en_hilo(ctx, lambda: _filas_ranking_periodo(
                             datos_kpi.ranking_periodo(ctx.cliente(), ctx.campana, *rango_rk), rk), listo,
                         lambda e: aviso.winfo_exists() and aviso.configure(text=f"No se pudo cargar el ranking: {e}"))
                return
            filas_v = cache[rango_rk]
        if not filas_v:
            _lbl(zona_tabla, "Nadie de la campaña tiene datos en este periodo.", ctx, ctx.F["label"],
                 C["text_dim"]).pack(anchor="w", padx=14, pady=(4, 12))
            return
        _tabla_ranking(ctx, zona_tabla, filas_v, vista, res["usuario"], alto=7)

    if rk or rango_rk:
        _segmentado(cab_r, ctx, VISTAS_RANKING, estado.get("rk_vista", "General"), pintar_ranking,
                    bg=C["card"]).pack(side="right")
        zona_tabla.pack(fill="both", expand=True)
        pintar_ranking(estado.get("rk_vista", "General"))
        mio = res["mio"] if rango_rk is None else None
        if mio and mio["puesto"] > 1:
            arriba = next((x for x in rk if x["puesto"] == mio["puesto"] - 1), None)
            txt = None
            if arriba:
                # Se nombra el indicador en el que de verdad esta por debajo
                if arriba["tnps"] is not None and mio["tnps"] is not None and arriba["tnps"] > mio["tnps"]:
                    txt = (f"Para alcanzar el puesto {arriba['puesto']} te faltan "
                           f"{arriba['tnps'] - mio['tnps']:.1f} puntos de TNPS.")
                elif arriba["tmg_seg"] is not None and mio["tmg_seg"] is not None and arriba["tmg_seg"] < mio["tmg_seg"]:
                    txt = (f"Para alcanzar el puesto {arriba['puesto']} necesitas bajar tu TMG "
                           f"{int(round(mio['tmg_seg'] - arriba['tmg_seg']))} s.")
            if txt:
                _lbl(r, txt, ctx, ctx.F["label"], C["text_dim"]).pack(anchor="w", padx=14, pady=(0, 12))
    else:
        _lbl(r, "El ranking aparece cuando el supervisor carga el reporte.", ctx, ctx.F["label"],
             C["text_dim"]).pack(anchor="w", padx=14, pady=(0, 12))

    rc = _tarjeta(abajo, ctx)
    rc.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
    _lbl(rc, "Mis rachas", ctx, ("Archivo ExtraBold", 13)).pack(anchor="w", padx=14, pady=(12, 6))
    pintar_rachas(ctx, rc, res["rachas"], bg=C["card"])

    # --- Vitrina de medallas
    v = _tarjeta(cont, ctx, fill="x", padx=18, pady=(14, 18))
    fila_v = tk.Frame(v, bg=C["card"])
    fila_v.pack(fill="x", padx=14, pady=(12, 2))
    _lbl(fila_v, "Mis medallas", ctx, ("Archivo ExtraBold", 13)).pack(side="left")
    ctx.boton_moderno(fila_v, "Ver vitrina y cómo ganarlas", lambda: abrir_mis_medallas(ctx, res),
                      primario=False, ancho=24).pack(side="right")
    _lbl(v, "Las grises con candado todavía no las ganas. En la vitrina ves cómo ganar cada una y cuánto te falta.",
         ctx, ctx.F["small"], C["text_dim"]).pack(anchor="w", padx=14)
    pintar_vitrina(ctx, v, res["vitrina"])


def _pintar_resultado_campana(ctx, cont, res, ref, propio, cfilas=None, periodo="mes", desde=None, hasta=None):
    """Banda con el TNPS y TMG de toda la campana en el periodo elegido (dia,
    semana o mes) frente al objetivo, y la comparacion con el propio agente
    en ese mismo periodo: que todo el equipo sepa como va la campana. Sin los
    totales diarios de la campana, usa el ranking publicado del mes."""
    C = ctx.C
    if cfilas:
        fs = kc.filtrar_periodo(cfilas, desde, min(hasta, ref))
        cres = dict(kc.acumular(fs), corte=max((f["fecha"] for f in fs), default=None))
    else:
        periodo = "mes"
        cres = res.get("campana_res")
    if not cres or (cres["tnps"] is None and cres["tmg"] is None):
        return
    obj_t, obj_m = res["objetivos"].para("", ref)
    caja = _tarjeta(cont, ctx, fill="x", padx=18, pady=(0, 10))
    fila = tk.Frame(caja, bg=C["card"])
    fila.pack(fill="x", padx=14, pady=10)
    izq = tk.Frame(fila, bg=C["card"])
    izq.pack(side="left", fill="x", expand=True)
    corte = cres.get("corte")
    cuando = {"dia": f"día {ref:%d/%m}", "semana": f"semana del {desde:%d/%m}" if desde else "semana",
              "mes": _nombre_mes(ref)}[periodo]
    _etiqueta_seccion(izq, f"Resultado de toda la campaña · {cuando}"
                      + (f" · al {corte:%d/%m}" if hasattr(corte, "day") and periodo != "dia" else ""),
                      ctx).pack(anchor="w")
    frases = []
    if cres["tnps"] is not None and obj_t is not None:
        d = cres["tnps"] - obj_t
        frases.append(f"TNPS {d:+.1f} vs objetivo" if abs(d) >= 0.05 else "TNPS justo en el objetivo")
    if cres["tmg"] is not None and obj_m is not None:
        d = cres["tmg"] - obj_m
        frases.append(f"TMG {int(round(abs(d)))} s {'sobre' if d > 0 else 'dentro del'} objetivo")
    texto = " · ".join(frases) or "Sin objetivo de campaña cargado."
    tu = []
    if propio["tnps"] is not None and cres["tnps"] is not None:
        tu.append(f"tu TNPS {'suma' if propio['tnps'] >= cres['tnps'] else 'resta'} al de la campaña")
    if propio["tmg"] is not None and cres["tmg"] is not None:
        tu.append(f"tu TMG {'ayuda a bajar' if propio['tmg'] <= cres['tmg'] else 'sube'} el de la campaña")
    en = {"dia": "Este día", "semana": "Esta semana", "mes": "Este mes"}[periodo]
    _lbl(izq, texto + (f". {en} {' y '.join(tu)}." if tu else ""), ctx, ctx.F["label"], C["text_dim"],
         wraplength=520, justify="left").pack(anchor="w")
    der = tk.Frame(fila, bg=C["card"])
    der.pack(side="right")
    for etq, val, nota, ok in (
            ("TNPS campaña", kc.formato_tnps(cres["tnps"]),
             f"objetivo {kc.formato_tnps(obj_t)} · {cres['encuestas']:,} encuestas" if obj_t is not None
             else f"{cres['encuestas']:,} encuestas", kc.cumple_tnps(cres["tnps"], obj_t)),
            ("TMG campaña", kc.formato_hms(cres["tmg"]),
             f"objetivo {kc.formato_hms(obj_m)} · {cres['llamadas']:,} llamadas" if obj_m is not None
             else f"{cres['llamadas']:,} llamadas", kc.cumple_tmg(cres["tmg"], obj_m))):
        _bloque_numero(der, ctx, etq, val, nota, ok).pack(side="left", padx=(18, 0))


def pintar_rachas(ctx, parent, rachas, bg, compacto=False):
    """Bloque de rachas (dias / semanas / meses) de TNPS y TMG + tira de 7
    dias. compacto=True: version angosta para la columna derecha de la
    vista principal."""
    C = ctx.C
    tam_ico, tam_num, pad_caja, celda = (22, 11, 5, 14) if compacto else (30, 13, 8, 20)
    for clave, titulo, col, claro in (("tnps", "TNPS", FUEGO, FUEGO_CLARO), ("tmg", "TMG", RAYO, RAYO_CLARO)):
        fila = tk.Frame(parent, bg=bg)
        fila.pack(fill="x", padx=8 if compacto else 12, pady=2 if compacto else 3)
        ico = medallas.imagen(ctx.base_dir, "tnps_chispa" if clave == "tnps" else "tmg_agil", tam_ico)
        lbl_ico = tk.Label(fila, image=ico, bg=bg)
        lbl_ico.image = ico
        lbl_ico.pack(side="left", padx=(0, 4))
        _lbl(fila, titulo, ctx, ("Archivo ExtraBold", 9 if compacto else 10), bg=bg, width=5 if compacto else None,
             anchor="w").pack(side="left", padx=(0, 4))
        for k, nombre in (("dias", "días"), ("semanas", "sem."), ("meses", "meses")):
            caja = tk.Frame(fila, bg=claro)
            caja.pack(side="left", padx=2)
            tk.Label(caja, text=str(rachas[clave][k]), bg=claro, fg=col,
                     font=("Archivo ExtraBold", tam_num)).pack(padx=pad_caja)
            tk.Label(caja, text=nombre, bg=claro, fg=col, font=("Archivo", 7)).pack(padx=pad_caja, pady=(0, 2))
    tira = tk.Frame(parent, bg=bg)
    tira.pack(fill="x", padx=8 if compacto else 12, pady=(6, 6 if compacto else 10))
    _lbl(tira, "7 días" if compacto else "Últimos 7 días", ctx, ctx.F["small"], C["text_dim"],
         bg=bg).pack(side="left", padx=(0, 6))
    for d in rachas["ultimos_dias"]:
        cv = tk.Canvas(tira, width=celda, height=celda, bg=bg, highlightthickness=0)
        cv.pack(side="left", padx=1)
        t, m = d["tnps"], d["tmg"]
        a, b = 2, celda - 2
        if t is None and m is None:
            cv.create_rectangle(a, a, b, b, fill=C["border"], width=0)
        else:
            cv.create_polygon(a, a, b, a, a, b, fill=FUEGO if t else ("#FFFFFF" if t is False else C["border"]),
                              outline=C["border"])
            cv.create_polygon(b, a, b, b, a, b, fill=RAYO if m else ("#FFFFFF" if m is False else C["border"]),
                              outline=C["border"])
        if d.get("en_curso") and (t is not None or m is not None):
            cv.create_rectangle(a - 1, a - 1, b + 1, b + 1, outline=C["text"], dash=(2, 2))
    hay_hoy = any(d.get("en_curso") and (d["tnps"] is not None or d["tmg"] is not None) for d in rachas["ultimos_dias"])
    if not compacto:
        _lbl(tira, "gris = descanso", ctx, ctx.F["small"], C["text_muted"], bg=bg).pack(side="left", padx=6)
        if hay_hoy:
            _lbl(parent, "Punteado = hoy, en curso: suma o corta la racha recién cuando cierra el día.", ctx,
                 ctx.F["small"], C["text_muted"], bg=bg).pack(anchor="w", padx=12, pady=(0, 8))


def pintar_vitrina(ctx, parent, vitrina, tam=72):
    """Las 10 medallas: ganadas con brillo animado y contador; las demas grises."""
    C = ctx.C
    grilla = tk.Frame(parent, bg=C["card"])
    grilla.pack(fill="x", padx=14, pady=(8, 14))
    animaciones = []
    for i, (mid, nombre_m, desc, _ind) in enumerate(kr.MEDALLAS):
        celda = tk.Frame(grilla, bg=C["card"])
        celda.grid(row=0, column=i, padx=4, sticky="n")
        grilla.columnconfigure(i, weight=1)
        lbl = tk.Label(celda, bg=C["card"])
        lbl.pack()
        info = vitrina.get(mid)
        if info:
            animaciones.append(medallas.MedallaAnimada(lbl, ctx.base_dir, mid, tam, "brillo"))
        else:
            img = medallas.imagen(ctx.base_dir, mid, tam, bloqueada=True)
            lbl.configure(image=img)
            lbl.image = img
        tk.Label(celda, text=nombre_m, bg=C["card"], fg=C["text"] if info else C["text_muted"],
                 font=("Archivo SemiBold", 8), wraplength=tam + 16).pack()
        if info and info["veces"] > 1:
            tk.Label(celda, text=f"x{info['veces']}", bg=C["card"], fg=C["accent"],
                     font=("Archivo ExtraBold", 8)).pack()
        _tooltip(lbl, ctx, desc)
    parent.animaciones_medallas = animaciones
    return grilla


def abrir_mis_medallas(ctx, res=None):
    """Vitrina completa del agente: las 10 medallas, ganadas (con brillo y
    cuantas veces) o bloqueadas, con como se gana cada una y cuanto le
    falta hoy. res: resumen_agente() ya cargado, o None para leerlo."""
    C = ctx.C
    win, cuerpo = _ventana(ctx, "Mis medallas", 1140, 780)
    cab = tk.Frame(cuerpo, bg=C["bg"])
    cab.pack(fill="x", padx=18, pady=(14, 6))
    lbl_sub = _lbl(cab, "MIS MEDALLAS", ctx, ("Archivo SemiBold", 9), C["text_dim"], bg=C["bg"])
    lbl_sub.pack(anchor="w")
    lbl_titulo = _lbl(cab, "Vitrina de medallas", ctx, ("Archivo ExtraBold", 18), bg=C["bg"])
    lbl_titulo.pack(anchor="w")
    contenido = tk.Frame(cuerpo, bg=C["bg"])
    contenido.pack(fill="both", expand=True)
    aviso = _cargando(contenido, ctx)

    def pintar(r):
        if not win.winfo_exists():
            return
        for w in contenido.winfo_children():
            w.destroy()
        _pintar_mis_medallas(ctx, contenido, r, lbl_sub, lbl_titulo)

    if res is not None:
        pintar(res)
    else:
        _en_hilo(ctx, lambda: cargar_datos_agente(ctx), pintar,
                 lambda e: win.winfo_exists() and aviso.configure(text=f"No se pudieron cargar tus medallas: {e}"))
    return win


def _pintar_mis_medallas(ctx, cont, res, lbl_sub, lbl_titulo):
    C = ctx.C
    vit = res["vitrina"]
    prog = kr.progreso_medallas(res["filas"], res["usuario"], res["objetivos"], res["ref"], res.get("mio"))
    ganadas = sum(1 for m in kr.MEDALLAS if m[0] in vit)
    total_logros = sum(v["veces"] for v in vit.values())
    lbl_titulo.configure(text=f"Tienes {ganadas} de {len(kr.MEDALLAS)} medallas")
    lbl_sub.configure(text=f"MIS MEDALLAS · {total_logros} LOGRO{'S' if total_logros != 1 else ''} EN TOTAL"
                           f" · DATOS AL {res['ref']:%d/%m/%Y}")
    # La que esta mas cerca (sin ganar) va en el relato, para dar un paso concreto
    en_camino = [mid for mid, p in prog.items() if mid not in vit and (p["avance"] or 0) >= 1]
    cerca = sorted(((p["avance"], mid) for mid, p in prog.items()
                    if mid not in vit and p["avance"] is not None and p["avance"] < 1), reverse=True)
    frases = []
    if en_camino:
        nombres = [medallas.nombre(m) for m in en_camino]
        lista = nombres[0] if len(nombres) == 1 else ", ".join(nombres[:-1]) + " y " + nombres[-1]
        frases.append(f"Vas en camino de desbloquear {lista}: mantén el ritmo hasta el cierre.")
    if cerca:
        mid = cerca[0][1]
        frases.append(f"La siguiente más cercana es {medallas.nombre(mid)}: {prog[mid]['texto']}")
    if frases:
        _relato(cont, ctx, " ".join(frases))
    elif ganadas == len(kr.MEDALLAS):
        _relato(cont, ctx, "¡Tienes todas las medallas! Cada semana y cada mes puedes volver a ganarlas.")
    grilla = tk.Frame(cont, bg=C["bg"])
    grilla.pack(fill="both", expand=True, padx=14, pady=(4, 18))
    columnas = 5
    for c in range(columnas):
        grilla.columnconfigure(c, weight=1, uniform="med")
    animaciones = []
    # primero las ganadas, despues las bloqueadas de la mas cercana a la mas lejana
    orden = sorted(kr.MEDALLAS, key=lambda m: (m[0] not in vit,
                                                -(prog.get(m[0], {}).get("avance") or 0)))
    for i, (mid, nombre_m, _desc, _ind) in enumerate(orden):
        info = vit.get(mid)
        p = prog.get(mid, {})
        bg = C["card"]
        tarjeta = _tarjeta(grilla, ctx, borde=C["accent"] if info else None)
        tarjeta.grid(row=i // columnas, column=i % columnas, sticky="nsew", padx=5, pady=5)
        lbl_img = tk.Label(tarjeta, bg=bg)
        lbl_img.pack(pady=(12, 2))
        if info:
            animaciones.append(medallas.MedallaAnimada(lbl_img, ctx.base_dir, mid, 96, "brillo"))
        else:
            img = medallas.imagen(ctx.base_dir, mid, 96, bloqueada=True)
            lbl_img.configure(image=img)
            lbl_img.image = img
        _lbl(tarjeta, nombre_m, ctx, ("Archivo ExtraBold", 11), bg=bg).pack()
        if info:
            estado = f"Ganada ×{info['veces']} · última {info['ultima']:%d/%m}"
            _lbl(tarjeta, estado, ctx, ("Archivo SemiBold", 9), C["accent"], bg=bg).pack()
        else:
            _lbl(tarjeta, "Bloqueada", ctx, ("Archivo SemiBold", 9), C["text_muted"], bg=bg).pack()
        _lbl(tarjeta, "CÓMO SE GANA", ctx, ("Archivo SemiBold", 7), C["text_dim"], bg=bg).pack(
            anchor="w", padx=12, pady=(8, 0))
        _lbl(tarjeta, p.get("como", ""), ctx, ("Archivo", 9), bg=bg, wraplength=180, justify="left",
             anchor="w").pack(anchor="w", fill="x", padx=12)
        _lbl(tarjeta, "TU AVANCE", ctx, ("Archivo SemiBold", 7), C["text_dim"], bg=bg).pack(
            anchor="w", padx=12, pady=(8, 0))
        if p.get("avance") is not None:
            color = C["accent"] if (p["avance"] >= 1 or info) else FUEGO
            _barra_progreso(tarjeta, ctx, p["avance"], color, bg).pack(fill="x", padx=12, pady=(2, 2))
        _lbl(tarjeta, p.get("texto", ""), ctx, ("Archivo", 9), C["text_dim"], bg=bg, wraplength=180,
             justify="left", anchor="w").pack(anchor="w", fill="x", padx=12, pady=(0, 12))
    cont.animaciones_medallas = animaciones


def _tooltip(widget, ctx, texto):
    estado = {"tip": None}

    def mostrar(e):
        if estado["tip"] is not None:
            return
        tip = tk.Toplevel(widget)
        tip.wm_overrideredirect(True)
        tip.geometry(f"+{e.x_root + 12}+{e.y_root + 12}")
        tk.Label(tip, text=texto, bg=ctx.C["text"], fg="#FFFFFF", font=("Archivo", 9),
                 padx=8, pady=4, wraplength=240, justify="left").pack()
        estado["tip"] = tip

    def ocultar(_e):
        if estado["tip"] is not None:
            estado["tip"].destroy()
            estado["tip"] = None
    widget.bind("<Enter>", mostrar)
    widget.bind("<Leave>", ocultar)


# -----------------------------------------------------
# VISTA PRINCIPAL DEL AGENTE: etiquetas del encabezado y "Mis rachas"
# -----------------------------------------------------

def pintar_etiquetas_encabezado(ctx, frame, res, al_click):
    """Etiquetas chicas del encabezado: racha TNPS, racha TMG y puesto."""
    C = ctx.C
    for w in frame.winfo_children():
        w.destroy()
    ra = res["rachas"]

    def _chip(img_id, texto, bg, fg):
        f = tk.Frame(frame, bg=bg, cursor="hand2")
        f.pack(side="left", padx=3)
        if img_id:
            img = medallas.imagen(ctx.base_dir, img_id, 22)
            li = tk.Label(f, image=img, bg=bg, cursor="hand2")
            li.image = img
            li.pack(side="left", padx=(4, 2), pady=2)
        lt = tk.Label(f, text=texto, bg=bg, fg=fg, font=("Archivo SemiBold", 9), cursor="hand2")
        lt.pack(side="left", padx=(2, 10), pady=4)
        for w in (f, lt) + ((li,) if img_id else ()):
            w.bind("<Button-1>", lambda _e: al_click())
    _chip("tnps_chispa", f"{ra['tnps']['dias']} TNPS", FUEGO_CLARO, FUEGO_OSCURO)
    _chip("tmg_agil", f"{ra['tmg']['dias']} TMG", RAYO_CLARO, RAYO)
    mio = res["mio"]
    if mio:
        txt = f"Ranking {mio['puesto']}.º"
        prev = mio.get("puesto_semana_anterior")
        if prev and prev > mio["puesto"]:
            txt += f" ▲{prev - mio['puesto']}"
        _chip(None, txt, C["accent_dark"], C["accent_dim"])
    cres = res.get("campana_res")
    if cres and (cres["tnps"] is not None or cres["tmg"] is not None):
        _chip(None, f"Campaña: TNPS {kc.formato_tnps(cres['tnps'])} · TMG {kc.formato_hms(cres['tmg'])}",
              C["card_alt"], C["text"])


def pintar_tarjeta_mis_rachas(ctx, parent, res, al_click):
    """Contenido de la seccion 'Mis rachas' de la columna derecha."""
    C = ctx.C
    for w in parent.winfo_children():
        w.destroy()
    pintar_rachas(ctx, parent, res["rachas"], bg=C["card"], compacto=True)
    pie = tk.Frame(parent, bg=C["card"])
    pie.pack(fill="x", padx=12, pady=(0, 6))
    enlace = tk.Label(pie, text="Ver mi desempeño →", bg=C["card"], fg=C["accent"],
                      font=("Archivo SemiBold", 8), cursor="hand2")
    enlace.pack(side="right")
    enlace.bind("<Button-1>", lambda _e: al_click())
    vit = res.get("vitrina") or {}
    medallas_lbl = tk.Label(pie, text=f"Mis medallas ({sum(1 for m in kr.MEDALLAS if m[0] in vit)}/{len(kr.MEDALLAS)}) →",
                            bg=C["card"], fg=C["accent"], font=("Archivo SemiBold", 8), cursor="hand2")
    medallas_lbl.pack(side="left")
    medallas_lbl.bind("<Button-1>", lambda _e: abrir_mis_medallas(ctx, res))


def mostrar_desbloqueos(ctx, res, vistos, guardar_vistos):
    """Popup con la animacion de desbloqueo de las medallas nuevas (hasta 3,
    de la mas reciente a la mas vieja). Las marca como vistas."""
    nuevos = medallas.logros_nuevos(res["logros"], vistos)
    if not nuevos:
        return
    for l in nuevos:
        vistos.add(medallas.clave_logro(*l))
    guardar_vistos(vistos)
    mostrar = list(reversed(nuevos))[:3]
    C = ctx.C
    win = tk.Toplevel(ctx.root)
    win.title("¡Nueva medalla! - MDY Call Reminder")
    win.configure(bg=C["bg"])
    ctx.configurar_ventana(win, 460, 420, centrar_en=ctx.root)
    estado = {"i": 0, "anim": None}
    lbl_img = tk.Label(win, bg=C["bg"])
    lbl_img.pack(pady=(14, 0))
    lbl_t = tk.Label(win, text="", bg=C["bg"], fg=C["text"], font=("Archivo ExtraBold", 16))
    lbl_t.pack()
    lbl_d = tk.Label(win, text="", bg=C["bg"], fg=C["text_dim"], font=("Archivo", 10), wraplength=380)
    lbl_d.pack(pady=(4, 10))
    pie = tk.Frame(win, bg=C["bg"])
    pie.pack(pady=(0, 14))

    def siguiente():
        if estado["i"] >= len(mostrar):
            win.destroy()
            return
        mid, fecha = mostrar[estado["i"]]
        estado["i"] += 1
        lbl_t.configure(text=f"¡Ganaste {medallas.nombre(mid)}!")
        lbl_d.configure(text=f"{medallas.descripcion(mid)} · {fecha:%d/%m/%Y}")
        # Detener la animacion de la medalla anterior: si sigue corriendo,
        # sus cuadros se pisan con los de la nueva sobre el mismo label.
        if estado["anim"] is not None:
            estado["anim"].detener()
        estado["anim"] = medallas.MedallaAnimada(lbl_img, ctx.base_dir, mid, 192, "desbloqueo")
    texto_btn = "Siguiente" if len(mostrar) > 1 else "¡Genial!"
    ctx.boton_moderno(pie, texto_btn, siguiente, primario=True, ancho=16).pack()
    siguiente()


# -----------------------------------------------------
# SUPERVISOR: Cargar reporte
# -----------------------------------------------------

def abrir_carga_reporte(ctx):
    C = ctx.C
    win, cuerpo = _ventana(ctx, "Cargar reporte TNPS y TMG", 1080, 760)
    ctx.encabezado_ventana(cuerpo, "upload", "Cargar el reporte de trazabilidad",
                           "Se guardan los días que trae el archivo. Volver a cargar un día lo reemplaza, no lo duplica.",
                           bg=C["bg"])
    campanas = ctx.campanas_permitidas() or []
    estado = {"res": None, "campana": campanas[0] if campanas else None}

    # 1) campana (solo las asignadas) + archivo
    t1 = _tarjeta(cuerpo, ctx, fill="x", padx=18, pady=(8, 8))
    fila = tk.Frame(t1, bg=C["card"])
    fila.pack(fill="x", padx=14, pady=12)
    _lbl(fila, "Campaña a cargar", ctx, ctx.F["label_bold"]).pack(side="left")
    combo = ctx.combobox_moderno(fila, values=campanas, state="readonly", width=26)
    if estado["campana"]:
        combo.set(estado["campana"])
    combo.pack(side="left", padx=10)
    combo.bind("<<ComboboxSelected>>", lambda _e: (estado.update(campana=combo.get()), refrescar_vista()))
    if not campanas:
        _lbl(fila, "No tienes campañas asignadas.", ctx, ctx.F["label"], C["danger"]).pack(side="left")
    lbl_archivo = _lbl(fila, "Ningún archivo elegido", ctx, ctx.F["label"], C["text_dim"])
    ctx.boton_moderno(fila, "Elegir reporte (.xls)", lambda: elegir(), primario=False, ancho=20,
                      icono="upload").pack(side="right")
    lbl_archivo.pack(side="right", padx=10)
    lbl_aviso_campana = _lbl(t1, "", ctx, ctx.F["label_bold"], C["warning_dim"], wraplength=980, justify="left")

    # 2) vista previa
    t2 = _tarjeta(cuerpo, ctx, fill="both", expand=True, padx=18, pady=8)
    cab2 = tk.Frame(t2, bg=C["card"])
    cab2.pack(fill="x", padx=14, pady=(12, 4))
    _lbl(cab2, "Vista previa por agente", ctx, ("Archivo ExtraBold", 12)).pack(side="left")
    lbl_resumen = _lbl(cab2, "", ctx, ctx.F["label"], C["text_dim"])
    lbl_resumen.pack(side="right")
    zona_tabla = tk.Frame(t2, bg=C["card"])
    zona_tabla.pack(fill="both", expand=True)
    lbl_adv = _lbl(t2, "", ctx, ctx.F["small"], C["warning_dim"], justify="left", wraplength=980)
    lbl_adv.pack(anchor="w", padx=14, pady=(0, 10))

    # 3) objetivos de la semana
    t3 = _tarjeta(cuerpo, ctx, fill="x", padx=18, pady=8)
    # Los objetivos rigen desde la semana del primer dia del reporte elegido
    # (sin reporte, desde esta semana).
    def _lunes_objetivo():
        res = estado.get("res")
        return kc.inicio_semana(res.fechas[0] if res is not None and res.fechas else date.today())
    lbl_titulo_obj = _lbl(t3, "", ctx, ("Archivo ExtraBold", 12))
    lbl_titulo_obj.pack(anchor="w", padx=14, pady=(12, 6))

    def _titulo_objetivos():
        lbl_titulo_obj.configure(text=f"Objetivos desde la semana del {_lunes_objetivo():%d/%m/%Y} "
                                      f"(para toda la campaña)")
    _titulo_objetivos()
    fobj = tk.Frame(t3, bg=C["card"])
    fobj.pack(fill="x", padx=14, pady=(0, 12))
    _lbl(fobj, "TNPS objetivo", ctx, ctx.F["label_bold"]).pack(side="left")
    e_tnps = ctx.campo_entry_moderno(fobj, ancho=8, fondo_blanco=True)
    e_tnps.pack(side="left", padx=(6, 18))
    _lbl(fobj, "TMG objetivo (mm:ss)", ctx, ctx.F["label_bold"]).pack(side="left")
    e_tmg = ctx.campo_entry_moderno(fobj, ancho=8, fondo_blanco=True)
    e_tmg.pack(side="left", padx=6)
    lbl_obj = _lbl(fobj, "", ctx, ctx.F["small"], C["text_dim"])
    lbl_obj.pack(side="left", padx=10)

    pie = tk.Frame(cuerpo, bg=C["bg"])
    pie.pack(fill="x", padx=18, pady=(4, 18))
    btn_guardar = ctx.boton_moderno(pie, "Guardar", lambda: guardar(), primario=True, ancho=30, icono="check")
    btn_guardar.pack(side="right")
    lbl_estado = _lbl(pie, "", ctx, ctx.F["label_bold"], C["accent"], bg=C["bg"])
    lbl_estado.pack(side="right", padx=12)

    def cargar_objetivos():
        camp = estado["campana"]
        if not camp:
            return

        def trabajo():
            return kr.Objetivos(datos_kpi.listar_objetivos(ctx.cliente(), camp)).para("", _lunes_objetivo())

        def listo(obj):
            if not win.winfo_exists():
                return
            t, m = obj
            e_tnps.delete(0, "end")
            e_tmg.delete(0, "end")
            if t is not None:
                e_tnps.insert(0, f"{t:g}")
            if m is not None:
                e_tmg.insert(0, kc.formato_hms(m)[3:])
            lbl_obj.configure(text="Vigentes" if t is not None else "Sin objetivos todavía")
        _en_hilo(ctx, trabajo, listo)

    def refrescar_vista():
        _titulo_objetivos()
        cargar_objetivos()
        res = estado["res"]
        lbl_aviso_campana.pack_forget()
        if res is None:
            return
        alias = estado.get("alias")
        if alias and estado["campana"] and alias.lower() != estado["campana"].lower():
            lbl_aviso_campana.configure(text=f"Atención: el reporte dice '{res.campana_reporte}', que corresponde "
                                             f"a {alias}, pero elegiste {estado['campana']}. Revisa antes de guardar.")
            lbl_aviso_campana.pack(anchor="w", padx=14, pady=(0, 12))
        for w in zona_tabla.winfo_children():
            w.destroy()
        conocidos = estado.get("conocidos", {})
        filas_t = []
        for a in res.resumen_por_agente():
            existe = a["usuario"].lower() in conocidos
            filas_t.append({"usuario": a["usuario"], "nombre": a["nombre"], "promotores": a["promotores"],
                            "neutros": a["neutros"], "detractores": a["detractores"],
                            "tnps": kc.formato_tnps(a["tnps"]), "llamadas": a["llamadas"],
                            "tmg": kc.formato_hms(a["tmg"]),
                            "estado": "OK" if existe else "Usuario no existe en el app", "_ok": existe})
        _tabla(zona_tabla, ctx, [("usuario", "Usuario"), ("nombre", "Agente"), ("promotores", "Prom."),
                                 ("neutros", "Neutros"), ("detractores", "Detr."), ("tnps", "TNPS"),
                                 ("llamadas", "Llamadas"), ("tmg", "TMG"), ("estado", "Estado")], filas_t,
               alto=10, resaltar=lambda f: None if f["_ok"] else "alerta",
               anchos={"usuario": 80, "nombre": 220, "promotores": 60, "neutros": 60, "detractores": 60,
                       "tnps": 60, "llamadas": 70, "tmg": 75, "estado": 220})
        tot = kc.acumular(res.filas_diarias)
        fechas = res.fechas
        lbl_resumen.configure(text=f"{len(res.agentes)} agentes · {tot['encuestas']} encuestas · "
                                   f"{tot['llamadas']} llamadas · {fechas[0]:%d/%m} al {fechas[-1]:%d/%m}")
        lbl_adv.configure(text="  ".join(res.advertencias))
        lbl_estado.configure(text=f"Se guardarán {len(fechas)} día(s) de {len(res.agentes)} agentes en "
                                  f"{estado['campana']}.", fg=C["text_dim"])

    def elegir():
        ruta = ctx.filedialog.askopenfilename(parent=win, title="Elegir Report De Trazabilidad(BPO)",
                                              filetypes=[("Excel", "*.xls *.xlsx"), ("Todos", "*.*")])
        if not ruta:
            return
        lbl_archivo.configure(text="Leyendo...")

        def trabajo():
            res = kpi_importador.leer_reporte(ruta)
            cli = ctx.cliente()
            alias = datos_kpi.campana_de_reporte(cli, res.campana_reporte)
            conocidos = {u.lower(): n for u, n in ctx.agentes_conocidos(estado["campana"]).items()}
            return res, alias, conocidos

        def listo(r):
            if not win.winfo_exists():
                return
            res, alias, conocidos = r
            estado.update(res=res, alias=alias, conocidos=conocidos)
            if alias and alias in campanas and alias != estado["campana"]:
                estado["campana"] = alias      # el reporte dice de que campana es: se propone
                combo.set(alias)
            lbl_archivo.configure(text=res.archivo)
            refrescar_vista()

        def fallo(e):
            if win.winfo_exists():
                lbl_archivo.configure(text="Ningún archivo elegido")
                ctx.messagebox.showerror("No se pudo leer el reporte", str(e), parent=win)
        _en_hilo(ctx, trabajo, listo, fallo)

    def _leer_objetivos():
        t_txt, m_txt = e_tnps.get().strip(), e_tmg.get().strip()
        t = m = None
        if t_txt:
            t = float(t_txt.replace(",", "."))
        if m_txt:
            partes = [int(p) for p in m_txt.split(":")]
            m = partes[0] * 60 + partes[1] if len(partes) == 2 else partes[0] * 3600 + partes[1] * 60 + partes[2]
        return t, m

    def guardar():
        res, camp = estado["res"], estado["campana"]
        try:
            obj_t, obj_m = _leer_objetivos()
        except (ValueError, IndexError):
            ctx.messagebox.showerror("Objetivos", "Revisa los objetivos: TNPS es un número y TMG va como mm:ss.",
                                     parent=win)
            return
        if not camp:
            ctx.messagebox.showerror("Campaña", "Elige la campaña a cargar.", parent=win)
            return
        if res is None and obj_t is None and obj_m is None:
            ctx.messagebox.showinfo("Nada que guardar", "Elige un reporte o fija los objetivos.", parent=win)
            return
        alias = estado.get("alias")
        if res is not None and alias and alias.lower() != camp.lower():
            if not ctx.messagebox.askyesno("Campaña distinta",
                                           f"El reporte parece ser de {alias} y lo vas a cargar en {camp}. ¿Continuar?",
                                           parent=win):
                return
        lbl_estado.configure(text="Guardando...", fg=C["text_dim"])

        lunes = _lunes_objetivo()

        def trabajo():
            cli = ctx.cliente()
            msgs = []
            if obj_t is not None or obj_m is not None:
                datos_kpi.guardar_objetivo(cli, camp, lunes, obj_t, obj_m, actualizado_por=ctx.usuario)
                msgs.append("Objetivos guardados.")
            if res is not None:
                ok, m = datos_kpi.guardar_reporte(cli, camp, res.filas_diarias, res.archivo, ctx.usuario)
                msgs.append(m)
                if not ok:
                    return False, " ".join(msgs)
                if res.campana_reporte and not alias:
                    datos_kpi.guardar_alias_campana(cli, res.campana_reporte, camp)
                ok2, m2 = datos_kpi.publicar_ranking(cli, camp, res.fechas)
                msgs.append(m2)
            return True, " ".join(msgs)

        def listo(r):
            if not win.winfo_exists():
                return
            ok, msg = r
            lbl_estado.configure(text=msg, fg=C["accent"] if ok else C["danger"])
        _en_hilo(ctx, trabajo, listo,
                 lambda e: win.winfo_exists() and lbl_estado.configure(text=f"Error: {e}", fg=C["danger"]))

    cargar_objetivos()


# -----------------------------------------------------
# SUPERVISOR: datos de la campana
# -----------------------------------------------------

def _cargar_campana(ctx, campana, dias, mes=None):
    """Datos de la campana hasta el fin del mes elegido (o hoy si es el mes
    en curso). ref = ultimo dia con datos de ese mes."""
    hoy = date.today()
    hasta = _hasta_para_mes(mes, hoy)
    cli = ctx.cliente()
    filas = datos_kpi.listar_kpi(cli, hasta - timedelta(days=dias), hasta, campana=campana)
    obj = kr.Objetivos(datos_kpi.listar_objetivos(cli, campana))
    nombres = ctx.agentes_conocidos(campana)
    if mes is not None:
        ref = max([f["fecha"] for f in filas if kc.inicio_mes(f["fecha"]) == kc.inicio_mes(mes)], default=None)
    else:
        ref = max([f["fecha"] for f in filas], default=hoy)
    return {"filas": filas, "obj": obj, "nombres": nombres, "hoy": hasta, "ref": ref or hasta,
            "sin_datos_mes": mes is not None and ref is None, "mes": mes,
            "meses": datos_kpi.meses_con_ranking(cli, campana)}


def _selector_campana(ctx, parent, al_elegir, bg):
    campanas = ctx.campanas_permitidas() or []
    actual = ctx.campana_activa() or (campanas[0] if campanas else None)
    if len(campanas) > 1:
        _lbl(parent, "Campaña", ctx, ctx.F["label_bold"], bg=bg).pack(side="left", padx=(0, 6))
        combo = ctx.combobox_moderno(parent, values=campanas, state="readonly", width=22)
        if actual:
            combo.set(actual)
        combo.pack(side="left")
        combo.bind("<<ComboboxSelected>>", lambda _e: al_elegir(combo.get()))
    return actual


# -----------------------------------------------------
# SUPERVISOR: Desempeno del equipo
# -----------------------------------------------------

def abrir_desempeno_equipo(ctx):
    C = ctx.C
    win, cuerpo = _ventana(ctx, "Desempeño del equipo", 1180, 780)
    estado = {"periodo": "Semana", "direccion": "Total", "datos": None, "campana": None, "mes": None,
              "rk_vista": "General"}
    cab = tk.Frame(cuerpo, bg=C["bg"])
    cab.pack(fill="x", padx=18, pady=(14, 6))
    izq = tk.Frame(cab, bg=C["bg"])
    izq.pack(side="left")
    lbl_sub = _lbl(izq, "DESEMPEÑO DEL EQUIPO", ctx, ("Archivo SemiBold", 9), C["text_dim"], bg=C["bg"])
    lbl_sub.pack(anchor="w")
    lbl_titulo = _lbl(izq, "TNPS y TMG", ctx, ("Archivo ExtraBold", 18), bg=C["bg"])
    lbl_titulo.pack(anchor="w")
    der = tk.Frame(cab, bg=C["bg"])
    der.pack(side="right")
    contenido = tk.Frame(cuerpo, bg=C["bg"])
    contenido.pack(fill="both", expand=True)

    def repintar(*_):
        if estado["datos"] is None:
            return
        for w in contenido.winfo_children():
            w.destroy()
        _pintar_equipo(ctx, contenido, estado, lbl_titulo, lbl_sub)

    fila2 = tk.Frame(cuerpo, bg=C["bg"])
    fila2.pack(fill="x", padx=18, pady=(0, 6), before=contenido)
    zona_mes = tk.Frame(fila2, bg=C["bg"])

    def cargar(campana=None, mes="igual"):
        campana = campana or estado["campana"]
        if mes != "igual":
            estado["mes"] = mes
        estado.update(campana=campana, datos=None)
        for w in contenido.winfo_children():
            w.destroy()
        aviso = _cargando(contenido, ctx)
        if not campana:
            aviso.configure(text="No tienes campañas asignadas.")
            return

        def listo(d):
            if win.winfo_exists():
                estado["datos"] = d
                for w in zona_mes.winfo_children():
                    w.destroy()
                _selector_mes(ctx, zona_mes, d["meses"], estado["mes"] or d["ref"],
                              lambda m: cargar(mes=m), C["bg"])
                poner_fecha()
                repintar()
        _en_hilo(ctx, lambda: _cargar_campana(ctx, campana, 70, estado["mes"]), listo,
                 lambda e: win.winfo_exists() and aviso.configure(text=f"No se pudieron cargar los datos: {e}"))

    _segmentado(der, ctx, ["Total", "Entrante", "Saliente"], "Total",
                lambda v: (estado.update(direccion=v), repintar())).pack(side="right", padx=(8, 0))
    zona_fecha = tk.Frame(fila2, bg=C["bg"])

    def poner_fecha():
        d = estado["datos"]
        if d is not None:
            dias = [f["fecha"] for f in d["filas"]
                    if kc.inicio_mes(f["fecha"]) == kc.inicio_mes(d["ref"]) and f["fecha"] <= d["ref"]]
            _selector_fecha(ctx, zona_fecha, estado, dias, repintar)

    _segmentado(der, ctx, ["Día", "Semana", "Mes"], "Semana",
                lambda v: (estado.update(periodo=v), poner_fecha(), repintar())).pack(side="right", padx=(8, 0))

    def exportar():
        d = estado["datos"]
        if d is None or not d["filas"] or d.get("sin_datos_mes"):
            ctx.messagebox.showinfo("Exportar a Excel", "No hay datos de este mes para exportar.", parent=win)
            return
        import exportar_excel
        exportar_a_excel(ctx, win, f"Ranking_TNPS_TMG_{estado['campana']}_{d['ref']:%Y-%m}.xlsx".replace(" ", "_"),
                         lambda ruta: exportar_excel.libro_ranking(ruta, d["filas"], d["obj"], d["nombres"],
                                                                   estado["campana"], d["ref"], ctx.usuario))
    ctx.boton_moderno(fila2, "Exportar Excel del mes", exportar, primario=False, ancho=22).pack(side="right")
    inicial = _selector_campana(ctx, fila2, lambda c: cargar(c, mes=None), C["bg"])
    zona_mes.pack(side="left", padx=(12, 0))
    zona_fecha.pack(side="left", padx=(12, 0))
    cargar(inicial)


def _pintar_equipo(ctx, cont, estado, lbl_titulo, lbl_sub):
    C = ctx.C
    d = estado["datos"]
    periodo = {"Día": "dia", "Semana": "semana", "Mes": "mes"}[estado["periodo"]]
    direccion = None if estado["direccion"] == "Total" else estado["direccion"]
    filas = [f for f in d["filas"] if direccion is None or f["direccion"] == direccion]
    ref = d["ref"]
    if periodo != "mes" and estado.get("fecha"):
        ref = estado["fecha"]       # dia o semana elegidos en el selector de fecha
    if not d["filas"] or d.get("sin_datos_mes"):
        _relato(cont, ctx, (f"No hay datos de {_nombre_mes(d['mes'])} para {estado['campana']}."
                            if d.get("sin_datos_mes") else
                            f"Todavía no hay reportes cargados para {estado['campana']}. Cárgalo desde "
                            "'Cargar reporte' en la barra lateral."))
        return
    desde, hasta = _periodo_rango(periodo, ref)
    fs_per = kc.filtrar_periodo(filas, desde, min(hasta, ref))
    act = kc.acumular(fs_per)
    obj_t, obj_m = d["obj"].para("", ref)
    proy = kc.proyeccion_semana(fs_per, kc.filtrar_periodo(filas, kc.inicio_mes(ref), ref), ref) \
        if periodo == "semana" else None
    por_u = kc.por_usuario(fs_per)
    cumplen, sobre_tmg = 0, []
    for u, fs in por_u.items():
        a = kc.acumular(fs)
        ot, om = d["obj"].para(u, ref)
        if kc.cumple_tnps(a["tnps"], ot) and kc.cumple_tmg(a["tmg"], om):
            cumplen += 1
        if om is not None and a["tmg"] is not None and a["tmg"] > om:
            sobre_tmg.append((nombre_corto(d["nombres"].get(u)) or u, a["tmg"]))
    cumplen_previo = None
    if periodo == "semana":
        p_ini = desde - timedelta(days=7)
        fs_prev = kc.filtrar_periodo(filas, p_ini, p_ini + timedelta(days=6))
        if fs_prev:
            cumplen_previo = 0
            for u, fs in kc.por_usuario(fs_prev).items():
                a = kc.acumular(fs)
                ot, om = d["obj"].para(u, p_ini)
                if kc.cumple_tnps(a["tnps"], ot) and kc.cumple_tmg(a["tmg"], om):
                    cumplen_previo += 1
    lbl_titulo.configure(text={"dia": f"Día {ref:%d/%m}", "semana": f"Semana del {desde:%d/%m} al {hasta:%d/%m}",
                               "mes": f"Mes de {ref:%m/%Y}"}[periodo])
    lbl_sub.configure(text=f"DESEMPEÑO DEL EQUIPO · {estado['campana']} · {len(por_u)} AGENTES · DATOS AL {ref:%d/%m/%Y}"
                           + (" · DÍA EN CURSO (CORTE PARCIAL)" if kr.en_curso(ref) else ""))
    _relato(cont, ctx, kpi_relatos.relato_equipo(act, obj_t, obj_m, proy, cumplen, len(por_u),
                                                 sobre_tmg, cumplen_previo))

    kpis = tk.Frame(cont, bg=C["bg"])
    kpis.pack(fill="x", padx=18)
    kpis.columnconfigure((0, 1, 2, 3), weight=1, uniform="k")
    nt, okt = _delta_tnps(act["tnps"], obj_t)
    nm, okm = _delta_tmg(act["tmg"], obj_m)
    rachas_t = rachas_m = 0
    for u, fs in kc.por_usuario(kc.filtrar_periodo(d["filas"], ref - timedelta(days=60), ref)).items():
        ra = kr.rachas(fs, u, d["obj"], ref)
        rachas_t += ra["tnps"]["dias"] >= kr.DIAS_CHISPA
        rachas_m += ra["tmg"]["dias"] >= kr.DIAS_CHISPA
    for i, (et, val, nota, ok, nota2) in enumerate([
            ("TNPS del equipo", _texto_tnps(act["tnps"]), nt, okt,
             f"Proyección de cierre: {_texto_tnps(proy['tnps'])}" if proy else ""),
            ("TMG del equipo", kc.formato_hms(act["tmg"]), nm, okm,
             f"Proyección de cierre: {kc.formato_hms(proy['tmg'])}" if proy else ""),
            ("Cumplen ambos", f"{cumplen} de {len(por_u)}",
             f"la semana pasada: {cumplen_previo}" if cumplen_previo is not None else "", None, ""),
            ("Rachas activas", f"{rachas_t} · {rachas_m}", "TNPS · TMG (3+ días)", None, "")]):
        t = _tarjeta(kpis, ctx)
        t.grid(row=0, column=i, sticky="nsew", padx=4)
        _bloque_numero(t, ctx, et, val, nota, ok, nota2=nota2).pack(anchor="w", padx=14, pady=12)

    abajo = tk.Frame(cont, bg=C["bg"])
    abajo.pack(fill="both", expand=True, padx=18, pady=(14, 18))
    abajo.columnconfigure(0, weight=3, uniform="ab")
    abajo.columnconfigure(1, weight=2, uniform="ab")
    r = _tarjeta(abajo, ctx)
    r.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
    rk = kc.ranking(fs_per, d["nombres"])
    por_u_hist = kc.por_usuario([f for f in filas if f["fecha"] <= ref])
    filas_rk = []
    for x in rk:
        ra = kr.rachas(por_u_hist.get(x["usuario"], []), x["usuario"], d["obj"], ref)
        filas_rk.append({"usuario": x["usuario"], "nombre": nombre_corto(x["nombre"]) or x["usuario"],
                         "puesto": x["puesto"], "puesto_tnps": x["puesto_tnps"], "puesto_tmg": x["puesto_tmg"],
                         "tnps": x["tnps"], "tmg": x["tmg"], "encuestas": x["encuestas"],
                         "llamadas": x["llamadas"], "racha_tnps": ra["tnps"]["dias"],
                         "racha_tmg": ra["tmg"]["dias"]})
    cab_r = tk.Frame(r, bg=C["card"])
    cab_r.pack(fill="x", padx=14, pady=(12, 6))
    _lbl(cab_r, {"mes": f"Ranking de {_nombre_mes(ref)}", "semana": f"Ranking semana del {desde:%d/%m}",
                 "dia": f"Ranking del {ref:%d/%m}"}[periodo], ctx, ("Archivo ExtraBold", 13)).pack(side="left")
    zona_rk = tk.Frame(r, bg=C["card"])

    def pintar_rk(vista):
        estado["rk_vista"] = vista
        for w in zona_rk.winfo_children():
            w.destroy()
        _tabla_ranking(ctx, zona_rk, filas_rk, vista, alto=12)

    _segmentado(cab_r, ctx, VISTAS_RANKING, estado.get("rk_vista", "General"), pintar_rk,
                bg=C["card"]).pack(side="right")
    zona_rk.pack(fill="both", expand=True)
    pintar_rk(estado.get("rk_vista", "General"))

    a = _tarjeta(abajo, ctx)
    a.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
    _lbl(a, "Necesitan apoyo", ctx, ("Archivo ExtraBold", 13)).pack(anchor="w", padx=14, pady=(12, 6))
    apoyo = []
    for x in rk:
        ot, om = d["obj"].para(x["usuario"], ref)
        motivos = []
        if x["tnps"] is not None and ot is not None and x["tnps"] < ot - 10:
            motivos.append(f"TNPS {x['tnps']:.0f} ({x['encuestas']} encuestas)")
        if x["tmg"] is not None and om is not None and x["tmg"] > om + 60:
            motivos.append(f"TMG {kc.formato_hms(x['tmg'])}, {int(x['tmg'] - om)} s sobre el objetivo")
        if motivos:
            apoyo.append((x["nombre"], "; ".join(motivos)))
    if not apoyo:
        _lbl(a, "Nadie está lejos de los objetivos en este periodo.", ctx, ctx.F["label"],
             C["text_dim"]).pack(anchor="w", padx=14)
    for nombre_a, motivo in apoyo[:6]:
        caja = tk.Frame(a, bg=C["warning_light"])
        caja.pack(fill="x", padx=14, pady=3)
        tk.Label(caja, text=nombre_a, bg=C["warning_light"], fg=C["text"], font=("Archivo SemiBold", 10),
                 anchor="w").pack(fill="x", padx=10, pady=(6, 0))
        tk.Label(caja, text=motivo, bg=C["warning_light"], fg=C["warning_dim"], font=("Archivo", 9),
                 anchor="w", justify="left", wraplength=360).pack(fill="x", padx=10, pady=(0, 6))


# -----------------------------------------------------
# SUPERVISOR: Rachas del equipo
# -----------------------------------------------------

def abrir_rachas_equipo(ctx):
    C = ctx.C
    win, cuerpo = _ventana(ctx, "Rachas del equipo", 1180, 780)
    cab = tk.Frame(cuerpo, bg=C["bg"])
    cab.pack(fill="x", padx=18, pady=(14, 6))
    izq = tk.Frame(cab, bg=C["bg"])
    izq.pack(side="left")
    lbl_sub = _lbl(izq, "RACHAS E INSIGNIAS", ctx, ("Archivo SemiBold", 9), C["text_dim"], bg=C["bg"])
    lbl_sub.pack(anchor="w")
    lbl_titulo = _lbl(izq, "Rachas del equipo", ctx, ("Archivo ExtraBold", 18), bg=C["bg"])
    lbl_titulo.pack(anchor="w")
    der = tk.Frame(cab, bg=C["bg"])
    der.pack(side="right")
    contenido = tk.Frame(cuerpo, bg=C["bg"])
    contenido.pack(fill="both", expand=True)

    estado = {"campana": None, "mes": None, "filtro": "Ambos", "datos": None}
    fila2 = tk.Frame(cuerpo, bg=C["bg"])
    fila2.pack(fill="x", padx=18, pady=(0, 6), before=contenido)
    zona_mes = tk.Frame(fila2, bg=C["bg"])

    def repintar():
        if estado["datos"] is None:
            return
        for w in contenido.winfo_children():
            w.destroy()
        _pintar_rachas_equipo(ctx, contenido, estado["datos"], estado["campana"], lbl_titulo, lbl_sub,
                              estado["filtro"])

    def cargar(campana=None, mes="igual"):
        campana = campana or estado["campana"]
        if mes != "igual":
            estado["mes"] = mes
        estado.update(campana=campana, datos=None)
        for w in contenido.winfo_children():
            w.destroy()
        aviso = _cargando(contenido, ctx)
        if not campana:
            aviso.configure(text="No tienes campañas asignadas.")
            return

        def trabajo():
            dts = _cargar_campana(ctx, campana, 100, estado["mes"])
            dts["logros_rk"] = datos_kpi.logros_ranking(ctx.cliente(), campana=campana)
            return dts

        def listo(d):
            if win.winfo_exists():
                estado["datos"] = d
                for w in zona_mes.winfo_children():
                    w.destroy()
                _selector_mes(ctx, zona_mes, d["meses"], estado["mes"] or d["ref"],
                              lambda m: cargar(mes=m), C["bg"])
                repintar()
        _en_hilo(ctx, trabajo, listo,
                 lambda e: win.winfo_exists() and aviso.configure(text=f"No se pudieron cargar los datos: {e}"))

    _segmentado(der, ctx, ["Ambos", "TNPS", "TMG"], "Ambos",
                lambda v: (estado.update(filtro=v), repintar())).pack(side="right", padx=(8, 0))
    inicial = _selector_campana(ctx, fila2, lambda c: cargar(c, mes=None), C["bg"])
    zona_mes.pack(side="left", padx=(12, 0))
    cargar(inicial)


def _tmg_corto(seg):
    """Segundos -> 'm:ss' (o 'h:mm:ss' si pasa la hora). None -> ''."""
    if seg is None:
        return ""
    s = int(round(seg))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def _mapa_resultados(ctx, cont, agentes, ref, obj, claves):
    """Mapa del mes completo: una fila por agente e indicador con el resultado
    de cada dia (coloreado segun cumplio el objetivo de ese dia), el acumulado
    del mes y la racha. Al pasar el mouse se ve el detalle (encuestas/llamadas)."""
    C = ctx.C
    mes_ini, mes_fin = kc.inicio_mes(ref), _fin_mes(ref)
    dias = [mes_ini + timedelta(days=i) for i in range((mes_fin - mes_ini).days + 1)]
    obj_t, obj_m = obj.para("", ref)
    tarjeta = _tarjeta(cont, ctx, fill="x", padx=18, pady=(14, 0))
    _lbl(tarjeta, f"Resultado diario · {_nombre_mes(ref)}", ctx, ("Archivo ExtraBold", 13)).pack(
        anchor="w", padx=14, pady=(12, 2))
    partes = []
    if "tnps" in claves:
        partes.append(f"Naranja: cumplió TNPS (objetivo {kc.formato_tnps(obj_t)})" if obj_t is not None
                      else "TNPS sin objetivo cargado")
    if "tmg" in claves:
        partes.append(f"Azul: cumplió TMG (objetivo {_tmg_corto(obj_m)})" if obj_m is not None
                      else "TMG sin objetivo cargado")
    partes += ["Rojo: no cumplió", "Gris: sin dato", "Racha: días seguidos ya cerrados"]
    if kr.en_curso(ref):
        partes.append("Hoy está en curso (borde punteado): cuenta para la racha recién al cerrar el día")
    _lbl(tarjeta, " · ".join(partes), ctx, ctx.F["small"], C["text_dim"]).pack(anchor="w", padx=14, pady=(0, 6))

    alto, ancho_nombre, ancho_ind, ancho_mes, ancho_racha, celda = 21, 170, 40, 62, 46, 40
    x_mes = ancho_nombre + ancho_ind
    x_dias = x_mes + ancho_mes + ancho_racha
    filas = [(a, k) for a in sorted(agentes, key=lambda a: -sum(a["ra"][k]["dias"] for k in claves))
             for k in claves]
    ancho_total = celda * len(dias) + 6
    alto_total = alto * (len(filas) + 1) + 6
    alto_vista = min(alto_total, 430)

    # Columnas fijas a la izquierda (agente, indicador, mes, racha) y los dias
    # con desplazamiento horizontal; el vertical mueve las dos partes juntas.
    marco = tk.Frame(tarjeta, bg=C["card"])
    marco.pack(fill="x", padx=14, pady=(0, 4))
    marco.columnconfigure(1, weight=1)
    fijo = tk.Canvas(marco, width=x_dias, height=alto_vista, bg=C["card"], highlightthickness=0,
                     scrollregion=(0, 0, x_dias, alto_total))
    cv = tk.Canvas(marco, height=alto_vista, bg=C["card"], highlightthickness=0,
                   scrollregion=(0, 0, ancho_total, alto_total))
    fijo.grid(row=0, column=0, sticky="ns")
    cv.grid(row=0, column=1, sticky="ew")
    sx = tk.Scrollbar(marco, orient="horizontal", command=cv.xview)
    cv.configure(xscrollcommand=sx.set)
    sx.grid(row=1, column=1, sticky="ew")
    if alto_total > alto_vista:
        def mover_y(*a):
            fijo.yview(*a)
            cv.yview(*a)
        sy = tk.Scrollbar(marco, orient="vertical", command=mover_y)
        cv.configure(yscrollcommand=sy.set)
        sy.grid(row=0, column=2, sticky="ns")
        for w in (fijo, cv):
            w.bind("<MouseWheel>", lambda e: mover_y("scroll", int(-e.delta / 120), "units"))
            w.bind("<Button-4>", lambda e: mover_y("scroll", -1, "units"))
            w.bind("<Button-5>", lambda e: mover_y("scroll", 1, "units"))
    cv.bind("<Shift-MouseWheel>", lambda e: cv.xview_scroll(int(-e.delta / 120), "units"))

    fuente, fuente_b = ("Archivo", 8), ("Archivo SemiBold", 8)
    rojo, rojo_claro = "#C92A2A", "#FDECEC"
    fijo.create_text(x_mes + ancho_mes / 2, 10, text="Mes", font=fuente_b, fill=C["text_dim"])
    fijo.create_text(x_mes + ancho_mes + ancho_racha / 2, 10, text="Racha", font=fuente_b, fill=C["text_dim"])
    for j, dd in enumerate(dias):
        cv.create_text(j * celda + celda / 2, 10,
                       text="Hoy" if kr.en_curso(dd) else f"{'LMMJVSD'[dd.weekday()]} {dd.day}",
                       font=fuente_b if dd == ref else fuente,
                       fill=FUEGO_OSCURO if dd == ref else C["text_dim"])

    def colores(cumple, k):
        if cumple is None:
            return C["border"], C["text_dim"]
        if cumple:
            return (FUEGO_CLARO, FUEGO_OSCURO) if k == "tnps" else (RAYO_CLARO, RAYO)
        return rojo_claro, rojo

    def texto(k, v):
        if v is None:
            return "--"
        if k == "tmg":
            return _tmg_corto(v)
        return f"{v:.0f}" if v in (100, -100) else f"{v:.1f}"

    detalle = {}
    anterior = None
    for i, (a, k) in enumerate(filas):
        y = alto * (i + 1)
        if a is not anterior:
            if i:
                fijo.create_line(0, y, x_dias, y, fill=C["border"])
                cv.create_line(0, y, ancho_total, y, fill=C["border"])
            fijo.create_text(4, y + alto * len(claves) / 2 + 1, text=a["nombre"][:24], anchor="w",
                           font=("Archivo", 9), fill=C["text"])
            anterior = a
        fijo.create_text(ancho_nombre + 2, y + alto / 2 + 1, text=k.upper(), anchor="w", font=fuente,
                       fill=FUEGO_OSCURO if k == "tnps" else RAYO)
        # acumulado del mes hasta el corte
        mes = kc.acumular([f for f in a["filas"] if mes_ini <= f["fecha"] <= ref])
        v = mes[k]
        o = obj.para(a["usuario"], ref)[0 if k == "tnps" else 1]
        fondo, color = colores(kc.cumple_tnps(v, o) if k == "tnps" else kc.cumple_tmg(v, o), k)
        fijo.create_rectangle(x_mes + 2, y + 2, x_mes + ancho_mes - 2, y + alto - 1, fill=fondo, width=0)
        fijo.create_text(x_mes + ancho_mes / 2, y + alto / 2 + 1, font=fuente_b, fill=color, text=texto(k, v))
        detalle[(i, "mes")] = (f"{a['nombre']} · {_nombre_mes(ref)} al {ref:%d/%m}: "
                               + (f"TNPS {kc.formato_tnps(v)} con {mes['encuestas']} encuestas" if k == "tnps"
                                  else f"TMG {_tmg_corto(v) or '--'} con {mes['llamadas']} llamadas"))
        fijo.create_text(x_mes + ancho_mes + ancho_racha / 2, y + alto / 2 + 1, text=str(a["ra"][k]["dias"]),
                       font=fuente_b, fill=FUEGO if k == "tnps" else RAYO)
        for j, dd in enumerate(dias):
            if dd > ref:
                continue
            x = j * celda
            e = a["diario"].get(dd)
            if not e or e.get("valor_" + k) is None:
                cv.create_rectangle(x + 2, y + 2, x + celda - 2, y + alto - 1, fill=C["bg"], width=0)
                continue
            v = e["valor_" + k]
            fondo, color = colores(e[k], k)
            cv.create_rectangle(x + 2, y + 2, x + celda - 2, y + alto - 1, fill=fondo, width=0)
            if kr.en_curso(dd):
                cv.create_rectangle(x + 2, y + 2, x + celda - 2, y + alto - 1, outline=C["text"], dash=(2, 2))
            cv.create_text(x + celda / 2, y + alto / 2 + 1, font=fuente, fill=color, text=texto(k, v))
            detalle[(i, j)] = (f"{a['nombre']} · {dd:%d/%m}: "
                               + (f"TNPS {kc.formato_tnps(v)} con {e['encuestas']} encuesta(s)" if k == "tnps"
                                  else f"TMG {_tmg_corto(v)} en {e['llamadas']} llamada(s)")
                               + ({True: " · va cumpliendo", False: " · va por debajo", None: ""}[e[k]]
                                  + " (día en curso, corte parcial)" if kr.en_curso(dd) else
                                  {True: " · cumplió", False: " · no cumplió", None: ""}[e[k]]))

    ayuda = "Pasa el mouse por una celda para ver el detalle."
    lbl_det = _lbl(tarjeta, ayuda, ctx, ctx.F["small"], C["text_dim"])
    lbl_det.pack(anchor="w", padx=14, pady=(0, 10))

    def mover(ev, en_dias):
        w = cv if en_dias else fijo
        x, y = w.canvasx(ev.x), w.canvasy(ev.y)
        i = int(y // alto) - 1
        clave = None
        if 0 <= i < len(filas):
            if en_dias:
                clave = (i, int(x // celda))
            elif x_mes <= x < x_mes + ancho_mes:
                clave = (i, "mes")
        lbl_det.configure(text=detalle.get(clave, ayuda))
    cv.bind("<Motion>", lambda e: mover(e, True))
    fijo.bind("<Motion>", lambda e: mover(e, False))
    # muestra el final del mes con datos (el corte) a la vista
    cv.update_idletasks()
    visible = cv.winfo_width()
    fin_datos = ref.day * celda + 6
    if visible > 1 and fin_datos > visible:
        cv.xview_moveto((fin_datos - visible) / ancho_total)


def _pintar_rachas_equipo(ctx, cont, d, campana, lbl_titulo, lbl_sub, filtro="Ambos"):
    """filtro: "Ambos", "TNPS" o "TMG" (que indicador mostrar en el mapa y las listas)."""
    C = ctx.C
    ref, obj = d["ref"], d["obj"]
    ind = {"Ambos": (("tnps", "TNPS"), ("tmg", "TMG")), "TNPS": (("tnps", "TNPS"),),
           "TMG": (("tmg", "TMG"),)}[filtro]
    claves = [k for k, _n in ind]
    if not d["filas"] or d.get("sin_datos_mes"):
        _relato(cont, ctx, f"No hay datos de {_nombre_mes(d['mes'])}." if d.get("sin_datos_mes")
                else "Todavía no hay datos para calcular rachas.")
        return
    lunes = kc.inicio_semana(ref)
    agentes = []
    for u, fs in kc.por_usuario(d["filas"]).items():
        ra = kr.rachas(fs, u, obj, ref)
        ra_ini = kr.rachas([f for f in fs if f["fecha"] < lunes], u, obj, lunes - timedelta(days=1))
        logros = kr.medallas_agente(fs, u, obj, d["hoy"]) + list(d["logros_rk"].get(u, []))
        agentes.append({"usuario": u, "nombre": nombre_corto(d["nombres"].get(u) or fs[0].get("nombre_agente")) or u,
                        "ra": ra, "ra_ini": ra_ini, "logros": logros, "filas": fs,
                        "diario": kr.dias_cumplidos(fs, u, obj)})
    activas_t = sum(a["ra"]["tnps"]["dias"] >= kr.DIAS_CHISPA for a in agentes)
    activas_m = sum(a["ra"]["tmg"]["dias"] >= kr.DIAS_CHISPA for a in agentes)
    nuevas = sum((a["ra"][k]["dias"] >= kr.DIAS_CHISPA) and (a["ra_ini"][k]["dias"] < kr.DIAS_CHISPA)
                 for a in agentes for k in claves)
    a_un_paso = []
    for a in agentes:
        for k, nombre_k in ind:
            n = a["ra"][k]["dias"]
            if n == kr.DIAS_CHISPA - 1:
                a_un_paso.append((a["nombre"], f"{nombre_k} {n} → {'Chispa' if k == 'tnps' else 'Ágil'}"))
            elif n == 6:
                a_un_paso.append((a["nombre"], f"{nombre_k} {n} → 7 días seguidos"))
    cortadas = []
    # el dia en curso no corta rachas: se mira el ultimo dia ya cerrado
    cierre = ref - timedelta(days=1) if kr.en_curso(ref) else ref
    for a in agentes:
        for k, nombre_k in ind:
            if a["ra"][k]["dias"] == 0 and a["diario"].get(cierre, {}).get(k) is False:
                previo = kr.rachas([f for f in d["filas"] if f["usuario"] == a["usuario"] and f["fecha"] < cierre],
                                   a["usuario"], obj, cierre - timedelta(days=1))[k]["dias"]
                if previo >= kr.DIAS_CHISPA:
                    cortadas.append((a["nombre"], nombre_k, previo))
    mes_ini = kc.inicio_mes(ref)
    insignias_mes = sum(1 for a in agentes for _m, f in a["logros"] if f >= mes_ini)
    lbl_titulo.configure(text={"Ambos": f"{activas_t} en racha de TNPS y {activas_m} en racha de TMG",
                               "TNPS": f"{activas_t} en racha de TNPS",
                               "TMG": f"{activas_m} en racha de TMG"}[filtro])
    lbl_sub.configure(text=f"RACHAS E INSIGNIAS · {campana} · {_nombre_mes(ref).upper()} · DATOS AL {ref:%d/%m/%Y}"
                           + (" · DÍA EN CURSO" if kr.en_curso(ref) else ""))
    _relato(cont, ctx, kpi_relatos.relato_rachas(nuevas, a_un_paso, cortadas))
    # (a_un_paso puede traer al mismo agente dos veces: TNPS y TMG)

    kpis = tk.Frame(cont, bg=C["bg"])
    kpis.pack(fill="x", padx=18)
    kpis.columnconfigure((0, 1, 2, 3), weight=1, uniform="k")
    for i, (et, val, nota) in enumerate([
            ("Rachas TNPS activas", str(activas_t), "3 días o más"),
            ("Rachas TMG activas", str(activas_m), "3 días o más"),
            (f"Insignias ganadas en {ref:%m/%Y}", str(insignias_mes), "todas las medallas"),
            (f"Rachas cortadas el {cierre:%d/%m}", str(len(cortadas)),
             ", ".join(f"{n} ({k} {dias})" for n, k, dias in cortadas[:1]) + (" y más" if len(cortadas) > 1 else ""))]):
        t = _tarjeta(kpis, ctx)
        t.grid(row=0, column=i, sticky="nsew", padx=4)
        _bloque_numero(t, ctx, et, val, nota).pack(anchor="w", padx=14, pady=12)

    _mapa_resultados(ctx, cont, agentes, ref, obj, claves)

    abajo = tk.Frame(cont, bg=C["bg"])
    abajo.pack(fill="both", expand=True, padx=18, pady=(14, 18))
    abajo.columnconfigure((0, 1), weight=1, uniform="ab")
    lado = tk.Frame(abajo, bg=C["bg"])
    lado.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
    lado2 = tk.Frame(abajo, bg=C["bg"])
    lado2.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
    paso = _tarjeta(lado, ctx, fill="x")
    _lbl(paso, "A un paso de un hito", ctx, ("Archivo ExtraBold", 13)).pack(anchor="w", padx=14, pady=(12, 6))
    if not a_un_paso:
        _lbl(paso, "Nadie está a un día de un hito.", ctx, ctx.F["label"], C["text_dim"]).pack(anchor="w", padx=14, pady=(0, 12))
    for n, txt in a_un_paso[:6]:
        f = tk.Frame(paso, bg=C["card"])
        f.pack(fill="x", padx=14, pady=2)
        _lbl(f, n, ctx, ctx.F["label"]).pack(side="left")
        _lbl(f, txt, ctx, ctx.F["label_bold"], FUEGO_OSCURO if "TNPS" in txt else RAYO).pack(side="right")
    tk.Frame(paso, bg=C["card"], height=8).pack()
    largas = _tarjeta(lado2, ctx, fill="x")
    _lbl(largas, "Rachas más largas", ctx, ("Archivo ExtraBold", 13)).pack(anchor="w", padx=14, pady=(12, 6))
    top = sorted(agentes, key=lambda a: -max(a["ra"][k]["dias"] for k in claves))[:5]
    for i, a in enumerate(top, 1):
        f = tk.Frame(largas, bg=C["card"])
        f.pack(fill="x", padx=14, pady=2)
        _lbl(f, f"{i}. {a['nombre']}", ctx, ctx.F["label"]).pack(side="left")
        if "tmg" in claves:
            _lbl(f, f"TMG {a['ra']['tmg']['dias']}", ctx, ctx.F["label_bold"], RAYO).pack(side="right")
        if "tnps" in claves:
            _lbl(f, f"TNPS {a['ra']['tnps']['dias']}" + (" · " if "tmg" in claves else ""), ctx,
                 ctx.F["label_bold"], FUEGO_OSCURO).pack(side="right")
    tk.Frame(largas, bg=C["card"], height=8).pack()
