"""IngestService con un scraper falso y el resto de dependencias reales en memoria."""

import asyncio
import time
from dataclasses import replace

import pytest

from app.models.URLModel import CrawlOptions, Page
from app.services.IngestService import IngestError, IngestService
from app.services.ScraperService import RobotsDisallowedError, SiteUnreachableError
from app.utils.network import UnsafeURLError
from tests.helpers import FakeEmbeddings, FakeScraper, found_texts, site_pages

URL = "https://a.com/"
USER = "u@x.com"
PAGES = site_pages(URL, ["Portada de la web", "Subpágina"])


class FailingEmbeddings:
    def embed_documents(self, texts):
        """Falla como si el modelo de embeddings no pudiera calcular los vectores."""
        raise RuntimeError("fallo del modelo")


class SlowEmbeddings(FakeEmbeddings):
    """Calcula los vectores despacio y sin ceder el control, como el modelo real en la CPU."""

    def embed_documents(self, texts):
        """Calcula los vectores tras medio segundo, como un modelo real que ocupa la CPU."""
        time.sleep(0.5)
        return super().embed_documents(texts)


def make_service(scraper, chat_service, embeddings, url_repo):
    """IngestService con el rastreador y los embeddings indicados."""
    return IngestService(
        scraper,
        chat_service.chunk_repository,
        chat_service,
        embeddings,
        url_repo,
        chat_service.document_files,
    )


def ingest(service, owner=USER, is_anonymous=False, **kwargs):
    """Analiza la URL de prueba con esas opciones de rastreo."""
    return asyncio.run(service.ingest_url(URL, owner, is_anonymous, CrawlOptions(**kwargs)))


def test_returns_the_normalized_url(chat_service, embeddings, url_repo):
    """La ingesta devuelve la URL normalizada, que es la del chat al que se redirige."""
    service = make_service(FakeScraper(PAGES), chat_service, embeddings, url_repo)

    assert ingest(service) == URL


def test_stores_the_fragments_of_every_page(chat_service, embeddings, url_repo):
    """La ingesta guarda en ChromaDB los fragmentos de todas las páginas rastreadas."""
    service = make_service(FakeScraper(PAGES), chat_service, embeddings, url_repo)

    ingest(service)

    url_id = chat_service.get_url_id(USER, URL)
    assert found_texts(chat_service.chunk_repository, USER, url_id) == [
        "Portada de la web",
        "Subpágina",
    ]


def test_fragments_keep_the_title_of_their_page(chat_service, embeddings, url_repo):
    """Cada fragmento guarda la página y el título de los que procede, para poder citarlos."""
    service = make_service(FakeScraper(PAGES), chat_service, embeddings, url_repo)

    ingest(service)

    url_id = chat_service.get_url_id(USER, URL)
    chunks = chat_service.chunk_repository.search([1.0, 0.0], USER, url_id, 10)
    assert {(c.url, c.title) for c in chunks} == {(URL, "Inicio"), (URL + "pagina-1", "Página 1")}


def test_registers_subpages_with_title_and_depth(chat_service, embeddings, url_repo):
    """La ingesta registra las subpáginas con su título, profundidad y página padre."""
    service = make_service(FakeScraper(PAGES), chat_service, embeddings, url_repo)

    ingest(service)

    sub = url_repo.get_by_url(USER, URL + "pagina-1")
    assert (sub.title, sub.depth, sub.parent_url) == ("Página 1", 2, URL)


def test_crawl_options_are_passed_to_the_scraper(chat_service, embeddings, url_repo):
    """Las opciones del formulario llegan al scraper tal cual."""
    scraper = FakeScraper(PAGES)
    service = make_service(scraper, chat_service, embeddings, url_repo)

    ingest(service, max_depth=3, max_pages=7, max_links_per_page=4, describe_media=True)

    assert scraper.last_url == URL
    assert scraper.last_kwargs == {
        "max_depth": 3,
        "max_pages": 7,
        "max_links_per_page": 4,
        "describe_media": True,
    }


def test_visitors_only_process_the_given_page(chat_service, embeddings, url_repo):
    """Los visitantes anónimos solo analizan la página indicada, aunque pidan más profundidad."""
    scraper = FakeScraper(PAGES)
    service = make_service(scraper, chat_service, embeddings, url_repo)

    ingest(service, owner="anon-1", is_anonymous=True, max_depth=3)

    assert scraper.last_kwargs["max_depth"] == 1


def test_anonymous_ingest_does_not_register_subpages(chat_service, embeddings, url_repo):
    """Para anónimos solo se registra la URL inicial, marcada como anónima."""
    service = make_service(FakeScraper(PAGES), chat_service, embeddings, url_repo)

    ingest(service, owner="anon-1", is_anonymous=True)

    assert url_repo.get_by_url("anon-1", URL).is_anonymous
    assert url_repo.get_by_url("anon-1", URL + "pagina-1") is None


def test_already_ingested_url_is_not_crawled_again(chat_service, embeddings, url_repo):
    """Una URL ya procesada no se vuelve a rastrear."""
    scraper = FakeScraper(PAGES)
    service = make_service(scraper, chat_service, embeddings, url_repo)
    ingest(service)

    ingest(service)

    assert scraper.calls == 1


@pytest.mark.parametrize("scraper, key", [
    (FakeScraper(error=RobotsDisallowedError(URL)), "index.error_robots"),
    (FakeScraper(error=SiteUnreachableError(URL)), "index.error_scrape"),
    (FakeScraper(error=UnsafeURLError(URL)), "index.error_unsafe_url"),
    (FakeScraper(error=TimeoutError()), "index.error_scrape"),
    (FakeScraper([]), "index.error_no_content"),
    (FakeScraper([replace(PAGES[0], content="")]), "index.error_no_content"),
])
def test_errors_are_reported_with_their_message_key(
    chat_service, embeddings, url_repo, scraper, key
):
    """Cada tipo de fallo del rastreo se convierte en su mensaje de error para el usuario."""
    service = make_service(scraper, chat_service, embeddings, url_repo)

    with pytest.raises(IngestError) as error:
        ingest(service)

    assert error.value.message_key == key


def test_embedding_failure_is_reported(chat_service, url_repo):
    """Si fallan los embeddings, el usuario recibe el mensaje de error correspondiente."""
    service = make_service(FakeScraper(PAGES), chat_service, FailingEmbeddings(), url_repo)

    with pytest.raises(IngestError) as error:
        ingest(service)

    assert error.value.message_key == "index.error_embeddings"


def test_embedding_failure_leaves_nothing_saved(chat_service, url_repo):
    """
    Si fallan los embeddings, no queda ni la sesión ni la URL, y la ingesta se puede reintentar.
    """
    service = make_service(FakeScraper(PAGES), chat_service, FailingEmbeddings(), url_repo)

    with pytest.raises(IngestError):
        ingest(service)

    assert chat_service.get_session_by_url(USER, URL) is None
    assert url_repo.get_by_url(USER, URL) is None


def test_crawl_options_are_saved_with_the_url(chat_service, embeddings, url_repo):
    """La configuración del rastreo se guarda con la URL para poder repetirlo."""
    service = make_service(FakeScraper(PAGES), chat_service, embeddings, url_repo)

    ingest(service, max_depth=3, max_pages=7, max_links_per_page=4, describe_media=True)

    record = url_repo.get_by_url(USER, URL)
    assert record.crawl_options == CrawlOptions(3, 7, 4, True)
    assert record.synced_at is not None


def test_concurrent_ingestions_do_not_block_the_server(chat_service, url_repo):
    """
    Dos ingestas a la vez terminan las dos y, mientras tanto, el servidor sigue atendiendo otras
    tareas: el cálculo de los vectores se hace fuera del bucle de eventos (RNF-REN-2).
    """
    service = make_service(SlowScraper(PAGES), chat_service, SlowEmbeddings(), url_repo)
    other = "otro@x.com"
    waits = []

    async def other_requests(done):
        """Pide paso cada 10 ms y anota cuánto espera, hasta que terminen las ingestas."""
        # Una tarea que pide paso cada 10 ms, como lo haría cualquier otra petición
        last = time.perf_counter()
        while not done.is_set():
            await asyncio.sleep(0.01)
            now = time.perf_counter()
            waits.append(now - last)
            last = now

    async def both():
        """Lanza las dos ingestas a la vez mientras se miden las esperas."""
        done = asyncio.Event()
        probe = asyncio.create_task(other_requests(done))
        urls = await asyncio.gather(
            service.ingest_url(URL, USER, False, CrawlOptions()),
            service.ingest_url(URL, other, False, CrawlOptions()),
        )
        done.set()
        await probe
        return urls

    assert asyncio.run(both()) == [URL, URL]
    for owner in (USER, other):
        url_id = chat_service.get_url_id(owner, URL)
        assert found_texts(chat_service.chunk_repository, owner, url_id) == [
            "Portada de la web",
            "Subpágina",
        ]
    # Si los vectores se calcularan en el bucle de eventos, alguna espera duraría al menos 0,5 s
    assert max(waits) < 0.25


class TestResync:
    NEW_PAGES = site_pages(URL, ["Portada de hoy", "Noticia nueva"])

    @pytest.fixture
    def scraper(self) -> FakeScraper:
        """Rastreador falso con las páginas de la web de prueba."""
        return FakeScraper(PAGES)

    @pytest.fixture
    def service(self, scraper, chat_service, embeddings, url_repo) -> IngestService:
        """IngestService con la web de prueba ya analizada."""
        service = make_service(scraper, chat_service, embeddings, url_repo)
        ingest(service, max_depth=3, max_pages=7)
        return service

    @staticmethod
    def resync(service, url=URL, user=USER):
        """Resincroniza la web del usuario."""
        return asyncio.run(service.resync_url(url, user))

    def test_replaces_the_content_with_the_current_one(self, service, scraper, chat_service):
        """Tras resincronizar, el chat solo encuentra el contenido actual de la web."""
        scraper.pages = self.NEW_PAGES

        pages = self.resync(service)

        url_id = chat_service.get_url_id(USER, URL)
        assert pages == 2
        assert found_texts(chat_service.chunk_repository, USER, url_id) == [
            "Noticia nueva",
            "Portada de hoy",
        ]

    def test_repeats_the_original_crawl_options(self, service, scraper):
        """La web se vuelve a rastrear con la misma configuración que la primera vez."""
        self.resync(service)

        assert scraper.calls == 2
        assert scraper.last_kwargs["max_depth"] == 3
        assert scraper.last_kwargs["max_pages"] == 7

    def test_keeps_the_chat_and_its_messages(self, service, chat_service):
        """El chat y sus mensajes se conservan al resincronizar."""
        session = chat_service.get_session_by_url(USER, URL)
        chat_service.save_message(USER, False, URL, "¿Qué es?", "Una web", "gemini-2.5-flash")

        self.resync(service)

        assert chat_service.get_session_by_url(USER, URL).id == session.id
        assert [m.question for m in chat_service.get_messages_by_url(USER, URL)] == ["¿Qué es?"]

    def test_updates_the_sync_date(self, service, url_repo):
        """La fecha de la última sincronización se actualiza."""
        before = url_repo.get_by_url(USER, URL).last_synced_at

        self.resync(service)

        assert url_repo.get_by_url(USER, URL).last_synced_at > before

    def test_registers_new_subpages(self, service, scraper, url_repo):
        """Las subpáginas nuevas quedan registradas en el árbol del rastreo."""
        scraper.pages = self.NEW_PAGES + [Page(URL + "nueva", "Nueva", "x", 2, URL)]

        self.resync(service)

        assert url_repo.get_by_url(USER, URL + "nueva").parent_url == URL

    @pytest.mark.parametrize("error, key", [
        (TimeoutError(), "index.error_scrape"),
        (RobotsDisallowedError(URL), "index.error_robots"),
    ])
    def test_failed_crawl_keeps_the_previous_content(
        self, service, scraper, chat_service, error, key
    ):
        """Si la web no responde, se avisa y el chat sigue con el contenido anterior."""
        scraper.error = error

        with pytest.raises(IngestError) as raised:
            self.resync(service)

        url_id = chat_service.get_url_id(USER, URL)
        assert raised.value.message_key == key
        assert found_texts(chat_service.chunk_repository, USER, url_id) == [
            "Portada de la web",
            "Subpágina",
        ]

    def test_failed_embeddings_keep_the_previous_content(self, service, chat_service):
        """Si fallan los embeddings, el chat sigue con el contenido anterior."""
        service.embeddings = FailingEmbeddings()

        with pytest.raises(IngestError) as raised:
            self.resync(service)

        url_id = chat_service.get_url_id(USER, URL)
        assert raised.value.message_key == "index.error_embeddings"
        assert found_texts(chat_service.chunk_repository, USER, url_id) == [
            "Portada de la web",
            "Subpágina",
        ]

    @pytest.mark.parametrize("url, user", [
        ("https://otra.com/", USER),
        (URL, "otro@x.com"),
        ("/documents/abc.pdf", USER),
    ])
    def test_only_own_websites_can_be_resynced(self, service, url, user):
        """Solo se resincronizan las webs propias; ni las ajenas ni los documentos."""
        with pytest.raises(IngestError) as raised:
            self.resync(service, url, user)

        assert raised.value.message_key == "mis_chats.resync_not_found"

    def test_same_website_cannot_be_resynced_twice_at_once(self, service, chat_service):
        """Una segunda resincronización de la misma web, mientras la primera sigue, se rechaza."""
        service.scraper = SlowScraper(self.NEW_PAGES)

        async def both():
            """Lanza dos resincronizaciones de la misma web a la vez."""
            return await asyncio.gather(
                service.resync_url(URL, USER),
                service.resync_url(URL, USER),
                return_exceptions=True,
            )

        first, second = asyncio.run(both())

        url_id = chat_service.get_url_id(USER, URL)
        assert first == 2
        assert second.message_key == "mis_chats.resync_in_progress"
        assert found_texts(chat_service.chunk_repository, USER, url_id) == [
            "Noticia nueva",
            "Portada de hoy",
        ]

    def test_failed_resync_can_be_retried(self, service, scraper):
        """Si una resincronización falla, la web se puede volver a resincronizar."""
        scraper.error = TimeoutError()
        with pytest.raises(IngestError):
            self.resync(service)
        scraper.error = None

        assert self.resync(service) == 2

    def test_deleting_the_chat_during_resync_leaves_nothing_behind(
        self, service, chat_service, url_repo
    ):
        """
        Si el chat se borra mientras se resincroniza, no quedan fragmentos huérfanos ni la URL
        recreada.
        """
        service.scraper = SlowScraper(self.NEW_PAGES)
        url_id = chat_service.get_url_id(USER, URL)
        session = chat_service.get_session_by_url(USER, URL)

        async def delete_while_resyncing():
            """Borra el chat mientras se resincroniza su web."""
            resync = asyncio.create_task(service.resync_url(URL, USER))
            await asyncio.sleep(0.05)
            chat_service.delete_url_context(session.id, USER)
            await resync

        with pytest.raises(IngestError) as raised:
            asyncio.run(delete_while_resyncing())

        assert raised.value.message_key == "mis_chats.resync_deleted"
        assert found_texts(chat_service.chunk_repository, USER, url_id) == []
        assert url_repo.get_by_url(USER, URL) is None


class SlowScraper(FakeScraper):
    """
    Tarda un poco en rastrear, para poder hacer algo mientras la resincronización sigue en marcha.
    """

    async def scrape_url_with_depth(self, url: str, **kwargs) -> list[dict]:
        """Devuelve las páginas tras una pausa, como un rastreo real."""
        await asyncio.sleep(0.2)
        return await super().scrape_url_with_depth(url, **kwargs)
