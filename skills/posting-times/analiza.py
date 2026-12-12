#!/usr/bin/env python3
"""Analiza frecuencia y horas de publicación de una cuenta (skill posting-times).

Entrada: CSV con columnas code, posted ("YYYY-MM-DD HH:MM", hora local), views, y opcionales
likes, comments, saves, shares, follows, caption, tipo. Lo produce recoger.js; las columnas que solo
ve el dueño de la cuenta (saves, follows…) se añaden a mano desde Insights.

Cada reel se compara con la mediana de los reels publicados en la ventana de --ventana días a cada
lado (sin contarse a sí mismo, y solo con vecinos que tengan la métrica y al menos --min-edad días):
«rel» 1,0 = normal para su momento; 0,8 = un 20 % peor. Así el crecimiento de la cuenta no se
confunde con el efecto de la hora o del orden.

Uso:
  python3 analiza.py datos.csv [--metrica views|likes|comments|saves|likes/views…]
                     [--tipos tipos.json] [--min-edad 2] [--ventana 3.5] [--hoy YYYY-MM-DD]
                     [--out informe.md]
--metrica acepta una columna o un cociente «a/b» (p. ej. comments/views: comentarios por vista).
tipos.json: {"final": "(?i)\\bfinal\\b", ...}; la primera regla que case con el texto del reel
gana; sin regla → «otro». Si el CSV ya trae «tipo», se respeta.
Tests: python3 -m unittest discover -s <carpeta de la skill> -b
"""
import argparse
import csv
import json
import re
import statistics as st
import sys
from collections import defaultdict
from datetime import datetime, timedelta

POCA = 5          # grupos con menos reels se marcan «⚠ poca señal»
MIN_VECINOS = 4   # reels necesarios en la ventana para calcular la mediana de referencia
MIN_SENAL = 20    # por debajo de tantos reels analizables, el informe no da reglas
VIRAL = 3         # «viral» = el triple de lo normal
DIAS = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]


def fnum(x):
    try:
        return float(str(x).replace(",", ""))
    except (TypeError, ValueError):
        return None


def valor(r, metrica):
    """Una columna («views») o un cociente de dos («comments/views»)."""
    if "/" in metrica:
        a, b = (fnum(r.get(c)) for c in metrica.split("/", 1))
        return a / b if a is not None and b else None
    return fnum(r.get(metrica))


def load(path, metrica, tipos):
    with open(path, newline="", encoding="utf-8") as f:
        return prepare(list(csv.DictReader(f)), metrica, tipos)


def prepare(raw, metrica, tipos):
    """Todas las filas, también las que no tienen la métrica (v = None): cuentan para el orden en el
    día, los reels de ese día y las horas desde el anterior, porque se publicaron igual."""
    rows = []
    for r in raw:
        r = dict(r)
        r["t"] = datetime.strptime(r["posted"].strip(), "%Y-%m-%d %H:%M")
        r["v"] = valor(r, metrica)
        if not (r.get("tipo") or "").strip():
            r["tipo"] = "otro"
            for nombre, rx in tipos.items():
                if re.search(rx, r.get("caption") or ""):
                    r["tipo"] = nombre
                    break
        rows.append(r)
    rows.sort(key=lambda r: r["t"])
    return rows


def annotate(rows, ventana, min_edad, hoy):
    """Añade orden, n_dia, gap, rel, joven y siguiente a cada fila (en orden de publicación).

    Devuelve las filas analizables: con la métrica, con rel calculable y con al menos min_edad días.
    Los reels jóvenes no sirven de vecinos: aún suman vistas y bajarían la mediana de referencia.
    """
    w = timedelta(days=ventana)
    corte = hoy - timedelta(days=min_edad)
    by_day = defaultdict(list)
    for r in rows:
        by_day[r["t"].date()].append(r)
    for day in by_day.values():
        for i, r in enumerate(day):
            r["orden"] = i + 1
            r["n_dia"] = len(day)
    for r in rows:
        r["joven"] = r["t"] > corte
    for i, r in enumerate(rows):
        r["gap"] = (r["t"] - rows[i - 1]["t"]).total_seconds() / 3600 if i else None
        r["siguiente"] = rows[i + 1] if i + 1 < len(rows) else None
        vecinos = [x["v"] for x in rows if x is not r and x["v"] is not None and not x["joven"]
                   and abs(x["t"] - r["t"]) <= w]
        ref = st.median(vecinos) if len(vecinos) >= MIN_VECINOS else 0
        r["rel"] = r["v"] / ref if r["v"] is not None and ref > 0 else None
    return [r for r in rows if r["rel"] is not None and not r["joven"]]


def fmt(v, cociente=False):
    """Cocientes (comments/views) con 3 decimales; cuentas como 23 K o 1.5 M. Se decide por la métrica, no
    por el tamaño: una mediana de 0,5 guardados es media cuenta, no un cociente."""
    if cociente:
        return f"{v:.3f}"
    if abs(v) >= 1e6:
        return f"{v / 1e6:.1f} M"
    if abs(v) >= 1e3:
        return f"{v / 1e3:.0f} K"
    return f"{v:.0f}" if v == int(v) else f"{v:.1f}"


def cuartiles(xs):
    if len(xs) < 4:
        return "–"
    q = st.quantiles(xs, n=4)
    return f"{q[0]:.2f}–{q[2]:.2f}"


# Agrupadores: cada uno devuelve la etiqueta del grupo de un reel (o None para dejarlo fuera).
def orden(r):
    return "3.º+" if r["orden"] >= 3 else f"{r['orden']}.º"


def n_dia(r):
    return "4+" if r["n_dia"] >= 4 else str(r["n_dia"])


def franja(r):
    h = r["t"].hour
    for lim, nombre in [(7, "a <07"), (10, "b 07–10"), (13, "c 10–13"), (16, "d 13–16"), (19, "e 16–19")]:
        if h < lim:
            return nombre
    return "f 19+"


def gap(r):
    g = r["gap"]
    if g is None:
        return None
    return "a <2 h" if g < 2 else "b 2–4 h" if g < 4 else "c 4–8 h" if g < 8 else "d 8–24 h" if g < 24 else "e >24 h"


def dia(r):
    return DIAS[r["t"].weekday()]


def tabla(titulo, rows, key, orden_grupos=None, cociente=False):
    g = defaultdict(list)
    for r in rows:
        k = key(r)
        if k is not None:
            g[k].append(r)
    out = [f"### {titulo}", "",
           "| Grupo | Reels | rel (mediana) | rel p25–p75 | % sobre lo normal | Métrica (mediana) |",
           "|---|---|---|---|---|---|"]
    for k in orden_grupos or sorted(g):
        s = g.get(k, [])
        if not s:
            continue
        rels = [r["rel"] for r in s]
        sobre = 100 * sum(x > 1 for x in rels) / len(s)
        aviso = " ⚠ poca señal" if len(s) < POCA else ""
        out.append(f"| {k} | {len(s)}{aviso} | {st.median(rels):.2f} | {cuartiles(rels)} | {sobre:.0f} % | "
                   f"{fmt(st.median(r['v'] for r in s), cociente)} |")
    return "\n".join(out) + "\n"


def cruce(rows, fila, col, titulo):
    g = defaultdict(lambda: defaultdict(list))
    cols = set()
    for r in rows:
        c = col(r)
        if c is None:
            continue
        g[fila(r)][c].append(r["rel"])
        cols.add(c)
    cols = sorted(cols)
    out = [f"### {titulo}", "", "| | " + " | ".join(cols) + " |", "|---" * (len(cols) + 1) + "|"]
    for f in sorted(g):
        celdas = [f"{st.median(s):.2f} (n={len(s)})" if (s := g[f].get(c)) else "–" for c in cols]
        out.append(f"| {f} | " + " | ".join(celdas) + " |")
    return "\n".join(out) + "\n"


def informe(todos, rows, *, nombre, metrica, min_edad, ventana):
    dias = (todos[-1]["t"].date() - todos[0]["t"].date()).days + 1
    coc = "/" in metrica
    sin = sum(r["v"] is None for r in todos)
    out = [f"# Frecuencia y horas: {nombre}", "",
           f"- {len(todos)} reels del {todos[0]['t']:%Y-%m-%d} al {todos[-1]['t']:%Y-%m-%d} "
           f"({len(todos) / dias:.1f} al día de media). Métrica: **{metrica}**"
           + (f" (falta en {sin} reels: cuentan para el orden y las horas, no para rel)." if sin else "."),
           f"- Analizados: {len(rows)} (se excluyen los de menos de {min_edad:g} días y los que no tienen "
           f"≥ {MIN_VECINOS} vecinos con al menos esa edad en ±{ventana:g} días).",
           "- rel = el reel ÷ la mediana de sus vecinos en el tiempo. 1,00 = normal; > 1 = mejor. "
           "p25–p75: la mitad central de los reels del grupo cae en ese rango.", ""]
    if len(rows) < MIN_SENAL:
        out += [f"> ⚠ **No hay señal suficiente** ({len(rows)} reels analizables, mínimo {MIN_SENAL}): "
                "las tablas son orientativas; no saques reglas de ellas.", ""]
    if rows:
        out.append(tabla("Orden dentro del día", rows, orden, ["1.º", "2.º", "3.º+"], cociente=coc))
        out.append(tabla("Reels publicados ese día", rows, n_dia, ["1", "2", "3", "4+"], cociente=coc))
        out.append(tabla("Horas desde el reel anterior", rows, gap, cociente=coc))
        out.append(tabla("Franja horaria (local)", rows, franja, cociente=coc))
        out.append(tabla("Día de la semana", rows, dia, DIAS, cociente=coc))
        if len({r["tipo"] for r in rows}) > 1:
            out.append(tabla("Tipo de contenido", rows, lambda r: r["tipo"], cociente=coc))
            out.append(cruce(rows, lambda r: r["tipo"], franja, "Tipo × franja: rel (n)"))
            out.append(cruce(rows, lambda r: r["tipo"], orden, "Tipo × orden en el día: rel (n)"))
        # el reel publicado justo después (de todos, no solo de rows), si también es analizable: con rel y no joven
        nxt = [r["siguiente"]["rel"] for r in rows
               if r["rel"] > VIRAL and r["siguiente"] and r["siguiente"]["rel"] is not None
               and not r["siguiente"]["joven"]]
        if nxt:
            out.append(f"- Reel siguiente a uno con más de {VIRAL:g}× lo normal (rel > {VIRAL:g}): n={len(nxt)}, "
                       f"rel mediana {st.median(nxt):.2f}.\n")

    sem = defaultdict(list)
    for r in todos:
        if r["v"] is not None:
            sem[r["t"].date() - timedelta(days=r["t"].weekday())].append(r["v"])
    out += ["### Por semana (todos los reels, también los jóvenes)", "",
            "| Semana (lunes) | Reels | Mediana | Total |", "|---|---|---|---|"]
    for k in sorted(sem):
        total = "–" if coc else fmt(sum(sem[k]))  # sumar cocientes no significa nada
        out.append(f"| {k} | {len(sem[k])} | {fmt(st.median(sem[k]), coc)} | {total} |")
    return "\n".join(out) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("csv")
    ap.add_argument("--metrica", default="views", help="columna o cociente a/b (por defecto views)")
    ap.add_argument("--tipos", help="JSON {tipo: regex} para etiquetar por el texto del reel")
    ap.add_argument("--min-edad", type=float, default=2, help="días: los reels más jóvenes aún suman vistas")
    ap.add_argument("--ventana", type=float, default=3.5,
                    help="días a cada lado para la mediana de referencia (solo vecinos con --min-edad)")
    ap.add_argument("--hoy", help="YYYY-MM-DD: analizar como al FINAL de ese día (por defecto, ahora)")
    ap.add_argument("--out", help="escribe también el informe en este archivo")
    a = ap.parse_args(argv)

    tipos = json.load(open(a.tipos, encoding="utf-8")) if a.tipos else {}
    # --hoy D = fin del día D (medianoche del D+1): los reels publicados el día D cuentan como de ese día
    hoy = datetime.strptime(a.hoy, "%Y-%m-%d") + timedelta(days=1) if a.hoy else datetime.now()
    todos = load(a.csv, a.metrica, tipos)
    if not any(r["v"] is not None for r in todos):
        msg = f"Sin filas con la métrica «{a.metrica}» en {a.csv}: ¿falta la columna o está vacía?"
        if a.out:  # que no quede un informe viejo pareciendo el de ahora
            with open(a.out, "w", encoding="utf-8") as f:
                f.write(f"# Frecuencia y horas: {a.csv}\n\n> ⚠ {msg}\n")
        sys.exit(msg)
    rows = annotate(todos, a.ventana, a.min_edad, hoy)
    texto = informe(todos, rows, nombre=a.csv, metrica=a.metrica, min_edad=a.min_edad, ventana=a.ventana)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(texto)
    print(texto)


if __name__ == "__main__":
    main()
