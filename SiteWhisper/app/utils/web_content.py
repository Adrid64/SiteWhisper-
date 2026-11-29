"""Funciones para interpretar el resultado de crawl4ai: título, multimedia y tipo de enlace."""

import html
import re
from urllib.parse import urlparse

# Ficheros multimedia: nunca se abren como páginas, porque no tienen texto
MEDIA_EXTENSIONS = (
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".webp",
    ".svg",
    ".mp4",
    ".webm",
    ".mp3",
    ".wav",
)

# Formatos de imagen que suelen ser iconos o logos, no contenido
DECORATIVE_IMAGE_FORMATS = {"svg", "gif", "ico"}

# Máximo de descripciones de imágenes y vídeos que se añaden por página
MAX_MEDIA_DESCRIPTIONS = 30

MEDIA_LABELS = {"images": "Imagen", "videos": "Vídeo", "audios": "Audio"}


def is_media_url(url: str) -> bool:
    """
    Indica si la URL apunta a un fichero multimedia, por la extensión de su ruta.

    Args:
        url (str): URL que se comprueba.

    Returns:
        bool: True si es multimedia.
    """
    return urlparse(url).path.lower().endswith(MEDIA_EXTENSIONS)


def summarize_media(media: dict) -> str:
    """
    Resume en texto las imágenes, vídeos y audios de una página a partir de su texto
    alternativo, para que el RAG pueda responder sobre ellos.

    Se descartan los elementos sin texto alternativo, las imágenes decorativas (iconos, logos)
    y los repetidos.

    Args:
        media (dict): ``result.media`` de crawl4ai.

    Returns:
        str: Una línea por elemento, o una cadena vacía si no hay ninguno útil.
    """
    lines: list[str] = []
    seen: set[str] = set()
    for kind, label in MEDIA_LABELS.items():
        for item in media.get(kind) or []:
            alt = " ".join((item.get("alt") or "").split())
            if not alt or alt.lower() in seen:
                continue
            if kind == "images" and (item.get("format") or "").lower() in DECORATIVE_IMAGE_FORMATS:
                continue
            seen.add(alt.lower())
            lines.append(f"- {label}: {alt}")
    return "\n".join(lines[:MAX_MEDIA_DESCRIPTIONS])


def extract_title(result, default: str = "") -> str:
    """
    Busca el título de una página rastreada por crawl4ai.

    Prueba, en orden, el título de los metadatos de crawl4ai, la etiqueta <title> del HTML y la
    primera línea con texto del Markdown.

    Args:
        result (CrawlResult): Resultado de crawl4ai.
        default (str): Resultado si no tiene título.

    Returns:
        str: El título, o ``default`` si no tiene.
    """
    title = (result.metadata or {}).get("title")
    if isinstance(title, str) and title.strip():
        return title.strip()
    if result.html:
        match = re.search(r"<title[^>]*>(.*?)</title>", result.html, re.IGNORECASE | re.DOTALL)
        if match and match.group(1).strip():
            return html.unescape(match.group(1)).strip()
    if result.markdown:
        for line in result.markdown.raw_markdown.splitlines():
            clean = line.strip(" #*-")
            if clean:
                return clean[:80]
    return default
