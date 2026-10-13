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
        ws.append(["FECHA", "SN DE LLAMADA", "CAMPANA", "TIEMPO CONVERSACION", "USUARIO AGENTE",
                   "NOMBRE AGENTE", "RESPUESTA PREGUNTA 1", "RESPUESTA PREGUNTA 2", "DIRECCION INICIAL"])
        ws.append(["01/09/2026", "SN1", "Postpago", "600", "E1", "Ana", "10", "0", "Entrante"])
        ws.append(["01/09/2026", "SN1", "Postpago", "600", "E1", "Ana", "0", "0", "Entrante"])  # SN repetido
        ws.append(["01/09/2026", "-", "Hfc", "300", "E1", "Ana", "5", "-", "Entrante"])          # SN vacio cuenta
        ws.append(["01/09/2026", "-", "Hfc", "0", "-", "-", "-", "-", "Entrante"])               # sin agente
        ws.append(["01/09/2026", "SN3", "-", "0", "E1", "Ana", "-", "-", "Saliente"])             # conv 0
        ws.append(["02/09/2026", "SN4", "-", "120", "E2", "Beto", "8", "-", "Saliente"])
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "reporte.xlsx")
            wb.save(ruta)
            r = ki.leer_reporte(ruta)
        self.assertEqual(r.campana_reporte, "PREMIUM_MDY")
        self.assertEqual((r.sn_repetidos, r.sin_agente), (1, 1))
        e1 = kc.acumular([f for f in r.filas_diarias if f["usuario"] == "E1"])
        self.assertEqual((e1["encuestas"], e1["promotores"], e1["detractores"]), (2, 1, 1))  # P2 ignorada
        self.assertEqual((e1["llamadas"], e1["tmg"]), (2, 450))                             # conv 0 no cuenta
        self.assertEqual(r.fechas, [date(2026, 9, 1), date(2026, 9, 2)])


if __name__ == "__main__":
    unittest.main()
