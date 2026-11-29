"""Dobles de prueba y funciones auxiliares compartidas por los tests."""

import asyncio
from dataclasses import dataclass, field
from types import SimpleNamespace

import pymupdf

from app.models.URLModel import Page
from app.services.ChatService import ChatService
from app.services.IngestService import IngestService


class FakeEmbeddings:
    """Todos los textos tienen el mismo vector: la búsqueda depende solo de los filtros."""

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """El mismo vector para todos los fragmentos."""
        return [[1.0, 0.0] for _ in texts]

    def embed_query(self, question: str) -> list[float]:
        """El mismo vector que los fragmentos, para que todos se parezcan igual a la pregunta."""
        return [1.0, 0.0]


@dataclass
class FakeApiKeys:
    """Claves de API del usuario, ya descifradas, sin base de datos."""

    keys: list = field(default_factory=list)

    def get_api_keys(self, user_email: str) -> list:
        """Las claves configuradas, sea cual sea el usuario."""
        return self.keys


class FakeScraper:
    """Devuelve las páginas indicadas (o lanza el error indicado) en lugar de rastrear."""

    def __init__(self, pages: list[Page] | None = None, error: Exception | None = None):
        """
        ``pages`` son las páginas que devuelve y ``error``, la excepción que lanza en su
        lugar.
        """
        self.pages = pages or []
        self.error = error
        self.calls = 0
        self.last_url: str | None = None
        self.last_kwargs: dict = {}

    async def scrape_url_with_depth(self, url: str, **kwargs) -> list[Page]:
        """Anota la llamada y devuelve las páginas configuradas o lanza el error."""
        self.calls += 1
        self.last_url = url
        self.last_kwargs = kwargs
        if self.error:
            raise self.error
        return self.pages


def site_pages(url: str, texts: list[str]) -> list[Page]:
    """Páginas de un rastreo: la primera es la URL inicial y el resto, subpáginas suyas."""
    pages = [Page(url, "Inicio", texts[0])]
    pages += [
        Page(f"{url}pagina-{i}", f"Página {i}", text, depth=2, parent_url=url)
        for i, text in enumerate(texts[1:], start=1)
    ]
    return pages


def pdf_bytes(*pages: str) -> bytes:
    """PDF con una página por texto; un texto vacío es una página en blanco."""
    with pymupdf.open() as document:
        for text in pages:
            page = document.new_page()
            if text:
                page.insert_text((72, 72), text)
        return document.tobytes()


def ingest(chat_service: ChatService, owner: str, url: str, texts: list[str], is_anonymous: bool):
    """
    Procesa una URL con el IngestService real, sustituyendo solo el rastreo.

    Returns:
        ChatSessionModel: La sesión de chat creada para la URL.
    """
    service = IngestService(
        FakeScraper(site_pages(url, texts)),
        chat_service.chunk_repository,
        chat_service,
        FakeEmbeddings(),
        chat_service.url_repository,
        chat_service.document_files,
    )
    asyncio.run(service.ingest_url(url, owner, is_anonymous))
    return chat_service.get_session_by_url(owner, url)


def found_texts(chunk_repo, owner: str, root_id: int) -> list[str]:
    """Textos de los fragmentos que la búsqueda encuentra para un dueño y un rastreo, ordenados."""
    return sorted(chunk.text for chunk in chunk_repo.search([1.0, 0.0], owner, root_id, 10))


def api_key(model_id: str, key: str) -> SimpleNamespace:
    """Clave de API de un modelo, como la devuelve ApiKeyService."""
    return SimpleNamespace(model_id=model_id, api_key=key)
