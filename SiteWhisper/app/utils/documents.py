"""Extracción del texto de los documentos que suben los usuarios."""

from pathlib import Path

import pymupdf
import pymupdf4llm
from fastapi import UploadFile

from app.models.URLModel import Page

# Extensiones admitidas y tipo MIME con el que se sirve cada una
DOCUMENT_MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/plain; charset=utf-8",
}

MAX_DOCUMENT_NAME = 120


def document_name(upload: UploadFile) -> str:
    """
    Obtiene el nombre del fichero subido, sin la ruta que añaden algunos navegadores.

    Args:
        upload (UploadFile): Fichero subido.

    Returns:
        str: Nombre del fichero.
    """
    return Path(upload.filename or "").name[:MAX_DOCUMENT_NAME]


def _read_text(path: Path) -> str:
    """
    Lee un fichero TXT o Markdown en UTF-8 o, si no lo es, en Windows-1252.

    Args:
        path (Path): Fichero en disco.

    Returns:
        str: Contenido del fichero.
    """
    data = path.read_bytes()
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def extract_pages(path: Path, url: str, name: str) -> list[Page]:
    """
    Extrae el texto de un documento en páginas, como las que devuelve el rastreo de una web.

    Cada página de un PDF es una página distinta, con su URL apuntando a esa página
    para que las citas lleven a la página exacta. Un fichero de texto es una
    sola página.

    Args:
        path (Path): Fichero en disco.
        url (str): URL con la que se sirve el documento.
        name (str): Nombre original, que se usa como título.

    Returns:
        list[Page]: Páginas con texto.
    """
    if path.suffix.lower() != ".pdf":
        return [Page(url, name, _read_text(path).strip())]

    with pymupdf.open(path) as document:
        chunks = pymupdf4llm.to_markdown(document, page_chunks=True)

    pages = []
    for chunk in chunks:
        content = chunk["text"].strip()
        if content:
            number = chunk["metadata"]["page_number"]
            pages.append(Page(f"{url}#page={number}", f"{name}, p. {number}", content))
    return pages
