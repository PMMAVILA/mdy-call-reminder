# =====================================================
# MDY CALL REMINDER - RELATOS (storytelling) DE LOS TABLEROS
# =====================================================
# Convierte los numeros en 1 a 3 frases que cuentan que esta pasando,
# cuanto falta y que accion concreta lo resuelve. Solo texto: sin
# pantallas ni base de datos, para poder probarlo y ajustarlo aislado.
import kpi_calculo as kc


def _pts(v):
    v = abs(v)
    return f"{v:.0f} punto" + ("" if round(v) == 1 else "s")


def _seg(v):
    v = int(round(abs(v)))
    return f"{v} s" if v < 60 else kc.formato_hms(v)


def relato_agente(periodo, act, obj_tnps, obj_tmg, proy=None, puesto=None, puesto_previo=None):
    """act: acumular() del periodo. proy: proyeccion_semana() (solo semana).
    puesto/puesto_previo: ranking del mes y al cierre de la semana anterior."""
    frases = []
    nombre_periodo = {"dia": "hoy", "semana": "esta semana", "mes": "este mes"}.get(periodo, periodo)
    if act["tnps"] is None:
        frases.append(f"Todavía no tienes encuestas {nombre_periodo}.")
    elif obj_tnps is not None:
        dif = act["tnps"] - obj_tnps
        if dif >= 0:
            t = f"Tu TNPS va {_pts(dif)} sobre el objetivo" if dif >= 0.5 else "Tu TNPS está justo en el objetivo"
        else:
            t = f"Tu TNPS está {_pts(dif)} bajo el objetivo"
        if proy and proy.get("tnps") is not None and periodo == "semana" and proy.get("dias_restantes"):
            t += f" y, a tu ritmo del mes, cierras la semana en {proy['tnps']:.0f}"
        frases.append(t + ".")
    if act["tmg"] is not None and obj_tmg is not None:
        dif = act["tmg"] - obj_tmg
        if dif <= 0:
            frases.append(f"El TMG va {_seg(dif)} dentro del objetivo ({kc.formato_hms(act['tmg'])}).")
        else:
            frases.append(f"El TMG es lo que más te frena: estás {_seg(dif)} sobre el objetivo "
                          f"({kc.formato_hms(act['tmg'])} frente a {kc.formato_hms(obj_tmg)}).")
    if puesto and puesto_previo and puesto_previo != puesto:
        if puesto < puesto_previo:
            frases.append(f"En el ranking del mes subiste {puesto_previo - puesto} "
                          f"puesto{'s' if puesto_previo - puesto > 1 else ''}: vas {puesto}.º.")
        else:
            frases.append(f"En el ranking del mes bajaste al {puesto}.º; una buena semana te devuelve arriba.")
    if obj_tnps is None and obj_tmg is None:
        frases.append("Tu supervisor todavía no fijó los objetivos de la semana.")
    return " ".join(frases)


def relato_equipo(act, obj_tnps, obj_tmg, proy=None, cumplen_ambos=None, total=None,
                  sobre_tmg=None, cumplen_previo=None):
    """sobre_tmg: lista de (usuario, tmg) de los agentes sobre el objetivo de TMG."""
    frases = []
    if act["tnps"] is not None and obj_tnps is not None:
        dif = act["tnps"] - obj_tnps
        t = (f"El TNPS del equipo va {_pts(dif)} sobre el objetivo" if dif >= 0
             else f"El TNPS del equipo está {_pts(dif)} bajo el objetivo")
        if proy and proy.get("tnps") is not None and proy.get("dias_restantes"):
            t += f" y proyecta cerrar la semana en {proy['tnps']:.0f}"
        frases.append(t + ".")
    if act["tmg"] is not None and obj_tmg is not None:
        dif = act["tmg"] - obj_tmg
        if dif <= 0:
            frases.append(f"El TMG está {_seg(dif)} dentro del objetivo.")
        else:
            t = f"El TMG está {_seg(dif)} arriba"
            if sobre_tmg:
                peores = sorted(sobre_tmg, key=lambda x: -x[1])[:4]
                t += f": lo explican sobre todo {len(peores)} agente{'s' if len(peores) > 1 else ''} " \
                     f"({', '.join(u for u, _ in peores)})"
            frases.append(t + ".")
    if cumplen_ambos is not None and total:
        t = f"Cumplen ambos indicadores {cumplen_ambos} de {total}"
        if cumplen_previo is not None and cumplen_previo != cumplen_ambos:
            dif = cumplen_ambos - cumplen_previo
            t += f", {abs(dif)} {'más' if dif > 0 else 'menos'} que la semana pasada"
        frases.append(t + ".")
    if obj_tnps is None and obj_tmg is None:
        frases.append("Falta fijar los objetivos de la semana en la pantalla de carga.")
    return " ".join(frases)


def relato_rachas(nuevas_semana, a_un_paso, cortadas):
    """nuevas_semana: cantidad de rachas de 3+ dias que nacieron esta semana.
    a_un_paso: lista de (usuario, texto). cortadas: lista de (usuario, indicador, dias)."""
    frases = []
    if nuevas_semana:
        frases.append(f"El equipo sumó {nuevas_semana} racha{'s' if nuevas_semana > 1 else ''} nueva"
                      f"{'s' if nuevas_semana > 1 else ''} esta semana.")
    if a_un_paso:
        n = len({u for u, _ in a_un_paso})
        frases.append(f"{n} agente{'s' if n > 1 else ''} "
                      f"está{'n' if n > 1 else ''} a un día de un hito.")
    largas = [c for c in cortadas if c[2] >= 5]
    if largas:
        u, ind, dias = max(largas, key=lambda c: c[2])
        frases.append(f"{u} cortó una racha de {ind} de {dias} días: es buen momento para reconocer "
                      f"lo que logró y ayudarle a retomarla.")
    return " ".join(frases) or "Todavía no hay rachas activas en el equipo."
