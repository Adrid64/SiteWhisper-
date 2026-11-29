"""
Citas [n] de las respuestas del RAG: cómo se reconocen en el texto y cómo se muestran como enlaces.
"""

import re
from typing import Sequence

from markupsafe import Markup, escape

from app.models.RagModel import Source
from app.utils.url import is_document_url

_CITATION = r"\[\d+(?:\s*[,\-–]\s*\d+)*\]"
CITATION_PATTERN = re.compile(_CITATION)
# Citas seguidas, separadas solo por espacios: [1][2], [1] [3]
CITATION_RUN_PATTERN = re.compile(rf"\s*{_CITATION}(?:\s*{_CITATION})*")

# Notas al pie de las propias webs, como las de Wikipedia: [6], [nota 2], [cita requerida]
FOOTNOTE_PATTERN = re.compile(
    r"\[(?:\d+|(?:nota|note|n\.)\s*\d+|cita requerida|citation needed)\]", re.IGNORECASE
)


def _numbers(citation: str) -> list[int]:
    """
    Extrae los números de una cita.

    Args:
        citation (str): Cita, p. ej. [1] o [1-3].

    Returns:
        list[int]: Sus números; un rango como [1-3] son el 1, el 2 y el 3.
    """
    numbers: list[int] = []
    for part in re.split(r"\s*,\s*", citation.strip("[]")):
        bounds = [int(n) for n in re.split(r"\s*[-–]\s*", part)]
        start, end = bounds[0], bounds[-1]
        numbers.extend(range(start, end + 1) if 0 < end - start < 20 else bounds)
    return numbers


def cited_numbers(text: str) -> set[int]:
    """
    Busca los números de fuente que cita un texto.

    Args:
        text (str): Texto de la respuesta.

    Returns:
        set[int]: Números citados.
    """
    return {number for citation in CITATION_PATTERN.findall(text) for number in _numbers(citation)}


def remove_citations(text: str) -> str:
    """
    Quita las citas [n] de un texto.

    Args:
        text (str): Texto de la respuesta.

    Returns:
        str: El texto sin citas.
    """
    return CITATION_RUN_PATTERN.sub("", text)


def remove_footnotes(text: str) -> str:
    """
    Quita las notas al pie que trae el texto de una web. Tienen la misma forma que las
    citas del LLM, que las copiaría en la respuesta como si fueran fuentes.

    Args:
        text (str): Texto de la web.

    Returns:
        str: El texto sin notas al pie.
    """
    return FOOTNOTE_PATTERN.sub("", text)


def link_citations(text: str, sources: Sequence[Source]) -> Markup:
    """
    Convierte las citas [n] de un texto en enlaces a sus fuentes, escapando el resto del texto.

    Las citas seguidas se juntan en una, sin números repetidos y en orden: [2][1][2] se muestra
    como [1][2], con un enlace por fuente. Si varias frases de un párrafo citan las mismas
    fuentes, la cita se muestra solo una vez, al final. Los números que no son ninguna fuente
    se quitan, y solo se enlazan URLs http(s) y las de los documentos del usuario.

    Args:
        text (str): Texto de la respuesta.
        sources (Sequence[Source]): Fuentes citadas.

    Returns:
        Markup: HTML seguro para insertar en una plantilla.
    """
    by_number = {
        source.number: source
        for source in sources
        if source.url.lower().startswith(("http://", "https://")) or is_document_url(source.url)
    }

    def render(number: int) -> str:
        """
        Crea el enlace de una cita a su fuente, con la URL y el título escapados.

        Args:
            number (int): Número de la cita.

        Returns:
            str: Enlace en HTML.
        """
        source = by_number[number]
        return (
            f'<a class="chat-citation" href="{escape(source.url)}" target="_blank" '
            'rel="noopener noreferrer" '
            f'title="{escape(source.title or source.url)}">[{number}]</a>'
        )

    runs = list(CITATION_RUN_PATTERN.finditer(text))
    numbers = [
        sorted(
            {n for citation in CITATION_PATTERN.findall(run.group()) for n in _numbers(citation)}
            & by_number.keys()
        )
        for run in runs
    ]

    parts: list[str] = []
    last = 0
    for i, run in enumerate(runs):
        parts.append(str(escape(text[last:run.start()])))
        repeated = (
            i + 1 < len(runs)
            and numbers[i + 1] == numbers[i]
            and "\n\n" not in text[run.end():runs[i + 1].start()]
        )
        if numbers[i] and not repeated:
            # Se conserva el espacio que hubiera antes de la cita
            space = run.group()[: len(run.group()) - len(run.group().lstrip())]
            parts.append(space + "".join(render(number) for number in numbers[i]))
        last = run.end()
    parts.append(str(escape(text[last:])))
    return Markup("".join(parts))
