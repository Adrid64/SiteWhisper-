"""ScraperService: rastreo real con el navegador contra un servidor local."""

import asyncio

import pymupdf
import pytest

import app.services.ScraperService as scraper_module
from app.models.URLModel import Page
from app.services.ScraperService import RobotsDisallowedError, ScraperService, SiteUnreachableError
from app.utils.network import UnsafeURLError
from app.utils.url import site_key


def page(title: str, body: str, links: tuple[str, ...] = ()) -> tuple:
    """Ruta HTML para ``local_site`` con un título, texto y enlaces."""
    # Texto para no caer en el filtro antibot de crawl4ai, que descarta páginas casi
    # vacías
    paragraphs = f"<p>{body}</p>" * 10
    anchors = "".join(f'<a href="{href}">{href}</a> ' for href in links)
    html = (
        f"<html><head><title>{title}</title></head>"
        f"<body><main>{paragraphs}{anchors}</main></body></html>"
    )
    return 200, "text/html", html.encode()


def crawl(site, path: str = "/", **kwargs) -> list[Page]:
    """Rastrea el servidor local desde ``path`` con esas opciones (como mucho 50 páginas)."""
    kwargs.setdefault("max_pages", 50)
    return asyncio.run(
        ScraperService(allow_private_networks=True).scrape_url_with_depth(
            site.url + path, **kwargs
        )
    )


def paths(site, pages: list[Page]) -> set[str]:
    """Rutas de las páginas rastreadas, sin la dirección del servidor."""
    return {p.url.removeprefix(site.url) for p in pages}


@pytest.mark.integration
class TestCrawl:
    @pytest.fixture
    def shop(self, local_site):
        """
        Tienda de prueba: una imagen, enlaces a ficheros multimedia, a otra página y a una
        zona que robots.txt no permite rastrear.
        """
        status, ctype, html = page(
            "Inicio", "Bienvenido a la tienda de prueba con varios productos.",
            links=("/foto.jpg", "/video.mp4", "/privado/x", "/otra"),
        )
        html = html.replace(
            b"</main>",
            b'<img src="/foto.jpg" alt="Zapatillas rojas de running para mujer"></main>',
        )
        local_site.routes.update({
            "/robots.txt": (200, "text/plain", b"User-agent: *\nDisallow: /privado/\n"),
            "/": (status, ctype, html),
            "/otra": page("Otra", "Informacion sobre envios y devoluciones de la tienda."),
            "/privado/x": page("Privado", "Contenido que robots.txt no permite rastrear."),
            "/foto.jpg": (200, "image/jpeg", b"\xff\xd8\xff"),
            "/video.mp4": (200, "video/mp4", b"x"),
        })
        return local_site

    def test_follows_links_but_not_media_or_disallowed_pages(self, shop):
        """
        Se siguen los enlaces internos, pero no los ficheros multimedia ni las páginas que prohíbe
        robots.txt.
        """
        pages = crawl(shop, max_depth=2)

        assert paths(shop, pages) == {"/", "/otra"}
        assert "/video.mp4" not in shop.hits and "/privado/x" not in shop.hits

    def test_links_that_cannot_be_crawled_do_not_use_the_links_limit(self, shop):
        """
        Los enlaces a multimedia o prohibidos por robots.txt no gastan el límite de enlaces de la
        página.
        """
        pages = crawl(shop, max_depth=2, max_links_per_page=1)

        assert paths(shop, pages) == {"/", "/otra"}

    def test_initial_redirect_to_another_host_keeps_crawling(self, local_site):
        """Si la URL inicial redirige a otro dominio (como de example.com a www.example.com),
        se siguen los enlaces de ese dominio."""
        port = local_site.url.rsplit(":", 1)[1]
        local_site.routes.update({
            "/": (301, "text/html", b"", {"Location": f"http://localhost:{port}/inicio"}),
            "/inicio": page("Inicio", "Portada tras la redirección.", links=("/otra",)),
            "/otra": page("Otra", "Página enlazada desde la portada."),
        })

        pages = crawl(local_site, max_depth=2)

        assert [p.url for p in pages] == [local_site.url + "/", f"http://localhost:{port}/otra"]

    def test_pages_have_depth_parent_and_title(self, shop):
        """Cada página guarda su profundidad, su página padre y su título."""
        pages = {p.url.removeprefix(shop.url): p for p in crawl(shop, max_depth=2)}

        assert pages["/"].depth == 1 and pages["/"].parent_url is None
        assert pages["/otra"].depth == 2 and pages["/otra"].parent_url == shop.url + "/"
        assert pages["/otra"].title == "Otra"

    def test_describe_media_adds_image_descriptions(self, shop):
        """Con la opción multimedia, el contenido incluye la descripción de las imágenes."""
        [home] = crawl(shop, max_depth=1, describe_media=True)

        assert "Imagen: Zapatillas rojas de running para mujer" in home.content

    def test_without_describe_media_there_are_no_image_descriptions(self, shop):
        """Sin la opción multimedia, no se añade la sección de imágenes y vídeos."""
        [home] = crawl(shop, max_depth=1)

        assert "Imágenes y vídeos" not in home.content

    def test_pages_that_differ_in_query_parameters_are_crawled(self, local_site):
        """Las páginas que solo cambian en los parámetros (?page=2) se rastrean por separado,
        pero un parámetro de seguimiento no crea una página nueva."""
        local_site.routes.update(
            {
                "/": page(
                    "Inicio",
                    "Listado de productos de la tienda.",
                    links=("/lista?page=1", "/lista?page=2", "/lista?page=1&utm_source=boletin"),
                ),
                "/lista?page=1": page("Lista 1", "Primera página del listado de productos."),
                "/lista?page=2": page("Lista 2", "Segunda página del listado de productos."),
            }
        )

        pages = crawl(local_site, max_depth=2)

        assert paths(local_site, pages) == {"/", "/lista?page=1", "/lista?page=2"}
        assert not any("utm_source" in hit for hit in local_site.hits)

    def test_root_disallowed_by_robots_raises(self, local_site):
        """Si robots.txt prohíbe la URL inicial, se avisa con un error propio."""
        local_site.routes["/robots.txt"] = (200, "text/plain", b"User-agent: *\nDisallow: /\n")

        with pytest.raises(RobotsDisallowedError):
            crawl(local_site, max_depth=1)

    def test_site_that_does_not_respond_raises_unreachable(self, local_site):
        """
        Si el sitio no responde, se avisa de que no se pudo acceder, no de que robots.txt lo
        prohíba.
        """
        local_site.routes["/robots.txt"] = (503, "text/plain", b"")

        with pytest.raises(SiteUnreachableError):
            crawl(local_site, max_depth=1)


@pytest.mark.integration
class TestRobotsAfterRedirects:
    """
    robots.txt se comprueba también con la URL final de una redirección. Caso real:
    elcomercio.es/eltiempo está permitida, pero redirige a /eltiempo/, que no lo está.
    """

    @pytest.fixture
    def site(self, local_site):
        """Sitio donde /tiempo redirige a /tiempo/, que robots.txt no permite rastrear."""
        local_site.routes.update({
            "/robots.txt": (200, "text/plain", b"User-agent: *\nDisallow: /tiempo/\n"),
            "/tiempo": (301, "text/html", b"", {"Location": local_site.url + "/tiempo/"}),
            "/tiempo/": page("Tiempo", "Previsión del tiempo que robots.txt no permite rastrear."),
        })
        return local_site

    def test_linked_page_that_redirects_to_a_disallowed_page_is_not_saved(self, site):
        """Un enlace permitido que redirige a una página prohibida no se guarda."""
        site.routes["/"] = page(
            "Inicio", "Portada con un enlace a la sección del tiempo.", ("/tiempo",)
        )

        pages = crawl(site, max_depth=2)

        assert paths(site, pages) == {"/"}

    def test_initial_url_that_redirects_to_a_disallowed_page_raises(self, site):
        """
        Si la URL inicial redirige a una página prohibida, se avisa como si estuviera prohibida.
        """
        with pytest.raises(RobotsDisallowedError):
            crawl(site, "/tiempo", max_depth=1)

    def test_pdf_that_redirects_to_a_disallowed_path_is_not_downloaded(self, site):
        """Si un PDF redirige a una ruta prohibida, no se sigue la redirección."""
        site.routes.update(
            {
                "/": page("Inicio", "Portada con un enlace a un PDF.", ("/catalogo.pdf",)),
                "/catalogo.pdf": (
                    302,
                    "application/pdf",
                    b"",
                    {"Location": site.url + "/tiempo/catalogo.pdf"},
                ),
            }
        )

        pages = crawl(site, max_depth=2)

        assert paths(site, pages) == {"/"}
        assert "/tiempo/catalogo.pdf" not in site.hits


@pytest.mark.integration
class TestCrawlLimits:
    """
    Límites que el usuario configura al procesar una URL.

    Sitio en árbol: la raíz enlaza a 3 secciones y cada sección a 2 subpáginas
    (profundidad 1: 1 página, profundidad 2: 3, profundidad 3: 6).
    """

    SECTIONS = ("/s1", "/s2", "/s3")

    @pytest.fixture
    def tree(self, local_site):
        """
        Sitio en forma de árbol: el inicio enlaza a varias secciones y cada una, a dos
        subpáginas.
        """
        local_site.routes["/robots.txt"] = (404, "text/plain", b"")
        local_site.routes["/"] = page(
            "Inicio", "Portada del sitio de prueba en forma de arbol.", self.SECTIONS
        )
        for section in self.SECTIONS:
            children = (f"{section}/a", f"{section}/b")
            local_site.routes[section] = page(
                section, f"Seccion {section} con sus subpaginas.", children
            )
            for child in children:
                local_site.routes[child] = page(child, f"Subpagina {child} con texto propio.")
        return local_site

    @staticmethod
    def depths(pages: list[dict]) -> list[int]:
        """Profundidades de las páginas rastreadas, ordenadas."""
        return sorted(p.depth for p in pages)

    def test_depth_one_is_only_the_initial_url(self, tree):
        """Con profundidad 1 solo se guarda la URL inicial."""
        pages = crawl(tree, max_depth=1)

        assert paths(tree, pages) == {"/"}

    def test_depth_two_adds_the_linked_pages(self, tree):
        """Con profundidad 2 se añaden las páginas enlazadas, pero no las suyas."""
        pages = crawl(tree, max_depth=2)

        assert paths(tree, pages) == {"/", *self.SECTIONS}

    def test_depth_three_reaches_the_whole_tree(self, tree):
        """Con profundidad 3 se recorre el árbol completo."""
        pages = crawl(tree, max_depth=3)

        assert self.depths(pages) == [1, 2, 2, 2, 3, 3, 3, 3, 3, 3]

    def test_max_pages_stops_the_crawl_in_breadth_order(self, tree):
        """El máximo de páginas corta el rastreo, completando antes cada nivel."""
        pages = crawl(tree, max_depth=3, max_pages=4)

        # Recorrido en anchura: primero se completa la profundidad 2 y luego se baja
        assert self.depths(pages) == [1, 2, 2, 2]

    def test_links_per_page_limit_applies_to_every_page(self, tree):
        """
        El límite de enlaces se aplica a cada página: todas las secciones visitadas aportan sus
        subpáginas.
        """
        pages = crawl(tree, max_depth=3, max_links_per_page=2)

        assert paths(tree, pages) == {"/", "/s1", "/s2", "/s1/a", "/s1/b", "/s2/a", "/s2/b"}

    def test_zero_links_per_page_means_no_limit(self, tree):
        """Un límite de 0 enlaces por página significa sin límite."""
        pages = crawl(tree, max_depth=2, max_links_per_page=0)

        assert paths(tree, pages) == {"/", *self.SECTIONS}

    def test_failed_pages_do_not_use_the_page_limit(self, tree):
        """
        Una página que no se puede descargar no cuenta para el máximo: se rastrea otra en su lugar.
        """
        del tree.routes["/s1"]

        pages = crawl(tree, max_depth=3, max_pages=4)

        assert self.depths(pages) == [1, 2, 2, 3]
        assert "/s1" not in paths(tree, pages)


@pytest.mark.integration
class TestCrawlPdf:
    PDF_TEXT = "Catalogo de productos 2026 con precios y referencias"

    @pytest.fixture
    def pdf_bytes(self) -> bytes:
        """Un PDF de una página con PDF_TEXT."""
        document = pymupdf.open()
        document.new_page().insert_text((72, 72), self.PDF_TEXT)
        return document.tobytes()

    def test_linked_pdf_is_processed(self, local_site, pdf_bytes):
        """
        Un PDF enlazado se procesa: se extrae su texto con su título, profundidad y página padre.
        """
        local_site.routes.update({
            "/robots.txt": (404, "text/plain", b""),
            "/": page("Inicio", "Portada con un enlace al catalogo en PDF.", ("/catalogo.pdf",)),
            "/catalogo.pdf": (200, "application/pdf", pdf_bytes),
        })

        pages = {p.url.removeprefix(local_site.url): p for p in crawl(local_site, max_depth=2)}

        pdf = pages["/catalogo.pdf"]
        assert self.PDF_TEXT in " ".join(pdf.content.split())
        assert pdf.title == "catalogo.pdf"
        assert pdf.depth == 2 and pdf.parent_url == local_site.url + "/"

    def test_pdf_as_initial_url(self, local_site, pdf_bytes):
        """Un PDF como URL inicial también se procesa."""
        local_site.routes.update({
            "/robots.txt": (404, "text/plain", b""),
            "/catalogo.pdf": (200, "application/pdf", pdf_bytes),
        })

        [pdf] = crawl(local_site, "/catalogo.pdf", max_depth=2)

        assert self.PDF_TEXT in " ".join(pdf.content.split())

    def test_pdf_is_converted_outside_the_event_loop(self, local_site, pdf_bytes, monkeypatch):
        """
        La extracción del texto del PDF, costosa, se hace en otro hilo sin bloquear el event loop.
        """
        on_event_loop = []
        original = scraper_module._pdf_to_markdown

        def record(data):
            """Anota si la conversión se ejecuta en el bucle de eventos y la hace."""
            try:
                asyncio.get_running_loop()
                on_event_loop.append(True)
            except RuntimeError:
                on_event_loop.append(False)
            return original(data)

        monkeypatch.setattr(scraper_module, "_pdf_to_markdown", record)
        local_site.routes.update({
            "/robots.txt": (404, "text/plain", b""),
            "/catalogo.pdf": (200, "application/pdf", pdf_bytes),
        })

        [pdf] = crawl(local_site, "/catalogo.pdf", max_depth=1)

        assert self.PDF_TEXT in " ".join(pdf.content.split())
        assert on_event_loop == [False]

    def test_pdf_disallowed_by_robots_is_skipped(self, local_site, pdf_bytes):
        """Un PDF que prohíbe robots.txt ni siquiera se descarga."""
        local_site.routes.update(
            {
                "/robots.txt": (200, "text/plain", b"User-agent: *\nDisallow: /docs/\n"),
                "/": page(
                    "Inicio", "Portada con un enlace a un PDF privado.", ("/docs/catalogo.pdf",)
                ),
                "/docs/catalogo.pdf": (200, "application/pdf", pdf_bytes),
            }
        )

        pages = crawl(local_site, max_depth=2)

        assert paths(local_site, pages) == {"/"}
        assert "/docs/catalogo.pdf" not in local_site.hits

    def test_pdf_larger_than_the_limit_is_skipped(self, local_site, pdf_bytes, monkeypatch):
        """
        Un PDF enlazado que pasa del tamaño máximo no se guarda, aunque no declare su tamaño.
        """
        monkeypatch.setattr(scraper_module, "MAX_PDF_BYTES", len(pdf_bytes) - 1)
        local_site.routes.update({
            "/robots.txt": (404, "text/plain", b""),
            "/": page("Inicio", "Portada con un enlace al catalogo en PDF.", ("/catalogo.pdf",)),
            "/catalogo.pdf": (200, "application/pdf", pdf_bytes),
        })

        pages = crawl(local_site, max_depth=2)

        assert paths(local_site, pages) == {"/"}


def test_pdfs_are_downloaded_with_the_same_limits_as_pages(monkeypatch):
    """
    Los PDF de un nivel se descargan como mucho de CONCURRENCY en CONCURRENCY y con una pausa antes
    de cada uno.
    """
    active, peak, pauses = 0, 0, []

    async def fake_fetch_pdf(self, url, crawl):
        """Descarga falsa que anota cuántas hay a la vez."""
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.02)
        active -= 1
        return scraper_module._Fetched("texto", "doc.pdf", url, [])

    def fake_uniform(low, high):
        """Anota cada pausa pedida sin esperar."""
        pauses.append((low, high))
        return 0

    monkeypatch.setattr(ScraperService, "_fetch_pdf", fake_fetch_pdf)
    monkeypatch.setattr(scraper_module.random, "uniform", fake_uniform)
    state = scraper_module._Crawl(
        root="https://a.com/",
        max_depth=1,
        max_pages=50,
        max_links_per_page=0,
        describe_media=False,
    )
    urls = [f"https://a.com/doc{i}.pdf" for i in range(12)]

    fetched = asyncio.run(ScraperService()._fetch(None, urls, state))

    assert len(fetched) == 12
    assert peak == scraper_module.CONCURRENCY
    assert pauses == [scraper_module.REQUEST_DELAY_S] * 12


def test_www_is_the_same_site():
    """example.com y www.example.com se consideran el mismo sitio; otro subdominio no."""
    site = site_key

    assert site("https://www.a.com/x") == site("https://a.com/y")
    assert site("https://blog.a.com/") != site("https://a.com/")


@pytest.mark.integration
class TestSsrfProtection:
    def test_private_initial_url_is_rejected_without_any_request(self, local_site):
        """Una URL inicial de una red privada se rechaza antes de hacer ninguna petición."""
        local_site.routes["/"] = page("Interno", "Panel de administración de un servicio interno.")

        with pytest.raises(UnsafeURLError):
            asyncio.run(ScraperService().scrape_url_with_depth(local_site.url + "/", max_depth=2))

        assert local_site.hits == []

    @pytest.fixture
    def site_with_internal_links(self, local_site, monkeypatch):
        """
        Web "pública" que enlaza y redirige a una dirección interna.

        Como todo el servidor de pruebas es local, solo las rutas ``/interno...`` se tratan
        como red privada.
        """
        async def fake_ensure_public_url(url):
            """Trata como privadas solo las rutas /interno."""
            if "/interno" in url:
                raise UnsafeURLError(url)

        monkeypatch.setattr(scraper_module, "ensure_public_url", fake_ensure_public_url)
        with pymupdf.open() as document:
            document.new_page().insert_text((72, 72), "Documento interno")
            pdf = document.tobytes()
        local_site.routes.update(
            {
                "/": page(
                    "Inicio",
                    "Portada pública de la tienda.",
                    links=("/interno", "/salto", "/doc.pdf"),
                ),
                "/interno": page("Secreto", "SECRETO del servicio interno."),
                "/salto": (302, "text/html", b"", {"Location": "/interno"}),
                "/doc.pdf": (302, "text/html", b"", {"Location": "/interno.pdf"}),
                "/interno.pdf": (200, "application/pdf", pdf),
            }
        )
        return local_site

    def test_internal_content_is_never_stored(self, site_with_internal_links):
        """
        Ni los enlaces ni las redirecciones a una dirección interna acaban en el contenido
        guardado.
        """
        pages = asyncio.run(
            ScraperService().scrape_url_with_depth(site_with_internal_links.url + "/", max_depth=2)
        )

        assert paths(site_with_internal_links, pages) == {"/"}
        assert not any("SECRETO" in p.content for p in pages)

    def test_internal_addresses_are_not_requested(self, site_with_internal_links):
        """Ni un enlace directo ni la redirección de un PDF llegan a pedir la dirección interna."""
        asyncio.run(
            ScraperService().scrape_url_with_depth(site_with_internal_links.url + "/", max_depth=2)
        )

        # La única visita a /interno es la del navegador al seguir la redirección de /salto,
        # y su contenido se descarta (ver el test anterior)
        assert site_with_internal_links.hits.count("/interno") == 1
        assert "/interno.pdf" not in site_with_internal_links.hits
