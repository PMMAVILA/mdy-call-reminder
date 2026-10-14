# =====================================================
# MDY CALL REMINDER - PANTALLAS DE COMISIONES
# =====================================================
# Vistas ADICIONALES (ventanas propias desde la barra lateral):
#   Agente:     Mis comisiones (avance del mes, registrar venta, desglose)
#   Supervisor: Comisiones del equipo (relato, ranking, distribucion) con
#               las ventanas de tablas de comision y de metas/amonestaciones.
# Usa el mismo "contexto" que kpi_dashboard (MDYCallReminderApp._contexto_kpi)
# y sus utilidades de UI, para que todo el app se vea igual.
import re
import tkinter as tk
import unicodedata
from datetime import date, datetime

import customtkinter as ctk

import comisiones as cm
import datos_comisiones as dc
from kpi_dashboard import (RELATO_BG, exportar_a_excel, _hasta_para_mes, _selector_mes, _bloque_numero, _cargando, _en_hilo, _etiqueta_seccion, _lbl, _relato,
                           _selector_campana, _tabla, _tarjeta, _ventana, nombre_corto)

COLORES_TIPO = {"jade": "#17B381", "blue": "#3D7DE0", "violet": "#8B5CF6", "pink": "#EC6FA8", "amber": "#E8A23A"}
MODOS = {"flatAmount": "Monto fijo por venta", "flatPercent": "Porcentaje fijo del plan",
         "tierByAmount": "Según el monto del plan", "tierByQty": "Según la cantidad de plays",
         "tierByMonthlyCount": "Según ventas del mes",
         "tierByMonthlyCumplimiento": "Según cumplimiento de la meta"}
MESES = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre",
         "Octubre", "Noviembre", "Diciembre"]
AVISO = "Cálculo referencial: la comisión se paga solo si la venta se concluye."


def _soles(v):
    return cm.formato_soles(v or 0)


def _num(texto):
    t = str(texto or "").strip().replace("S/", "").replace(",", ".").strip()
    if t.count(".") > 1:   # 1.234.50 -> 1234.50
        ent, dec = t.rsplit(".", 1)
        t = ent.replace(".", "") + "." + dec
    return float(t) if t else None


def _fecha(texto):
    t = str(texto or "").strip()
    for fmt in ("%d/%m/%Y", "%d/%m/%y", "%Y-%m-%d", "%d/%m"):
        try:
            d = datetime.strptime(t, fmt).date()
            return d.replace(year=date.today().year) if fmt == "%d/%m" else d
        except ValueError:
            pass
    return None


def _slug(nombre):
    t = unicodedata.normalize("NFKD", nombre).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-") or "tipo"


def _ultimos_meses(hoy, n=12):
    """Primeros dias de los ultimos n meses (incluido el actual)."""
    out, m = [], cm.inicio_mes(hoy)
    for _ in range(n):
        out.append(m)
        m = cm.mes_anterior(m)
    return out


def _cabecera(ctx, cuerpo, subtitulo, titulo):
    C = ctx.C
    cab = tk.Frame(cuerpo, bg=C["bg"])
    cab.pack(fill="x", padx=18, pady=(14, 6))
    izq = tk.Frame(cab, bg=C["bg"])
    izq.pack(side="left", fill="x", expand=True)
    lbl_sub = _lbl(izq, subtitulo, ctx, ("Archivo SemiBold", 9), C["text_dim"], bg=C["bg"])
    lbl_sub.pack(anchor="w")
    lbl_titulo = _lbl(izq, titulo, ctx, ("Archivo ExtraBold", 18), bg=C["bg"], justify="left",
                      anchor="w", wraplength=1040)
    lbl_titulo.pack(anchor="w", fill="x")
    der = tk.Frame(cab, bg=C["bg"])
    der.pack(side="right")
    return lbl_sub, lbl_titulo, der


def _kpis(ctx, cont, tarjetas):
    kp = tk.Frame(cont, bg=ctx.C["bg"])
    kp.pack(fill="x", padx=18)
    kp.columnconfigure(tuple(range(len(tarjetas))), weight=1, uniform="k")
    for i, (et, val, nota, ok) in enumerate(tarjetas):
        t = _tarjeta(kp, ctx)
        t.grid(row=0, column=i, sticky="nsew", padx=4)
        _bloque_numero(t, ctx, et, val, nota, ok).pack(anchor="w", padx=14, pady=12)


def _barras_desglose(ctx, parent, desglose, tipos, maximo=6):
    """Lista 'nombre ...... S/ x' con una barra del color del tipo."""
    C = ctx.C
    colores = {t["tipo_id"]: COLORES_TIPO.get(t.get("color"), C["accent"]) for t in tipos}
    filas = sorted(desglose.items(), key=lambda kv: -kv[1]["total"])
    total = sum(d["total"] for _k, d in filas) or 1
    if len(filas) > maximo:
        resto = filas[maximo - 1:]
        filas = filas[:maximo - 1] + [("_otros", {"nombre": f"Otros {len(resto)} tipos",
                                                  "total": sum(d["total"] for _k, d in resto),
                                                  "ventas": sum(d["ventas"] for _k, d in resto)})]
    for tid, d in filas:
        f = tk.Frame(parent, bg=C["card"])
        f.pack(fill="x", padx=14, pady=(4, 0))
        _lbl(f, d["nombre"], ctx, ctx.F["label"]).pack(side="left")
        _lbl(f, f"{_soles(d['total'])} · {d['total'] / total * 100:.0f} %", ctx, ctx.F["label_bold"]).pack(side="right")
        pb = ctk.CTkProgressBar(parent, height=6, corner_radius=3, fg_color=C["card_alt"],
                                progress_color=colores.get(tid, C["text_dim"]), bg_color=C["card"])
        pb.set(d["total"] / total)
        pb.pack(fill="x", padx=14, pady=(2, 4))


# -----------------------------------------------------
# Banners y graficos (los mismos de la calculadora web)
# -----------------------------------------------------

AMBAR_BG, AMBAR_BORDE, AMBAR_TXT = "#FFF6E5", "#F2D9A6", "#8A5A00"
EXITO_BG, EXITO_BORDE = "#E3F5EC", "#A9DEC4"
RIESGO_BG, RIESGO_BORDE = "#FDEDEC", "#F3C4C0"


def _banner(ctx, parent, titulo, detalle, bg, borde, color_titulo=None, icono="", avance=None, color_barra=None,
            accion=None, **pack):
    """Franja con titulo, detalle y (opcional) barra de avance y boton."""
    C = ctx.C
    caja = _tarjeta(parent, ctx, bg=bg, borde=borde, **(pack or {"fill": "x", "padx": 18, "pady": (0, 10)}))
    fila = tk.Frame(caja, bg=bg)
    fila.pack(fill="x", padx=16, pady=12)
    if icono:
        tk.Label(fila, text=icono, bg=bg, font=("Segoe UI Emoji", 20)).pack(side="left", padx=(0, 12))
    txt = tk.Frame(fila, bg=bg)
    txt.pack(side="left", fill="x", expand=True)
    tk.Label(txt, text=titulo, bg=bg, fg=color_titulo or C["text"], font=("Archivo ExtraBold", 13),
             anchor="w", justify="left").pack(fill="x")
    if detalle:
        tk.Label(txt, text=detalle, bg=bg, fg=C["text"], font=("Archivo", 10), anchor="w", justify="left",
                 wraplength=880).pack(fill="x", pady=(2, 0))
    if avance is not None:
        pb = ctk.CTkProgressBar(txt, height=8, corner_radius=4, fg_color="#FFFFFF",
                                progress_color=color_barra or C["accent"], bg_color=bg)
        pb.set(max(0.0, min(1.0, avance)))
        pb.pack(fill="x", pady=(8, 0))
    if accion:
        ctx.boton_moderno(fila, accion[0], accion[1], primario=False,
                          ancho=max(22, len(accion[0]) + 6)).pack(side="right", padx=(12, 0))
    return caja


def _banner_meta(ctx, parent, r, cerrado):
    est = cm.estado_meta(r, cerrado)
    estilos = {"alcanzada": (EXITO_BG, EXITO_BORDE, ctx.C["accent"], "🎉"),
               "en_camino": (RELATO_BG, ctx.C["border"], None, "🎯"),
               "sin_meta": ("#FFFFFF", ctx.C["border"], None, "🎯"),
               "en_riesgo": (AMBAR_BG, AMBAR_BORDE, AMBAR_TXT, "⚠️"),
               "no_alcanzada": (RIESGO_BG, RIESGO_BORDE, "#B42318", "📉")}
    bg, borde, color, icono = estilos[est["tipo"]]
    _banner(ctx, parent, est["titulo"], est["detalle"], bg, borde, color, icono, est["avance"],
            AMBAR_TXT if est["tipo"] == "en_riesgo" else None)


def _banner_condiciones(ctx, parent, r=None, abrir_tablas=None):
    """'Importante' de la calculadora: cuando se paga una comision y como
    afectan las amonestaciones."""
    lineas = ["Este cálculo es referencial. La comisión se paga solo si: " +
              " · ".join(c.rstrip(".").lower() for c in cm.CONDICIONES_PAGO) + "."]
    if r is not None:
        if r["amonestaciones"] and r["factor"] < 1:
            lineas.append(f"Tienes {r['amonestaciones']} amonestación(es) este mes: se descuenta el "
                          f"{descuento_pct(r['factor'])} en los tipos marcados con descuento.")
        else:
            lineas.append("Sin amonestaciones este mes: cobras el 100 % de lo que vendas.")
    _banner(ctx, parent, "Importante para comisionar", "\n".join(lineas), AMBAR_BG, AMBAR_BORDE, AMBAR_TXT, "💡",
            accion=("Ver tablas y condiciones", abrir_tablas) if abrir_tablas else None)


def _canvas_redibujable(parent, alto, dibujar, bg):
    """Canvas que se redibuja con su ancho real (como el setupCanvas web)."""
    cv = tk.Canvas(parent, height=alto, bg=bg, highlightthickness=0)
    cv.bind("<Configure>", lambda e: (cv.delete("all"), dibujar(cv, e.width, alto)))
    return cv


def _fmt_eje(v):
    return f"{v / 1000:.1f}k" if v >= 1000 else f"{v:.0f}"


def grafico_avance(ctx, parent, r, alto=230):
    """Avance del mes: real acumulado (area verde) vs meta (linea ideal
    punteada) vs proyeccion a tu ritmo (punteada ambar)."""
    C = ctx.C
    serie = cm.serie_acumulada(r)
    a, meta = r["avance"], r["meta"]
    total_dh = a["dias_habiles"] or 1

    def dibujar(cv, w, h):
        pl, pr, pt, pb = 46, 14, 12, 24
        pw, ph = max(10, w - pl - pr), h - pt - pb
        maximo = max([meta, a["proyeccion"]] + [v for _d, v in serie] + [1]) * 1.08
        x = lambda i: pl + pw * i / total_dh  # noqa: E731
        y = lambda v: pt + ph - ph * v / maximo  # noqa: E731
        for g in range(5):
            gy = pt + ph * g / 4
            cv.create_line(pl, gy, w - pr, gy, fill="#E5F2EC")
            cv.create_text(pl - 6, gy, text=_fmt_eje(maximo * (1 - g / 4)), anchor="e", font=("Archivo", 8),
                           fill=C["text_dim"])
        cv.create_text(pl, h - 8, text="Día 1", anchor="w", font=("Archivo", 8), fill=C["text_dim"])
        cv.create_text(w - pr, h - 8, text=f"Día hábil {total_dh}", anchor="e", font=("Archivo", 8), fill=C["text_dim"])
        if meta:
            cv.create_line(x(0), y(0), x(total_dh), y(meta), fill="#A9B8B0", dash=(5, 4), width=2)
            cv.create_text(x(total_dh) - 4, y(meta) - 8, text=f"Meta {_soles(meta)}", anchor="e",
                           font=("Archivo SemiBold", 8), fill=C["text_dim"])
        pts = [(x(0), y(0))] + [(x(i + 1), y(v)) for i, (_d, v) in enumerate(serie)]
        if len(pts) > 1:
            cv.create_polygon(*[c for p in pts for c in p], pts[-1][0], y(0), fill="#CDEFE0", outline="")
            cv.create_line(*[c for p in pts for c in p], fill="#0F9468", width=2.5, joinstyle="round")
        ult_x, ult_y = pts[-1]
        if a["dias_restantes"] > 0:
            cv.create_line(ult_x, ult_y, x(total_dh), y(a["proyeccion"]), fill="#E8A23A", dash=(4, 4), width=2)
            # si la proyeccion cae cerca de la meta, su etiqueta va mas abajo para no encimarse
            sep = 26 if meta and abs(y(a["proyeccion"]) - y(meta)) < 22 else 10
            cv.create_text(x(total_dh) - 4, y(a["proyeccion"]) + sep, text=f"Proyección {_soles(a['proyeccion'])}",
                           anchor="e", font=("Archivo SemiBold", 8), fill="#B7791F")
        cv.create_oval(ult_x - 5, ult_y - 5, ult_x + 5, ult_y + 5, fill="#0A5C41", outline="#FFFFFF", width=2)

    return _canvas_redibujable(parent, alto, dibujar, C["card"])


def grafico_semanas(ctx, parent, r, alto=190):
    """Comision de cada semana del mes frente a su meta semanal."""
    C = ctx.C
    semanas = cm.avance_semanal(r)

    def dibujar(cv, w, h):
        pl, pr, pt, pb = 46, 14, 12, 24
        pw, ph = max(10, w - pl - pr), h - pt - pb
        if not semanas:
            cv.create_text(w / 2, h / 2, text="Sin ventas registradas aún", font=("Archivo", 10), fill=C["text_dim"])
            return
        maximo = max([t for _l, t, _m in semanas] + [m for _l, _t, m in semanas] + [1]) * 1.15
        y = lambda v: pt + ph - ph * v / maximo  # noqa: E731
        for g in range(4):
            gy = pt + ph * g / 3
            cv.create_line(pl, gy, w - pr, gy, fill="#E5F2EC")
            cv.create_text(pl - 6, gy, text=_fmt_eje(maximo * (1 - g / 3)), anchor="e", font=("Archivo", 8),
                           fill=C["text_dim"])
        ancho = pw / len(semanas)
        for i, (lunes, tot, meta_s) in enumerate(semanas):
            cx = pl + ancho * (i + 0.5)
            bw = min(48, ancho * 0.5)
            ok = meta_s and tot >= meta_s
            cv.create_rectangle(cx - bw / 2, y(tot), cx + bw / 2, y(0), fill="#17B381" if ok or not meta_s else "#7FD4B0",
                                width=0)
            cv.create_text(cx, y(tot) - 8, text=_soles(tot).replace("S/ ", ""), font=("Archivo SemiBold", 8),
                           fill=C["text"])
            if meta_s:
                cv.create_line(cx - ancho * 0.4, y(meta_s), cx + ancho * 0.4, y(meta_s), fill="#E8A23A",
                               dash=(4, 3), width=2)
            cv.create_text(cx, h - 8, text=f"Sem. {lunes:%d/%m}", font=("Archivo", 8), fill=C["text_dim"])

    return _canvas_redibujable(parent, alto, dibujar, C["card"])


def grafico_dona(ctx, parent, desglose, tipos, alto=200):
    """Dona de la comision por tipo de venta, con el total al centro."""
    C = ctx.C
    colores = {t["tipo_id"]: COLORES_TIPO.get(t.get("color"), C["accent"]) for t in tipos}
    datos = sorted([(tid, d) for tid, d in desglose.items() if d["total"] > 0], key=lambda kv: -kv[1]["total"])
    total = sum(d["total"] for _t, d in datos)

    def dibujar(cv, w, h):
        r_ext = max(10, min(w, h) / 2 - 8)
        cx, cy, grosor = w / 2, h / 2, r_ext * 0.3
        r_med = r_ext - grosor / 2
        caja = (cx - r_med, cy - r_med, cx + r_med, cy + r_med)
        if not datos:
            cv.create_oval(*caja, outline="#E5F2EC", width=grosor)
            cv.create_text(cx, cy, text="Sin datos aún", font=("Archivo", 10), fill=C["text_dim"])
            return
        inicio = 90.0
        for tid, d in datos:
            ext = d["total"] / total * 360
            cv.create_arc(*caja, start=inicio, extent=-min(ext, 359.9), style="arc", outline=colores.get(tid, C["accent"]),
                          width=grosor)
            inicio -= ext
        cv.create_text(cx, cy - 6, text=_soles(total), font=("Archivo ExtraBold", 11), fill=C["text"])
        cv.create_text(cx, cy + 12, text="total comisión", font=("Archivo", 8), fill=C["text_dim"])

    return _canvas_redibujable(parent, alto, dibujar, C["card"])


def _tabla_tipo(ctx, parent, tipo, bg=None, resaltar=None):
    """Tabla 'Cuando -> Paga' de un tipo; resaltar: indice de la fila vigente."""
    C = ctx.C
    bg = bg or C["card"]
    exp = cm.explicar_tipo(tipo)
    g = tk.Frame(parent, bg=bg)
    g.columnconfigure(0, weight=1)
    for i, (cuando, paga) in enumerate(exp["filas"]):
        fondo = RELATO_BG if i == resaltar else bg
        tk.Label(g, text=("▶ " if i == resaltar else "") + cuando, bg=fondo, fg=C["text"] if i == resaltar else C["text_dim"],
                 font=("Archivo SemiBold" if i == resaltar else "Archivo", 10), anchor="w").grid(
            row=i, column=0, sticky="ew", ipady=3, padx=(0, 0))
        tk.Label(g, text=paga, bg=fondo, fg=C["text"], font=("Archivo ExtraBold", 10), anchor="e").grid(
            row=i, column=1, sticky="ew", ipady=3, ipadx=6)
        tk.Frame(g, bg=C["border"], height=1).grid(row=i, column=0, columnspan=2, sticky="sew")
    return g, exp


def _fila_vigente(tipo, venta):
    """Indice (en explicar_tipo) del tramo que aplica a esta venta, o None."""
    modo = tipo.get("calc_mode")
    if modo not in ("tierByAmount", "tierByQty") or not tipo.get("tramos"):
        return 0 if modo in ("flatAmount", "flatPercent") else None
    valor = venta.get("monto_plan") if modo == "tierByAmount" else venta.get("cantidad")
    tramos = sorted(tipo["tramos"], key=lambda t: t.get("min", 0))
    tramos = [t for i, t in enumerate(tramos)
              if not (t.get("min", 0) <= -9999 and i + 1 < len(tramos) and tramos[i + 1]["min"] <= 0)]
    elegido = cm.buscar_tramo(tramos, valor or 0)
    return next((i for i, t in enumerate(tramos) if t is elegido), None)


def abrir_tablas_explicadas(ctx, tipos, r=None, padre=None):
    """Tablas de comision y condiciones, para el agente (y el supervisor):
    cada tipo con su forma de pago en palabras, su tabla, sus
    consideraciones y cuanto le dejo este mes."""
    C = ctx.C
    win, cuerpo = _ventana(ctx, "Tablas de comisión y condiciones", 1100, 800, padre)
    _lbl(cuerpo, f"TABLAS DE COMISIÓN · {ctx.campana or ''}", ctx, ("Archivo SemiBold", 9), C["text_dim"],
         bg=C["bg"]).pack(anchor="w", padx=18, pady=(14, 0))
    _lbl(cuerpo, "Cómo se paga cada venta", ctx, ("Archivo ExtraBold", 18), bg=C["bg"]).pack(anchor="w", padx=18)
    activos = [t for t in tipos if t.get("activo", True)]
    if r is not None and r["desglose"]:
        mejor = max(r["desglose"].values(), key=lambda d: d["total"])
        texto = (f"Este mes llevas {_soles(r['total'])} en {r['ventas']} venta(s) de {len(r['desglose'])} tipo(s). "
                 f"Lo que más te deja es {mejor['nombre']} ({_soles(mejor['total'])}). Abajo ves cómo se paga cada "
                 "tipo: mira en qué tramo estás y cuánto ganarías subiendo al siguiente.")
    else:
        texto = (f"La campaña tiene {len(activos)} tipos de venta. Abajo ves cómo se paga cada uno, en qué casos las "
                 "amonestaciones descuentan y qué tiene que pasar para que la comisión se pague.")
    _relato(cuerpo, ctx, texto)
    _banner_condiciones(ctx, cuerpo, r)
    rejilla = tk.Frame(cuerpo, bg=C["bg"])
    rejilla.pack(fill="x", padx=14, pady=(0, 18))
    rejilla.columnconfigure((0, 1), weight=1, uniform="t")
    desglose = (r or {}).get("desglose", {})
    for i, t in enumerate(activos):
        card = _tarjeta(rejilla, ctx)
        card.grid(row=i // 2, column=i % 2, sticky="nsew", padx=4, pady=4)
        color = COLORES_TIPO.get(t.get("color"), C["accent"])
        cab = tk.Frame(card, bg=C["card"])
        cab.pack(fill="x", padx=14, pady=(12, 0))
        tk.Frame(cab, bg=color, width=6, height=30).pack(side="left", padx=(0, 10))
        _lbl(cab, t["nombre"], ctx, ("Archivo ExtraBold", 12), wraplength=360, justify="left").pack(side="left")
        tabla, exp = _tabla_tipo(ctx, card, t)
        _lbl(card, exp["forma"].upper(), ctx, ("Archivo SemiBold", 8), color).pack(anchor="w", padx=14, pady=(6, 4))
        tabla.pack(fill="x", padx=14)
        for c in exp["consideraciones"]:
            _lbl(card, "• " + c, ctx, ctx.F["small"], AMBAR_TXT if "descuentan" in c else C["text_dim"],
                 wraplength=420, justify="left").pack(anchor="w", padx=14, pady=(4, 0))
        d = desglose.get(t["tipo_id"])
        if r is not None:
            descontado = d and t.get("aplica_amonestacion") and r["factor"] < 1
            _lbl(card, (f"Este mes: {d['ventas']} venta(s) · {_soles(d['total'])}"
                        + (f" (con descuento de {descuento_pct(r['factor'])} por amonestación)" if descontado else "")
                        if d else "Este mes: todavía sin ventas de este tipo"), ctx, ctx.F["label_bold"],
                 C["accent"] if d else C["text_dim"]).pack(anchor="w", padx=14, pady=(8, 0))
        if t.get("fuente"):
            _lbl(card, t["fuente"], ctx, ("Archivo", 8), C["text_dim"], wraplength=420,
                 justify="left").pack(anchor="w", padx=14, pady=(4, 0))
        tk.Frame(card, bg=C["card"], height=10).pack()
    return win


# -----------------------------------------------------
# AGENTE: Mis comisiones
# -----------------------------------------------------

def cargar_datos_agente(ctx, hoy=None):
    hoy = hoy or date.today()
    cli = ctx.cliente()
    tipos = dc.listar_tipos(cli, ctx.campana)
    ventas = dc.listar_ventas(cli, cm.inicio_mes(hoy), cm.fin_mes(hoy), usuario=ctx.usuario)
    meta = dc.listar_metas(cli, cm.inicio_mes(hoy), usuario=ctx.usuario).get((ctx.usuario or "").lower(), {})
    config = dc.leer_config(cli, ctx.campana)
    return {"tipos": tipos, "ventas": ventas, "meta": meta, "config": config, "hoy": hoy}


def abrir_mis_comisiones(ctx):
    C = ctx.C
    win, cuerpo = _ventana(ctx, "Mis comisiones", 1120, 780)
    hoy = date.today()
    lbl_sub, lbl_titulo, der = _cabecera(ctx, cuerpo, f"COMISIONES · {MESES[hoy.month - 1].upper()} {hoy.year}",
                                         "Mis comisiones")
    contenido = tk.Frame(cuerpo, bg=C["bg"])
    contenido.pack(fill="both", expand=True)
    estado = {"datos": None, "hasta": hoy}

    def elegir_mes(mes):
        estado["hasta"] = _hasta_para_mes(mes, hoy)
        recargar()

    _selector_mes(ctx, der, _ultimos_meses(hoy), hoy, elegir_mes, C["bg"])

    def recargar():
        for w in contenido.winfo_children():
            w.destroy()
        aviso = _cargando(contenido, ctx)

        def listo(d):
            if win.winfo_exists():
                estado["datos"] = d
                for w in contenido.winfo_children():
                    w.destroy()
                _pintar_mis_comisiones(ctx, contenido, d, lbl_sub, lbl_titulo, recargar)
        _en_hilo(ctx, lambda: cargar_datos_agente(ctx, estado["hasta"]), listo,
                 lambda e: win.winfo_exists() and aviso.configure(text=f"No se pudieron cargar tus comisiones: {e}"))

    recargar()
    return win


def _pintar_mis_comisiones(ctx, cont, d, lbl_sub, lbl_titulo, recargar):
    C = ctx.C
    hoy, tipos = d["hoy"], d["tipos"]
    meta = d["meta"].get("meta_comision") or 0
    amon = d["meta"].get("amonestaciones") or 0
    r = cm.resumen_agente(tipos, d["ventas"], meta, amon, hoy, d["config"])
    a = r["avance"]
    lbl_sub.configure(text=f"COMISIONES · {MESES[hoy.month - 1].upper()} {hoy.year} · "
                           f"DÍA {a['dias_transcurridos']} DE {a['dias_habiles']} HÁBILES · {ctx.campana or ''}")
    if not tipos:
        lbl_titulo.configure(text="Mis comisiones")
        _relato(cont, ctx, f"Tu supervisor todavía no configuró las tablas de comisión de {ctx.campana or 'tu campaña'}.")
        return
    cerrado = cm.inicio_mes(hoy) < cm.inicio_mes(date.today())
    if cerrado:
        nombre_mes = f"{MESES[hoy.month - 1].lower()} {hoy.year}"
        relato = (f"Cerraste {nombre_mes} con {_soles(r['total'])}"
                  + (f": el {r['total'] / meta * 100:.0f} % de tu meta ({_soles(meta)})." if meta else ".")
                  + (f" Tuviste {amon} amonestación(es): se descontó el {(1 - r['factor']) * 100:.0f} % en los "
                     "tipos afectados." if amon and r["factor"] < 1 else ""))
    else:
        relato = cm.relato_agente(r)
    lbl_titulo.configure(text=relato.split(". ")[0].split(": ")[0].rstrip(".") + ".")
    _relato(cont, ctx, relato)
    _banner_meta(ctx, cont, r, cerrado)
    _banner_condiciones(ctx, cont, r, lambda: abrir_tablas_explicadas(ctx, tipos, r, cont.winfo_toplevel()))

    dif = a["proyeccion"] - meta
    if cerrado:
        _kpis(ctx, cont, [
            ("Comisión del mes", _soles(r["total"]), f"{r['ventas']} venta{'s' if r['ventas'] != 1 else ''}", None),
            ("Meta del mes", _soles(meta) if meta else "Sin meta", "", None),
            ("Cumplimiento", f"{r['total'] / meta * 100:.0f} %" if meta else "--",
             ("cumplió la meta" if r["total"] >= meta else f"faltaron {_soles(meta - r['total'])}") if meta else "",
             (r["total"] >= meta) if meta else None),
            ("Amonestaciones", str(amon), "sin descuento" if r["factor"] >= 1 else
             f"descuento del {(1 - r['factor']) * 100:.0f} %", None if r["factor"] >= 1 else False)])
    else:
        _kpis(ctx, cont, [
            ("Acumulado", _soles(r["total"]), f"{r['ventas']} venta{'s' if r['ventas'] != 1 else ''}", None),
            ("Proyección de cierre", _soles(a["proyeccion"]),
             (f"{_soles(abs(dif))} {'sobre' if dif >= 0 else 'bajo'} la meta" if meta else "a tu ritmo actual"),
             (dif >= 0) if meta else None),
            ("Meta del mes", _soles(meta) if meta else "Sin meta",
             "asignada por tu supervisor" if meta else "tu supervisor aún no la asigna", None),
            ("Necesitas por día", _soles(a["necesario_diario"]) if meta else "--",
             f"hoy llevas {_soles(r['hoy_total'])}", (r["hoy_total"] >= a["necesario_diario"]) if meta else None)])

    # --- Graficos (los de la calculadora web)
    g1 = tk.Frame(cont, bg=C["bg"])
    g1.pack(fill="x", padx=18, pady=(14, 0))
    g1.columnconfigure(0, weight=3, uniform="g")
    g1.columnconfigure(1, weight=2, uniform="g")
    linea = _tarjeta(g1, ctx)
    linea.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
    _lbl(linea, "Avance del mes: real vs. meta vs. proyección", ctx, ("Archivo ExtraBold", 13)).pack(
        anchor="w", padx=14, pady=(12, 0))
    _lbl(linea, "Verde: lo que llevas · gris punteado: el camino a tu meta · ámbar: a dónde llegas a este ritmo",
         ctx, ctx.F["small"], C["text_dim"]).pack(anchor="w", padx=14)
    grafico_avance(ctx, linea, r).pack(fill="x", padx=10, pady=(4, 12))
    dona = _tarjeta(g1, ctx)
    dona.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
    _lbl(dona, "Comisión por tipo de venta", ctx, ("Archivo ExtraBold", 13)).pack(anchor="w", padx=14, pady=(12, 0))
    grafico_dona(ctx, dona, r["desglose"], tipos, alto=170).pack(fill="x", padx=10, pady=(4, 0))
    if r["desglose"]:
        _barras_desglose(ctx, dona, r["desglose"], tipos, maximo=4)
    tk.Frame(dona, bg=C["card"], height=10).pack()

    g2 = tk.Frame(cont, bg=C["bg"])
    g2.pack(fill="x", padx=18, pady=(14, 0))
    g2.columnconfigure(0, weight=3, uniform="g")
    g2.columnconfigure(1, weight=2, uniform="g")
    sem = _tarjeta(g2, ctx)
    sem.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
    _lbl(sem, "Avance semanal", ctx, ("Archivo ExtraBold", 13)).pack(anchor="w", padx=14, pady=(12, 0))
    _lbl(sem, "Barras: comisión de cada semana · línea ámbar: lo que necesitas por semana para tu meta",
         ctx, ctx.F["small"], C["text_dim"]).pack(anchor="w", padx=14)
    grafico_semanas(ctx, sem, r).pack(fill="x", padx=10, pady=(4, 12))
    res_mes = _tarjeta(g2, ctx)
    res_mes.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
    _lbl(res_mes, "Resumen del mes", ctx, ("Archivo ExtraBold", 13)).pack(anchor="w", padx=14, pady=(12, 6))
    for etq, val, color in (
            ("Meta diaria", _soles(a["meta_diaria"]) if meta else "--", None),
            ("Ritmo diario actual", _soles(a["ritmo_diario"]), None),
            ("Falta para la meta", _soles(a["faltante"]) if meta else "--",
             ("#B42318" if a["faltante"] > 0 else C["accent"]) if meta else None),
            ("Días hábiles", f"{a['dias_transcurridos']} de {a['dias_habiles']} · quedan {a['dias_restantes']}", None),
            ("N.º de ventas registradas", str(r["ventas"]), None),
            ("Amonestaciones", f"{amon} · " + ("sin descuento" if r["factor"] >= 1 else
                                              f"descuento {descuento_pct(r['factor'])}"),
             None if r["factor"] >= 1 else AMBAR_TXT)):
        f = tk.Frame(res_mes, bg=C["card"])
        f.pack(fill="x", padx=14, pady=3)
        _lbl(f, etq, ctx, ctx.F["label"], C["text_dim"]).pack(side="left")
        _lbl(f, val, ctx, ctx.F["label_bold"], color or C["text"]).pack(side="right")
    tk.Frame(res_mes, bg=C["card"], height=10).pack()

    # --- Calculadora + como se paga el tipo elegido
    medio = tk.Frame(cont, bg=C["bg"])
    medio.pack(fill="both", expand=True, padx=18, pady=(14, 0))
    medio.columnconfigure(0, weight=3, uniform="m")
    medio.columnconfigure(1, weight=2, uniform="m")
    calc = _tarjeta(medio, ctx)
    calc.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
    det = _tarjeta(medio, ctx)
    det.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
    zona_det = tk.Frame(det, bg=C["card"])
    zona_det.pack(fill="both", expand=True)

    def detalle_tipo(t, venta=None):
        for w in zona_det.winfo_children():
            w.destroy()
        if not t:
            return
        _lbl(zona_det, t["nombre"], ctx, ("Archivo ExtraBold", 13), wraplength=380, justify="left").pack(
            anchor="w", padx=14, pady=(12, 0))
        tabla, exp = _tabla_tipo(ctx, zona_det, t, resaltar=_fila_vigente(t, venta or {}))
        _lbl(zona_det, exp["forma"].upper(), ctx, ("Archivo SemiBold", 8),
             COLORES_TIPO.get(t.get("color"), C["accent"])).pack(anchor="w", padx=14, pady=(2, 6))
        tabla.pack(fill="x", padx=14)
        for c in exp["consideraciones"]:
            _lbl(zona_det, "• " + c, ctx, ctx.F["small"], AMBAR_TXT if "descuentan" in c else C["text_dim"],
                 wraplength=380, justify="left").pack(anchor="w", padx=14, pady=(4, 0))
        dd = r["desglose"].get(t["tipo_id"])
        desc = dd and t.get("aplica_amonestacion") and r["factor"] < 1
        _lbl(zona_det, (f"Este mes: {dd['ventas']} venta(s) · {_soles(dd['total'])}"
                        + (f" (descuento {descuento_pct(r['factor'])} por amonestación)" if desc else "") if dd else
                        "Este mes: todavía sin ventas de este tipo"), ctx, ctx.F["label_bold"],
             C["accent"] if dd else C["text_dim"]).pack(anchor="w", padx=14, pady=(8, 0))
        if t.get("fuente"):
            _lbl(zona_det, t["fuente"], ctx, ("Archivo", 8), C["text_dim"], wraplength=380,
                 justify="left").pack(anchor="w", padx=14, pady=(4, 12))

    mes_cerrado = cerrado
    if mes_cerrado:
        _lbl(calc, "Mes cerrado", ctx, ("Archivo ExtraBold", 13)).pack(anchor="w", padx=14, pady=(12, 4))
        _lbl(calc, f"Estás viendo {MESES[hoy.month - 1].lower()} {hoy.year}. Las ventas se registran en el mes "
                   "en curso: vuelve al mes actual en el selector de arriba.", ctx, ctx.F["label"],
             C["text_dim"], wraplength=520, justify="left").pack(anchor="w", padx=14, pady=(0, 12))
        if r["desglose"]:
            detalle_tipo(next((t for t in tipos if t["tipo_id"] == max(r["desglose"], key=lambda k: r["desglose"][k]["total"])), None))
    else:
        _formulario_venta(ctx, calc, d, r, recargar, detalle_tipo)

    ult = _tarjeta(cont, ctx, fill="both", expand=True, padx=18, pady=(14, 18))
    top = tk.Frame(ult, bg=C["card"])
    top.pack(fill="x", padx=14, pady=(12, 6))
    _lbl(top, "Últimas ventas", ctx, ("Archivo ExtraBold", 13)).pack(side="left")
    nombres = {t["tipo_id"]: t["nombre"] for t in tipos}
    ventas = sorted(r["con_comision"], key=lambda vc: (vc[0]["fecha"], vc[0].get("id") or 0), reverse=True)
    filas = [{"id": v.get("id"), "fecha": f"{v['fecha']:%d/%m}", "nombre": nombres.get(v["tipo_id"], v["tipo_id"]),
              "monto": _soles(v["monto_plan"]), "cantidad": v["cantidad"], "comision": _soles(c),
              "estado": v.get("nota") or ""} for v, c in ventas]
    tv = _tabla(ult, ctx, [("fecha", "Fecha"), ("nombre", "Tipo"), ("monto", "Monto"), ("cantidad", "Cant."),
                           ("comision", "Comisión"), ("estado", "Nota")], filas, alto=8,
                anchos={"fecha": 70, "nombre": 300, "monto": 100, "cantidad": 60, "comision": 100, "estado": 220})
    ids = {iid: f["id"] for iid, f in zip(tv.get_children(), filas)}

    def eliminar():
        sel = tv.selection()
        if not sel:
            ctx.messagebox.showinfo("Eliminar venta", "Selecciona una venta de la lista.", parent=cont.winfo_toplevel())
            return
        if not ctx.messagebox.askyesno("Eliminar venta", "¿Eliminar la venta seleccionada?", parent=cont.winfo_toplevel()):
            return
        venta_id = ids.get(sel[0])
        _en_hilo(ctx, lambda: dc.eliminar_venta(ctx.cliente(), venta_id, ctx.usuario),
                 lambda ok: recargar() if ok else ctx.messagebox.showerror(
                     "Eliminar venta", "No se pudo eliminar la venta.", parent=cont.winfo_toplevel()))

    if not mes_cerrado:
        ctx.boton_moderno(top, "Eliminar seleccionada", eliminar, primario=False, ancho=20).pack(side="right")


def _formulario_venta(ctx, parent, d, r, recargar, al_cambiar_tipo=None):
    C = ctx.C
    tipos, hoy = d["tipos"], d["hoy"]
    _lbl(parent, "Registrar venta", ctx, ("Archivo ExtraBold", 13)).pack(anchor="w", padx=14, pady=(12, 6))
    por_nombre = {t["nombre"]: t for t in tipos}
    form = tk.Frame(parent, bg=C["card"])
    form.pack(fill="x", padx=14)
    form.columnconfigure((0, 1), weight=1)

    def campo(fila, col, etiqueta, columnas=1):
        f = tk.Frame(form, bg=C["card"])
        f.grid(row=fila, column=col, columnspan=columnas, sticky="ew", padx=(0, 10), pady=4)
        _etiqueta_seccion(f, etiqueta, ctx).pack(anchor="w")
        return f

    f_tipo = campo(0, 0, "Tipo de venta", columnas=2)
    combo_tipo = ctx.combobox_moderno(f_tipo, values=list(por_nombre), state="readonly", width=48)
    combo_tipo.pack(anchor="w", fill="x")
    f_monto = campo(1, 0, "Monto del plan (S/)")
    e_monto = ctx.campo_entry_moderno(f_monto, ancho=20, fondo_blanco=True)
    e_monto.pack(anchor="w", fill="x")
    f_cant = campo(1, 1, "N.º de plays")
    combo_cant = ctx.combobox_moderno(f_cant, state="readonly", width=18)
    combo_cant.pack(anchor="w", fill="x")
    f_fecha = campo(2, 0, "Fecha (dd/mm/aaaa)")
    e_fecha = ctx.campo_entry_moderno(f_fecha, ancho=20, fondo_blanco=True)
    e_fecha.insert(0, f"{hoy:%d/%m/%Y}")
    e_fecha.pack(anchor="w", fill="x")
    f_nota = campo(2, 1, "Nota (opcional)")
    e_nota = ctx.campo_entry_moderno(f_nota, ancho=20, fondo_blanco=True)
    e_nota.pack(anchor="w", fill="x")

    bg_res = RELATO_BG
    res = tk.Frame(parent, bg=bg_res)
    res.pack(fill="x", padx=14, pady=(10, 6))
    lbl_res = tk.Label(res, text="Comisión de esta venta  S/ 0.00", bg=bg_res, fg=C["text"],
                       font=("Archivo ExtraBold", 14), anchor="w")
    lbl_res.pack(fill="x", padx=12, pady=(8, 0))
    lbl_tramo = tk.Label(res, text="", bg=bg_res, fg=C["text_dim"], font=("Archivo", 9), anchor="w",
                         justify="left", wraplength=560)
    lbl_tramo.pack(fill="x", padx=12, pady=(0, 8))
    estado = {}

    def tipo_actual():
        return por_nombre.get(combo_tipo.get())

    def leer():
        t = tipo_actual()
        if not t:
            return None, "Elige el tipo de venta."
        modo = t["calc_mode"]
        monto = 0.0
        if modo not in ("flatAmount", "tierByQty"):
            try:
                monto = _num(e_monto.get())
            except ValueError:
                return None, "El monto no es un número."
            if monto is None:
                return None, "Ingresa el monto del plan."
        cant = 1
        if modo == "tierByQty":
            cant = estado.get("cantidades", {}).get(combo_cant.get(), 1)
        fecha = _fecha(e_fecha.get())
        if fecha is None:
            return None, "La fecha debe ser dd/mm/aaaa."
        if fecha > hoy:
            return None, "La fecha no puede ser futura."
        return {"tipo_id": t["tipo_id"], "monto_plan": monto, "cantidad": cant, "fecha": fecha}, ""

    def actualizar(*_):
        t = tipo_actual()
        if not t:
            return
        modo = t["calc_mode"]
        f_monto.grid() if modo not in ("flatAmount", "tierByQty") else f_monto.grid_remove()
        if modo == "tierByQty":
            tramos = sorted(t.get("tramos") or [], key=lambda x: x.get("min", 0))
            estado["cantidades"] = {(x.get("label") or f"{x.get('min')}"): int(x.get("min") or 1) for x in tramos}
            combo_cant.configure(values=list(estado["cantidades"]))
            if combo_cant.get() not in estado["cantidades"]:
                combo_cant.set(next(iter(estado["cantidades"]), ""))
            f_cant.grid()
        else:
            f_cant.grid_remove()
        venta, _msg = leer()
        sin_monto = venta is None
        if venta is None:
            venta = {"tipo_id": t["tipo_id"], "monto_plan": 0, "cantidad": 1, "fecha": hoy}
        ventas_mes = [v for v, _c in r["con_comision"]] + [venta]
        c = cm.comision_venta(t, venta, ventas_mes, r["amonestaciones"], d["config"].get("tramos_amonestacion"))
        lbl_res.configure(text=f"Comisión de esta venta  {_soles(c)}")
        detalle = MODOS.get(modo, modo)
        if modo == "tierByAmount" and sin_monto:
            detalle = "Ingresa el monto del plan para ver el tramo"
        elif modo in ("tierByAmount", "tierByQty") and t.get("tramos"):
            tr = cm.buscar_tramo(t["tramos"], venta["monto_plan"] if modo == "tierByAmount" else venta["cantidad"])
            lo, hi = tr.get("min", 0), tr.get("max", 0)
            rango = (f"hasta {hi:g}" if lo <= -9999 else f"desde {lo:g}" if hi >= 99999 else f"{lo:g} a {hi:g}")
            detalle = f"Tramo {tr.get('label') or rango}"
        if t.get("aplica_amonestacion") and r["factor"] < 1:
            detalle += f" · descuento por amonestación: {descuento_pct(r['factor'])}"
        lbl_tramo.configure(text=f"{detalle} · tabla vigente de {ctx.campana or 'la campaña'}")
        if al_cambiar_tipo:
            clave = (t["tipo_id"], _fila_vigente(t, venta))
            if estado.get("detalle") != clave:
                estado["detalle"] = clave
                al_cambiar_tipo(t, venta)

    combo_tipo.bind("<<ComboboxSelected>>", actualizar)
    combo_cant.bind("<<ComboboxSelected>>", actualizar)
    for e in (e_monto, e_fecha):
        e.bind("<KeyRelease>", actualizar)
    if tipos:
        combo_tipo.set(tipos[0]["nombre"])
    actualizar()

    pie = tk.Frame(parent, bg=C["card"])
    pie.pack(fill="x", padx=14, pady=(4, 12))
    lbl_msg = _lbl(pie, "", ctx, ctx.F["small"], C["text_dim"])
    lbl_msg.pack(side="left")

    def registrar():
        venta, err = leer()
        if venta is None:
            lbl_msg.configure(text=err, fg=C["warning_dim"])
            return
        lbl_msg.configure(text="Registrando...", fg=C["text_dim"])

        def listo(resultado):
            v, msg = resultado
            if v is None:
                lbl_msg.configure(text=msg, fg=C["warning_dim"])
            else:
                recargar()
        _en_hilo(ctx, lambda: dc.registrar_venta(ctx.cliente(), ctx.usuario, ctx.campana, venta["fecha"],
                                                  venta["tipo_id"], venta["monto_plan"], venta["cantidad"],
                                                  e_nota.get().strip()),
                 listo, lambda e: lbl_msg.configure(text=f"No se pudo registrar: {e}", fg=C["warning_dim"]))

    ctx.boton_moderno(pie, "Registrar venta", registrar, ancho=18).pack(side="right")


# -----------------------------------------------------
# SUPERVISOR: Comisiones del equipo
# -----------------------------------------------------

def _cargar_equipo(ctx, campana, hoy):
    cli = ctx.cliente()
    tipos = dc.listar_tipos(cli, campana)
    ventas = dc.listar_ventas(cli, cm.inicio_mes(hoy), cm.fin_mes(hoy), campana=campana)
    metas = dc.listar_metas(cli, cm.inicio_mes(hoy), campana=campana)
    config = dc.leer_config(cli, campana)
    nombres = ctx.agentes_conocidos(campana)
    return {"tipos": tipos, "ventas": ventas, "metas": metas, "config": config, "nombres": nombres,
            "hoy": hoy, "campana": campana}


def abrir_comisiones_equipo(ctx):
    C = ctx.C
    win, cuerpo = _ventana(ctx, "Comisiones del equipo", 1180, 800)
    hoy = date.today()
    lbl_sub, lbl_titulo, _der = _cabecera(ctx, cuerpo, "COMISIONES DEL EQUIPO", "Comisiones del equipo")
    der = tk.Frame(cuerpo, bg=C["bg"])
    der.pack(fill="x", padx=18, pady=(0, 6))
    contenido = tk.Frame(cuerpo, bg=C["bg"])
    contenido.pack(fill="both", expand=True)
    estado = {"campana": None, "datos": None, "hasta": hoy}

    def elegir_mes(mes):
        estado["hasta"] = _hasta_para_mes(mes, hoy)
        cargar()

    def cargar(campana=None):
        campana = campana or estado["campana"]
        estado["campana"] = campana
        for w in contenido.winfo_children():
            w.destroy()
        aviso = _cargando(contenido, ctx)
        if not campana:
            aviso.configure(text="No tienes campañas asignadas.")
            return

        def listo(d):
            if win.winfo_exists():
                estado["datos"] = d
                for w in contenido.winfo_children():
                    w.destroy()
                _pintar_equipo(ctx, contenido, d, lbl_sub, lbl_titulo)
        _en_hilo(ctx, lambda: _cargar_equipo(ctx, campana, estado["hasta"]), listo,
                 lambda e: win.winfo_exists() and aviso.configure(text=f"No se pudieron cargar los datos: {e}"))

    abrir_config = getattr(ctx, "abrir_config_comisiones", None)
    if abrir_config:
        # La configuracion (tablas, metas, reglas) vive en el panel de
        # Configuracion, como la de voz: aca solo se mira.
        ctx.boton_moderno(der, "Configurar comisiones", abrir_config, primario=False,
                          ancho=22).pack(side="right", padx=(8, 0))
    def exportar():
        d = estado["datos"]
        if d is None or not d["tipos"]:
            ctx.messagebox.showinfo("Exportar a Excel", "No hay comisiones para exportar.", parent=win)
            return
        import exportar_excel
        exportar_a_excel(ctx, win, f"Comisiones_{d['campana']}_{d['hoy']:%Y-%m}.xlsx".replace(" ", "_"),
                         lambda ruta: exportar_excel.libro_comisiones(ruta, d["tipos"], d["ventas"], d["metas"],
                                                                      d["hoy"], d["config"], d["nombres"],
                                                                      d["campana"], ctx.usuario))
    ctx.boton_moderno(der, "Exportar Excel", exportar, primario=False, ancho=16).pack(side="right", padx=(8, 0))
    ctx.boton_moderno(der, "Tablas y condiciones",
                      lambda: estado["datos"] and abrir_tablas_explicadas(ctx, estado["datos"]["tipos"], None, win),
                      primario=False, ancho=22).pack(side="right", padx=(8, 0))
    inicial = _selector_campana(ctx, der, cargar, C["bg"])
    _selector_mes(ctx, der, _ultimos_meses(hoy), hoy, elegir_mes, C["bg"])
    cargar(inicial)
    return win


def _pintar_equipo(ctx, cont, d, lbl_sub, lbl_titulo):
    C = ctx.C
    hoy = d["hoy"]
    e = cm.resumen_equipo(d["tipos"], d["ventas"], d["metas"], hoy, d["config"], d["nombres"])
    a = e["avance"]
    lbl_sub.configure(text=f"COMISIONES DEL EQUIPO · {d['campana']} · {MESES[hoy.month - 1].upper()}, "
                           f"DÍA {a['dias_transcurridos']} DE {a['dias_habiles']} HÁBILES")
    if not d["tipos"]:
        lbl_titulo.configure(text="Falta configurar las tablas de comisión")
        _relato(cont, ctx, f"{d['campana']} todavía no tiene tablas de comisión. Se configuran en "
                           "Configuración > Comisiones (supervisor o Ejecutivo): puedes partir de las tablas "
                           "base de la calculadora y ajustarlas a la tabla vigente.")
        return
    cerrado = cm.inicio_mes(hoy) < cm.inicio_mes(date.today())
    if cerrado:
        relato = (f"El equipo cerró {MESES[hoy.month - 1].lower()} {hoy.year} con {_soles(e['total'])}"
                  + (f": el {e['total'] / e['meta'] * 100:.0f} % de la meta del equipo." if e["meta"] else ".")
                  + (f" {e['al_ritmo']} de {e['con_meta']} agentes cumplieron su meta." if e["con_meta"] else ""))
    else:
        relato = cm.relato_equipo(e)
    lbl_titulo.configure(text=relato.split(". ")[0].split(": ")[0].rstrip(".") + ".")
    _relato(cont, ctx, relato)
    _kpis(ctx, cont, [
        ("Acumulado del equipo", _soles(e["total"]), f"{e['ventas']} ventas", None),
        ("Cierre del mes" if cerrado else "Proyección de cierre", _soles(a["proyeccion"]),
         f"meta {_soles(e['meta'])} · {a['avance_proyectado'] * 100:.0f} %" if e["meta"] else "sin metas asignadas",
         (a["proyeccion"] >= e["meta"]) if e["meta"] else None),
        ("Ventas del mes" if cerrado else "Ventas de hoy", str(e["ventas"] if cerrado else e["hoy_ventas"]),
         f"{_soles(e['total'] if cerrado else e['hoy_total'])} en comisiones", None),
        ("Cumplieron su meta" if cerrado else "Al ritmo de su meta",
         f"{e['al_ritmo']} de {e['con_meta']}" if e["con_meta"] else "--",
         "100 % o más de la meta" if cerrado else "proyección ≥ 100 % de la meta", None)])

    # --- Graficos del equipo (los de la calculadora web, sumando a todos)
    g1 = tk.Frame(cont, bg=C["bg"])
    g1.pack(fill="x", padx=18, pady=(14, 0))
    g1.columnconfigure(0, weight=3, uniform="g")
    g1.columnconfigure(1, weight=2, uniform="g")
    linea = _tarjeta(g1, ctx)
    linea.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
    _lbl(linea, "Avance del equipo: real vs. meta vs. proyección", ctx, ("Archivo ExtraBold", 13)).pack(
        anchor="w", padx=14, pady=(12, 0))
    _lbl(linea, "Suma de todos los agentes · meta = suma de las metas asignadas", ctx, ctx.F["small"],
         C["text_dim"]).pack(anchor="w", padx=14)
    grafico_avance(ctx, linea, e).pack(fill="x", padx=10, pady=(4, 12))
    sem = _tarjeta(g1, ctx)
    sem.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
    _lbl(sem, "Avance semanal del equipo", ctx, ("Archivo ExtraBold", 13)).pack(anchor="w", padx=14, pady=(12, 0))
    _lbl(sem, "Línea ámbar: lo que el equipo necesita por semana", ctx, ctx.F["small"], C["text_dim"]).pack(
        anchor="w", padx=14)
    grafico_semanas(ctx, sem, e, alto=230).pack(fill="x", padx=10, pady=(4, 12))

    medio = tk.Frame(cont, bg=C["bg"])
    medio.pack(fill="x", padx=18, pady=(14, 0))
    medio.columnconfigure((0, 1), weight=1, uniform="m")
    dist = _tarjeta(medio, ctx)
    dist.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
    _lbl(dist, "¿Dónde está cada agente frente a su meta?", ctx, ("Archivo ExtraBold", 13)).pack(anchor="w", padx=14, pady=(12, 0))
    _lbl(dist, "Proyección de cierre como % de la meta individual", ctx, ctx.F["small"],
         C["text_dim"]).pack(anchor="w", padx=14, pady=(0, 6))
    colores = [C["accent"], "#7CC9A2", "#E8A23A", "#E05A4F"]
    n_max = max([n for _e, n in e["distribucion"]] + [1])
    for (etq, n), col in zip(e["distribucion"], colores):
        f = tk.Frame(dist, bg=C["card"])
        f.pack(fill="x", padx=14, pady=(4, 0))
        _lbl(f, etq, ctx, ctx.F["label"]).pack(side="left")
        _lbl(f, f"{n} agente{'s' if n != 1 else ''}", ctx, ctx.F["label_bold"]).pack(side="right")
        pb = ctk.CTkProgressBar(dist, height=8, corner_radius=4, fg_color=C["card_alt"], progress_color=col,
                                bg_color=C["card"])
        pb.set(n / n_max)
        pb.pack(fill="x", padx=14, pady=(2, 4))
    sin_meta = len(e["agentes"]) - e["con_meta"]
    _lbl(dist, f"{sin_meta} agente(s) sin meta asignada." if sin_meta else "", ctx, ctx.F["small"],
         C["text_dim"]).pack(anchor="w", padx=14, pady=(4, 12))
    tipo = _tarjeta(medio, ctx)
    tipo.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
    _lbl(tipo, "Comisión por tipo de venta", ctx, ("Archivo ExtraBold", 13)).pack(anchor="w", padx=14, pady=(12, 0))
    grafico_dona(ctx, tipo, e["desglose"], d["tipos"], alto=170).pack(fill="x", padx=10, pady=(4, 0))
    if e["desglose"]:
        _barras_desglose(ctx, tipo, e["desglose"], d["tipos"], maximo=5)
    else:
        _lbl(tipo, "Todavía no hay ventas este mes.", ctx, ctx.F["label"], C["text_dim"]).pack(anchor="w", padx=14)
    tk.Frame(tipo, bg=C["card"], height=8).pack()

    rk = _tarjeta(cont, ctx, fill="both", expand=True, padx=18, pady=(14, 6))
    _lbl(rk, "Ranking de comisiones del mes", ctx, ("Archivo ExtraBold", 13)).pack(anchor="w", padx=14, pady=(12, 6))
    filas = [{"puesto": r["puesto"], "nombre": nombre_corto(r["nombre"]) or r["usuario"], "usuario": r["usuario"],
              "acumulado": _soles(r["total"]), "proyeccion": _soles(r["avance"]["proyeccion"]),
              "meta": _soles(r["meta"]) if r["meta"] else "--",
              "pct": f"{r['pct_proyectado'] * 100:.0f} %" if r["pct_proyectado"] is not None else "--",
              "ventas": r["ventas"], "_alerta": r["meta"] and r["pct_proyectado"] < 0.7} for r in e["agentes"]]
    _tabla(rk, ctx, [("puesto", "#"), ("nombre", "Agente"), ("usuario", "Usuario"), ("acumulado", "Acumulado"),
                     ("proyeccion", "Proyección"), ("meta", "Meta"), ("pct", "% meta"), ("ventas", "Ventas")],
           filas, alto=10, resaltar=lambda f: "alerta" if f["_alerta"] else None,
           anchos={"puesto": 40, "nombre": 200, "usuario": 100, "acumulado": 110, "proyeccion": 110,
                   "meta": 100, "pct": 70, "ventas": 70})
    for r in e["amonestados"]:
        caja = tk.Frame(cont, bg=C["warning_light"])
        caja.pack(fill="x", padx=18, pady=(4, 0))
        tk.Label(caja, text=f"{nombre_corto(r['nombre']) or r['usuario']}: {r['amonestaciones']} amonestación(es) "
                            f"este mes; se le descuenta el {descuento_pct(r['factor'])} de la comisión "
                            "en los tipos afectados.",
                 bg=C["warning_light"], fg=C["warning_dim"], font=("Archivo SemiBold", 10),
                 anchor="w").pack(fill="x", padx=12, pady=6)
    tk.Frame(cont, bg=C["bg"], height=14).pack()


# -----------------------------------------------------
# SUPERVISOR: tablas de comision
# -----------------------------------------------------

def abrir_tablas(ctx, campana, al_cambiar=None, padre=None):
    C = ctx.C
    win, cuerpo = _ventana(ctx, f"Tablas de comisión · {campana}", 980, 640, padre)
    _lbl(cuerpo, f"TABLAS DE COMISIÓN · {campana}", ctx, ("Archivo SemiBold", 9), C["text_dim"],
         bg=C["bg"]).pack(anchor="w", padx=18, pady=(14, 0))
    _lbl(cuerpo, "Cuánto paga cada tipo de venta", ctx, ("Archivo ExtraBold", 18), bg=C["bg"]).pack(anchor="w", padx=18)
    _lbl(cuerpo, "Haz doble clic en un tipo para cambiar cuánto paga. 'Nuevo tipo' agrega otro; 'Activar / "
                 "desactivar' lo oculta a los agentes sin borrar sus ventas.", ctx, ctx.F["small"], C["text_dim"],
         bg=C["bg"], wraplength=900, justify="left").pack(anchor="w", padx=18)
    barra = tk.Frame(cuerpo, bg=C["bg"])
    barra.pack(fill="x", padx=18, pady=(8, 4))
    lbl_msg = _lbl(barra, "", ctx, ctx.F["small"], C["text_dim"], bg=C["bg"])
    lbl_msg.pack(side="left")
    lista = tk.Frame(cuerpo, bg=C["bg"])
    lista.pack(fill="both", expand=True)
    estado = {"tipos": []}

    def avisar(msg):
        lbl_msg.configure(text=msg)
        if al_cambiar:
            al_cambiar()

    def cargar():
        for w in lista.winfo_children():
            w.destroy()
        _cargando(lista, ctx)

        def listo(tipos):
            if not win.winfo_exists():
                return
            estado["tipos"] = tipos
            for w in lista.winfo_children():
                w.destroy()
            card = _tarjeta(lista, ctx, fill="both", expand=True, padx=18, pady=(6, 18))
            if not tipos:
                _lbl(card, "Esta campaña todavía no tiene tipos de venta. Lo más rápido: 'Partir de las tablas base' "
                           "copia los 12 tipos de la calculadora; después ajustas lo que cambie con doble clic.", ctx, ctx.F["label"],
                     C["text_dim"], wraplength=860, justify="left").pack(anchor="w", padx=14, pady=14)
                return
            filas = [{"orden": (t.get("orden") or 0) + 1, "nombre": t["nombre"], "modo": MODOS.get(t["calc_mode"], t["calc_mode"]),
                      "detalle": _detalle_tipo(t), "amon": "Sí" if t.get("aplica_amonestacion") else "No",
                      "estado": "Activo" if t.get("activo", True) else "Inactivo"} for t in tipos]
            tv = _tabla(card, ctx, [("orden", "#"), ("nombre", "Tipo"), ("modo", "Se paga"), ("detalle", "Cuánto"),
                                    ("amon", "Amonest. descuentan"), ("estado", "Estado")], filas, alto=12,
                        anchos={"orden": 36, "nombre": 260, "modo": 180, "detalle": 260, "amon": 130, "estado": 70})
            estado["tv"] = tv
            estado["por_iid"] = dict(zip(tv.get_children(), tipos))
            tv.bind("<Double-1>", lambda _e: editar())
        _en_hilo(ctx, lambda: dc.listar_tipos(ctx.cliente(), campana, incluir_inactivos=True), listo,
                 lambda e: lbl_msg.configure(text=f"No se pudieron cargar las tablas: {e}"))

    def seleccionado():
        tv = estado.get("tv")
        sel = tv.selection() if tv else ()
        return estado["por_iid"].get(sel[0]) if sel else None

    def editar():
        t = seleccionado()
        if t is None:
            lbl_msg.configure(text="Selecciona un tipo de la lista.")
            return
        _editor_tipo(ctx, campana, t, lambda m: (avisar(m), cargar()), padre=win)

    def nuevo():
        _editor_tipo(ctx, campana, None, lambda m: (avisar(m), cargar()), padre=win,
                     orden=max([t.get("orden") or 0 for t in estado["tipos"]] + [-1]) + 1)

    def activar():
        t = seleccionado()
        if t is None:
            lbl_msg.configure(text="Selecciona un tipo de la lista.")
            return
        t = dict(t, activo=not t.get("activo", True))
        _en_hilo(ctx, lambda: dc.guardar_tipo(ctx.cliente(), campana, t, ctx.usuario),
                 lambda res: (avisar(res[1]), cargar()))

    def base():
        if not ctx.messagebox.askyesno(
                "Partir de las tablas base",
                f"Se copiarán a {campana} los 12 tipos de la calculadora original (agosto 2026). "
                "Revísalos contra la tabla vigente de la campaña antes de que los agentes registren ventas.\n\n¿Continuar?",
                parent=win):
            return
        _en_hilo(ctx, lambda: dc.copiar_tipos_base(ctx.cliente(), campana, ctx.usuario),
                 lambda res: (avisar(res[1]), cargar()))

    ctx.boton_moderno(barra, "Activar / desactivar", activar, primario=False, ancho=18).pack(side="right", padx=(8, 0))
    ctx.boton_moderno(barra, "Editar seleccionado", editar, primario=False, ancho=18).pack(side="right", padx=(8, 0))
    ctx.boton_moderno(barra, "Nuevo tipo", nuevo, primario=False, ancho=12).pack(side="right", padx=(8, 0))
    ctx.boton_moderno(barra, "Partir de las tablas base", base, ancho=22).pack(side="right", padx=(8, 0))
    cargar()
    return win


# Formas de pago de un tipo de venta, en el orden en que se ofrecen, con su
# explicacion en lenguaje simple y un ejemplo.
GUIA_MODOS = [
    ("flatAmount", "Monto fijo por venta",
     "Cada venta paga lo mismo.", "Ej.: S/ 2 por cada upgrade."),
    ("flatPercent", "Porcentaje fijo del plan",
     "Cada venta paga un % del monto del plan.", "Ej.: 5 % de un plan de S/ 80 = S/ 4."),
    ("tierByAmount", "Según el monto del plan",
     "Mientras más alto el plan, más paga (por tramos).", "Ej.: desde S/ 264 paga S/ 40; desde S/ 352 paga S/ 80."),
    ("tierByQty", "Según la cantidad de plays",
     "Paga según cuántos plays tiene la venta.", "Ej.: 1 play S/ 4 · 2 plays S/ 5 · 3 o más S/ 7."),
    ("tierByMonthlyCount", "Según cuántas ventas lleva en el mes",
     "La venta paga más a medida que el agente suma ventas de este tipo en el mes.",
     "Ej.: de la 1.ª a la 9.ª S/ 3; desde la 10.ª S/ 5."),
    ("tierByMonthlyCumplimiento", "Según el cumplimiento de la meta del mes",
     "Paga un % del plan según cuánto lleva de la meta mensual de este tipo.",
     "Ej.: desde 80 % de la meta paga 6 %; desde 100 % paga 9 %."),
]
MODOS_TIER = ("tierByAmount", "tierByQty", "tierByMonthlyCount", "tierByMonthlyCumplimiento")
_INFINITO = 999999


def _n(v):
    """Numero para mostrar sin ceros de mas (12.5, 40, 0.04 -> '0.04')."""
    return f"{round(float(v), 4):g}"


def _paga_en_pct(modo, unidad):
    return modo == "tierByMonthlyCumplimiento" or (modo in MODOS_TIER and unidad == "percent")


def _texto_desde(modo, valor):
    """Como se lee el 'desde' de un tramo segun la forma de pago."""
    if modo == "tierByAmount":
        return f"S/ {_n(valor)}"
    if modo == "tierByQty":
        return f"{_n(valor)} play{'s' if valor != 1 else ''}"
    if modo == "tierByMonthlyCount":
        return f"la venta N.º {_n(valor)}"
    return f"{_n(valor)} % de la meta"


def tramos_a_filas(tipo):
    """Tramos guardados -> filas para editar en pantalla, en las unidades que
    entiende una persona: [{"desde", "paga", "etiqueta"}]. Los % se muestran
    enteros (0.05 -> 5) y el cumplimiento tambien (0.8 -> 80). Un 'desde'
    de -999999 (todo lo menor) se muestra como 0: el primer tramo ya cubre
    todo lo que quede por debajo."""
    modo = tipo.get("calc_mode")
    pct_paga = _paga_en_pct(modo, tipo.get("unidad"))
    filas = []
    for t in sorted(tipo.get("tramos") or [], key=lambda x: x.get("min", 0)):
        desde = max(float(t.get("min", 0)), 0.0)
        if modo == "tierByMonthlyCumplimiento":
            desde *= 100
        paga = float(t.get("value") or 0) * (100 if pct_paga else 1)
        filas.append({"desde": desde, "paga": paga, "etiqueta": t.get("label") or ""})
    return filas


def filas_a_tramos(filas, modo, unidad):
    """Filas de pantalla -> tramos como los usa el calculo (min, max, value).
    Cada tramo va desde su 'desde' hasta el siguiente. Lanza ValueError con
    un mensaje para la persona si algo no cuadra."""
    pct_paga = _paga_en_pct(modo, unidad)
    limpias = []
    for i, f in enumerate(filas, 1):
        d_txt, p_txt = str(f.get("desde", "")).strip(), str(f.get("paga", "")).strip()
        if not d_txt and not p_txt:
            continue
        try:
            desde = float(d_txt.replace(",", ".").replace("%", "").replace("S/", "").strip() or 0)
            paga = float(p_txt.replace(",", ".").replace("%", "").replace("S/", "").strip())
        except ValueError:
            raise ValueError(f"Tramo {i}: 'desde' y 'paga' deben ser números.") from None
        if desde < 0 or paga < 0:
            raise ValueError(f"Tramo {i}: los valores no pueden ser negativos.")
        if pct_paga and paga > 100:
            raise ValueError(f"Tramo {i}: el porcentaje va de 0 a 100.")
        limpias.append((desde, paga, (f.get("etiqueta") or "").strip()))
    if not limpias:
        raise ValueError("Agrega al menos un tramo.")
    limpias.sort(key=lambda x: x[0])
    for a, b in zip(limpias, limpias[1:]):
        if a[0] == b[0]:
            raise ValueError(f"Hay dos tramos que empiezan en {_n(a[0])}.")
    escala_desde = 0.01 if modo == "tierByMonthlyCumplimiento" else 1
    paso = 0.01 if modo in ("tierByAmount", "tierByMonthlyCumplimiento") else 1
    tramos = []
    for i, (desde, paga, etiqueta) in enumerate(limpias):
        siguiente = limpias[i + 1][0] if i + 1 < len(limpias) else None
        t = {"min": round(desde * escala_desde, 6),
             "max": round((siguiente - (paso if escala_desde == 1 else 1)) * escala_desde, 6)
             if siguiente is not None else _INFINITO,
             "value": round(paga / 100, 6) if pct_paga else paga}
        if etiqueta:
            t["label"] = etiqueta
        tramos.append(t)
    return tramos


def ejemplo_comision(tipo, monto=0.0, cantidad=1, n_mes=1, cumplimiento_pct=0.0):
    """Comision de una venta de prueba (sin amonestaciones), para el
    'Probar' del editor. n_mes: N.º de venta del tipo en el mes;
    cumplimiento_pct: % de la meta mensual del tipo."""
    modo = tipo.get("calc_mode")
    if modo == "tierByMonthlyCount":
        ventas = [{"tipo_id": tipo.get("tipo_id"), "monto_plan": monto}] * max(1, int(n_mes))
        return cm.comision_venta(tipo, {"monto_plan": monto}, ventas)
    if modo == "tierByMonthlyCumplimiento":
        return monto * cm.buscar_tramo(tipo.get("tramos"), cumplimiento_pct / 100)["value"]
    return cm.comision_venta(tipo, {"monto_plan": monto, "cantidad": cantidad})


def _detalle_tipo(t):
    """Como paga un tipo, en una linea, para la lista de tablas."""
    modo = t["calc_mode"]
    if modo == "flatAmount":
        return f"{_soles(t.get('tarifa') or 0)} por venta"
    if modo == "flatPercent":
        return f"{_n((t.get('tarifa') or 0) * 100)} % del plan"
    filas = tramos_a_filas(t)
    if not filas:
        return "sin tramos (no paga)"
    pct = _paga_en_pct(modo, t.get("unidad"))
    pagos = [f["paga"] for f in filas if f["paga"]]
    if not pagos:
        return "no paga"
    fmt = (lambda v: f"{_n(v)} %") if pct else _soles
    rango = fmt(min(pagos)) if min(pagos) == max(pagos) else f"{fmt(min(pagos))} a {fmt(max(pagos))}"
    por = {"tierByAmount": "según monto", "tierByQty": "según plays", "tierByMonthlyCount": "según ventas del mes",
           "tierByMonthlyCumplimiento": "según cumplimiento"}[modo]
    return f"{rango} {por} ({len(filas)} tramos)"


def _editor_tipo(ctx, campana, tipo, al_guardar, orden=0, padre=None):
    """Editor guiado de un tipo de venta: 1) nombre, 2) como se paga (con
    explicacion de cada forma), 3) cuanto (tarifa o tramos 'desde -> paga'
    en S/ o % enteros), 4) prueba en vivo y 5) si le aplican descuentos."""
    C = ctx.C
    win, cuerpo = _ventana(ctx, "Editar tipo de venta" if tipo else "Nuevo tipo de venta", 720, 820, padre)
    t = dict(tipo or {"calc_mode": "flatAmount", "unidad": "monto", "color": "jade", "orden": orden,
                      "activo": True, "aplica_amonestacion": False})
    est = {"modo": t["calc_mode"], "unidad": "percent" if t.get("unidad") == "percent" else "monto",
           "filas": [dict(f, desde=_n(f["desde"]), paga=_n(f["paga"])) for f in tramos_a_filas(t)]}

    def paso(numero, titulo, ayuda=None):
        card = _tarjeta(cuerpo, ctx, fill="x", padx=18, pady=(10, 0))
        cab = tk.Frame(card, bg=C["card"])
        cab.pack(fill="x", padx=14, pady=(12, 2))
        tk.Label(cab, text=str(numero), bg=C["accent"], fg="#FFFFFF", font=("Archivo ExtraBold", 10),
                 width=2).pack(side="left", padx=(0, 8))
        _lbl(cab, titulo, ctx, ("Archivo ExtraBold", 12)).pack(side="left")
        if ayuda:
            _lbl(card, ayuda, ctx, ctx.F["small"], C["text_dim"], justify="left", wraplength=620).pack(
                anchor="w", padx=14)
        return card

    # 1) nombre
    c1 = paso(1, "Nombre del tipo de venta", "Así lo verán los agentes al registrar una venta.")
    e_nombre = ctx.campo_entry_moderno(c1, ancho=60, fondo_blanco=True)
    e_nombre.insert(0, t.get("nombre") or "")
    e_nombre.pack(anchor="w", padx=14, pady=(6, 14), fill="x")

    # 2) como se paga
    c2 = paso(2, "¿Cómo se paga esta venta?")
    var_modo = tk.StringVar(value=est["modo"])
    for modo, titulo, expl, ej in GUIA_MODOS:
        op = tk.Frame(c2, bg=C["card"])
        op.pack(fill="x", padx=14, pady=(6, 0))
        ctk.CTkRadioButton(op, text=titulo, variable=var_modo, value=modo, command=lambda: cambiar_modo(),
                           font=("Archivo SemiBold", 11), text_color=C["text"], fg_color=C["accent"],
                           hover_color=C["accent"], bg_color=C["card"]).pack(anchor="w")
        _lbl(op, f"{expl} {ej}", ctx, ctx.F["small"], C["text_dim"], justify="left",
             wraplength=600).pack(anchor="w", padx=(28, 0))
    tk.Frame(c2, bg=C["card"], height=12).pack()

    # 3) cuanto
    c3 = paso(3, "¿Cuánto paga?")
    zona = tk.Frame(c3, bg=C["card"])
    zona.pack(fill="x", padx=14, pady=(6, 14))
    campos = {}

    # 4) probar
    c4 = paso(4, "Prueba el cálculo", "Escribe una venta de ejemplo y mira cuánto pagaría (sin amonestaciones).")
    zona_prueba = tk.Frame(c4, bg=C["card"])
    zona_prueba.pack(fill="x", padx=14, pady=(6, 0))
    lbl_res = _lbl(c4, "", ctx, ("Archivo ExtraBold", 13), C["accent"])
    lbl_res.pack(anchor="w", padx=14, pady=(6, 14))
    prueba = {}

    # 5) descuentos
    c5 = paso(5, "Descuento por amonestaciones",
              "Si lo marcas, las amonestaciones del agente reducen la comisión de este tipo según las reglas de "
              "la campaña (Configuración > Comisiones). Nunca suman.")
    var_amon = tk.BooleanVar(value=bool(t.get("aplica_amonestacion")))
    ctk.CTkCheckBox(c5, text="Las amonestaciones descuentan esta comisión", variable=var_amon,
                    font=("Archivo", 10), text_color=C["text"], fg_color=C["accent"], hover_color=C["accent"],
                    bg_color=C["card"]).pack(anchor="w", padx=14, pady=(6, 14))

    # mas opciones
    c6 = _tarjeta(cuerpo, ctx, fill="x", padx=18, pady=(10, 0))
    fila6 = tk.Frame(c6, bg=C["card"])
    fila6.pack(fill="x", padx=14, pady=12)
    _lbl(fila6, "Color", ctx, ctx.F["label_bold"]).pack(side="left")
    c_color = ctx.combobox_moderno(fila6, values=list(COLORES_TIPO), state="readonly", width=10)
    c_color.set(t.get("color") or "jade")
    c_color.pack(side="left", padx=(6, 16))
    _lbl(fila6, "Fuente (opcional)", ctx, ctx.F["label_bold"]).pack(side="left")
    e_fuente = ctx.campo_entry_moderno(fila6, ancho=34, fondo_blanco=True)
    e_fuente.insert(0, t.get("fuente") or "")
    e_fuente.pack(side="left", padx=6, fill="x", expand=True)

    pie = tk.Frame(cuerpo, bg=C["bg"])
    pie.pack(fill="x", padx=18, pady=14)
    lbl_err = _lbl(pie, "", ctx, ctx.F["label_bold"], C["warning_dim"], bg=C["bg"], wraplength=420,
                   justify="left")
    lbl_err.pack(side="left")

    def entrada(parent, ancho, valor="", al_cambiar=True):
        e = ctx.campo_entry_moderno(parent, ancho=ancho, fondo_blanco=True)
        if valor != "":
            e.insert(0, valor)
        if al_cambiar:
            e.bind("<KeyRelease>", lambda _e: probar())
        return e

    def leer_filas():
        if "filas" not in campos:
            return est["filas"]
        return [{"desde": d.get(), "paga": p.get(), "etiqueta": et.get() if et else ""}
                for d, p, et in campos["filas"]]

    def pintar_cuanto():
        for w in zona.winfo_children():
            w.destroy()
        campos.clear()
        modo = est["modo"]
        if modo in ("flatAmount", "flatPercent"):
            f = tk.Frame(zona, bg=C["card"])
            f.pack(anchor="w")
            if modo == "flatAmount":
                _lbl(f, "S/", ctx, ctx.F["label_bold"]).pack(side="left", padx=(0, 6))
                valor = _n(t["tarifa"]) if t.get("tarifa") is not None and t["calc_mode"] == modo else ""
            else:
                valor = _n(t["tarifa"] * 100) if t.get("tarifa") is not None and t["calc_mode"] == modo else ""
            campos["tarifa"] = entrada(f, 10, valor)
            campos["tarifa"].pack(side="left")
            _lbl(f, "por cada venta" if modo == "flatAmount" else "% del monto del plan (escribe 5 para 5 %)",
                 ctx, ctx.F["label"], C["text_dim"]).pack(side="left", padx=8)
            return
        if modo == "tierByMonthlyCumplimiento":
            fm = tk.Frame(zona, bg=C["card"])
            fm.pack(anchor="w", pady=(0, 8))
            _lbl(fm, "Meta mensual de este tipo: S/", ctx, ctx.F["label_bold"]).pack(side="left")
            campos["meta"] = entrada(fm, 12, _n(t["meta_mensual"]) if t.get("meta_mensual") else "")
            campos["meta"].pack(side="left", padx=6)
        else:
            fu = tk.Frame(zona, bg=C["card"])
            fu.pack(anchor="w", pady=(0, 8))
            _lbl(fu, "Los tramos pagan", ctx, ctx.F["label_bold"]).pack(side="left", padx=(0, 8))
            seg = ctk.CTkSegmentedButton(fu, values=["Soles (S/)", "% del plan"],
                                         command=lambda v: cambiar_unidad("percent" if v.startswith("%") else "monto"),
                                         fg_color=C["card_alt"], selected_color=C["accent"],
                                         selected_hover_color=C["accent"], unselected_color=C["card_alt"],
                                         unselected_hover_color=C["card_hover"], text_color=C["text"],
                                         font=("Archivo SemiBold", 10), corner_radius=10, height=30,
                                         bg_color=C["card"])
            seg.set("% del plan" if est["unidad"] == "percent" else "Soles (S/)")
            seg.pack(side="left")
        pct = _paga_en_pct(modo, est["unidad"])
        desde_txt = {"tierByAmount": "Plan desde S/", "tierByQty": "Desde N.º de plays",
                     "tierByMonthlyCount": "Desde la venta N.º", "tierByMonthlyCumplimiento": "Desde % de la meta"}[modo]
        _lbl(zona, "Cada tramo paga desde su valor hasta el siguiente; el último paga de ahí en adelante. "
                   "Lo que esté por debajo del primero paga como el primero.", ctx, ctx.F["small"],
             C["text_dim"], justify="left", wraplength=620).pack(anchor="w", pady=(0, 6))
        grilla = tk.Frame(zona, bg=C["card"])
        grilla.pack(anchor="w")
        con_etiqueta = modo == "tierByQty"
        cabeceras = [desde_txt, "Paga " + ("% del plan" if pct else "S/")] + (["Nombre (opcional)"] if con_etiqueta else [])
        for col, txt_ in enumerate(cabeceras):
            _etiqueta_seccion(grilla, txt_, ctx).grid(row=0, column=col, sticky="w", padx=(0, 10))
        campos["filas"] = []
        filas = est["filas"] or [{"desde": "0" if modo != "tierByQty" else "1", "paga": "", "etiqueta": ""}]
        for i, f in enumerate(filas, 1):
            d = entrada(grilla, 12, f.get("desde", ""))
            d.grid(row=i, column=0, sticky="w", padx=(0, 10), pady=2)
            p = entrada(grilla, 10, f.get("paga", ""))
            p.grid(row=i, column=1, sticky="w", padx=(0, 10), pady=2)
            et = None
            if con_etiqueta:
                et = entrada(grilla, 14, f.get("etiqueta", ""), al_cambiar=False)
                et.grid(row=i, column=2, sticky="w", padx=(0, 10), pady=2)
            ctx.boton_moderno(grilla, "Quitar", lambda i=i: quitar_fila(i - 1), primario=False,
                              ancho=8).grid(row=i, column=3 if con_etiqueta else 2, sticky="w", pady=2)
            campos["filas"].append((d, p, et))
        ctx.boton_moderno(zona, "+ Agregar tramo", agregar_fila, primario=False, ancho=16).pack(anchor="w", pady=(8, 0))

    def pintar_prueba():
        for w in zona_prueba.winfo_children():
            w.destroy()
        prueba.clear()
        modo = est["modo"]

        def caja(etq, valor):
            _lbl(zona_prueba, etq, ctx, ctx.F["label_bold"]).pack(side="left")
            e = entrada(zona_prueba, 9, valor)
            e.pack(side="left", padx=(6, 14))
            return e
        if modo != "flatAmount" and modo != "tierByQty":
            prueba["monto"] = caja("Monto del plan S/", "80")
        if modo == "tierByQty":
            prueba["cantidad"] = caja("Plays", "2")
        if modo == "tierByMonthlyCount":
            prueba["n_mes"] = caja("Es la venta N.º", "1")
        if modo == "tierByMonthlyCumplimiento":
            prueba["cumpl"] = caja("Cumplimiento %", "100")
        if modo == "flatAmount":
            _lbl(zona_prueba, "Toda venta paga la tarifa.", ctx, ctx.F["label"], C["text_dim"]).pack(side="left")

    def armar_tipo():
        """Tipo con lo que hay en pantalla (lanza ValueError si algo falla)."""
        modo = est["modo"]
        nuevo = dict(t, calc_mode=modo, unidad=est["unidad"] if modo in MODOS_TIER else "monto")
        if modo in ("flatAmount", "flatPercent"):
            v = _num(campos["tarifa"].get())
            if v is None:
                raise ValueError("Escribe cuánto paga.")
            nuevo.update(tarifa=v if modo == "flatAmount" else v / 100, tramos=None, meta_mensual=None)
        else:
            meta = _num(campos["meta"].get()) if "meta" in campos else None
            if modo == "tierByMonthlyCumplimiento" and not meta:
                raise ValueError("Escribe la meta mensual de este tipo.")
            nuevo.update(tramos=filas_a_tramos(leer_filas(), modo, nuevo["unidad"]), tarifa=None,
                         meta_mensual=meta)
            if modo == "tierByMonthlyCumplimiento":
                nuevo["unidad"] = "percent"
        return nuevo

    def probar():
        try:
            tp = armar_tipo()
            val = lambda k, d: _num(prueba[k].get()) if k in prueba and prueba[k].get().strip() else d  # noqa: E731
            c = ejemplo_comision(tp, monto=val("monto", 0) or 0, cantidad=int(val("cantidad", 1) or 1),
                                 n_mes=int(val("n_mes", 1) or 1), cumplimiento_pct=val("cumpl", 0) or 0)
            lbl_res.configure(text=f"Pagaría {_soles(c)}", fg=C["accent"])
        except (ValueError, TypeError) as e:
            lbl_res.configure(text=str(e) if str(e) else "Completa los valores para ver el resultado.",
                              fg=C["text_dim"])

    def cambiar_modo():
        est["filas"] = leer_filas() if est["modo"] in MODOS_TIER and var_modo.get() in MODOS_TIER else []
        est["modo"] = var_modo.get()
        if est["modo"] == "tierByMonthlyCumplimiento":
            est["unidad"] = "percent"
        pintar_cuanto()
        pintar_prueba()
        probar()

    def cambiar_unidad(u):
        est["filas"] = leer_filas()
        est["unidad"] = u
        pintar_cuanto()
        probar()

    def agregar_fila():
        est["filas"] = leer_filas() + [{"desde": "", "paga": "", "etiqueta": ""}]
        pintar_cuanto()

    def quitar_fila(i):
        filas = leer_filas()
        if len(filas) > 1:
            filas.pop(i)
        est["filas"] = filas
        pintar_cuanto()
        probar()

    def guardar():
        nombre = e_nombre.get().strip()
        if not nombre:
            lbl_err.configure(text="Falta el nombre.")
            return
        try:
            nuevo = armar_tipo()
        except ValueError as e:
            lbl_err.configure(text=str(e))
            return
        nuevo.update(nombre=nombre, aplica_amonestacion=var_amon.get(), color=c_color.get(),
                     fuente=e_fuente.get().strip())
        nuevo.setdefault("tipo_id", _slug(nombre))
        lbl_err.configure(text="Guardando...", fg=C["text_dim"])
        _en_hilo(ctx, lambda: dc.guardar_tipo(ctx.cliente(), campana, nuevo, ctx.usuario),
                 lambda res: (win.destroy(), al_guardar(res[1])) if res[0]
                 else lbl_err.configure(text=res[1], fg=C["warning_dim"]))

    ctx.boton_moderno(pie, "Guardar", guardar, ancho=12).pack(side="right")
    ctx.boton_moderno(pie, "Cancelar", win.destroy, primario=False, ancho=12).pack(side="right", padx=(0, 8))
    pintar_cuanto()
    pintar_prueba()
    probar()
    return win


# -----------------------------------------------------
# SUPERVISOR: metas y amonestaciones del mes
# -----------------------------------------------------

def abrir_metas(ctx, campana, al_cambiar=None, padre=None):
    C = ctx.C
    hoy = date.today()
    mes = cm.inicio_mes(hoy)
    win, cuerpo = _ventana(ctx, f"Metas y amonestaciones · {campana}", 820, 700, padre)
    _lbl(cuerpo, f"METAS Y AMONESTACIONES · {campana} · {MESES[mes.month - 1].upper()} {mes.year}", ctx,
         ("Archivo SemiBold", 9), C["text_dim"], bg=C["bg"]).pack(anchor="w", padx=18, pady=(14, 0))
    _lbl(cuerpo, "Meta de comisión de cada agente", ctx, ("Archivo ExtraBold", 18), bg=C["bg"]).pack(anchor="w", padx=18)
    _lbl(cuerpo, "Meta: cuánto debería ganar en comisiones este mes (S/); con ella se calcula su avance y su "
                 "proyección. Amonestaciones: cuántas tiene en el mes; descuentan según las reglas de la campaña. "
                 "Escribe una meta arriba y 'Aplicar a todos' para no llenarla uno por uno.", ctx, ctx.F["small"],
         C["text_dim"], bg=C["bg"], wraplength=760, justify="left").pack(anchor="w", padx=18)
    barra = tk.Frame(cuerpo, bg=C["bg"])
    barra.pack(fill="x", padx=18, pady=(8, 4))
    _lbl(barra, "Meta para todos (S/)", ctx, ctx.F["label_bold"], bg=C["bg"]).pack(side="left")
    e_todos = ctx.campo_entry_moderno(barra, ancho=12, fondo_blanco=True)
    e_todos.pack(side="left", padx=6)
    lista = tk.Frame(cuerpo, bg=C["bg"])
    lista.pack(fill="both", expand=True)
    pie = tk.Frame(cuerpo, bg=C["bg"])
    pie.pack(fill="x", padx=18, pady=(4, 16))
    lbl_msg = _lbl(pie, "", ctx, ctx.F["small"], C["text_dim"], bg=C["bg"])
    lbl_msg.pack(side="left")
    filas = []   # (usuario, entry_meta, entry_amon, valores_iniciales)

    def cargar():
        _cargando(lista, ctx)

        def listo(res):
            metas, nombres = res
            if not win.winfo_exists():
                return
            for w in lista.winfo_children():
                w.destroy()
            usuarios = {u.lower(): (u, n) for u, n in nombres.items()}
            for u, m in metas.items():
                usuarios.setdefault(u, (m["usuario"], ""))
            card = _tarjeta(lista, ctx, fill="both", expand=True, padx=18, pady=6)
            if not usuarios:
                _lbl(card, "No hay agentes registrados en esta campaña.", ctx, ctx.F["label"],
                     C["text_dim"]).pack(anchor="w", padx=14, pady=14)
                return
            grilla = tk.Frame(card, bg=C["card"])
            grilla.pack(fill="x", padx=14, pady=(12, 10))
            grilla.columnconfigure(0, minsize=260)
            grilla.columnconfigure(1, minsize=120)
            for col, txt_ in enumerate(("Agente", "Usuario", "Meta del mes S/", "Amonestaciones")):
                _etiqueta_seccion(grilla, txt_, ctx).grid(row=0, column=col, sticky="w", padx=(0, 10), pady=(0, 4))
            for i, clave in enumerate(sorted(usuarios, key=lambda k: (usuarios[k][1] or usuarios[k][0]).lower()), 1):
                u, n = usuarios[clave]
                m = metas.get(clave, {})
                _lbl(grilla, nombre_corto(n) or u, ctx, ("Archivo", 10)).grid(row=i, column=0, sticky="w")
                _lbl(grilla, u, ctx, ("Archivo", 9), C["text_dim"]).grid(row=i, column=1, sticky="w")
                em = ctx.campo_entry_moderno(grilla, ancho=11, fondo_blanco=True)
                ini_m = "" if not m.get("meta_comision") else f"{m['meta_comision']:g}"
                em.insert(0, ini_m)
                em.grid(row=i, column=2, sticky="w", padx=(0, 10), pady=1)
                ea = ctx.campo_entry_moderno(grilla, ancho=8, fondo_blanco=True)
                ini_a = str(m.get("amonestaciones") or 0)
                ea.insert(0, ini_a)
                ea.grid(row=i, column=3, sticky="w", pady=1)
                filas.append((u, em, ea, (ini_m, ini_a)))
        _en_hilo(ctx, lambda: (dc.listar_metas(ctx.cliente(), mes, campana=campana), ctx.agentes_conocidos(campana)),
                 listo, lambda e: lbl_msg.configure(text=f"No se pudieron cargar las metas: {e}"))

    def aplicar_todos():
        v = e_todos.get().strip()
        for _u, em, _ea, _ini in filas:
            em.delete(0, "end")
            em.insert(0, v)

    def guardar():
        cambios = []
        for u, em, ea, ini in filas:
            if (em.get().strip(), ea.get().strip()) == ini:
                continue
            try:
                meta = _num(em.get()) or 0
                amon = int(ea.get().strip() or 0)
            except ValueError:
                lbl_msg.configure(text=f"Revisa los números de {u}.", fg=C["warning_dim"])
                return
            cambios.append((u, meta, amon))
        if not cambios:
            lbl_msg.configure(text="No hay cambios que guardar.", fg=C["text_dim"])
            return
        lbl_msg.configure(text="Guardando...", fg=C["text_dim"])

        def trabajo():
            cli = ctx.cliente()
            return sum(dc.guardar_meta(cli, u, mes, campana, meta, amon, ctx.usuario) for u, meta, amon in cambios)

        def listo(ok):
            lbl_msg.configure(text=f"Se guardaron {ok} de {len(cambios)} agente(s).",
                              fg=C["text_dim"] if ok == len(cambios) else C["warning_dim"])
            if al_cambiar:
                al_cambiar()
        _en_hilo(ctx, trabajo, listo)

    ctx.boton_moderno(barra, "Aplicar a todos", aplicar_todos, primario=False, ancho=14).pack(side="left")
    ctx.boton_moderno(pie, "Guardar cambios", guardar, ancho=16).pack(side="right")
    cargar()
    return win


# -----------------------------------------------------
# CONFIGURACION: categoria "Comisiones" del panel de Configuracion
# -----------------------------------------------------

def descuento_pct(factor):
    """Texto del descuento por amonestacion a partir del factor de pago."""
    return f"{(1 - factor) * 100:.0f} %"


def reglas_a_filas(tramos):
    """[{count, factor}] -> [(amonestaciones, % de descuento)] sin la regla
    de 0 amonestaciones (que siempre es 'sin descuento')."""
    return [(int(t["count"]), round((1 - t["factor"]) * 100, 4))
            for t in sorted(tramos or [], key=lambda t: t["count"]) if int(t["count"]) > 0]


def filas_a_reglas(filas):
    """[(amonestaciones, % de descuento)] (textos o numeros) -> [{count,
    factor}] con factor = fraccion que se paga. Siempre agrega 0 -> sin
    descuento. Lanza ValueError con un mensaje para la persona."""
    reglas = {0: 1}
    for i, (c, pct) in enumerate(filas, 1):
        c, pct = str(c).strip(), str(pct).replace("%", "").replace(",", ".").strip()
        if not c and not pct:
            continue
        try:
            count, pct = int(c), float(pct)
        except ValueError:
            raise ValueError(f"Regla {i}: escribe números (ej. 1 amonestación → 100 %).") from None
        if count < 1:
            raise ValueError(f"Regla {i}: la cantidad de amonestaciones empieza en 1.")
        if not 0 <= pct <= 100:
            raise ValueError(f"Regla {i}: el descuento va de 0 a 100 %.")
        if count in reglas and count != 0:
            raise ValueError(f"Hay dos reglas para {count} amonestación(es).")
        reglas[count] = round(1 - pct / 100, 6)
    return [{"count": c, "factor": f} for c, f in sorted(reglas.items())]


def explicar_reglas(reglas):
    """Las reglas en palabras: 'Sin amonestaciones cobra todo. Con 1: se
    descuenta el 50 %. Con 2 o más: se descuenta el 100 %.'"""
    filas = reglas_a_filas(reglas)
    if not filas:
        return "Las amonestaciones no descuentan nada."
    partes = ["Sin amonestaciones se cobra el 100 %."]
    for i, (c, pct) in enumerate(filas):
        ultimo = i == len(filas) - 1
        cuantas = f"{c} o más" if ultimo else (str(c) if filas[i + 1][0] == c + 1 else f"{c} a {filas[i + 1][0] - 1}")
        partes.append(f"Con {cuantas}: se descuenta el {_n(pct)} %" + (" (no cobra nada)." if pct >= 100 else "."))
    return " ".join(partes)


def pintar_config_comisiones(ctx, parent, padre_win, bg_tarjeta=None):
    """Contenido de Configuracion > Comisiones (solo supervisor / Ejecutivo /
    Master: el agente nunca llega al panel completo), como una guia de 3
    pasos con su estado: 1) tablas de comision, 2) metas del mes, 3) reglas
    de amonestacion y dias habiles. Cada bloque guarda por su cuenta en
    Supabase; no depende del boton 'Guardar configuracion'."""
    C = ctx.C
    bg = bg_tarjeta or C["card"]
    campanas = ctx.campanas_permitidas() or []
    estado = {"campana": ctx.campana_activa() or (campanas[0] if campanas else None), "reglas": []}
    mes_txt = MESES[date.today().month - 1].lower()

    def lbl(par, texto, fuente=None, color=None, **pack):
        w = tk.Label(par, text=texto, bg=bg, fg=color or C["text"], font=fuente or ctx.F["label"],
                     justify="left", anchor="w", wraplength=430)
        w.pack(anchor="w", fill="x", **pack)
        return w

    if not campanas:
        lbl(parent, "No tienes campañas asignadas.", color=C["text_dim"])
        return
    lbl(parent, "Configura las comisiones en 3 pasos. Los agentes ven su comisión en 'Mis comisiones' "
                "apenas tengan tablas y meta.", ctx.F["small"], C["text_dim"], pady=(0, 8))
    fila = tk.Frame(parent, bg=bg)
    fila.pack(fill="x", pady=(0, 6))
    tk.Label(fila, text="Campaña", bg=bg, fg=C["text"], font=ctx.F["label_bold"]).pack(side="left", padx=(0, 8))
    combo = ctx.combobox_moderno(fila, values=campanas, state="readonly", width=24)
    combo.set(estado["campana"])
    combo.pack(side="left")

    def paso(numero, titulo, ayuda):
        caja = tk.Frame(parent, bg=bg, highlightthickness=1, highlightbackground=C["border"])
        caja.pack(fill="x", pady=(8, 0))
        cab = tk.Frame(caja, bg=bg)
        cab.pack(fill="x", padx=10, pady=(8, 0))
        tk.Label(cab, text=str(numero), bg=C["accent"], fg="#FFFFFF", font=("Archivo ExtraBold", 10),
                 width=2).pack(side="left", padx=(0, 8))
        tk.Label(cab, text=titulo, bg=bg, fg=C["text"], font=ctx.F["label_bold"]).pack(side="left")
        marca = tk.Label(cab, text="", bg=bg, font=ctx.F["label_bold"])
        marca.pack(side="right")
        cuerpo = tk.Frame(caja, bg=bg)
        cuerpo.pack(fill="x", padx=10, pady=(2, 10))
        lbl(cuerpo, ayuda, ctx.F["small"], C["text_dim"])
        return cuerpo, marca

    def marcar(marca, ok, texto):
        marca.configure(text=("✓ " if ok else "! ") + texto, fg=C["accent"] if ok else C["warning_dim"])

    # 1) tablas
    p1, m1 = paso(1, "Tablas de comisión", "Qué tipos de venta existen y cuánto paga cada uno.")
    lbl_tablas = lbl(p1, "Cargando...", ctx.F["small"], C["text"])
    ctx.boton_moderno(p1, "Ver y editar tablas", lambda: abrir_tablas(ctx, estado["campana"], refrescar, padre_win),
                      primario=False, ancho=20).pack(anchor="e", pady=(4, 0))

    # 2) metas
    p2, m2 = paso(2, f"Metas de {mes_txt}", "La meta de comisión (S/) de cada agente y sus amonestaciones del mes.")
    lbl_metas = lbl(p2, "Cargando...", ctx.F["small"], C["text"])
    ctx.boton_moderno(p2, "Asignar metas", lambda: abrir_metas(ctx, estado["campana"], refrescar, padre_win),
                      primario=False, ancho=20).pack(anchor="e", pady=(4, 0))

    # 3) reglas
    p3, m3 = paso(3, "Amonestaciones y días hábiles",
                  "Las amonestaciones DESCUENTAN comisión, solo en los tipos marcados con 'las amonestaciones "
                  "descuentan'. Nunca suman.")
    zona_reglas = tk.Frame(p3, bg=bg)
    zona_reglas.pack(fill="x", pady=(6, 0))
    lbl_explica = lbl(p3, "", ctx.F["small"], C["accent"], pady=(4, 0))
    var_dom = tk.BooleanVar(value=True)
    ctk.CTkCheckBox(p3, text="No contar los domingos como días hábiles (para el ritmo y la proyección)",
                    variable=var_dom, font=("Archivo", 10), text_color=C["text"], fg_color=C["accent"],
                    hover_color=C["accent"], bg_color=bg).pack(anchor="w", pady=(8, 4))
    pie = tk.Frame(p3, bg=bg)
    pie.pack(fill="x", pady=(4, 0))
    lbl_msg = tk.Label(pie, text="", bg=bg, fg=C["text_dim"], font=ctx.F["small"], wraplength=260, justify="left")
    lbl_msg.pack(side="left")
    entradas = []

    def leer_reglas():
        return [(c.get(), p.get()) for c, p in entradas]

    def explicar(*_):
        try:
            lbl_explica.configure(text=explicar_reglas(filas_a_reglas(leer_reglas())), fg=C["accent"])
        except ValueError as e:
            lbl_explica.configure(text=str(e), fg=C["warning_dim"])

    def pintar_reglas(filas):
        for w in zona_reglas.winfo_children():
            w.destroy()
        entradas.clear()
        for i, (c, pct) in enumerate(filas):
            f = tk.Frame(zona_reglas, bg=bg)
            f.pack(anchor="w", pady=2)
            tk.Label(f, text="Con", bg=bg, fg=C["text"], font=ctx.F["label"]).pack(side="left")
            ec = ctx.campo_entry_moderno(f, ancho=4, fondo_blanco=True)
            ec.configure(width=52)
            ec.insert(0, str(c))
            ec.pack(side="left", padx=4)
            tk.Label(f, text="o más amonestaciones, descontar", bg=bg, fg=C["text"],
                     font=ctx.F["label"]).pack(side="left")
            ep = ctx.campo_entry_moderno(f, ancho=4, fondo_blanco=True)
            ep.configure(width=56)
            ep.insert(0, _n(pct) if pct != "" else "")
            ep.pack(side="left", padx=4)
            tk.Label(f, text="%", bg=bg, fg=C["text"], font=ctx.F["label"]).pack(side="left")
            x = tk.Label(f, text="✕", bg=bg, fg=C["text_dim"], font=("Archivo SemiBold", 11), cursor="hand2")
            x.pack(side="left", padx=(10, 0))
            x.bind("<Button-1>", lambda _e, i=i: quitar(i))
            for e in (ec, ep):
                e.bind("<KeyRelease>", explicar)
            entradas.append((ec, ep))
        ctx.boton_moderno(zona_reglas, "+ Agregar regla", agregar, primario=False, ancho=16).pack(anchor="w", pady=(4, 0))
        explicar()

    def agregar():
        filas = leer_reglas()
        ultimo = max([int(c) for c, _p in filas if str(c).strip().isdigit()] + [0])
        pintar_reglas(filas + [(ultimo + 1, 100)])

    def quitar(i):
        filas = leer_reglas()
        filas.pop(i)
        pintar_reglas(filas)

    def guardar_reglas():
        try:
            reglas = filas_a_reglas(leer_reglas())
        except ValueError as e:
            lbl_msg.configure(text=str(e), fg=C["warning_dim"])
            return
        lbl_msg.configure(text="Guardando...", fg=C["text_dim"])
        _en_hilo(ctx, lambda: dc.guardar_config(ctx.cliente(), estado["campana"], var_dom.get(), reglas),
                 lambda ok: (lbl_msg.configure(text="Guardado." if ok else "No se pudo guardar.",
                                               fg=C["text_dim"] if ok else C["warning_dim"]),
                             ok and marcar(m3, True, "listo")))

    ctx.boton_moderno(pie, "Guardar reglas", guardar_reglas, ancho=16).pack(side="right")

    def refrescar(*_):
        campana = estado["campana"]
        hoy = date.today()

        def trabajo():
            cli = ctx.cliente()
            return (dc.listar_tipos(cli, campana, incluir_inactivos=True),
                    dc.listar_metas(cli, cm.inicio_mes(hoy), campana=campana), dc.leer_config(cli, campana),
                    ctx.agentes_conocidos(campana) if hasattr(ctx, "agentes_conocidos") else {})

        def listo(res):
            tipos, metas, cfg, agentes = res
            if not parent.winfo_exists() or campana != estado["campana"]:
                return
            activos = sum(1 for t in tipos if t.get("activo", True))
            if activos:
                lbl_tablas.configure(text=f"{activos} tipo(s) de venta activos.")
                marcar(m1, True, "listo")
            else:
                lbl_tablas.configure(text="Todavía no hay tablas: los agentes no pueden registrar ventas. Entra a "
                                          "'Ver y editar tablas' y usa 'Partir de las tablas base'.")
                marcar(m1, False, "falta")
            con_meta = sum(1 for m in metas.values() if m.get("meta_comision"))
            amon = sum(1 for m in metas.values() if m.get("amonestaciones"))
            total = len(agentes) or len(metas)
            lbl_metas.configure(text=(f"{con_meta} de {total} agente(s) con meta" if total else
                                      f"{con_meta} agente(s) con meta") + f" · {amon} con amonestaciones.")
            if con_meta and (not total or con_meta >= total):
                marcar(m2, True, "listo")
            else:
                marcar(m2, False, "faltan metas" if con_meta else "falta")
            var_dom.set(bool(cfg.get("excluir_domingos", True)))
            pintar_reglas(reglas_a_filas(cfg["tramos_amonestacion"]))
            marcar(m3, True, "listo")

        _en_hilo(ctx, trabajo, listo, lambda e: parent.winfo_exists() and lbl_tablas.configure(
            text=f"No se pudo leer la configuración: {e}"))

    def cambiar(_e=None):
        estado["campana"] = combo.get()
        refrescar()

    combo.bind("<<ComboboxSelected>>", cambiar)
    refrescar()
