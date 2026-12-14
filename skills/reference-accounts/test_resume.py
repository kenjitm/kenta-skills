"""Tests de resume.py: python3 -m unittest discover -s skills/reference-accounts -b"""
import csv
import os
import re
import sys
import tempfile
import unittest
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import resume as r  # noqa: E402

HOY = datetime(2026, 12, 15)  # fin del 14: los tests no dependen del reloj
CAMPOS = "cuenta,seguidores,code,posted,views,likes,comments,dur,pagado,dueno,caption".split(",")


def escribe(dirname, nombre, filas):
    p = os.path.join(dirname, nombre)
    with open(p, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, CAMPOS)
        w.writeheader()
        for x in filas:
            w.writerow({k: x.get(k, "") for k in CAMPOS})
    return p


def lee(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def fila(cuenta, dia, views, caption="Un reel.", **extra):
    base = dict(cuenta=cuenta, seguidores="14000", code=f"C{dia:02d}{views}", posted=f"2026-12-{dia:02d} 08:00",
                views=str(views), likes="10", comments="1", dur="30", pagado="0", dueno=cuenta, caption=caption)
    return {**base, **extra}


class Gancho(unittest.TestCase):
    def test_primera_frase(self):
        self.assertEqual(r.gancho("¿Playa o montaña? Lo dice tu maleta."), "¿Playa o montaña?")

    def test_sin_puntuacion_y_corte(self):
        g = r.gancho("palabra " * 40, n=30)
        self.assertTrue(g.endswith("…") and len(g) <= 30)

    def test_quita_comilla_de_seguridad(self):
        self.assertEqual(r.gancho("'-18 g de harina."), "-18 g de harina.")

    def test_cierre_es_el_resto(self):
        self.assertEqual(r.cierre("¿Tu pan sale duro? Guárdalo 📌 y síguenos."), " Guárdalo 📌 y síguenos.")

    def test_cierre_no_mira_la_primera_frase(self):
        # «guarda» en el gancho no es un cierre «guárdalo»
        filas = [{"caption": "¿Dónde guarda tu abuela el pan? Te lo cuento.", "rel": 2.0}]
        self.assertEqual(r.patrones(filas)["Cierre: guárdalo"][:2], (None, 0))


class Carga(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        filas = [fila("a", d, v) for d, v in zip(range(1, 8), [1000, 1000, 1000, 1000, 1000, 5000, 900])]
        filas += [fila("a", 8, 22_000_000, pagado="1"),             # anuncio: fuera
                  fila("a", 9, 50, dueno="otra"),                   # colaboración: fuera
                  fila("a", 10, ""),                                # sin vistas: fuera
                  fila("a", 11, 1000, dueno="A"),                   # la misma cuenta en mayúsculas: cuenta
                  fila("a", 14, 10)]                                # reciente: fuera
        self.p = escribe(self.tmp.name, "a.csv", filas)

    def tearDown(self):
        self.tmp.cleanup()

    def test_mediana_sin_apartados(self):
        c = r.carga([self.p], HOY, 2)["a"]
        self.assertEqual(c["mediana"], 1000)
        self.assertEqual(len(c["filas"]), 8)
        self.assertEqual(sorted(x["motivo"] for x in c["aparte"]), ["de @otra", "pagado", "reciente", "sin vistas"])

    def test_tabla_sin_filas_repetidas(self):
        # 8 reels analizables: los 6 mejores y solo los 2 que quedan, sin repetir ni fila «flojos»
        md = r.informe(r.carga([self.p], HOY, 2), datetime(2026, 12, 14))
        tabla = md.split("## @a")[1].split("## Patrones")[0]
        for code in {x["code"] for x in r.carga([self.p], HOY, 2)["a"]["filas"]}:
            self.assertEqual(tabla.count(f"| {code} |"), 1, code)
        self.assertNotIn("flojos", tabla)

    def test_rel_y_viral(self):
        c = r.carga([self.p], HOY, 2)["a"]
        self.assertEqual(max(x["rel"] for x in c["filas"]), 5.0)
        md = r.informe({"a": c}, datetime(2026, 12, 14))
        self.assertIn("## Virales", md)
        self.assertIn("(5×)", md)
        self.assertNotIn("22,0 M (", md.split("## Virales")[1])  # el anuncio no cuenta como viral


class Patrones(unittest.TestCase):
    def test_con_y_sin(self):
        filas = [{"caption": "¿Playa o montaña? ¿Tú cuál eliges?", "rel": 4.0},
                 {"caption": "Receta de hoy. Guárdalo.", "rel": 1.0},
                 {"caption": "Mucha gente no sabe usar su freidora de aire.", "rel": 2.0}]
        p = r.patrones(filas)
        self.assertEqual(p["Gancho: A o B"][:2], (4.0, 1))
        self.assertEqual(p["Gancho: desmiente"][:2], (2.0, 1))
        self.assertEqual(p["Cierre: guárdalo"][:2], (1.0, 1))
        self.assertEqual(p["Cierre: pide comentar"][:2], (4.0, 1))

    def test_zonas(self):
        # «Parte 1 de 4» va en la segunda frase: cuenta como serie (todo el texto) y el «casi todos» del
        # inicio visible cuenta como gancho que desmiente, aunque no esté en la primera frase.
        filas = [{"caption": "¿Cuántas clases de pan existen? Parte 1 de 4. Síguenos.", "rel": 3.0},
                 {"caption": "¿Tu pan sale duro? Casi todos lo amasan mal.", "rel": 2.0}]
        p = r.patrones(filas)
        self.assertEqual(p["Texto: serie / parte"][:2], (3.0, 1))
        self.assertEqual(p["Gancho: desmiente"][:2], (2.0, 1))

    def test_poca_senal(self):
        self.assertIn("⚠ poca señal", r.fmt_rel(1.5, 3))
        self.assertNotIn("⚠", r.fmt_rel(1.5, 5))


class Main(unittest.TestCase):
    def test_escribe_informe(self):
        with tempfile.TemporaryDirectory() as d:
            a = escribe(d, "a.csv", [fila("a", x, 1000 + x) for x in range(1, 7)])
            b = escribe(d, "b.csv", [fila("b", x, 50000 * x, "¿Pan de molde? No es pan de verdad.") for x in range(1, 7)])
            out = os.path.join(d, "o.md")
            self.assertEqual(r.main([a, b, "--hoy", "2026-12-14", "--out", out]), 0)
            md = lee(out)
            self.assertLess(md.index("## @b"), md.index("## @a"))  # la de más mediana primero
            self.assertIn("| Gancho: desmiente | 1,00 (n=6) |", md)  # los 6 reels de b dicen «No es»

    def test_flojos_con_hueco(self):
        with tempfile.TemporaryDirectory() as d:
            a = escribe(d, "a.csv", [fila("a", x, 1000 * x) for x in range(1, 11)])
            out = os.path.join(d, "o.md")
            r.main([a, "--hoy", "2026-12-14", "--out", out])
            tabla = lee(out).split("## @a")[1].split("## Patrones")[0]
            self.assertEqual(tabla.count("*… flojos:*"), 1)
            self.assertEqual(len(re.findall(r"\| C\d", tabla)), 9)  # 6 mejores + 3 flojos de 10

    def test_hoy_es_fin_de_dia(self):
        # recogida el 14, --min-edad 2: el reel del 12 a las 08:00 ya tiene más de 2 días al final del 14;
        # el del 13 no
        with tempfile.TemporaryDirectory() as d:
            a = escribe(d, "a.csv", [fila("a", 12, 1000), fila("a", 13, 2000)])
            out = os.path.join(d, "o.md")
            self.assertEqual(r.main([a, "--hoy", "2026-12-14", "--min-edad", "2", "--out", out]), 0)
            md = lee(out)
            self.assertIn("| C121000 |", md)
            self.assertIn("C132000 reciente", md)

    def test_csv_sin_columna_cuenta(self):
        # un CSV de posting-times (code,posted,views,likes,comments,caption): la cuenta sale del nombre del archivo
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "otracuenta.csv")
            with open(p, "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(["code", "posted", "views", "likes", "comments", "caption"])
                for x in range(1, 6):
                    w.writerow([f"K{x}", f"2026-12-0{x} 09:00", 100 * x, 1, 0, "Hola."])
            cuentas = r.carga([p], HOY, 2)
            self.assertEqual(list(cuentas), ["otracuenta"])
            self.assertEqual(len(cuentas["otracuenta"]["filas"]), 5)

    def test_mediana_cero_no_rompe(self):
        with tempfile.TemporaryDirectory() as d:
            a = escribe(d, "a.csv", [fila("a", x, 0) for x in range(1, 4)])
            self.assertEqual(r.main([a, "--hoy", "2026-12-14", "--out", os.path.join(d, "o.md")]), 0)

    def test_sin_filas_sale_1(self):
        with tempfile.TemporaryDirectory() as d:
            a = escribe(d, "a.csv", [fila("a", 14, 10)])
            self.assertEqual(r.main([a, "--hoy", "2026-12-14", "--out", os.path.join(d, "o.md")]), 1)


if __name__ == "__main__":
    unittest.main()
