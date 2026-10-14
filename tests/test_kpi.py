"""Pruebas del modulo de desempeno (sin base de datos ni pantallas).

    python -m unittest discover -s tests

Usan datos inventados: el reporte real tiene nombres de agentes y no se
sube al repositorio. kpi_importador se verifico ademas contra el cierre de
septiembre 2026 de CLARO PREMIUM (TNPS 84.7, TMG 00:13:44, 3514 encuestas).
"""
import os
import sys
import tempfile
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import kpi_calculo as kc  # noqa: E402
import kpi_rachas as kr  # noqa: E402


def fila(fecha, usuario="E1", direccion="Entrante", pro=0, neu=0, det=0, llamadas=0, segundos=0):
    return {"fecha": fecha, "usuario": usuario, "direccion": direccion, "nombre_agente": usuario,
            "encuestas": pro + neu + det, "promotores": pro, "neutros": neu, "detractores": det,
            "llamadas": llamadas, "segundos_conversacion": segundos}


class TestCalculo(unittest.TestCase):
    def test_conversion_de_notas(self):
        self.assertEqual([kc.nota_a_tnps(n) for n in range(11)],
                         [-100] * 7 + [0, 0] + [100, 100])
        self.assertIsNone(kc.nota_a_tnps("-"))
        self.assertEqual(kc.nota_a_tnps("10"), 100)
        self.assertEqual(kc.nota_a_tnps(9.0), 100)

    def test_tnps_es_promedio_de_conversiones(self):
        # 3 promotores (+300), 1 neutro (0), 1 detractor (-100) -> 200/5 = 40
        self.assertAlmostEqual(kc.tnps(3, 1, 5), 40.0)
        self.assertIsNone(kc.tnps(0, 0, 0))

    def test_formato_hms(self):
        self.assertEqual(kc.formato_hms(824), "00:13:44")
        self.assertEqual(kc.formato_hms(3725), "01:02:05")
        self.assertEqual(kc.formato_hms(None), "--:--:--")

    def test_acumulado_pondera_por_volumen(self):
        # Dia 1: 1 encuesta promotora (TNPS 100). Dia 2: 9 detractoras (-100).
        # El promedio de los dias daria 0; el acumulado real es -80.
        fs = [fila(date(2026, 9, 1), pro=1), fila(date(2026, 9, 2), det=9)]
        self.assertAlmostEqual(kc.acumular(fs)["tnps"], -80.0)

    def test_tmg_total_mezcla_direcciones(self):
        fs = [fila(date(2026, 9, 1), llamadas=2, segundos=1200),
              fila(date(2026, 9, 1), direccion="Saliente", llamadas=2, segundos=400)]
        self.assertEqual(kc.acumular(fs)["tmg"], 400)
        self.assertEqual(kc.acumular(fs, "Saliente")["tmg"], 200)

    def test_ranking_incluye_a_todos(self):
        fs = [fila(date(2026, 9, 1), "A", pro=10, llamadas=10, segundos=6000),
              fila(date(2026, 9, 1), "B", pro=1, llamadas=1, segundos=300),
              fila(date(2026, 9, 1), "C", llamadas=5, segundos=3000)]
        rk = kc.ranking(fs)
        self.assertEqual(len(rk), 3)
        # A y B empatan en puesto combinado (1+2)/2; desempata el mejor puesto
        # en TNPS, y en TNPS A gana el empate a 100 por tener mas encuestas.
        self.assertEqual([r["usuario"] for r in rk[:2]], ["A", "B"])
        self.assertEqual({r["usuario"]: r["puesto_tnps"] for r in rk}["C"], 3)  # sin encuestas -> al final

    def test_volumen_primero(self):
        d = date(2026, 9, 1)
        fs = [fila(d, "POCO", pro=1, llamadas=1, segundos=60),                     # 100 con 1 encuesta, TMG 60 s
              fila(d, "A", pro=9, det=1, llamadas=40, segundos=40 * 600),           # 80 con 10 encuestas
              fila(d, "B", pro=8, det=2, llamadas=50, segundos=50 * 500),           # 60 con 10 encuestas
              fila(d, "C", pro=17, det=3, llamadas=60, segundos=60 * 500)]          # 70 con 20 encuestas
        rk = {r["usuario"]: r for r in kc.ranking(fs)}
        # mediana de encuestas = 10: POCO (1) compite despues aunque tenga 100
        self.assertEqual(sorted(rk, key=lambda u: rk[u]["puesto_tnps"]), ["A", "C", "B", "POCO"])
        # mediana de llamadas = 45: compiten primero B y C (empatan en 500 s; gana C por mas
        # llamadas); A (40) y POCO (1) quedan debajo de la mediana y se ordenan entre ellos por TMG
        self.assertEqual(sorted(rk, key=lambda u: rk[u]["puesto_tmg"]), ["C", "B", "POCO", "A"])
        self.assertFalse(rk["POCO"]["volumen_ok_tnps"])

    def test_ranking_guardado_se_reordena_con_la_regla_vigente(self):
        try:
            import kpi_dashboard as kd
        except Exception as e:  # sin tkinter
            self.skipTest(str(e))
        # Como quedo guardado septiembre con la regla anterior: 100 con pocas encuestas arriba
        guardado = [
            {"usuario": "MARY", "puesto": 1, "puesto_tnps": 1, "puesto_tmg": 9, "tnps": 100.0, "encuestas": 23, "tmg_seg": 900, "llamadas": 60},
            {"usuario": "SILVANA", "puesto": 2, "puesto_tnps": 2, "puesto_tmg": 8, "tnps": 100.0, "encuestas": 8, "tmg_seg": 880, "llamadas": 30},
            {"usuario": "ANTONY", "puesto": 3, "puesto_tnps": 3, "puesto_tmg": 2, "tnps": 93.6, "encuestas": 171, "tmg_seg": 729, "llamadas": 404},
            {"usuario": "FRANCO", "puesto": 4, "puesto_tnps": 4, "puesto_tmg": 1, "tnps": 92.5, "encuestas": 107, "tmg_seg": 654, "llamadas": 220},
            {"usuario": "OTRO", "puesto": 5, "puesto_tnps": 5, "puesto_tmg": 3, "tnps": 80.0, "encuestas": 40, "tmg_seg": 700, "llamadas": 300}]
        rk = kd.reordenar_ranking_guardado(guardado)
        por_tnps = [r["usuario"] for r in sorted(rk, key=lambda r: r["puesto_tnps"])]
        por_tmg = [r["usuario"] for r in sorted(rk, key=lambda r: r["puesto_tmg"])]
        self.assertEqual(por_tnps, ["ANTONY", "FRANCO", "OTRO", "MARY", "SILVANA"])   # mediana 40 encuestas
        self.assertEqual(por_tmg, ["FRANCO", "OTRO", "ANTONY", "SILVANA", "MARY"])    # mediana 220 llamadas; debajo, por TMG
        self.assertIn("tmg_seg", rk[0])

    def test_proyeccion_repite_ritmo_del_mes(self):
        lunes = date(2026, 9, 14)
        mes = [fila(date(2026, 9, d), pro=4, det=1, llamadas=10, segundos=6000) for d in range(1, 11)]
        semana = [fila(lunes, pro=1, det=1, llamadas=10, segundos=9000)]
        p = kc.proyeccion_semana(semana, mes, lunes, dias_laborables=7)
        self.assertEqual(p["dias_restantes"], 6)
        self.assertGreater(p["tnps"], kc.acumular(semana)["tnps"])
        self.assertLess(p["tmg"], kc.acumular(semana)["tmg"])


class TestRachas(unittest.TestCase):
    def setUp(self):
        self.obj = kr.Objetivos([{"semana_inicio": date(2026, 8, 31), "usuario": "",
                                  "tnps_objetivo": 50, "tmg_objetivo_seg": 600}])

    def test_objetivo_por_agente_y_herencia(self):
        obj = kr.Objetivos([
            {"semana_inicio": date(2026, 8, 31), "usuario": "", "tnps_objetivo": 50, "tmg_objetivo_seg": 600},
            {"semana_inicio": date(2026, 9, 14), "usuario": "E9", "tnps_objetivo": 70, "tmg_objetivo_seg": 500}])
        self.assertEqual(obj.para("E1", date(2026, 9, 20)), (50, 600))   # hereda la semana del 31/08
        self.assertEqual(obj.para("E9", date(2026, 9, 20)), (70, 500))
        self.assertEqual(obj.para("E9", date(2026, 9, 2)), (50, 600))
        self.assertEqual(kr.Objetivos([]).para("E1", date(2026, 9, 2)), (None, None))

    def test_descanso_no_corta_la_racha(self):
        fs = [fila(date(2026, 9, d), pro=1, llamadas=1, segundos=300) for d in (1, 2, 4, 5)]
        r = kr.rachas(fs, "E1", self.obj, date(2026, 9, 5))
        self.assertEqual(r["tnps"]["dias"], 4)   # el 3 no tiene datos: no corta
        self.assertEqual(r["tmg"]["dias"], 4)

    def test_dia_incumplido_corta(self):
        fs = [fila(date(2026, 9, 1), pro=1), fila(date(2026, 9, 2), det=1), fila(date(2026, 9, 3), pro=1)]
        self.assertEqual(kr.rachas(fs, "E1", self.obj, date(2026, 9, 3))["tnps"]["dias"], 1)

    def test_medallas_de_dias_semana_y_mes(self):
        # Todo septiembre perfecto en ambos indicadores
        fs = [fila(date(2026, 9, d), pro=2, llamadas=5, segundos=2500) for d in range(1, 31)]
        v = kr.vitrina(kr.medallas_agente(fs, "E1", self.obj, date(2026, 10, 13)))
        self.assertEqual(v["tnps_chispa"]["veces"], 1)          # la racha llega a 3 una sola vez
        self.assertEqual(v["tnps_corazon_fuego"]["veces"], 1)
        self.assertEqual(v["tmg_maestro_tiempo"]["veces"], 1)
        self.assertIn("doble_corona", v)
        self.assertIn("tnps_llama", v)
        self.assertNotIn("leyenda_mdy", v)                      # hace falta 3 meses

    def test_numero_uno_y_remontada(self):
        fs = []
        # B arranca ultimo y termina el mes primero; A empeora
        for d in range(1, 31):
            dia = date(2026, 9, d)
            buena = d > 13
            fs.append(fila(dia, "A", pro=1 if d <= 13 else 0, det=0 if d <= 13 else 2, llamadas=2, segundos=1200))
            fs.append(fila(dia, "B", pro=3 if buena else 0, det=0 if buena else 1, llamadas=2, segundos=200 if buena else 2000))
            for k in range(10):
                fs.append(fila(dia, f"X{k}", pro=1, neu=1, llamadas=2, segundos=1000 + k))
        logros = kr.medallas_ranking(fs, date(2026, 10, 13))
        self.assertIn(("numero_uno", date(2026, 9, 30)), logros.get("B", []))
        # B sube 5+ puestos en el acumulado del mes; la semana del 28/09 al
        # 04/10 se evalua al 30/09 (cierre de su mes), no en octubre.
        self.assertTrue(any(m == "remontada" for m, _ in logros.get("B", [])))
        self.assertNotIn("remontada", [m for m, _ in logros.get("A", [])])


class TestImportador(unittest.TestCase):
    def test_lee_xlsx_con_reglas(self):
        try:
            import openpyxl
        except ImportError:
            self.skipTest("openpyxl no instalado")
        import kpi_importador as ki
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["Report De Trazabilidad(BPO)"])
        ws.append(["BPO PREMIUM_MDY"])
        ws.append([])
        ws.append(["FECHA", "HORA DE INICIO", "SN DE LLAMADA", "CAMPANA", "TIEMPO CONVERSACION", "USUARIO AGENTE",
                   "NOMBRE AGENTE", "RESPUESTA PREGUNTA 1", "RESPUESTA PREGUNTA 2", "DIRECCION INICIAL"])
        ws.append(["01/09/2026", "10:00:00", "SN1", "Postpago", "600", "E1", "Ana", "10", "0", "Entrante"])
        ws.append(["01/09/2026", "10:00:00", "SN1", "Postpago", "600", "E1", "Ana", "0", "0", "Entrante"])  # duplicado exacto
        ws.append(["01/09/2026", "10:15:00", "SN1", "Postpago", "300", "E1", "Ana", "9", "-", "Entrante"])  # mismo SN, otra hora: cuenta
        ws.append(["01/09/2026", "11:00:00", "-", "Hfc", "300", "E1", "Ana", "5", "-", "Entrante"])          # SN vacio cuenta
        ws.append(["01/09/2026", "11:05:00", "-", "Hfc", "0", "-", "-", "-", "-", "Entrante"])               # sin agente
        ws.append(["01/09/2026", "12:00:00", "SN3", "-", "0", "E1", "Ana", "-", "-", "Saliente"])             # conv 0
        ws.append(["02/09/2026", "09:00:00", "SN4", "-", "120", "E2", "Beto", "8", "-", "Saliente"])
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "reporte.xlsx")
            wb.save(ruta)
            r = ki.leer_reporte(ruta)
        self.assertEqual(r.campana_reporte, "PREMIUM_MDY")
        self.assertEqual((r.sn_repetidos, r.sin_agente), (1, 1))
        e1 = kc.acumular([f for f in r.filas_diarias if f["usuario"] == "E1"])
        self.assertEqual((e1["encuestas"], e1["promotores"], e1["detractores"]), (3, 2, 1))  # P2 ignorada
        self.assertEqual((e1["llamadas"], e1["tmg"]), (3, 400))                             # conv 0 no cuenta
        self.assertEqual(r.fechas, [date(2026, 9, 1), date(2026, 9, 2)])


class TestComisiones(unittest.TestCase):
    """Ejemplos confirmados con la calculadora original (README de COMISIONES)."""

    def setUp(self):
        import comisiones
        self.c = comisiones
        self.t = {t["tipo_id"]: t for t in comisiones.tipos_base()}

    def com(self, tid, monto=0, cant=1, amon=0):
        return self.c.comision_venta(self.t[tid], {"monto_plan": monto, "cantidad": cant}, amonestaciones=amon)

    def test_tablas_base(self):
        self.assertEqual(len(self.t), 12)
        self.assertAlmostEqual(self.com("alta-porta-hfc", 100), 9.0)          # 9 % desde S/ 100
        self.assertAlmostEqual(self.com("alta-porta-hfc", 109), 9.81)
        self.assertAlmostEqual(self.com("renovacion-atc-ft", 45), 4.0)        # tramo 45 a 54
        self.assertAlmostEqual(self.com("migra-hfc-tramo", 412), 125.0)
        self.assertAlmostEqual(self.com("portabilidad-alta-fija", 79.9, 2), 5.0)   # 2 Play
        self.assertAlmostEqual(self.com("upgrade-movil-fija"), 2.0)

    def test_amonestacion_nunca_suma(self):
        # Las amonestaciones solo descuentan: con cualquier cantidad, ninguna venta paga mas que sin ellas
        for tid in self.t:
            base = self.com(tid, 109, 2)
            for n in range(4):
                self.assertLessEqual(self.com(tid, 109, 2, amon=n), base)

    def test_amonestacion_solo_en_tipos_marcados(self):
        self.assertEqual(self.com("alta-porta-hfc", 100, amon=1), 0)        # aplica
        self.assertAlmostEqual(self.com("renovacion-atc-ft", 45, amon=1), 4.0)  # no aplica

    def test_proyeccion_por_dias_habiles(self):
        # octubre 2026: 27 dias habiles sin domingos; al 13/10 van 11
        a = self.c.avance_mes(1100, 3000, date(2026, 10, 13))
        self.assertEqual((a["dias_habiles"], a["dias_transcurridos"]), (27, 11))
        self.assertAlmostEqual(a["proyeccion"], 2700.0)
        self.assertAlmostEqual(a["necesario_diario"], 1900 / 16)

    def test_resumen_equipo_distribucion(self):
        hoy = date(2026, 10, 13)
        v = lambda u, m: {"usuario": u, "fecha": date(2026, 10, 5), "tipo_id": "migra-hfc-tramo",  # noqa: E731
                          "monto_plan": m, "cantidad": 1}
        ventas = [v("A", 412)] * 10 + [v("B", 412)] * 2       # A: 1250, B: 250
        metas = {"a": {"usuario": "A", "meta_comision": 2000, "amonestaciones": 0},
                 "b": {"usuario": "B", "meta_comision": 2000, "amonestaciones": 1},
                 "c": {"usuario": "C", "meta_comision": 0, "amonestaciones": 0}}
        e = self.c.resumen_equipo(list(self.t.values()), ventas, metas, hoy)
        self.assertEqual([r["usuario"] for r in e["agentes"]][:2], ["A", "B"])
        self.assertAlmostEqual(e["total"], 1500)
        self.assertEqual((e["al_ritmo"], e["con_meta"]), (1, 2))   # A proyecta 3068 >= 2000
        self.assertEqual(dict(e["distribucion"])["Menos de 70 %"], 1)
        self.assertEqual([r["usuario"] for r in e["amonestados"]], ["B"])
        self.assertAlmostEqual(e["agentes"][1]["total"], 250)      # migra-hfc no se reduce
        self.assertIn("1 de 2 agentes", self.c.relato_equipo(e))

    def test_tablero_como_la_web(self):
        c = self.c
        tipos = [{"tipo_id": "f", "nombre": "Fijo", "calc_mode": "flatAmount", "tarifa": 10}]
        hoy = date(2026, 10, 14)   # miercoles; domingos 4 y 11 no cuentan
        ventas = [{"tipo_id": "f", "fecha": date(2026, 10, d), "monto_plan": 0, "cantidad": 1} for d in (1, 2, 4, 12, 14)]
        r = c.resumen_agente(tipos, ventas, 260, 0, hoy)
        serie = c.serie_acumulada(r)
        self.assertEqual(len(serie), 12)                       # 12 dias habiles al 14/10
        self.assertEqual(serie[0][1], 10)
        self.assertEqual(serie[3][1], 30)                      # la venta del domingo 4 suma al lunes 5
        self.assertEqual(serie[-1][1], 50)
        semanas = c.avance_semanal(r)
        self.assertEqual([round(t) for _l, t, _m in semanas], [30, 0, 20])
        self.assertAlmostEqual(semanas[0][2], 260 / 27 * 3)    # 27 dias habiles; semana del 28/09: 3 en octubre
        self.assertEqual(c.estado_meta(r)["tipo"], "en_riesgo")    # necesita S/ 14/dia y va a S/ 4
        self.assertEqual(c.estado_meta(c.resumen_agente(tipos, ventas, 100, 0, hoy))["tipo"], "en_camino")
        self.assertEqual(c.estado_meta(c.resumen_agente(tipos, ventas, 0, 0, hoy))["tipo"], "sin_meta")
        self.assertEqual(c.estado_meta(c.resumen_agente(tipos, ventas, 40, 0, hoy))["tipo"], "alcanzada")
        self.assertEqual(c.estado_meta(c.resumen_agente(tipos, ventas, 2000, 0, hoy))["tipo"], "en_riesgo")
        self.assertEqual(c.estado_meta(c.resumen_agente(tipos, ventas, 2000, 0, hoy), cerrado=True)["tipo"],
                         "no_alcanzada")

    def test_tablas_explicadas(self):
        base = {t["tipo_id"]: t for t in self.c.tipos_base()}
        migra = self.c.explicar_tipo(base["migra-hfc-tramo"])
        self.assertEqual(migra["filas"][0], ("Plan menor a S/ 264", "S/ 0.00"))
        self.assertEqual(migra["filas"][-1], ("Plan desde S/ 484 a más", "S/ 350.00"))
        hfc = self.c.explicar_tipo(base["alta-porta-hfc"])
        self.assertEqual(hfc["filas"][-1], ("Plan desde S/ 100 a más", "9 % del plan"))
        self.assertIn("descuentan", hfc["consideraciones"][-1])
        plays = self.c.explicar_tipo(base["portabilidad-alta-fija"])
        self.assertEqual(plays["filas"], [("1 Play", "S/ 4.00"), ("2 Play", "S/ 5.00"), ("3 Play", "S/ 7.00")])

    def test_tramos_en_pantalla_ida_y_vuelta(self):
        try:
            import comisiones_ui as ui
        except Exception as e:  # sin tkinter / customtkinter
            self.skipTest(str(e))
        base = {t["tipo_id"]: t for t in self.c.tipos_base()}
        # % del plan: se editan como enteros (0.04 -> 4) y vuelven a fraccion
        hfc = base["alta-porta-hfc"]
        filas = ui.tramos_a_filas(hfc)
        self.assertEqual(filas[1]["desde"], 1)
        self.assertAlmostEqual(filas[1]["paga"], 4)
        tramos = ui.filas_a_tramos(filas, "tierByAmount", "percent")
        for monto in (0, 10, 19.5, 45, 100, 250):
            self.assertAlmostEqual(self.c.comision_venta(dict(hfc, tramos=tramos), {"monto_plan": monto}),
                                   self.c.comision_venta(hfc, {"monto_plan": monto}))
        # plays con etiqueta
        plays = ui.filas_a_tramos([{"desde": "2", "paga": "5", "etiqueta": "2 Play"},
                                   {"desde": "1", "paga": "4"}, {"desde": "3", "paga": "7"}], "tierByQty", "monto")
        self.assertEqual([t["value"] for t in plays], [4, 5, 7])
        self.assertEqual(plays[1]["label"], "2 Play")
        # cumplimiento: 80 % de la meta paga 6 %
        cump = ui.filas_a_tramos([{"desde": "0", "paga": "0"}, {"desde": "80", "paga": "6"}],
                                 "tierByMonthlyCumplimiento", "percent")
        self.assertEqual(cump[1]["min"], 0.8)
        self.assertAlmostEqual(cump[1]["value"], 0.06)
        tipo = {"calc_mode": "tierByMonthlyCumplimiento", "tramos": cump, "meta_mensual": 1000}
        self.assertAlmostEqual(ui.ejemplo_comision(tipo, monto=100, cumplimiento_pct=85), 6)
        with self.assertRaises(ValueError):
            ui.filas_a_tramos([{"desde": "x", "paga": "4"}], "tierByAmount", "monto")
        with self.assertRaises(ValueError):
            ui.filas_a_tramos([{"desde": "1", "paga": "4"}, {"desde": "1", "paga": "5"}], "tierByAmount", "monto")

    def test_reglas_de_amonestacion_en_pantalla(self):
        try:
            import comisiones_ui as ui
        except Exception as e:  # sin tkinter / customtkinter
            self.skipTest(str(e))
        # Se escriben como % de DESCUENTO: 1 amonestacion descuenta la mitad, 2 descuentan todo
        reglas = ui.filas_a_reglas([("1", "50"), ("2", "100 %")])
        self.assertEqual(reglas, [{"count": 0, "factor": 1}, {"count": 1, "factor": 0.5}, {"count": 2, "factor": 0}])
        self.assertEqual(self.c.factor_amonestacion(1, reglas), 0.5)
        self.assertEqual(ui.reglas_a_filas(self.c.TRAMOS_AMONESTACION_DEFECTO), [(1, 100)])
        self.assertEqual(ui.filas_a_reglas(ui.reglas_a_filas(reglas)), reglas)
        self.assertIn("Con 2 o más: se descuenta el 100 %", ui.explicar_reglas(reglas))
        with self.assertRaises(ValueError):
            ui.filas_a_reglas([("1", "150")])



class TestResumenCampana(unittest.TestCase):
    def test_igual_al_acumulado_del_equipo(self):
        fs = [fila(date(2026, 9, 1), "A", pro=3, det=1, llamadas=4, segundos=2400),
              fila(date(2026, 9, 2), "B", pro=1, neu=1, llamadas=10, segundos=3000),
              fila(date(2026, 9, 2), "C", llamadas=2, segundos=1000)]          # sin encuestas
        rk = [{"usuario": r["usuario"], "tnps": r["tnps"], "encuestas": r["encuestas"], "tmg_seg": r["tmg"],
               "llamadas": r["llamadas"]} for r in kc.instantanea_ranking(fs, date(2026, 9, 2))]
        c = kc.resumen_campana_desde_ranking(rk)
        total = kc.acumular(fs)
        self.assertAlmostEqual(c["tnps"], total["tnps"])
        self.assertAlmostEqual(c["tmg"], total["tmg"])
        self.assertEqual((c["encuestas"], c["llamadas"]), (total["encuestas"], total["llamadas"]))

class TestProgresoMedallas(unittest.TestCase):
    def test_avance_y_textos(self):
        obj = kr.Objetivos([{"semana_inicio": date(2026, 8, 31), "usuario": "", "tnps_objetivo": 50,
                             "tmg_objetivo_seg": 600}])
        # 2 dias seguidos cumpliendo TNPS: le falta 1 para Chispa
        fs = [fila(date(2026, 9, d), pro=1, llamadas=1, segundos=900) for d in (14, 15)]
        p = kr.progreso_medallas(fs, "E1", obj, date(2026, 9, 15),
                                 {"puesto": 3, "total_agentes": 10, "puesto_semana_anterior": 6})
        self.assertEqual(set(p), {m[0] for m in kr.MEDALLAS})
        self.assertAlmostEqual(p["tnps_chispa"]["avance"], 2 / 3)
        self.assertIn("te falta 1", p["tnps_chispa"]["texto"])
        self.assertEqual(p["tmg_agil"]["avance"], 0)            # TMG 900 s > 600: no cumple
        self.assertIn("subiste 3 puestos", p["remontada"]["texto"])
        self.assertTrue(all(d["como"] for d in p.values()))
        sin_rk = kr.progreso_medallas(fs, "E1", obj, date(2026, 9, 15))
        self.assertIsNone(sin_rk["numero_uno"]["avance"])


class TestCargaUsuarios(unittest.TestCase):
    def setUp(self):
        try:
            import openpyxl  # noqa: F401
        except ImportError:
            self.skipTest("openpyxl no instalado")
        import carga_usuarios as cu
        self.cu = cu

    def test_plantilla_ida_y_vuelta_y_validacion(self):
        import openpyxl
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "plantilla.xlsx")
            self.cu.generar_plantilla(ruta, ["CLARO PREMIUM", "FULL CLARO"], ["Agente", "Supervisor"])
            wb = openpyxl.load_workbook(ruta)
            ws = wb["Usuarios"]
            for fila_x in (["E1", "Ana Torres", "claro premium", "agente", "clave1"],
                           ["E2", "Beto", "CLARO PREMIUM", "Supervisor", ""],          # usa la clave por defecto
                           ["E1", "Repetido", "CLARO PREMIUM", "Agente", "abcd"],      # repetido en el archivo
                           ["E 3", "Con espacio", "CLARO PREMIUM", "Agente", "abcd"],  # usuario invalido
                           ["E4", "Otra campana", "OTRA", "Agente", "abcd"],           # campana fuera de alcance
                           ["E5", "Quiere ser Master", "CLARO PREMIUM", "Master", "abcd"],
                           ["EXISTE", "Ya existe", "CLARO PREMIUM", "Agente", "abcd"],
                           ["E6", "Clave corta", "CLARO PREMIUM", "Agente", "12"]):
                ws.append(fila_x)
            wb.save(ruta)
            filas = self.cu.leer_archivo(ruta)
        campanas = {"claro premium": "CLARO PREMIUM", "full claro": "FULL CLARO"}
        res = self.cu.validar(filas, campanas, ["Agente", "Supervisor"], {"existe"}, "inicial1")
        por_u = {(r["usuario"], r["fila"]): r for r in res}
        ok = [r["usuario"] for r in res if not r["errores"]]
        self.assertEqual(ok, ["E1", "E2"])
        self.assertEqual(por_u[("E1", 2)]["campana"], "CLARO PREMIUM")   # normalizada
        self.assertEqual(por_u[("E1", 2)]["rol"], "Agente")
        self.assertEqual(por_u[("E2", 3)]["clave"], "inicial1")
        errores = {r["fila"]: " ".join(r["errores"]) for r in res if r["errores"]}
        self.assertIn("repetido", errores[4])
        self.assertIn("inválido", errores[5])
        self.assertIn("campaña", errores[6])
        self.assertIn("Master", errores[7])
        self.assertIn("ya existe", errores[8])
        self.assertIn("contraseña", errores[9])


class TestDiaEnCurso(unittest.TestCase):
    """Los reportes llegan por cortes cada hora: el dia de hoy no suma ni
    corta rachas ni da medallas hasta que cierra."""

    def setUp(self):
        self._real = kr.hoy_real
        kr.hoy_real = lambda: date(2026, 9, 4)

    def tearDown(self):
        kr.hoy_real = self._real

    def _fila(self, dia, prom, det, enc=10):
        return {"usuario": "A", "fecha": date(2026, 9, dia), "direccion": "Entrante", "encuestas": enc,
                "promotores": prom, "neutros": enc - prom - det, "detractores": det, "llamadas": 10,
                "segundos_conversacion": 3000}

    def test_hoy_no_corta_ni_suma(self):
        obj = kr.Objetivos([{"semana_inicio": date(2026, 8, 31), "usuario": "", "tnps_objetivo": 80,
                             "tmg_objetivo_seg": 600}])
        cumple = [self._fila(d, 10, 0) for d in (1, 2, 3)]
        # hoy (4/09) va mal a media manana: la racha de 3 dias sigue en 3
        ra = kr.rachas(cumple + [self._fila(4, 2, 6)], "A", obj, date(2026, 9, 4))
        self.assertEqual(ra["tnps"]["dias"], 3)
        self.assertIs(ra["tnps"]["hoy"], False)
        self.assertTrue(ra["ultimos_dias"][-1]["en_curso"])
        # hoy va bien: todavia no suma
        self.assertEqual(kr.rachas(cumple + [self._fila(4, 10, 0)], "A", obj, date(2026, 9, 4))["tnps"]["dias"], 3)

    def test_medalla_solo_al_cerrar_el_dia(self):
        obj = kr.Objetivos([{"semana_inicio": date(2026, 8, 31), "usuario": "", "tnps_objetivo": 80,
                             "tmg_objetivo_seg": 600}])
        filas = [self._fila(d, 10, 0) for d in (2, 3, 4)]      # el 3.er dia seguido es hoy
        self.assertNotIn("tnps_chispa", [m for m, _f in kr.medallas_agente(filas, "A", obj, date(2026, 9, 4))])
        kr.hoy_real = lambda: date(2026, 9, 5)                   # al dia siguiente, el 4 ya cerro
        self.assertIn(("tnps_chispa", date(2026, 9, 4)), kr.medallas_agente(filas, "A", obj, date(2026, 9, 4)))


class TestAvisosAgente(unittest.TestCase):
    def setUp(self):
        self._real = kr.hoy_real
        kr.hoy_real = lambda: date(2026, 9, 4)

    def tearDown(self):
        kr.hoy_real = self._real

    def _res(self, filas, puesto=None):
        obj = kr.Objetivos([{"semana_inicio": date(2026, 8, 31), "usuario": "", "tnps_objetivo": 80,
                             "tmg_objetivo_seg": 600}])
        hoy = date(2026, 9, 4)
        return {"usuario": "A", "filas": filas, "objetivos": obj, "ref": hoy,
                "rachas": kr.rachas(filas, "A", obj, hoy),
                "mio": {"puesto": puesto, "total_agentes": 20} if puesto else None}

    def _f(self, dia, prom, det):
        return {"usuario": "A", "fecha": date(2026, 9, dia), "direccion": "Entrante", "encuestas": 10,
                "promotores": prom, "neutros": 10 - prom - det, "detractores": det, "llamadas": 10,
                "segundos_conversacion": 5000}

    def test_racha_en_riesgo_y_sin_repetir(self):
        import kpi_avisos as ka
        filas = [self._f(d, 10, 0) for d in (1, 2, 3)] + [self._f(4, 3, 5)]
        avisos, est = ka.calcular_avisos(self._res(filas))
        self.assertEqual([a["clave"] for a in avisos], ["riesgo:tnps:2026-09-04"])
        self.assertIn("3 días seguidos", avisos[0]["texto"])
        self.assertEqual(ka.calcular_avisos(self._res(filas), est)[0], [])      # mismo dia: no se repite
        # sin racha previa no hay "riesgo"
        self.assertEqual(ka.calcular_avisos(self._res([self._f(4, 3, 5)]))[0], [])

    def test_subio_de_puesto(self):
        import kpi_avisos as ka
        filas = [self._f(4, 10, 0)]
        _a, est = ka.calcular_avisos(self._res(filas, puesto=8))
        avisos, est = ka.calcular_avisos(self._res(filas, puesto=5), est)
        self.assertEqual(avisos[0]["titulo"], "¡Subiste al puesto 5!")
        self.assertIn("Antes estabas en el 8 de 20", avisos[0]["texto"])
        self.assertEqual(ka.calcular_avisos(self._res(filas, puesto=3), est)[0], [])   # uno por dia
        self.assertEqual(ka.calcular_avisos(self._res(filas, puesto=9), est)[0], [])   # bajar no avisa


class TestExportarExcel(unittest.TestCase):
    def test_libros(self):
        try:
            import exportar_excel as ex
            from openpyxl import load_workbook
        except Exception as e:  # sin openpyxl
            self.skipTest(str(e))
        import comisiones as cm
        tmp = tempfile.mkdtemp()
        filas = [{"usuario": u, "nombre_agente": u, "fecha": date(2026, 9, d), "direccion": "Entrante",
                  "encuestas": 10, "promotores": p, "neutros": 10 - p, "detractores": 0, "llamadas": 20,
                  "segundos_conversacion": 20 * s} for u, p, s in (("A", 9, 500), ("B", 6, 700)) for d in (1, 2)]
        obj = kr.Objetivos([{"semana_inicio": date(2026, 8, 31), "usuario": "", "tnps_objetivo": 80,
                             "tmg_objetivo_seg": 600}])
        ex.libro_ranking(os.path.join(tmp, "rk.xlsx"), filas, obj, {"A": "Ana", "B": "Beto"}, "CP", date(2026, 9, 2))
        wb = load_workbook(os.path.join(tmp, "rk.xlsx"))
        self.assertEqual(wb.sheetnames, ["Resumen", "Ranking del mes", "Diario TNPS", "Diario TMG"])
        self.assertEqual(wb["Ranking del mes"]["B2"].value, "Ana")
        self.assertEqual(wb["Ranking del mes"]["L2"].value, "Sí")
        tipos = [{"tipo_id": "f", "nombre": "Fijo", "calc_mode": "flatAmount", "tarifa": 10, "aplica_amonestacion": True}]
        ventas = [{"usuario": "A", "fecha": date(2026, 9, 3), "tipo_id": "f", "monto_plan": 0, "cantidad": 1}] * 3
        metas = {"a": {"usuario": "A", "meta_comision": 20, "amonestaciones": 0}}
        ex.libro_comisiones(os.path.join(tmp, "c.xlsx"), tipos, ventas, metas, date(2026, 9, 30),
                            {"tramos_amonestacion": cm.TRAMOS_AMONESTACION_DEFECTO}, {"A": "Ana"}, "CP")
        ws = load_workbook(os.path.join(tmp, "c.xlsx"))["Cierre por agente"]
        self.assertEqual([c.value for c in ws[2]][:7], [1, "A", "Ana", 3, 30, 20, 1.5])


class TestPeriodosYObjetivos(unittest.TestCase):
    def test_objetivo_anterior_al_primero_cargado_usa_el_primero(self):
        # Objetivos fijados en octubre: septiembre (cargado despues) se evalua con ellos
        obj = kr.Objetivos([{"semana_inicio": date(2026, 10, 12), "usuario": "",
                             "tnps_objetivo": 91.0, "tmg_objetivo_seg": 648}])
        self.assertEqual(obj.para("x", date(2026, 9, 10)), (91.0, 648))
        self.assertEqual(kr.Objetivos([]).para("x", date(2026, 9, 10)), (None, None))

    def test_opciones_de_fecha_y_ranking_del_periodo(self):
        try:
            import kpi_dashboard as kd
        except Exception as e:  # sin entorno grafico
            self.skipTest(str(e))
        dias = [date(2026, 9, 14), date(2026, 9, 15), date(2026, 9, 21)]
        self.assertEqual(kd._opciones_fecha("Día", dias)[0], ("Lun 21/09", date(2026, 9, 21)))
        self.assertEqual(kd._opciones_fecha("Semana", dias),
                         [("Semana del 21/09", date(2026, 9, 21)), ("Semana del 14/09", date(2026, 9, 15))])
        self.assertEqual(kd._opciones_fecha("Mes", dias), [])
        filas = [{"usuario": "a", "nombre_agente": "Ana Diaz", "tnps": 100.0, "tmg": 600, "encuestas": 2, "llamadas": 5},
                 {"usuario": "b", "nombre_agente": "Beto Paz", "tnps": 90.0, "tmg": 500, "encuestas": 20, "llamadas": 30}]
        out = kd._filas_ranking_periodo(filas, [{"usuario": "A", "racha_tnps": 4, "racha_tmg": 1}])
        por = {f["usuario"]: f for f in out}
        self.assertEqual(por["b"]["puesto_tnps"], 1)    # volumen primero
        self.assertEqual(por["a"]["racha_tnps"], 4)     # la racha sale del ranking del mes


if __name__ == "__main__":
    unittest.main()
