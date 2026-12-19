"""Piezas de la vista de lectura de la CPEUM: portada, índice y artículos.

Funciones puras que, a partir del árbol de docutils, generan el HTML propio
de la página principal. Las usa ``scripts/rst2html5.py``; el comportamiento
interactivo (búsqueda, atajos, etc.) vive en ``scripts/lector.js``.
"""

import itertools
import re
from dataclasses import dataclass
from html import escape

from docutils import nodes

# Límites superiores de cada nivel de intensidad en el mapa de reformas. El
# último nivel (len(NIVELES)) agrupa todo lo que los rebasa.
NIVELES = (0, 2, 5, 10, 20)

_MATERIA = re.compile(r"Mexicanos,? en (materias? .+?)\.?$")


@dataclass(frozen=True)
class Articulo:
    """Datos de un artículo necesarios para enlazarlo."""

    ident: str
    reformas: int

    @property
    def numero(self) -> str:
        """Número del artículo, sin ceros a la izquierda."""
        return self.ident.lstrip("0") or "0"


def es_articulo(nodo: nodes.Node) -> bool:
    """Indica si el nodo es la sección de un artículo."""
    return isinstance(nodo, nodes.section) and "articulo" in nodo["classes"]


def es_transitorio(nodo: nodes.Node) -> bool:
    """Indica si el nodo agrupa artículos transitorios."""
    return isinstance(nodo, nodes.section) and nodo["ids"][0].startswith(
        "articulos-transitorios"
    )


def historial(seccion: nodes.section) -> list[dict[str, str]]:
    """Devuelve las reformas (de la más nueva a la más antigua)."""
    for hijo in seccion.children:
        if isinstance(hijo, nodes.container) and "git-history" in hijo:
            return hijo["git-history"]
    return []


def articulos_de(nodo: nodes.Element) -> list[Articulo]:
    """Devuelve, en orden, todos los artículos contenidos en el nodo."""
    return [
        Articulo(seccion["ids"][0], len(historial(seccion)))
        for seccion in nodo.findall(es_articulo)
    ]


def materia(decreto: str) -> str | None:
    """Extrae la materia de un decreto, si su título la declara."""
    match = _MATERIA.search(decreto)
    if not match:
        return None
    # «materia educativa» se conserva; de «materia de vivienda» sobra el inicio.
    texto = re.sub(r"^materias? de ", "", match.group(1))
    return texto[0].upper() + texto[1:]


def contar(cantidad: int, singular: str, plural: str) -> str:
    """Concuerda un sustantivo con su cantidad."""
    return f"{cantidad} {singular if cantidad == 1 else plural}"


def _solo_negritas(nodo: nodes.Node) -> bool:
    """Indica si el nodo es un párrafo formado únicamente por negritas."""
    return (
        isinstance(nodo, nodes.paragraph)
        and len(nodo) == 1
        and isinstance(nodo[0], nodes.strong)
    )


def preparar(documento: nodes.document) -> None:
    """Reorganiza el árbol para que la página se pueda leer por partes."""
    # El decreto promulgatorio son los párrafos sueltos previos al Título
    # Primero: se agrupan para poder ocultarlos al elegir un artículo.
    sueltos = [n for n in documento.children if isinstance(n, nodes.paragraph)]
    if sueltos:
        preambulo = nodes.section(ids=["promulgacion"], classes=["promulgacion"])
        documento.insert(documento.index(sueltos[0]), preambulo)
        for parrafo in sueltos:
            documento.remove(parrafo)
            preambulo.append(parrafo)

    for seccion in list(documento.findall(nodes.section)):
        if es_articulo(seccion):
            _preparar_articulo(seccion)
            continue
        if es_transitorio(seccion):
            for parrafo in seccion.findall(_solo_negritas):
                parrafo["classes"].append("transitorio-titulo")
        # Los títulos se enlazan a sí mismos: dentro de un artículo sirven
        # como ruta de navegación hacia su capítulo y su título.
        if isinstance(seccion[0], nodes.title):
            seccion[0]["refid"] = seccion["ids"][0]


def _preparar_articulo(seccion: nodes.section) -> None:
    """Separa el encabezado del artículo, su texto y sus reformas."""
    texto = nodes.container(classes=["articulo-texto"])
    if _solo_negritas(seccion[0]):
        seccion[0]["articulo-titulo"] = True
    for hijo in list(seccion.children):
        es_historial = isinstance(hijo, nodes.container) and "git-history" in hijo
        if es_historial or (
            isinstance(hijo, nodes.paragraph) and "articulo-titulo" in hijo
        ):
            continue
        seccion.remove(hijo)
        texto.append(hijo)
    seccion.insert(1 if "articulo-titulo" in seccion[0] else 0, texto)


def _rango(articulos: list[Articulo]) -> str:
    """Describe los artículos que abarca un título."""
    if len(articulos) == 1:
        return f"Artículo {articulos[0].numero}"
    return f"Artículos {articulos[0].numero} a {articulos[-1].numero}"


def _enlace_seccion(seccion: nodes.section, clase: str) -> str:
    """Enlace al título, capítulo o sección."""
    return (
        f'<p class="{clase}"><a href="#{seccion["ids"][0]}">'
        f"{escape(seccion[0].astext())}</a></p>\n"
    )


def _rejilla(articulos: list[Articulo]) -> str:
    """Rejilla de números de artículo del índice."""
    celdas = "".join(
        f'<li><a href="#{a.ident}" aria-label="Artículo {a.numero}">{a.numero}</a></li>'
        for a in articulos
    )
    return f'<ul class="toc-rejilla">{celdas}</ul>\n'


def _contenido_indice(seccion: nodes.section) -> str:
    """Genera recursivamente los capítulos y artículos de una sección."""
    partes = []
    directos = [
        Articulo(hijo["ids"][0], 0) for hijo in seccion.children if es_articulo(hijo)
    ]
    if directos:
        partes.append(_rejilla(directos))
    for hijo in seccion.children:
        if isinstance(hijo, nodes.section) and not es_articulo(hijo):
            partes.append(_enlace_seccion(hijo, "toc-capitulo"))
            partes.append(_contenido_indice(hijo))
    return "".join(partes)


def _indice_transitorios(secciones: list[nodes.section]) -> str:
    """Agrupa en un solo apartado los transitorios de todos los decretos."""
    celdas = []
    originales = []
    for seccion in secciones:
        titulo = seccion[0].astext()
        numero = re.search(r"\((\d+)\)$", titulo)
        if numero is None:
            originales.append(_enlace_seccion(seccion, "toc-capitulo"))
            continue
        celdas.append(
            f'<li><a href="#{seccion["ids"][0]}" '
            f'aria-label="Transitorios del decreto {numero.group(1)}">'
            f"{numero.group(1)}</a></li>"
        )
    return (
        '<details class="toc-grupo">\n<summary>Artículos transitorios'
        f"<small>1917 y {len(celdas)} decretos</small></summary>\n"
        f"{''.join(originales)}"
        '<p class="toc-capitulo">Por número de decreto</p>\n'
        f'<ul class="toc-rejilla toc-decretos">{"".join(celdas)}</ul>\n</details>\n'
    )


def indice(documento: nodes.document) -> str:
    """Genera el índice lateral: un grupo plegable por título."""
    partes = [
        '<nav class="contents" id="contenido" role="doc-toc" aria-label="Contenido">\n',
        # En pantallas angostas sustituyen a los enlaces del banner.
        (
            '<p class="toc-suelto toc-sitio"><a href="decretos/index.html">Decretos</a>'
            '<a href="estadisticas.html">Estadísticas</a>'
            '<a href="acercade.html">Acerca de</a></p>\n'
        ),
        '<p class="toc-suelto"><a href="#">Portada</a></p>\n',
        '<p class="toc-suelto"><a href="#promulgacion">Promulgación (1917)</a></p>\n',
    ]
    transitorios = []
    for seccion in documento.children:
        if not isinstance(seccion, nodes.section):
            continue
        if es_transitorio(seccion):
            transitorios.append(seccion)
        elif articulos := articulos_de(seccion):
            partes.append(
                '<details class="toc-grupo">\n'
                f"<summary>{escape(seccion[0].astext())}"
                f"<small>{_rango(articulos)}</small></summary>\n"
                f'<p class="toc-todo"><a href="#{seccion["ids"][0]}">'
                "Leer el título completo</a></p>\n"
                f"{_contenido_indice(seccion)}</details>\n"
            )
    if transitorios:
        partes.append(_indice_transitorios(transitorios))
    partes.append("</nav>\n")
    return "".join(partes)


def _nivel(reformas: int) -> int:
    """Nivel de intensidad que corresponde a un número de reformas."""
    return sum(reformas > limite for limite in NIVELES)


def _leyenda() -> str:
    """Escala del mapa de reformas."""
    etiquetas = ["0"]
    for anterior, limite in itertools.pairwise(NIVELES):
        etiquetas.append(f"{anterior + 1}–{limite}")
    etiquetas.append(f"más de {NIVELES[-1]}")
    pasos = "".join(
        f'<li class="paso-{nivel}">{etiqueta}</li>'
        for nivel, etiqueta in enumerate(etiquetas)
    )
    return f'<ul class="mapa-leyenda" aria-label="Número de reformas">{pasos}</ul>\n'


def portada(documento: nodes.document, total_decretos: int) -> str:
    """Genera la portada con el mapa de reformas por artículo."""
    articulos = articulos_de(documento)
    ultima = max(
        (
            (commit["iso"], commit["pub_date"])
            for seccion in documento.findall(es_articulo)
            for commit in historial(seccion)
            if commit["iso"]
        ),
        default=None,
    )
    resumen = [f"{len(articulos)} artículos"]
    if total_decretos:
        resumen.append(
            f'<a href="decretos/index.html">{total_decretos} decretos de reforma</a>'
        )
    if ultima:
        resumen.append(
            f'última reforma: <time datetime="{ultima[0]}">{escape(ultima[1])}</time>'
        )

    partes = [
        '<div class="portada">\n',
        f'<p class="portada-resumen">{" · ".join(resumen)}</p>\n',
        (
            '<button class="abrir-busqueda portada-busqueda" type="button" hidden="hidden">'
            "Buscar un artículo, una palabra o una frase</button>\n"
        ),
        '<h2 class="mapa-titulo">Qué tanto ha cambiado cada artículo</h2>\n',
        (
            "<p>Cada cuadro es un artículo. Entre más intenso es su color, más "
            "veces se ha reformado desde 1917.</p>\n"
        ),
        _leyenda(),
    ]
    for seccion in documento.children:
        if not isinstance(seccion, nodes.section):
            continue
        del_titulo = articulos_de(seccion)
        if not del_titulo:
            continue
        celdas = "".join(
            f'<li><a class="nivel-{_nivel(a.reformas)}" href="#{a.ident}" '
            f'title="Artículo {a.numero}: '
            f'{contar(a.reformas, "reforma", "reformas")}">{a.numero}</a></li>'
            for a in del_titulo
        )
        partes.append(_enlace_seccion(seccion, "mapa-seccion"))
        partes.append(f'<ul class="mapa">{celdas}</ul>\n')
    partes.append("</div>\n")
    return "".join(partes)


def navegacion(anterior: Articulo | None, siguiente: Articulo | None) -> str:
    """Enlaces al artículo anterior y al siguiente."""
    partes = ['<nav class="articulo-nav" aria-label="Artículos contiguos">\n']
    if anterior:
        partes.append(
            f'<a rel="prev" href="#{anterior.ident}">← Artículo {anterior.numero}</a>\n'
        )
    if siguiente:
        partes.append(
            f'<a rel="next" href="#{siguiente.ident}">'
            f"Artículo {siguiente.numero} →</a>\n"
        )
    partes.append("</nav>\n")
    return "".join(partes)
