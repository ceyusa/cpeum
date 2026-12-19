#!/usr/bin/env python3
# :Copyright: © 2026 Víctor Jáquez.
# :License: Released under the terms of the `2-Clause BSD license`_, in short:
#
#    Copying and distribution of this file, with or without modification,
#    are permitted in any medium without royalty provided the copyright
#    notice and this notice are preserved.
#    This file is offered as-is, without any warranty.
#
# .. _2-Clause BSD license: https://opensource.org/licenses/BSD-2-Clause

"""Genera gráficas (SVG) sobre las reformas a la CPEUM.

Cada reforma constitucional está representada como un *commit* en el
repositorio. Este script recorre ese historial para obtener los datos que
se muestran en cinco gráficas:

1. Cuántas reformas se hicieron por presidencia.
2. Número de artículos modificados por presidencia.
3. Número de líneas nuevas o modificadas por presidencia.
4. Cuántas veces ha sido reformado cada artículo.
5. Extensión en palabras de los artículos al término de cada presidencia.

El resultado se guarda como archivos ``.svg`` en ``html/graficos/``.
"""

from __future__ import annotations

import re
import subprocess
from collections import Counter, defaultdict
from html import escape
from itertools import accumulate
from pathlib import Path

# -----------------------------------------------------------------------------
# Configuración
# -----------------------------------------------------------------------------

REPO_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = REPO_ROOT / "html" / "graficos"

ARTICLE_RE = re.compile(r"^CPEUM/(\d{3})\.rst$")
ARTICLE_FILE_RE = re.compile(r"^CPEUM/(?:\d{3}|T\d{3})\.rst$")

PRESIDENT_RE = re.compile(r"^President(a|e)\s+(.+)$")
PRESIDENT_NAME_RE = re.compile(r"^[A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÑáéíóúñü. º]*$")

# Colores para las barras (matiz por índice).
COLORS = [
    "#1f6fb0",
    "#2f9e77",
    "#c0563c",
    "#8e54a6",
    "#d4931f",
    "#3b82b0",
    "#6b8a3d",
]

# Colores para el tema (texto, ejes, fondo).
AXIS_COLOR = "#444"
TEXT_COLOR = "#222"
GRID_COLOR = "#d9d9d9"
BACKGROUND = "#ffffff"


# -----------------------------------------------------------------------------
# Acceso a git
# -----------------------------------------------------------------------------


def run_git(args: list[str], stdin: str | None = None) -> str:
    """Ejecuta un comando ``git`` en la raíz del repositorio y devuelve su salida."""
    return subprocess.run(
        ["git", "-C", "cpeum-decretos", *args],
        input=stdin,
        capture_output=True,
        text=True,
        check=True,
        cwd=REPO_ROOT,
        timeout=30,
    ).stdout


def reform_commits() -> list[dict]:
    """Devuelve los commits de reforma constitucional en orden cronológico.

    Igual que ``scripts/generar_reformas.js``, se buscan los commits cuyo
    mensaje menciona "Artículo"/"Articulo". Se conserva el hash y el cuerpo
    del mensaje (donde aparece el presidente que firmó el decreto).
    """
    output = run_git(
        [
            "log",
            "--reverse",
            "--grep=Artículo",
            "--grep=Articulo",
            "--format=%H%n%b%n@@@@@",
        ]
    )
    commits = []
    for block in output.split("@@@@@"):
        block = block.strip()
        if not block:
            continue
        lines = block.splitlines()
        body = "\n".join(lines[1:])
        commits.append({"hash": lines[0].strip(), "body": body})
    return commits


# -----------------------------------------------------------------------------
# Extracción de datos
# -----------------------------------------------------------------------------


def extract_president(body: str) -> str | None:
    """Devuelve el nombre normalizado del presidente que firma el decreto.

    El nombre se lee de la línea ``Presidente/Presidenta <Nombres>`` del
    cuerpo del commit. Se exigen al menos dos palabras capitalizadas para
    descartar falsos positivos (p. ej. "Presidente de la República...",
    "Presidente para ausentarse..."), que provienen de citas del texto
    constitucional dentro del mensaje.
    """
    for line in body.splitlines():
        match = PRESIDENT_RE.match(line.rstrip())
        if not match:
            continue
        rest = match.group(2).strip()
        if not PRESIDENT_NAME_RE.fullmatch(rest):
            continue
        if len(rest.split()) < 2:
            continue
        return rest
    return None


def estadisticas_por_commit() -> dict[str, tuple[list[str], int]]:
    """Archivos ``.rst`` y líneas añadidas de cada commit, en una sola pasada.

    Devuelve un mapa hash → (archivos ``.rst`` modificados, líneas añadidas
    a artículos o transitorios). Se descarta ``cpeum.rst`` del conteo de
    líneas por no ser un artículo.
    """
    output = run_git(["log", "--format=%x1e%H", "--numstat"])
    estadisticas: dict[str, tuple[list[str], int]] = {}
    for registro in output.split("\x1e"):
        lineas = registro.strip().splitlines()
        if not lineas:
            continue
        commit_hash = lineas[0].strip()
        archivos: list[str] = []
        total = 0
        for linea in lineas[1:]:
            parts = linea.split("\t")
            if len(parts) != 3:
                continue
            filename = parts[2]
            if not filename.endswith(".rst"):
                continue
            archivos.append(filename)
            if ARTICLE_FILE_RE.fullmatch(filename) and parts[0].isdigit():
                total += int(parts[0])
        estadisticas[commit_hash] = (archivos, total)
    return estadisticas


def is_article_file(filename: str) -> bool:
    """``True`` si el archivo es un artículo de la Constitución (no transitorio)."""
    return ARTICLE_RE.fullmatch(filename) is not None


def collect_data() -> tuple[Counter, Counter, Counter, Counter]:
    """Recopila los datos para las cuatro gráficas.

    Devuelve cuatro contadores:
    - ``reformas_por_presidente``: cuántos decretos firmó cada presidente.
    - ``articulos_por_presidente``: artículos (no transitorios) modificados.
    - ``lineas_por_presidente``: líneas nuevas o modificadas.
    - ``reformas_por_articulo``: cuántas veces se reformó cada artículo.
    """
    reformas_por_presidente: Counter[str] = Counter()
    lineas_por_presidente: Counter[str] = Counter()
    reformas_por_articulo: Counter[str] = Counter()

    articulos_por_presidente: defaultdict[str, set[str]] = defaultdict(set)
    estadisticas = estadisticas_por_commit()

    for commit in reform_commits():
        president = extract_president(commit["body"])
        rst_files, lineas = estadisticas.get(commit["hash"], ([], 0))
        articulos = [filename for filename in rst_files if is_article_file(filename)]

        # Conteo por artículo (independiente de la presidencia).
        for filename in articulos:
            reformas_por_articulo[filename] += 1

        if president is None:
            # Commits sin presidente identificable no aportan a las gráficas
            # por presidencia, pero sí al conteo por artículo.
            continue

        reformas_por_presidente[president] += 1
        lineas_por_presidente[president] += lineas
        articulos_por_presidente[president].update(articulos)

    articulos_por_presidente_count = Counter(
        {name: len(files) for name, files in articulos_por_presidente.items()}
    )

    return (
        reformas_por_presidente,
        articulos_por_presidente_count,
        lineas_por_presidente,
        reformas_por_articulo,
    )


def palabras_por_blob(blobs: list[str]) -> dict[str, int]:
    """Número de palabras de cada blob, leídos con un solo proceso de git."""
    # Cada objeto va precedido por su cabecera "<hash> blob <tamaño>".
    salida = run_git(["cat-file", "--batch"], stdin="\n".join(blobs) + "\n")
    partes = re.split(r"^([0-9a-f]{40,64}) blob \d+\n", salida, flags=re.MULTILINE)
    return {
        blob: len(re.findall(r"\w+", texto))
        for blob, texto in zip(partes[1::2], partes[2::2])
    }


def articulos_por_commit() -> list[tuple[str, dict[str, str]]]:
    """Artículos que cambia cada commit (ruta → blob), en orden cronológico."""
    registros = run_git(
        ["log", "--reverse", "--raw", "--no-abbrev", "--no-renames", "--format=%x1e%H"]
    ).split("\x1e")

    cambios: list[tuple[str, dict[str, str]]] = []
    for registro in registros:
        lineas = registro.strip().splitlines()
        if not lineas:
            continue
        # Formato: ":<modo> <modo> <blob previo> <blob nuevo> <estado>\t<ruta>"
        archivos = {}
        for linea in lineas[1:]:
            datos, _, ruta = linea.partition("\t")
            if is_article_file(ruta):
                archivos[ruta] = datos.split()[3]
        cambios.append((lineas[0], archivos))
    return cambios


def palabras_por_presidencia() -> dict[str, int]:
    """Total de palabras de los artículos al término de cada presidencia.

    El primer elemento es el texto original de 1917 y el resto sigue el
    orden cronológico. Los transitorios no se incluyen. Los commits sin
    presidente (p. ej. fe de erratas) se suman a la presidencia anterior.
    """
    presidentes = {c["hash"]: extract_president(c["body"]) for c in reform_commits()}
    cambios = articulos_por_commit()

    # Un blob de puros ceros indica que el archivo fue eliminado.
    blobs = {b for _, archivos in cambios for b in archivos.values() if b.strip("0")}
    palabras = palabras_por_blob(sorted(blobs))

    actual: Counter[str] = Counter()
    diferencias: Counter[str] = Counter()
    periodo = "Texto original (1917)"
    for commit_hash, archivos in cambios:
        periodo = presidentes.get(commit_hash) or periodo
        for ruta, blob in archivos.items():
            nuevas = palabras.get(blob, 0)
            diferencias[periodo] += nuevas - actual[ruta]
            actual[ruta] = nuevas

    return dict(zip(diferencias, accumulate(diferencias.values())))


# -----------------------------------------------------------------------------
# Generación de SVG de barras horizontales
# -----------------------------------------------------------------------------


def article_label(filename: str) -> str:
    """Convierte ``CPEUM/073.rst`` en la etiqueta ``Artículo 73``."""
    number = ARTICLE_RE.fullmatch(filename).group(1)
    return f"Artículo {int(number)}"


def render_bar_chart(
    title: str,
    labels: list[str],
    values: list[int],
    ordenar: bool = True,
) -> str:
    """Genera el XML de una gráfica de barras horizontales.

    ``labels`` y ``values`` deben estar en el mismo orden (una por fila).
    Las barras se dibujan de mayor a menor, salvo que ``ordenar`` sea falso.
    """
    # pylint: disable=too-many-locals
    if len(labels) != len(values):
        raise ValueError("labels y values deben tener la misma longitud")

    rows = list(zip(labels, values))
    if ordenar:
        rows.sort(key=lambda item: item[1], reverse=True)

    lay = {
        "width": 940,
        "left": 250,
        "right": 70,
        "top": 84,
        "bottom": 30,
        "bar": 26,
        "gap": 14,
    }
    lay["chart_y"] = lay["top"] + lay["bar"]

    max_value = max(1, *(v for _, v in rows))
    plot_width = lay["width"] - lay["left"] - lay["right"]

    body = []
    body.append(
        f'<rect x="0" y="0" width="{lay["width"]}" '
        f'height="{lay["chart_y"] * len(rows) + lay["bottom"]}" fill="{BACKGROUND}"/>'
    )
    body.append(
        f'<text x="{lay["width"] / 2:.0f}" y="40" text-anchor="middle" '
        f'font-family="Georgia, serif" font-size="26" font-weight="bold" '
        f'fill="{TEXT_COLOR}">{escape(title)}</text>'
    )

    body.append(
        f'<line x1="{lay["left"]}" x2="{lay["width"] - lay["right"]}" '
        f'y1="{lay["top"]}" y2="{lay["top"]}" stroke="{GRID_COLOR}" stroke-width="1"/>'
    )
    tick_step = _nice_step(max_value / 5)
    tick = 0
    while tick <= max_value:
        x = lay["left"] + plot_width * (tick / max_value)
        body.append(
            f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{lay["top"]}" y2="{lay["top"] - 6}" '
            f'stroke="{GRID_COLOR}" stroke-width="1"/>'
        )
        body.append(
            f'<text x="{x:.1f}" y="{lay["top"] - 14}" text-anchor="middle" '
            f'font-family="Arial, sans-serif" font-size="13" fill="{AXIS_COLOR}">'
            f"{int(tick)}</text>"
        )
        tick += tick_step

    for index, (label, value) in enumerate(rows):
        y = lay["top"] + index * (lay["bar"] + lay["gap"])
        bar_width = plot_width * (value / max_value)

        # Etiqueta a la izquierda, alineada a la derecha.
        body.append(
            f'<text x="{lay["left"] - 12}" y="{y + lay["bar"] - 6}" '
            f'text-anchor="end" font-family="Arial, sans-serif" font-size="15" '
            f'fill="{TEXT_COLOR}">{escape(label)}</text>'
        )

        color = COLORS[index % len(COLORS)]
        body.append(
            f'<rect x="{lay["left"]}" y="{y}" width="{bar_width:.1f}" '
            f'height="{lay["bar"]}" rx="6" fill="{color}"/>'
        )

        body.append(
            f'<text x="{lay["left"] + bar_width + 10:.1f}" y="{y + lay["bar"] - 6}" '
            f'font-family="Arial, sans-serif" font-size="15" font-weight="bold" '
            f'fill="{TEXT_COLOR}">{value}</text>'
        )

    height = (
        lay["top"] + len(rows) * (lay["bar"] + lay["gap"]) - lay["gap"] + lay["bottom"]
    )
    body_svg = "".join(body)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {lay["width"]} {height}" '
        f'width="100%" height="auto" role="img" aria-label="{escape(title)}">'
        f"{body_svg}</svg>\n"
    )


def _nice_step(raw: float) -> int:
    """Redondea ``raw`` al paso más cercano de 1/2/5 para los ejes."""
    for step in (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000):
        if raw <= step:
            return step
    return int(raw)


# -----------------------------------------------------------------------------
# Punto de entrada
# -----------------------------------------------------------------------------


def main() -> None:
    """Genera las cinco gráficas SVG en ``html/graficos/``."""
    (
        reformas_por_presidente,
        articulos_por_presidente,
        lineas_por_presidente,
        reformas_por_articulo,
    ) = collect_data()

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    charts = [
        (
            "Reformas por presidencia",
            "reformas_por_presidente.svg",
            reformas_por_presidente,
            None,
        ),
        (
            "Artículos modificados por presidencia",
            "articulos_por_presidente.svg",
            articulos_por_presidente,
            None,
        ),
        (
            "Líneas nuevas o modificadas por presidencia",
            "lineas_por_presidente.svg",
            lineas_por_presidente,
            None,
        ),
        (
            "Veces que ha sido reformado cada artículo",
            "reformas_por_articulo.svg",
            reformas_por_articulo,
            article_label,
        ),
    ]

    for title, filename, counter, label_fn in charts:
        labels = [label_fn(name) if label_fn else name for name in counter]
        values = list(counter.values())
        svg = render_bar_chart(title, labels, values)
        destination = OUTPUT_DIR / filename
        destination.write_text(svg, encoding="utf-8")
        print(f"Generado {destination}")

    palabras = palabras_por_presidencia()
    svg = render_bar_chart(
        "Palabras al término de cada presidencia",
        list(palabras),
        list(palabras.values()),
        ordenar=False,
    )
    destination = OUTPUT_DIR / "palabras_por_presidente.svg"
    destination.write_text(svg, encoding="utf-8")
    print(f"Generado {destination}")


if __name__ == "__main__":
    main()
