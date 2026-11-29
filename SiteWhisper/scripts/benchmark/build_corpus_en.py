"""Rastrea una vez las fuentes en inglés del benchmark y guarda su contenido en corpus_en/.

Son las versiones en inglés de dos fuentes del corpus en español, para comparar la
recuperación sobre el mismo tema en los dos idiomas.

"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import build_corpus
from app.services.ScraperService import ScraperService

build_corpus.CORPUS_DIR = Path(__file__).resolve().parent / "corpus_en"

WEBSITES = {
    "solar_system": ["https://en.wikipedia.org/wiki/Solar_System"],
    "european_union": ["https://en.wikipedia.org/wiki/European_Union"],
}


async def main() -> None:
    """Descarga las webs en inglés con el rastreador de la aplicación y las guarda."""
    scraper = ScraperService()
    for name, urls in WEBSITES.items():
        pages = []
        for url in urls:
            pages += await scraper.scrape_url_with_depth(url, max_depth=1, max_pages=1)
        build_corpus.save(name, {"urls": urls}, pages)


if __name__ == "__main__":
    asyncio.run(main())
