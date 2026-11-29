"""Rastrea una vez las fuentes del benchmark y guarda su contenido en corpus/.

Como las webs cambian, su contenido se guarda una vez y todas las configuraciones se
evalúan sobre el mismo texto. Así el benchmark se puede repetir.

Uso (dentro del contenedor):
    python scripts/benchmark/build_corpus.py
"""

import asyncio
import json
import sys
import tempfile
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.models.URLModel import Page  # noqa: E402
from app.services.ScraperService import ScraperService  # noqa: E402
from app.utils.documents import extract_pages  # noqa: E402

CORPUS_DIR = Path(__file__).resolve().parent / "corpus"

# Cada URL se rastrea con el scraper de la aplicación sin seguir enlaces, para controlar
# qué páginas entran. Una fuente puede tener varias páginas
TUTORIAL = "https://docs.python.org/es/3/tutorial/"
WEBSITES = {
    "sistema_solar": ["https://es.wikipedia.org/wiki/Sistema_solar"],
    "iphone": ["https://es.wikipedia.org/wiki/IPhone"],
    "union_europea": ["https://es.wikipedia.org/wiki/Unión_Europea"],
    "python_tutorial": [
        TUTORIAL + chapter
        for chapter in (
            "appetite.html", "interpreter.html", "introduction.html", "controlflow.html",
            "datastructures.html", "modules.html", "inputoutput.html", "errors.html",
            "classes.html", "stdlib.html", "stdlib2.html", "venv.html",
        )
    ],
}

# Los documentos se descargan y se extraen página a página, como si se hubieran subido
DOCUMENTS = {
    "ley_proteccion_datos": {
        "url": "https://www.boe.es/buscar/pdf/2018/BOE-A-2018-16673-consolidado.pdf",
        "name": "Ley Orgánica 3-2018 de Protección de Datos.pdf",
    },
}


def save(name: str, source: dict, pages: list[Page]) -> None:
    """Guarda las páginas de una fuente en corpus/<nombre>.json e indica su tamaño."""
    CORPUS_DIR.mkdir(exist_ok=True)
    corpus = {
        "source": source,
        "pages": [{"url": p.url, "title": p.title, "content": p.content} for p in pages],
    }
    (CORPUS_DIR / f"{name}.json").write_text(
        json.dumps(corpus, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    words = sum(len(p.content.split()) for p in pages)
    print(f"{name}: {len(pages)} páginas, {words} palabras")


async def main() -> None:
    """Descarga las webs con el rastreador de la aplicación y los documentos, y los guarda."""
    scraper = ScraperService()
    for name, urls in WEBSITES.items():
        pages = []
        for url in urls:
            pages += await scraper.scrape_url_with_depth(url, max_depth=1, max_pages=1)
        save(name, {"urls": urls}, pages)

    for name, source in DOCUMENTS.items():
        response = httpx.get(source["url"], follow_redirects=True, timeout=60)
        response.raise_for_status()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "documento.pdf"
            path.write_bytes(response.content)
            pages = extract_pages(path, f"/documents/{name}.pdf", source["name"])
        save(name, source, pages)


if __name__ == "__main__":
    asyncio.run(main())
