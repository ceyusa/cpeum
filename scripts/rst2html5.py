#!/usr/bin/env python3
# :Copyright: © 2025 Víctor Jáquez.
# :License: Released under the terms of the `2-Clause BSD license`_, in short:
#
#    Copying and distribution of this file, with or without modification,
#    are permitted in any medium without royalty provided the copyright
#    notice and this notice are preserved.
#    This file is offered as-is, without any warranty.
#
# .. _2-Clause BSD license: https://opensource.org/licenses/BSD-2-Clause

"""A minimal front end to the Docutils Publisher, producing HTML5 documents."""

import json
import logging
import re
import subprocess
from datetime import date
from functools import cache
from html import escape
from pathlib import Path

import lectura
from chevron import render
from decreto_index import Indice, construir_indice, leer_decretos, numero_decreto
from docutils import nodes
from docutils.core import default_description, publish_cmdline
from docutils.parsers.rst import Parser, directives
from docutils.parsers.rst.directives import misc
from docutils.writers.html5_polyglot import HTMLTranslator, Writer

DESCRIPTION = "Generador HTML5 de la CPEUM" + default_description

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parent.parent

# Datos y plantillas del "chrome" del sitio, compartidos con
# scripts/generar_reformas.js (véase templates/site.json). El render se hace
# con Mustache (chevron) usando el contexto de cada página.
_TEMPLATES_DIR = REPO_ROOT / "templates"


def _load_site_data() -> dict:
    """Carga templates/site.json con los datos del sitio."""
    with (_TEMPLATES_DIR / "site.json").open(encoding="utf-8") as handle:
        return json.load(handle)


SITE = _load_site_data()
GITHUB_URL = SITE["github_url"]

_BANNER_TEMPLATE = (_TEMPLATES_DIR / "banner.mustache").read_text(encoding="utf-8")
_HEAD_META_TEMPLATE = (_TEMPLATES_DIR / "head_meta.mustache").read_text(
    encoding="utf-8"
)

# Comportamiento de la vista de lectura; se incrusta al final de cada página.
_LECTOR_JS = (REPO_ROOT / "scripts" / "lector.js").read_text(encoding="utf-8")

# Nombres de los meses en español, en minúsculas.
MESES = (
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)

# Nombre de mes (en minúsculas) a su valor ISO 8601 numérico.
SPANISH_MONTHS = {nombre: numero for numero, nombre in enumerate(MESES, 1)}
SPANISH_MONTHS["setiembre"] = 9

# Ruta del catálogo de decretos, usado por scripts/generar_reformas.js para
# generar las páginas de diffs.
_DECRETOS_JSON = REPO_ROOT / "html" / "decretos.json"


def _commit_li(commit: dict[str, str], article: str | None, indice: Indice) -> str:
    """Devuelve el ``<li>`` de un commit en el sidebar de reformas."""
    numero = numero_decreto(commit.get("iso"), commit["decreto"], indice)
    if numero is not None and article:
        # Enlazamos directo al diff de este artículo dentro de la página del
        # decreto (el ancla es el nombre del .rst).
        enlace = f'href="decretos/{numero}.html#{article}"'
    elif numero is not None:
        enlace = f'href="decretos/{numero}.html"'
    else:
        enlace = (
            'rel="external noreferrer" target="_blank" '
            f'href="{GITHUB_URL}/commit/{commit["hash"]}"'
        )
    time_attr = f' datetime="{commit["iso"]}"' if commit["iso"] else ""
    decreto = escape(commit["decreto"].strip())
    materia = lectura.materia(commit["decreto"].strip())
    # La materia identifica a la reforma mucho mejor que el título completo,
    # casi idéntico entre decretos; éste queda a la mano como descripción.
    resumen = escape(materia) if materia else decreto
    return (
        f'<li class="git-commit"><a {enlace}>'
        f"<time{time_attr}>{commit['pub_date']}</time></a>"
        f'<p class="decreto" title="{decreto}">{resumen}</p></li>\n'
    )


@cache
def _build_decreto_index() -> Indice:
    """Construye los índices de decretos por fecha y por título.

    Devuelve una tupla (por_fecha, por_titulo) para el emparejamiento
    de los commits con su decreto correspondiente.
    """
    try:
        decretos = leer_decretos(_DECRETOS_JSON)
    except (OSError, ValueError) as exc:
        logger.warning("No se pudo cargar %s: %s", _DECRETOS_JSON, exc)
        decretos = []
    return construir_indice(decretos)


class IncludeWithSection(misc.Include):
    """Custom include directive handler."""

    _git_root_cache: str | None = None

    def run(self) -> list[nodes.Node]:
        """Process the include directive with section wrapping."""
        source_dir = Path(self.state.document.current_source).parent
        base_name = Path(self.arguments[0]).stem

        # if Transitorio go as normal include
        if base_name.startswith("T"):
            return super().run()

        # custom parser
        self.options["parser"] = Parser
        # Get the result from the parent class
        result = super().run()
        # delete custom parser
        del self.options["parser"]
        # Create a section node to wrap the included content
        section = nodes.section(classes=["articulo"])
        section["ids"].append(base_name)

        aside = None
        # Get git commit history for the included file
        git_fn = source_dir / self.arguments[0]
        git_history = self._parse_git_history(str(git_fn))
        if git_history:
            aside = nodes.container(classes=["git-history"])
            aside["git-history"] = git_history
            aside["git-article"] = base_name

        # Move all the result nodes into the section
        for node in result:
            section.append(node)

        # Add the git-history aside at the end of the section
        if aside is not None:
            section.append(aside)

        return [section]

    def _get_git_root(self, filename: str) -> str:
        """Ensure we operate from the git repository root. Result is cached."""
        if self._git_root_cache is not None:
            return self._git_root_cache
        file_dir = Path(filename).parent
        try:
            result = subprocess.run(
                ["git", "rev-parse", "--show-toplevel"],
                capture_output=True,
                text=True,
                cwd=str(file_dir),
                check=True,
            )
            IncludeWithSection._git_root_cache = result.stdout.strip()
        except (
            subprocess.CalledProcessError,
            FileNotFoundError,
            subprocess.TimeoutExpired,
        ) as e:
            logger.warning("Could not determine git root from %s: %s", filename, e)
            IncludeWithSection._git_root_cache = str(file_dir)
        return self._git_root_cache

    def _get_commit_blocks(self, git_root: str, rel_filename: str) -> list[str]:
        """Run git log filtered by 'Artículo' (y variantes) and return raw commit blocks."""
        try:
            result = subprocess.run(
                [
                    "git",
                    "log",
                    "--grep",
                    "Artículo",
                    "--grep",
                    "Articulo",
                    "--format=%H%n%n%b%n---END-COMMIT---",
                    "--",
                    rel_filename,
                ],
                capture_output=True,
                text=True,
                timeout=30,
                cwd=git_root,
                check=True,
            )
        except (
            subprocess.CalledProcessError,
            FileNotFoundError,
            subprocess.TimeoutExpired,
        ) as e:
            logger.warning("Could not get git history for %s: %s", rel_filename, e)
            return []

        return result.stdout.split("---END-COMMIT---")

    def _parse_git_history(self, filename: str) -> list[dict[str, str]]:
        """Parse git log to extract relevant commit information."""
        abs_filename = str(Path(filename).resolve())
        git_root = self._get_git_root(abs_filename)
        rel_filename = str(Path(abs_filename).relative_to(git_root))

        commits = []

        for block in self._get_commit_blocks(git_root, rel_filename):
            commit_info = self._parse_commit_block(block)
            if commit_info:
                commits.append(commit_info)
        return commits

    @staticmethod
    def _parse_commit_block(block: str) -> dict[str, str] | None:
        """Parse a single commit block into a structured dict."""
        lines = [line.replace("\n", " ") for line in block.strip().split("\n\n")]
        commit_hash = lines[0].strip()

        # Validate commit hash (supports SHA-1 and SHA-256)
        if not re.match(r"^[a-f0-9]{40,}$", commit_hash):
            return None

        body = "\n".join(lines[1:]).strip()

        # Match "Publicado en el Diario Oficial de la Federación [el] [date]"
        pub_pattern = (
            r"Publicado\s+en\s+el\s+Diario\s+Oficial\s+de\s+la\s+"
            r"Federación\s+(?:el\s+)?([^\.\n\r\t]+?)\s*(?:\.|$|\n|http)"
        )

        pub_date = None
        match = re.search(pub_pattern, body, re.IGNORECASE)
        if match:
            pub_date = match.group(1).strip()
            pub_date = re.sub(r"[,\s\.]*$", "", pub_date)
            pub_date = re.sub(r"\s*https?://\S*$", "", pub_date)

        # If no specific publication date found in patterns, try
        # to find any date in the body
        if not pub_date:
            date_pattern = r"(\d{1,2}\s+de\s+[A-Za-z]+\s+(?:de|del)\s+\d{4})"
            match = re.search(date_pattern, body)
            if match:
                pub_date = match.group(1)

        if not pub_date:
            logger.warning("Skipping commit %s: no publication date", commit_hash[:8])
            return None

        summary_pattern = (
            r"(?im)^(?:(?:a|al)\s+)?(?:la\s+)?"
            r"((?:DECRETO|REFORMAS|REFORMA|DECLARATORIA|LEY)\b.*)"
        )
        match = re.search(summary_pattern, body)
        if not match:
            logger.warning("Skipping commit %s: no decree summary", commit_hash[:8])
            return None

        return {
            "hash": commit_hash[:8],
            "pub_date": pub_date,
            "iso": pub_date_to_iso(pub_date),
            "decreto": match.group(1).strip(),
        }


def pub_date_to_iso(pub_date: str) -> str | None:
    """Convert a Spanish pub_date to an ISO 8601 date string.

    Handles the inconsistent wording found in the federal register, for
    example "10 de junio del 2011", "1ro de julio de 1994",
    "13 septiembre de 1999", "10 de julio 2015" or
    "26 de marzo del año 2019". Returns None when it cannot be parsed.
    """
    if not pub_date or pub_date == "Sin fecha":
        return None

    match = re.fullmatch(
        r"(\d{1,2})(?:[roº]+)?\.?"
        r"(?:\s+de)?\s+([A-Za-záéíóúñü]+)"
        r"\s+(?:(?:de|del)\s+)?(?:año\s+)?(\d{3,4})",
        pub_date.strip(),
        re.IGNORECASE,
    )
    if not match:
        return None

    day, month_name, year = match.group(1), match.group(2), match.group(3)
    month = SPANISH_MONTHS.get(month_name.lower())
    if month is None:
        return None

    year = int(year)
    day = int(day)
    if year < 1900:
        return None
    try:
        fecha = date(year, month, day)
    except ValueError:
        return None

    return fecha.isoformat()


class CustomHTMLTranslator(HTMLTranslator):
    """Custom HTML translator with git-history sidebar support."""

    _contiguos: dict[str, str]

    def visit_section(self, node: nodes.section) -> None:
        """Render sections as HTML5 <section> tags."""
        self.section_level += 1
        self.body.append(self.starttag(node, "section"))

    def depart_section(self, node: nodes.section) -> None:
        """Close the <section> tag."""
        if lectura.es_articulo(node):
            self.body.append(self._contiguos[node["ids"][0]])
        self.section_level -= 1
        self.body.append("</section>\n")

    def visit_topic(self, node: nodes.topic) -> None:
        """Replace the generated table of contents with the reading index."""
        if "contents" not in node["classes"]:
            super().visit_topic(node)
            return
        self.body_prefix[0] = '</head>\n<body class="with-toc">\n'
        self.body.append(lectura.indice(node.document))
        raise nodes.SkipNode

    def visit_paragraph(self, node: nodes.paragraph) -> None:
        """Render the first paragraph of an article as its heading."""
        if "articulo-titulo" not in node:
            super().visit_paragraph(node)
            return
        article = node.parent["ids"][0]
        # Las secciones de nivel n llevan un encabezado <h(n+1)>.
        tag = f"h{min(self.section_level + 1, 6)}"
        self.body.append(
            f'<{tag} class="articulo-titulo"><a href="#{article}">'
            f"{escape(node.astext())}</a></{tag}>\n"
            f"{self._article_meta(article, lectura.historial(node.parent))}"
        )
        raise nodes.SkipNode

    @staticmethod
    def _article_meta(article: str, commits: list[dict[str, str]]) -> str:
        """Summarize the reforms of an article below its heading."""
        if not commits:
            return '<p class="articulo-meta"><span>Sin reformas</span></p>\n'
        total = lectura.contar(len(commits), "reforma", "reformas")
        return (
            f'<p class="articulo-meta"><a href="#{article}">{total}</a> '
            f"<span>Última: {commits[0]['pub_date']}</span> "
            f'<a href="blame/{article}.html">Trazabilidad por párrafo</a></p>\n'
        )

    @staticmethod
    def _is_git_history(node: nodes.container) -> bool:
        """Check if a container node holds git-history data."""
        return (
            "git-history" in node.attributes
            and "classes" in node.attributes
            and "git-history" in node["classes"]
            and node.get("git-history")
        )

    def visit_container(self, node: nodes.container) -> None:
        """Render git-history containers as HTML aside with commit list."""
        if not self._is_git_history(node):
            HTMLTranslator.visit_container(self, node)
            return

        self.body.append('<aside class="sidebar git-history">\n')

        article = node.get("git-article")
        if article:
            number = article.lstrip("0") or "0"
            self.body.append(
                f'<p class="sidebar-title">Reformas al artículo {number}</p>\n'
            )

        commits = node["git-history"]
        if commits:
            indice = _build_decreto_index()
            self.body.append("<ul>\n")
            self.body.extend(_commit_li(commit, article, indice) for commit in commits)
            self.body.append("</ul>\n")

    def depart_container(self, node: nodes.container) -> None:
        """Close the git-history aside or delegate to parent."""
        if self._is_git_history(node):
            self.body.append("</aside>\n")
        else:
            HTMLTranslator.depart_container(self, node)

    def visit_document(self, node) -> None:
        """Prepare the reading view and add a fixed top banner after <body>."""
        super().visit_document(node)
        articles = lectura.articulos_de(node)
        self._contiguos = {
            current.ident: lectura.navegacion(previous, following)
            for previous, current, following in zip(
                [None, *articles], articles, [*articles[1:], None], strict=False
            )
        }
        if articles:
            lectura.preparar(node)
        self.body_prefix.append(
            render(
                _BANNER_TEMPLATE,
                {
                    **SITE,
                    "cpeum_href": "index.html",
                    "decretos_href": "decretos/index.html",
                    "estadisticas_href": "estadisticas.html",
                    "acerca_href": "acercade.html",
                },
            )
        )

    def depart_document(self, node) -> None:
        """Inject site header, metadata, and translate footer to Spanish."""
        if self._contiguos:
            try:
                total = len(leer_decretos(_DECRETOS_JSON))
            except (OSError, ValueError):
                total = 0
            self.body.insert(0, lectura.portada(node, total))
        super().depart_document(node)
        # Translate footer
        self.body_suffix = [
            line.replace("Generated on:", "Generado el") for line in self.body_suffix
        ]
        script = f"<script>\n{_LECTOR_JS}</script>\n"
        # Insert before the closing </body></html> tags so the script stays
        # inside the document body.
        for index, line in enumerate(self.body_suffix):
            if "</body>" in line:
                self.body_suffix.insert(index, script)
                break
        # Add resource links and metadata to <head> from the shared template.
        self.head.extend(
            [
                render(
                    _HEAD_META_TEMPLATE,
                    {
                        **SITE,
                        "og_title": "Constitución Política de los Estados "
                        "Unidos Mexicanos",
                        "og_description": SITE["description"],
                        "og_type": "website",
                        "og_url": SITE["site_url"],
                        "twitter_title": "Constitución Política de los Estados "
                        "Unidos Mexicanos",
                        "canonical": SITE["site_url"],
                        "icon_base": "",
                    },
                )
            ]
        )

    def unimplemented_visit(self, node):
        logger.warning("Unimplemented visit for node type: %s", type(node).__name__)


class CustomHTML5Writer(Writer):
    """Custom HTML5 writer using our translator."""

    def __init__(self) -> None:
        """Initialize writer with custom translator class."""
        Writer.__init__(self)
        self.translator_class = CustomHTMLTranslator


# Register our custom directive
directives.register_directive("include", IncludeWithSection)


def main() -> None:
    """Ejecuta la conversión de reStructuredText a HTML5."""
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s")

    overrides = {
        "stylesheet_dirs": [str(REPO_ROOT)],
    }

    publish_cmdline(
        writer=CustomHTML5Writer(),
        description=DESCRIPTION,
        settings_overrides=overrides,
    )


if __name__ == "__main__":
    main()
