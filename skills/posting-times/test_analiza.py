"""Tests de analiza.py: python3 -m unittest discover -s skills/posting-times -b"""
import contextlib
import csv
import io
import os
import sys
import tempfile
import unittest
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analiza as a  # noqa: E402

HOY = datetime(2026, 12, 11)  # fijo: los tests no dependen del reloj


def fila(posted, views, **extra):
    return {"code": posted, "posted": posted, "views": str(views), **extra}


def semana(views_por_dia, horas=("08:00", "11:00")):
    """Dos reels al día desde el 1 de diciembre con las vistas dadas."""
    raw = []
    for d, vs in enumerate(views_por_dia, start=1):
        for h, v in zip(horas, vs):
            raw.append(fila(f"2026-12-{d:02d} {h}", v))
    return raw


class Annotate(unittest.TestCase):
    def test_vistas_iguales_dan_rel_1(self):
        rows = a.prepare(semana([(100, 100)] * 6), "views", {})
        ok = a.annotate(rows, 3.5, 2, HOY)
        self.assertTrue(ok)
        self.assertTrue(all(r["rel"] == 1.0 for r in ok))

    def test_se_excluye_a_si_mismo_de_la_referencia(self):
        # vecinos 100, 100, 300, 300 → mediana 200 → rel 1,5; si se contara a sí mismo daría 300 → 1,0
        rows = a.prepare([fila("2026-12-01 08:00", 100), fila("2026-12-01 09:00", 100),
                          fila("2026-12-01 10:00", 300), fila("2026-12-01 11:00", 300),
                          fila("2026-12-01 12:00", 300)], "views", {})
        a.annotate(rows, 3.5, 0, HOY)
        self.assertEqual(rows[-1]["rel"], 1.5)

    def test_pocos_vecinos_no_tiene_rel(self):
        rows = a.prepare([fila("2026-12-01 08:00", 100), fila("2026-12-01 11:00", 100),
                          fila("2026-12-02 08:00", 100)], "views", {})
        self.assertEqual(a.annotate(rows, 3.5, 0, HOY), [])
        self.assertTrue(all(r["rel"] is None for r in rows))

    def test_jovenes_fuera(self):
        rows = a.prepare(semana([(100, 100)] * 10), "views", {})  # hasta el 10 de diciembre
        ok = a.annotate(rows, 3.5, 2, HOY)  # HOY = 11 a las 00:00 − 2 días = corte el 9 a las 00:00
        self.assertEqual(max(r["t"] for r in ok).day, 8)

    def test_orden_n_dia_y_gap(self):
        rows = a.prepare([fila("2026-12-01 08:00", 1), fila("2026-12-01 11:30", 1),
                          fila("2026-12-01 15:00", 1), fila("2026-12-02 07:00", 1)], "views", {})
        a.annotate(rows, 3.5, 0, HOY)
        self.assertEqual([r["orden"] for r in rows], [1, 2, 3, 1])
        self.assertEqual([r["n_dia"] for r in rows], [3, 3, 3, 1])
        self.assertEqual([r["gap"] for r in rows], [None, 3.5, 3.5, 16.0])
        self.assertEqual(a.orden(rows[2]), "3.º+")
        self.assertEqual(a.gap(rows[1]), "b 2–4 h")

    def test_siguiente_es_por_orden_de_publicacion(self):
        rows = a.prepare(semana([(100, 100)] * 4), "views", {})
        a.annotate(rows, 3.5, 0, HOY)
        self.assertIs(rows[0]["siguiente"], rows[1])
        self.assertIsNone(rows[-1]["siguiente"])

    def test_filas_sin_metrica_cuentan_para_orden_n_dia_y_gap(self):
        # saves solo en el 1.º y el 3.º: el 3.º sigue siendo el 3.º del día, a 3,5 h del anterior
        rows = a.prepare([fila("2026-12-01 08:00", 1, saves="5"), fila("2026-12-01 11:30", 1),
                          fila("2026-12-01 15:00", 1, saves="7")], "saves", {})
        a.annotate(rows, 3.5, 0, HOY)
        self.assertEqual([r["orden"] for r in rows], [1, 2, 3])
        self.assertEqual([r["n_dia"] for r in rows], [3, 3, 3])
        self.assertEqual(rows[2]["gap"], 3.5)
        self.assertIsNone(rows[1]["rel"])

    def test_filas_sin_metrica_no_son_vecinos_ni_analizables(self):
        raw = [fila(f"2026-12-01 0{h}:00", 100, saves="10") for h in range(1, 6)]
        raw.append(fila("2026-12-01 07:00", 100))  # sin saves
        rows = a.prepare(raw, "saves", {})
        ok = a.annotate(rows, 3.5, 0, HOY)
        self.assertEqual(len(ok), 5)
        self.assertTrue(all(r["rel"] == 1.0 for r in ok))

    def test_jovenes_no_son_vecinos(self):
        # 8 reels maduros de 100 (días 5–8) y 8 jóvenes de 10 (días 9–10, aún sumando vistas).
        # Si los jóvenes contaran, la mediana de los vecinos del último maduro sería 10 y su rel 10.
        raw = [fila(f"2026-12-{d:02d} {h}", 100) for d in range(5, 9) for h in ("08:00", "11:00")]
        raw += [fila(f"2026-12-{d:02d} {h}", 10) for d in (9, 10) for h in ("08:00", "10:00", "12:00", "14:00")]
        rows = a.prepare(raw, "views", {})
        ok = a.annotate(rows, 3.5, 2, HOY)  # corte: 9 de diciembre a las 00:00
        ultimo = max(ok, key=lambda r: r["t"])
        self.assertEqual(ultimo["t"], datetime(2026, 12, 8, 11, 0))
        self.assertEqual(ultimo["rel"], 1.0)

    def test_la_ventana_separa_el_crecimiento_de_la_hora(self):
        # 100 vistas los días 1–3 y 1.000 los días 8–10: el último reel es normal para su semana (rel 1,0).
        # Sin la ventana de ±3,5 días, sus vecinos serían todos y la mediana 100 le daría rel 10.
        raw = [fila(f"2026-12-{d:02d} {h}", 100) for d in (1, 2, 3) for h in ("08:00", "11:00")]
        raw += [fila(f"2026-12-{d:02d} {h}", 1000) for d in (8, 9, 10) for h in ("08:00", "11:00")]
        rows = a.prepare(raw, "views", {})
        a.annotate(rows, 3.5, 0, HOY)
        self.assertEqual(rows[-1]["rel"], 1.0)
        self.assertEqual(rows[0]["rel"], 1.0)


class Metricas(unittest.TestCase):
    def test_cociente(self):
        r = {"comments": "50", "views": "1000"}
        self.assertAlmostEqual(a.valor(r, "comments/views"), 0.05)
        self.assertIsNone(a.valor({"comments": "5", "views": "0"}, "comments/views"))
        self.assertIsNone(a.valor({"views": ""}, "views"))

    def test_fmt_por_metrica_no_por_tamano(self):
        self.assertEqual(a.fmt(0.5), "0.5")        # media cuenta de guardados, no un cociente
        self.assertEqual(a.fmt(0), "0")
        self.assertEqual(a.fmt(23600), "24 K")
        self.assertEqual(a.fmt(1.5e6), "1.5 M")
        self.assertEqual(a.fmt(0.05, cociente=True), "0.050")
        self.assertEqual(a.fmt(1.5, cociente=True), "1.500")

    def test_tipos_por_regex_y_columna(self):
        raw = [fila("2026-12-01 08:00", 1, caption="El final de La cala"),
               fila("2026-12-01 11:00", 1, caption="Parte 1"),
               fila("2026-12-01 12:00", 1, caption="El final", tipo="inicio")]
        rows = a.prepare(raw, "views", {"final": r"(?i)\bfinal\b"})
        self.assertEqual([r["tipo"] for r in rows], ["final", "otro", "inicio"])


class Informe(unittest.TestCase):
    def test_out_se_escribe_aunque_ninguna_fila_tenga_la_metrica(self):
        src = self._csv([fila("2026-12-10 08:00", 5)])
        out = src + ".md"
        self.addCleanup(lambda: os.path.exists(out) and os.remove(out))
        with self.assertRaises(SystemExit), contextlib.redirect_stdout(io.StringIO()):
            a.main([src, "--metrica", "saves", "--out", out])
        with open(out, encoding="utf-8") as f:
            self.assertIn("saves", f.read())

    def _csv(self, raw):
        f = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, newline="", encoding="utf-8")
        w = csv.DictWriter(f, fieldnames=["code", "posted", "views"])
        w.writeheader()
        w.writerows(raw)
        f.close()
        self.addCleanup(os.remove, f.name)
        return f.name

    def test_out_se_escribe_aunque_no_haya_reels_analizables(self):
        src = self._csv([fila("2026-12-10 08:00", 5)])
        out = src + ".md"
        self.addCleanup(lambda: os.path.exists(out) and os.remove(out))
        with contextlib.redirect_stdout(io.StringIO()):
            a.main([src, "--hoy", "2026-12-11", "--out", out])
        with open(out, encoding="utf-8") as f:
            self.assertIn("No hay señal suficiente", f.read())

    def test_hoy_es_el_final_de_ese_dia(self):
        # 2 reels al día del 1 al 10; --hoy 2026-12-10 con --min-edad 0: los del día 10 ya cuentan (20).
        # Si --hoy fuera el principio del día, los del 10 serían jóvenes y saldrían 18.
        src = self._csv(semana([(100, 100)] * 10))
        out = src + ".md"
        self.addCleanup(lambda: os.path.exists(out) and os.remove(out))
        with contextlib.redirect_stdout(io.StringIO()):
            a.main([src, "--hoy", "2026-12-10", "--min-edad", "0", "--out", out])
        with open(out, encoding="utf-8") as f:
            self.assertIn("- Analizados: 20 ", f.read())

    def test_reel_siguiente_a_uno_viral(self):
        raw = semana([(100, 100)] * 6)
        raw[4]["views"] = "400"  # día 3 a las 08:00: rel 4; el siguiente (día 3, 11:00) es normal
        rows = a.prepare(raw, "views", {})
        ok = a.annotate(rows, 3.5, 0, HOY)
        texto = a.informe(rows, ok, nombre="x", metrica="views", min_edad=0, ventana=3.5)
        self.assertIn(f"más de {a.VIRAL:g}× lo normal (rel > {a.VIRAL:g}): n=1, rel mediana 1.00.", texto)

    def test_reel_siguiente_joven_no_cuenta(self):
        raw = semana([(100, 100)] * 6)
        raw[10]["views"] = "400"  # día 6 a las 08:00, el último maduro; el siguiente (11:00) es joven
        rows = a.prepare(raw, "views", {})
        ok = a.annotate(rows, 3.5, 2, datetime(2026, 12, 8, 10, 0))  # corte: día 6 a las 10:00
        self.assertGreater(rows[10]["rel"], a.VIRAL)
        texto = a.informe(rows, ok, nombre="x", metrica="views", min_edad=2, ventana=3.5)
        self.assertNotIn("Reel siguiente", texto)

    def test_informe_completo(self):
        raw = semana([(100, 200), (100, 200), (100, 200), (100, 200), (100, 200), (100, 200),
                      (100, 200), (100, 200), (100, 200), (100, 200), (100, 200), (100, 200)])
        rows = a.prepare(raw, "views", {})
        ok = a.annotate(rows, 3.5, 2, datetime(2026, 12, 31))
        texto = a.informe(rows, ok, nombre="x", metrica="views", min_edad=2, ventana=3.5)
        self.assertNotIn("No hay señal suficiente", texto)
        self.assertIn("| 2.º |", texto)
        self.assertIn("### Por semana", texto)

    def test_informe_avisa_de_filas_sin_metrica(self):
        raw = semana([(100, 200)] * 12)
        for r in raw[::2]:
            r["saves"] = "3"
        rows = a.prepare(raw, "saves", {})
        ok = a.annotate(rows, 3.5, 2, datetime(2026, 12, 31))
        texto = a.informe(rows, ok, nombre="x", metrica="saves", min_edad=2, ventana=3.5)
        self.assertIn("- 24 reels", texto)
        self.assertIn("falta en 12 reels", texto)
        self.assertTrue(all(r["v"] is not None for r in ok))

    def test_cociente_no_suma_por_semana(self):
        raw = [dict(fila(f"2026-12-{d:02d} 08:00", 1000), comments=str(10 * d)) for d in range(1, 9)]
        rows = a.prepare(raw, "comments/views", {})
        ok = a.annotate(rows, 3.5, 0, datetime(2026, 12, 31))
        texto = a.informe(rows, ok, nombre="x", metrica="comments/views", min_edad=0, ventana=3.5)
        semanas = [l for l in texto.splitlines() if l.startswith("| 2026-")]
        self.assertEqual(len(semanas), 2)  # 1–8 de diciembre: semanas del lunes 30-nov y del 7-dic
        self.assertTrue(all(l.endswith("| – |") for l in semanas))
        self.assertIn("| 0.035 |", semanas[0])  # días 1–6: mediana de 0,010…0,060; la mediana de un cociente sigue con 3 decimales


if __name__ == "__main__":
    unittest.main()
