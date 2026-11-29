"""Rastrea webs con crawl4ai y descarga en Markdown sus páginas y los PDF que enlazan."""

import asyncio
import logging
import os
import random
from dataclasses import dataclass, field
from urllib.parse import urljoin

import aiohttp
import pymupdf
import pymupdf4llm
from crawl4ai import (
    AsyncWebCrawler,
    BrowserConfig,
    CrawlerRunConfig,
    DefaultMarkdownGenerator,
    LXMLWebScrapingStrategy,
)
from crawl4ai.async_dispatcher import RateLimiter, SemaphoreDispatcher
from starlette.concurrency import run_in_threadpool

from app.models.URLModel import CrawlOptions, Page
from app.utils.network import PublicResolver, UnsafeURLError, ensure_public_url
from app.utils.robots import RobotsRules, load_robots, robots_origin
from app.utils.url import normalize_url, site_key
from app.utils.web_content import extract_title, is_media_url, summarize_media

logger = logging.getLogger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)

EXCLUDED_TAGS = ["nav", "header", "footer", "aside", "form", "script", "style", "noscript"]

PAGE_TIMEOUT_MS = 30_000

MAX_PDF_REDIRECTS = 5

MAX_PDF_BYTES = 20 * 1024 * 1024

CONCURRENCY = 5

REQUEST_DELAY_S = (0.1, 0.3)


def _pdf_to_markdown(pdf_bytes: bytes) -> str:
    """
    Extrae el texto de un PDF en Markdown. Es costoso: se llama fuera del event loop.

    Args:
        pdf_bytes (bytes): Contenido del PDF.

    Returns:
        str: Texto en Markdown.
    """
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as document:
        return pymupdf4llm.to_markdown(document)


async def _read_pdf(response: aiohttp.ClientResponse) -> bytes | None:
    """
    Lee el PDF de la respuesta contando lo que va leyendo, porque Content-Length puede faltar o
    no ser cierto.

    Args:
        response (aiohttp.ClientResponse): Respuesta de la descarga.

    Returns:
        bytes | None: Contenido del PDF, o None si pasa de MAX_PDF_BYTES.
    """
    if (response.content_length or 0) > MAX_PDF_BYTES:
        return None
    data = bytearray()
    async for block in response.content.iter_chunked(64 * 1024):
        data += block
        if len(data) > MAX_PDF_BYTES:
            return None
    return bytes(data)


def _is_pdf(url: str) -> bool:
    """
    Indica si la URL parece un PDF, por su extensión o porque contiene «/pdf/».

    Args:
        url (str): URL de la página.

    Returns:
        bool: True si lo parece.
    """
    lowered = url.lower()
    return lowered.split("?")[0].endswith(".pdf") or "/pdf/" in lowered


# Datos internos del rastreo
@dataclass
class _Fetched:
    """Lo que se obtiene al descargar una página."""
    markdown: str
    title: str
    final_url: str
    links: list[str]


@dataclass
class _Crawl:
    """Estado de un rastreo en curso."""
    root: str
    max_depth: int
    max_pages: int
    max_links_per_page: int
    describe_media: bool
    robots: dict[str, RobotsRules] = field(default_factory=dict)
    sites: set[str] = field(default_factory=set)
    seen: set[str] = field(default_factory=set)
    pages: list[Page] = field(default_factory=list)
    blocked: set[str] = field(default_factory=set)

    @property
    def is_full(self) -> bool:
        """
        Indica si ya se ha llegado al máximo de páginas.

        Returns:
            bool: True si no caben más páginas.
        """
        return len(self.pages) >= self.max_pages


class RobotsDisallowedError(Exception):
    """El robots.txt del sitio no permite rastrear la URL inicial o la página a la que redirige."""


class SiteUnreachableError(Exception):
    """El sitio no responde: el dominio no existe, da un error del servidor o tarda demasiado."""


class ScraperService:
    """
    Rastrea webs con crawl4ai y devuelve su contenido en Markdown, página a página, para
    dividirlo en fragmentos y calcular sus embeddings.
    """

    def __init__(self, allow_private_networks: bool = False):
        """
        Configura el navegador headless de crawl4ai y la conversión de HTML a Markdown.

        Args:
            allow_private_networks (bool): Permite rastrear redes privadas o locales. Es solo
                para las pruebas con un servidor local: en la aplicación permitiría ataques
                SSRF contra los servicios internos.
        """
        self.allow_private_networks = allow_private_networks
        self.browser_config = BrowserConfig(
            headless=True,
            user_agent=USER_AGENT,
        )
        self.crawler_config = CrawlerRunConfig(
            scraping_strategy=LXMLWebScrapingStrategy(),
            excluded_tags=EXCLUDED_TAGS,
            markdown_generator=DefaultMarkdownGenerator(
                options={"ignore_links": True, "ignore_images": True},
            ),
            exclude_social_media_links=True,
            preserve_https_for_internal_links=True,
            page_timeout=PAGE_TIMEOUT_MS,
        )

    def _extract_links_from_result(self, result, base_url: str) -> list[str]:
        """
        Extrae los enlaces absolutos (internos y externos) de una página rastreada.

        Args:
            result (CrawlResult): Resultado de crawl4ai.
            base_url (str): URL de la página, para resolver los enlaces relativos.

        Returns:
            list[str]: Enlaces absolutos.
        """
        links: list[str] = []
        raw_links = []
        if hasattr(result, "links") and isinstance(result.links, dict):
            raw_links = result.links.get("internal", []) + result.links.get("external", [])

        for link_info in raw_links:
            href = link_info.get("href", "").strip() if isinstance(link_info, dict) else ""
            if not href or href.startswith(("#", "mailto:", "javascript:")):
                continue
            links.append(urljoin(base_url, href))

        return links

    async def _is_public(self, url: str) -> bool:
        """
        Indica si la URL se puede descargar sin riesgo de SSRF.

        Args:
            url (str): URL que se comprueba.

        Returns:
            bool: True si se puede descargar.
        """
        if self.allow_private_networks:
            return True
        try:
            await ensure_public_url(url)
            return True
        except UnsafeURLError:
            logger.warning("Se descarta %s: apunta a una red privada o local", url)
            return False

    async def _robots_allow(self, crawl: _Crawl, url: str) -> bool:
        """
        Indica si robots.txt permite rastrear la URL. El robots.txt de cada origen se
        descarga la primera vez que hace falta.

        Args:
            crawl (_Crawl): Estado del rastreo.
            url (str): URL que se comprueba.

        Returns:
            bool: True si lo permite.
        """
        origin = robots_origin(url)
        if origin not in crawl.robots:
            crawl.robots[origin] = await run_in_threadpool(
                load_robots, url, USER_AGENT, allow_private_networks=self.allow_private_networks
            )

        if crawl.robots[origin].can_fetch("*", url):
            return True
        logger.info("robots.txt no permite rastrear %s", url)
        return False

    async def _scrape_pdf(self, url: str, crawl: _Crawl) -> str:
        """
        Descarga un PDF y lo convierte a Markdown.

        Args:
            url (str): URL del PDF.
            crawl (_Crawl): Estado del rastreo, para comprobar robots.txt en las redirecciones.

        Returns:
            str: Texto en Markdown, o una cadena vacía si no se puede descargar o es demasiado
                grande.
        """
        headers = {"User-Agent": USER_AGENT, "Accept": "application/pdf,*/*;q=0.8"}

        connector = (
            None
            if self.allow_private_networks
            else aiohttp.TCPConnector(resolver=PublicResolver())
        )
        async with aiohttp.ClientSession(headers=headers, connector=connector) as session:
            for _ in range(MAX_PDF_REDIRECTS + 1):
                async with session.get(url, allow_redirects=False) as resp:
                    location = resp.headers.get("Location")
                    if resp.status in (301, 302, 303, 307, 308) and location:
                        url = urljoin(url, location)
                        if not await self._is_public(url) or not await self._robots_allow(
                            crawl, url
                        ):
                            return ""
                        continue
                    if resp.status != 200:
                        return ""
                    pdf_bytes = await _read_pdf(resp)
                    break
            else:
                return ""

        if pdf_bytes is None:
            logger.info("Se descarta %s: el PDF pasa de %s bytes", url, MAX_PDF_BYTES)
            return ""
        return await run_in_threadpool(_pdf_to_markdown, pdf_bytes)

    async def _fetch_pdf(self, url: str, crawl: _Crawl) -> _Fetched:
        """
        Descarga y convierte un PDF sin propagar los errores.

        Args:
            url (str): URL del PDF.
            crawl (_Crawl): Estado del rastreo.

        Returns:
            _Fetched: El resultado, sin texto si ha fallado.
        """
        try:
            markdown = await self._scrape_pdf(url, crawl)
        except Exception:
            logger.exception("Error procesando el PDF %s", url)
            markdown = ""
        return _Fetched(markdown, os.path.basename(url.split("?")[0]), url, [])

    async def _fetch(
        self, crawler: AsyncWebCrawler, urls: list[str], crawl: _Crawl
    ) -> dict[str, _Fetched]:
        """
        Descarga varias páginas a la vez: las webs con el navegador y los PDF aparte, porque el
        navegador no extrae su texto.

        Args:
            crawler (AsyncWebCrawler): Navegador de crawl4ai.
            urls (list[str]): URLs que se descargan.
            crawl (_Crawl): Estado del rastreo.

        Returns:
            dict[str, _Fetched]: Resultado de cada URL que se pudo descargar.
        """
        pdf_urls = [u for u in urls if _is_pdf(u)]
        html_urls = [u for u in urls if not _is_pdf(u)]
        semaphore = asyncio.Semaphore(CONCURRENCY)

        async def fetch_pdf(pdf_url: str) -> _Fetched:
            """
            Descarga un PDF sin pasar del límite de descargas a la vez y tras una pausa.

            Args:
                pdf_url (str): URL del PDF.

            Returns:
                _Fetched: El resultado de la descarga.
            """
            async with semaphore:
                await asyncio.sleep(random.uniform(*REQUEST_DELAY_S))
                return await self._fetch_pdf(pdf_url, crawl)

        fetched = dict(zip(pdf_urls, await asyncio.gather(*(fetch_pdf(u) for u in pdf_urls))))
        if not html_urls:
            return fetched

        dispatcher = SemaphoreDispatcher(
            semaphore_count=CONCURRENCY,
            # Espera un poco entre peticiones al mismo sitio y reintenta si responde 429 o 503
            rate_limiter=RateLimiter(base_delay=REQUEST_DELAY_S, max_retries=2),
        )
        for result in await crawler.arun_many(
            urls=html_urls, config=self.crawler_config, dispatcher=dispatcher
        ):
            if not result.success:
                logger.info(
                    "No se pudo rastrear %s (estado %s): %s",
                    result.url,
                    result.status_code,
                    result.error_message,
                )
                continue
            # El navegador sigue las redirecciones solo: si acabó en una red privada o en una
            # página que robots.txt no permite, su contenido no se guarda
            final_url = result.redirected_url or result.url
            if final_url != result.url:
                if not await self._is_public(final_url):
                    continue
                if not await self._robots_allow(crawl, final_url):
                    crawl.blocked.add(result.url)
                    continue

            markdown = result.markdown.raw_markdown if result.markdown else ""
            if crawl.describe_media and markdown:
                media_text = summarize_media(result.media or {})
                if media_text:
                    markdown += "\n\nImágenes y vídeos de la página:\n" + media_text
            links = self._extract_links_from_result(result, final_url)
            fetched[result.url] = _Fetched(
                markdown, extract_title(result, result.url), final_url, links
            )
        return fetched

    async def _select_links(self, links: list[str], crawl: _Crawl) -> list[str]:
        """
        Elige los enlaces de una página que se van a seguir, en el orden en que aparecen, y los
        marca como vistos en el rastreo.

        Solo cuentan para el límite los que se pueden rastrear: del mismo sitio, no vistos
        antes, que no sean multimedia, permitidos por robots.txt y públicos.

        Args:
            links (list[str]): Enlaces de la página.
            crawl (_Crawl): Estado del rastreo.

        Returns:
            list[str]: URLs normalizadas que se van a seguir.
        """
        selected: list[str] = []
        for link in links:
            url = normalize_url(link)
            if url in crawl.seen or site_key(url) not in crawl.sites or is_media_url(url):
                continue
            crawl.seen.add(url)
            if not await self._robots_allow(crawl, url):
                continue
            if not await self._is_public(url):
                continue
            selected.append(url)
            if crawl.max_links_per_page and len(selected) >= crawl.max_links_per_page:
                break
        return selected

    async def _crawl_level(
        self,
        crawler: AsyncWebCrawler,
        crawl: _Crawl,
        level: list[tuple[str, str | None]],
        depth: int,
    ) -> list[tuple[str, str | None]]:
        """
        Rastrea las páginas de un nivel. Las páginas guardadas se añaden al rastreo.

        Solo se descargan las páginas que aún caben en el máximo. Si alguna falla o sale vacía,
        se descarga el siguiente grupo del mismo nivel.

        Args:
            crawler (AsyncWebCrawler): Navegador de crawl4ai.
            crawl (_Crawl): Estado del rastreo.
            level (list[tuple[str, str | None]]): URLs del nivel, cada una con su página padre.
            depth (int): Profundidad del nivel (1 = URL inicial).

        Returns:
            list[tuple[str, str | None]]: URLs del siguiente nivel, cada una con su página
                padre.
        """
        next_level: list[tuple[str, str | None]] = []
        pending = level
        while pending and not crawl.is_full:
            room = crawl.max_pages - len(crawl.pages)
            batch, pending = pending[:room], pending[room:]
            fetched = await self._fetch(crawler, [url for url, _ in batch], crawl)

            for page_url, parent_url in batch:
                result = fetched.get(page_url)
                if result is None:
                    continue
                if page_url == crawl.root:
                    # Si la URL inicial redirige, ese dominio
                    # también es la web
                    crawl.sites.add(site_key(result.final_url))
                if result.markdown:
                    crawl.pages.append(
                        Page(page_url, result.title, result.markdown, depth, parent_url)
                    )
                if depth < crawl.max_depth:
                    links = await self._select_links(result.links, crawl)
                    next_level.extend((link, page_url) for link in links)
        return next_level

    async def scrape_url_with_depth(
        self,
        url: str,
        max_depth: int = 1,
        max_pages: int = CrawlOptions.max_pages,
        describe_media: bool = False,
        max_links_per_page: int = 0,
    ) -> list[Page]:
        """
        Rastrea una web en anchura a partir de una URL, sin salir de su dominio.

        Recorre la web nivel a nivel y descarga en paralelo las páginas de cada nivel.

        Args:
            url (str): URL inicial.
            max_depth (int): Profundidad máxima (1 = solo la URL inicial).
            max_pages (int): Número máximo de páginas con contenido que se guardan.
            describe_media (bool): Si se añade al contenido la descripción de las imágenes y vídeos
                de cada página.
            max_links_per_page (int): Máximo de enlaces que se siguen desde cada página (0 = sin
                límite).

        Returns:
            list[Page]: Las páginas con texto, en el orden en que se rastrearon.

        Raises:
            UnsafeURLError: Si la URL inicial apunta a una red privada o local.
            RobotsDisallowedError: Si el robots.txt del sitio no permite rastrear la URL inicial
                o la página a la que redirige.
            SiteUnreachableError: Si el sitio no responde al pedir su robots.txt.
        """
        root = normalize_url(url)
        if not await self._is_public(root):
            raise UnsafeURLError(root)

        crawl = _Crawl(
            root=root,
            max_depth=max(1, int(max_depth)),
            max_pages=max(1, int(max_pages)),
            max_links_per_page=max_links_per_page,
            describe_media=describe_media,
            sites={site_key(root)},
            seen={root},
        )
        if not await self._robots_allow(crawl, root):
            if not crawl.robots[robots_origin(root)].reachable:
                raise SiteUnreachableError(root)
            raise RobotsDisallowedError(root)

        level: list[tuple[str, str | None]] = [(root, None)]
        async with AsyncWebCrawler(config=self.browser_config) as crawler:
            for depth in range(1, crawl.max_depth + 1):
                level = await self._crawl_level(crawler, crawl, level, depth)
                if crawl.is_full or not level:
                    break
        if not crawl.pages and root in crawl.blocked:
            raise RobotsDisallowedError(root)
        return crawl.pages
