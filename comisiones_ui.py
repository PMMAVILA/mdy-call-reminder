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
from kpi_dashboard import (RELATO_BG, _hasta_para_mes, _selector_mes, _bloque_numero, _cargando, _en_hilo, _etiqueta_seccion, _lbl, _relato,
                           _selector_campana, _tabla, _tarjeta, _ventana, nombre_corto)

COLORES_TIPO = {"jade": "#17B381", "blue": "#3D7DE0", "violet": "#8B5CF6", "pink": "#EC6FA8", "amber": "#E8A23A"}
MODOS = {"flatPercent": "% fijo del monto", "flatAmount": "S/ fijo por venta",
         "tierByAmount": "Tramo por monto", "tierByQty": "Tramo por cantidad (plays)",
         "tierByMonthlyCount": "Tramo por N.º de ventas del mes",
         "tierByMonthlyCumplimiento": "% según cumplimiento del mes"}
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
    _lbl(cont, AVISO, ctx, ("Archivo", 9), C["text_dim"], bg=C["bg"]).pack(anchor="w", padx=22, pady=(0, 8))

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

    medio = tk.Frame(cont, bg=C["bg"])
    medio.pack(fill="both", expand=True, padx=18, pady=(14, 0))
    medio.columnconfigure(0, weight=3, uniform="m")
    medio.columnconfigure(1, weight=2, uniform="m")
    calc = _tarjeta(medio, ctx)
    calc.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
    mes_cerrado = cerrado
    if mes_cerrado:
        _lbl(calc, "Mes cerrado", ctx, ("Archivo ExtraBold", 13)).pack(anchor="w", padx=14, pady=(12, 4))
        _lbl(calc, f"Estás viendo {MESES[hoy.month - 1].lower()} {hoy.year}. Las ventas se registran en el mes "
                   "en curso: vuelve al mes actual en el selector de arriba.", ctx, ctx.F["label"],
             C["text_dim"], wraplength=520, justify="left").pack(anchor="w", padx=14, pady=(0, 12))
    else:
        _formulario_venta(ctx, calc, d, r, recargar)

    des = _tarjeta(medio, ctx)
    des.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
    _lbl(des, "De dónde viene tu comisión", ctx, ("Archivo ExtraBold", 13)).pack(anchor="w", padx=14, pady=(12, 6))
    if r["desglose"]:
        _barras_desglose(ctx, des, r["desglose"], tipos)
    else:
        _lbl(des, "Todavía no registras ventas este mes.", ctx, ctx.F["label"], C["text_dim"]).pack(anchor="w", padx=14)
    _lbl(des, f"Amonestaciones del mes: {amon} · " + (
        "sin descuento" if r["factor"] >= 1 else
        f"descuento del {descuento_pct(r['factor'])} en los tipos afectados"),
        ctx, ctx.F["small"], C["text_dim"] if r["factor"] >= 1 else C["warning_dim"]).pack(
        anchor="w", padx=14, pady=(10, 12))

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


def _formulario_venta(ctx, parent, d, r, recargar):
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
        lbl_tramo.configure(text=f"{detalle} · tabla vigente de {ctx.campana or 'la campaña'}"
                                 + (f"\n{t['fuente']}" if t.get("fuente") else ""))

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
    _lbl(tipo, "Por tipo de venta", ctx, ("Archivo ExtraBold", 13)).pack(anchor="w", padx=14, pady=(12, 6))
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
    _lbl(cuerpo, "Cómo se calcula cada tipo de venta", ctx, ("Archivo ExtraBold", 18), bg=C["bg"]).pack(anchor="w", padx=18)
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
                _lbl(card, "Esta campaña todavía no tiene tipos de venta. Usa 'Usar tablas base' para partir de "
                           "los 12 tipos de la calculadora y ajústalos a la tabla vigente.", ctx, ctx.F["label"],
                     C["text_dim"], wraplength=860, justify="left").pack(anchor="w", padx=14, pady=14)
                return
            filas = [{"orden": (t.get("orden") or 0) + 1, "nombre": t["nombre"], "modo": MODOS.get(t["calc_mode"], t["calc_mode"]),
                      "detalle": _detalle_tipo(t), "amon": "Sí" if t.get("aplica_amonestacion") else "No",
                      "estado": "Activo" if t.get("activo", True) else "Inactivo"} for t in tipos]
            tv = _tabla(card, ctx, [("orden", "#"), ("nombre", "Tipo"), ("modo", "Cálculo"), ("detalle", "Tarifa / tramos"),
                                    ("amon", "Desc. amonest."), ("estado", "Estado")], filas, alto=12,
                        anchos={"orden": 40, "nombre": 280, "modo": 180, "detalle": 240, "amon": 110, "estado": 80})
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
                "Usar tablas base",
                f"Se copiarán a {campana} los 12 tipos de la calculadora original (agosto 2026). "
                "Revísalos contra la tabla vigente de la campaña antes de que los agentes registren ventas.\n\n¿Continuar?",
                parent=win):
            return
        _en_hilo(ctx, lambda: dc.copiar_tipos_base(ctx.cliente(), campana, ctx.usuario),
                 lambda res: (avisar(res[1]), cargar()))

    ctx.boton_moderno(barra, "Activar / desactivar", activar, primario=False, ancho=18).pack(side="right", padx=(8, 0))
    ctx.boton_moderno(barra, "Editar", editar, primario=False, ancho=10).pack(side="right", padx=(8, 0))
    ctx.boton_moderno(barra, "Nuevo tipo", nuevo, primario=False, ancho=12).pack(side="right", padx=(8, 0))
    ctx.boton_moderno(barra, "Usar tablas base", base, ancho=16).pack(side="right", padx=(8, 0))
    cargar()
    return win


def _detalle_tipo(t):
    modo = t["calc_mode"]
    if modo == "flatAmount":
        return _soles(t.get("tarifa"))
    if modo == "flatPercent":
        return f"{(t.get('tarifa') or 0) * 100:g} %"
    tramos = sorted(t.get("tramos") or [], key=lambda x: x.get("min", 0))
    if not tramos:
        return "sin tramos"
    pct = t.get("unidad") == "percent" or modo == "tierByMonthlyCumplimiento"
    vals = [x["value"] for x in tramos if x.get("value")]
    if not vals:
        return f"{len(tramos)} tramos"
    fmt = (lambda v: f"{v * 100:g} %") if pct else _soles
    return f"{len(tramos)} tramos · {fmt(min(vals))} a {fmt(max(vals))}"


def _tramos_a_texto(tramos):
    return "\n".join(f"{x.get('min', '')}; {x.get('max', '')}; {x.get('value', '')}"
                     + (f"; {x['label']}" if x.get("label") else "")
                     for x in sorted(tramos or [], key=lambda x: x.get("min", 0)))


def _texto_a_tramos(texto):
    """'min; max; valor[; etiqueta]' por linea. Lanza ValueError si algo no cuadra."""
    tramos = []
    for n, linea in enumerate(texto.strip().splitlines(), 1):
        if not linea.strip():
            continue
        partes = [p.strip() for p in re.split(r"[;\t]", linea)]
        if len(partes) < 3:
            raise ValueError(f"Línea {n}: usa 'mínimo; máximo; valor'.")
        try:
            t = {"min": float(partes[0].replace(",", ".")), "max": float(partes[1].replace(",", ".")),
                 "value": float(partes[2].replace(",", "."))}
        except ValueError:
            raise ValueError(f"Línea {n}: mínimo, máximo y valor deben ser números.") from None
        if len(partes) > 3 and partes[3]:
            t["label"] = partes[3]
        tramos.append(t)
    return tramos


def _editor_tipo(ctx, campana, tipo, al_guardar, orden=0, padre=None):
    C = ctx.C
    win, cuerpo = _ventana(ctx, "Editar tipo de venta" if tipo else "Nuevo tipo de venta", 620, 790, padre)
    t = dict(tipo or {"calc_mode": "tierByAmount", "unidad": "monto", "color": "jade", "orden": orden,
                      "activo": True, "aplica_amonestacion": False})
    card = _tarjeta(cuerpo, ctx, fill="both", expand=True, padx=18, pady=14)

    def campo(etiqueta):
        _etiqueta_seccion(card, etiqueta, ctx).pack(anchor="w", padx=14, pady=(10, 2))

    campo("Nombre")
    e_nombre = ctx.campo_entry_moderno(card, ancho=60, fondo_blanco=True)
    e_nombre.insert(0, t.get("nombre") or "")
    e_nombre.pack(anchor="w", padx=14, fill="x")
    campo("Cómo se calcula")
    inv_modos = {v: k for k, v in MODOS.items()}
    c_modo = ctx.combobox_moderno(card, values=list(MODOS.values()), state="readonly", width=40)
    c_modo.set(MODOS.get(t["calc_mode"], ""))
    c_modo.pack(anchor="w", padx=14)
    campo("Los tramos pagan")
    c_unidad = ctx.combobox_moderno(card, values=["S/ fijo", "% del monto"], state="readonly", width=20)
    c_unidad.set("% del monto" if t.get("unidad") == "percent" else "S/ fijo")
    c_unidad.pack(anchor="w", padx=14)
    campo("Tarifa (modos fijos: S/ por venta, o fracción para %: 0.05 = 5 %)")
    e_tarifa = ctx.campo_entry_moderno(card, ancho=20, fondo_blanco=True)
    e_tarifa.insert(0, "" if t.get("tarifa") is None else f"{t['tarifa']:g}")
    e_tarifa.pack(anchor="w", padx=14)
    campo("Tramos: una línea por tramo · mínimo; máximo; valor; etiqueta (opcional)")
    _lbl(card, "Valor en S/, o en fracción si pagan % (0.09 = 9 %). Para plays: 2; 2; 5; 2 Play", ctx,
         ctx.F["small"], C["text_dim"]).pack(anchor="w", padx=14)
    txt = tk.Text(card, height=8, font=("Consolas", 10), bg="#FFFFFF", fg=C["text"], relief="solid", bd=1,
                  highlightthickness=0)
    txt.insert("1.0", _tramos_a_texto(t.get("tramos")))
    txt.pack(fill="x", padx=14, pady=(4, 0))
    campo("Meta mensual del tipo (solo '% según cumplimiento del mes')")
    e_meta = ctx.campo_entry_moderno(card, ancho=20, fondo_blanco=True)
    e_meta.insert(0, "" if t.get("meta_mensual") is None else f"{t['meta_mensual']:g}")
    e_meta.pack(anchor="w", padx=14)
    var_amon = tk.BooleanVar(value=bool(t.get("aplica_amonestacion")))
    ctk.CTkCheckBox(card, text="Las amonestaciones del agente descuentan esta comisión", variable=var_amon,
                    font=("Archivo", 10), text_color=C["text"], fg_color=C["accent"], hover_color=C["accent"],
                    bg_color=C["card"]).pack(anchor="w", padx=14, pady=(10, 0))
    campo("Color")
    c_color = ctx.combobox_moderno(card, values=list(COLORES_TIPO), state="readonly", width=12)
    c_color.set(t.get("color") or "jade")
    c_color.pack(anchor="w", padx=14)
    campo("Fuente (de qué tabla sale)")
    e_fuente = ctx.campo_entry_moderno(card, ancho=60, fondo_blanco=True)
    e_fuente.insert(0, t.get("fuente") or "")
    e_fuente.pack(anchor="w", padx=14, fill="x")
    pie = tk.Frame(card, bg=C["card"])
    pie.pack(fill="x", padx=14, pady=14)
    lbl_err = _lbl(pie, "", ctx, ctx.F["small"], C["warning_dim"])
    lbl_err.pack(side="left")

    def guardar():
        nombre = e_nombre.get().strip()
        if not nombre:
            lbl_err.configure(text="Falta el nombre.")
            return
        modo = inv_modos.get(c_modo.get())
        try:
            tarifa = _num(e_tarifa.get())
            meta = _num(e_meta.get())
            tramos = _texto_a_tramos(txt.get("1.0", "end"))
        except ValueError as e:
            lbl_err.configure(text=str(e) if "Línea" in str(e) else "Tarifa y meta deben ser números.")
            return
        if modo in ("flatAmount", "flatPercent") and tarifa is None:
            lbl_err.configure(text="Este cálculo necesita una tarifa.")
            return
        if modo not in ("flatAmount", "flatPercent") and not tramos:
            lbl_err.configure(text="Este cálculo necesita al menos un tramo.")
            return
        if modo == "tierByMonthlyCumplimiento" and not meta:
            lbl_err.configure(text="Este cálculo necesita la meta mensual del tipo.")
            return
        nuevo = dict(t, nombre=nombre, calc_mode=modo, tarifa=tarifa, meta_mensual=meta,
                     tramos=tramos or None, aplica_amonestacion=var_amon.get(), color=c_color.get(),
                     unidad="percent" if c_unidad.get() == "% del monto" else "monto",
                     fuente=e_fuente.get().strip())
        nuevo.setdefault("tipo_id", _slug(nombre))
        _en_hilo(ctx, lambda: dc.guardar_tipo(ctx.cliente(), campana, nuevo, ctx.usuario),
                 lambda res: (win.destroy(), al_guardar(res[1])) if res[0] else lbl_err.configure(text=res[1]))

    ctx.boton_moderno(pie, "Guardar", guardar, ancho=12).pack(side="right")
    ctx.boton_moderno(pie, "Cancelar", win.destroy, primario=False, ancho=12).pack(side="right", padx=(0, 8))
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
            for col, txt_ in enumerate(("Agente", "Usuario", "Meta S/", "Amonestaciones")):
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


def _reglas_a_texto(tramos):
    """[{count, factor}] -> 'amonestaciones; % de descuento' por linea."""
    return "\n".join(f"{int(t['count'])}; {(1 - t['factor']) * 100:g}"
                     for t in sorted(tramos, key=lambda t: t["count"]))


def _texto_a_reglas(texto):
    """'amonestaciones; % de descuento' por linea -> [{count, factor}], con
    factor = fraccion que se paga (1 - descuento). Sin regla para 0
    amonestaciones se asume 0 % de descuento."""
    reglas = []
    for n, linea in enumerate(texto.strip().splitlines(), 1):
        if not linea.strip():
            continue
        partes = [p.strip() for p in re.split(r"[;\t]", linea)]
        try:
            count, pct = int(partes[0]), float(partes[1].replace("%", "").replace(",", "."))
        except (ValueError, IndexError):
            raise ValueError(f"Línea {n}: usa 'amonestaciones; % de descuento' (ej. 1; 100).") from None
        if count < 0 or not 0 <= pct <= 100:
            raise ValueError(f"Línea {n}: el % va de 0 a 100.")
        reglas.append({"count": count, "factor": round(1 - pct / 100, 6)})
    if not any(r["count"] == 0 for r in reglas):
        reglas.append({"count": 0, "factor": 1})
    return sorted(reglas, key=lambda r: r["count"])


def pintar_config_comisiones(ctx, parent, padre_win, bg_tarjeta=None):
    """Contenido de Configuracion > Comisiones (solo supervisor / Ejecutivo /
    Master: el agente nunca llega al panel completo). Cada bloque guarda por
    su cuenta en Supabase; no depende del boton 'Guardar configuracion'."""
    C = ctx.C
    bg = bg_tarjeta or C["card"]
    campanas = ctx.campanas_permitidas() or []
    estado = {"campana": ctx.campana_activa() or (campanas[0] if campanas else None)}

    def lbl(texto, fuente=None, color=None, **pack):
        w = tk.Label(parent, text=texto, bg=bg, fg=color or C["text"], font=fuente or ctx.F["label"],
                     justify="left", anchor="w", wraplength=440)
        w.pack(anchor="w", fill="x", **pack)
        return w

    if not campanas:
        lbl("No tienes campañas asignadas.", color=C["text_dim"])
        return
    fila = tk.Frame(parent, bg=bg)
    fila.pack(fill="x", pady=(0, 8))
    tk.Label(fila, text="Campaña", bg=bg, fg=C["text"], font=ctx.F["label_bold"]).pack(side="left", padx=(0, 8))
    combo = ctx.combobox_moderno(fila, values=campanas, state="readonly", width=24)
    combo.set(estado["campana"])
    combo.pack(side="left")

    lbl("Tablas de comisión", ctx.F["label_bold"], pady=(8, 0))
    lbl_tablas = lbl("Cargando...", ctx.F["small"], C["text_dim"])
    ctx.boton_moderno(parent, "Editar tablas", lambda: abrir_tablas(ctx, estado["campana"], refrescar, padre_win),
                      primario=False, ancho=16).pack(anchor="e", pady=(2, 6))

    lbl(f"Metas y amonestaciones de {MESES[date.today().month - 1].lower()}", ctx.F["label_bold"], pady=(8, 0))
    lbl_metas = lbl("Cargando...", ctx.F["small"], C["text_dim"])
    ctx.boton_moderno(parent, "Asignar metas", lambda: abrir_metas(ctx, estado["campana"], refrescar, padre_win),
                      primario=False, ancho=16).pack(anchor="e", pady=(2, 6))

    lbl("Días hábiles y amonestaciones", ctx.F["label_bold"], pady=(8, 0))
    var_dom = tk.BooleanVar(value=True)
    ctk.CTkCheckBox(parent, text="Excluir domingos de los días hábiles (proyección y meta diaria)",
                    variable=var_dom, font=("Archivo", 10), text_color=C["text"], fg_color=C["accent"],
                    hover_color=C["accent"], bg_color=bg).pack(anchor="w", pady=(4, 6))
    lbl("Las amonestaciones DESCUENTAN comisión (solo en los tipos marcados). Una línea por regla: "
        "amonestaciones; % de descuento. Ej.: '1; 100' = con 1 o más se descuenta toda la comisión.",
        ctx.F["small"], C["text_dim"])
    txt = tk.Text(parent, height=3, font=("Consolas", 10), bg="#FFFFFF", fg=C["text"], relief="solid", bd=1,
                  highlightthickness=0)
    txt.pack(fill="x", pady=(4, 0))
    pie = tk.Frame(parent, bg=bg)
    pie.pack(fill="x", pady=(6, 0))
    lbl_msg = tk.Label(pie, text="", bg=bg, fg=C["text_dim"], font=ctx.F["small"], wraplength=260, justify="left")
    lbl_msg.pack(side="left")

    def guardar_reglas():
        try:
            reglas = _texto_a_reglas(txt.get("1.0", "end"))
        except ValueError as e:
            lbl_msg.configure(text=str(e), fg=C["warning_dim"])
            return
        lbl_msg.configure(text="Guardando...", fg=C["text_dim"])
        _en_hilo(ctx, lambda: dc.guardar_config(ctx.cliente(), estado["campana"], var_dom.get(), reglas),
                 lambda ok: lbl_msg.configure(text="Días hábiles y reglas guardados." if ok else "No se pudo guardar.",
                                              fg=C["text_dim"] if ok else C["warning_dim"]))

    ctx.boton_moderno(pie, "Guardar", guardar_reglas, ancho=12).pack(side="right")

    def refrescar(*_):
        campana = estado["campana"]
        hoy = date.today()

        def trabajo():
            cli = ctx.cliente()
            return (dc.listar_tipos(cli, campana, incluir_inactivos=True),
                    dc.listar_metas(cli, cm.inicio_mes(hoy), campana=campana), dc.leer_config(cli, campana))

        def listo(res):
            tipos, metas, cfg = res
            if not parent.winfo_exists() or campana != estado["campana"]:
                return
            activos = sum(1 for t in tipos if t.get("activo", True))
            lbl_tablas.configure(text=(f"{activos} tipo(s) activo(s) de {len(tipos)}." if tipos else
                                       "Sin tablas: los agentes no pueden registrar ventas. Usa 'Usar tablas base' "
                                       "dentro de Editar tablas y ajústalas a la tabla vigente."))
            con_meta = sum(1 for m in metas.values() if m.get("meta_comision"))
            amon = sum(1 for m in metas.values() if m.get("amonestaciones"))
            lbl_metas.configure(text=f"{con_meta} agente(s) con meta · {amon} con amonestaciones.")
            var_dom.set(bool(cfg.get("excluir_domingos", True)))
            txt.delete("1.0", "end")
            txt.insert("1.0", _reglas_a_texto(cfg["tramos_amonestacion"]))

        _en_hilo(ctx, trabajo, listo, lambda e: parent.winfo_exists() and lbl_tablas.configure(
            text=f"No se pudo leer la configuración: {e}"))

    def cambiar(_e=None):
        estado["campana"] = combo.get()
        refrescar()

    combo.bind("<<ComboboxSelected>>", cambiar)
    refrescar()
