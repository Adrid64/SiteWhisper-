"""
Analiza las fuentes: rastrea las webs o lee los documentos, los divide en fragmentos y calcula
sus vectores.
"""

import logging
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import UploadFile
from starlette.concurrency import run_in_threadpool

from app.models.URLModel import CrawlOptions, Page
from app.repositories.ChunkRepository import ChunkRepository
from app.repositories.URLRepository import URLRepository
from app.services.ChatService import ChatService
from app.services.EmbeddingsService import EmbeddingsService
from app.services.FileService import FileService, FileTooLargeError
from app.services.ScraperService import RobotsDisallowedError, ScraperService, SiteUnreachableError
from app.utils.documents import extract_pages
from app.utils.network import UnsafeURLError
from app.utils.text import split_into_chunks
from app.utils.url import is_document_url, normalize_url

logger = logging.getLogger(__name__)

# IDs de las URLs que se están resincronizando. Se crea un IngestService por petición
_resyncing: set[int] = set()


class IngestError(Exception):
    """Error de ingesta con la clave i18n del mensaje a mostrar al usuario."""

    def __init__(self, message_key: str):
        """
        Crea el error.

        Args:
            message_key (str): Clave del mensaje de error que se muestra al usuario.
        """
        super().__init__(message_key)
        self.message_key = message_key


class IngestService:
    """Procesa webs y documentos: los rastrea o lee, genera sus embeddings y crea su chat."""

    def __init__(
        self,
        scraper_service: ScraperService,
        chunk_repository: ChunkRepository,
        chat_service: ChatService,
        embeddings_service: EmbeddingsService,
        url_repository: URLRepository,
        document_files: FileService,
    ):
        """
        Recibe el rastreador, los repositorios, el servicio de chat, el de embeddings y los
        ficheros de los documentos subidos.

        Args:
            scraper_service (ScraperService): Rastreador de webs.
            chunk_repository (ChunkRepository): Repositorio de fragmentos.
            chat_service (ChatService): Servicio de chats.
            embeddings_service (EmbeddingsService): Servicio de embeddings.
            url_repository (URLRepository): Repositorio de URLs.
            document_files (FileService): Ficheros de los documentos subidos.
        """
        self.scraper = scraper_service
        self.chunk_repository = chunk_repository
        self.chat = chat_service
        self.embeddings = embeddings_service
        self.url_repository = url_repository
        self.document_files = document_files

    def _embed_pages(self, pages: list[Page]) -> tuple[list[str], list[list[float]], list[dict]]:
        """
        Trocea las páginas y calcula los vectores de sus fragmentos.

        Args:
            pages (list[Page]): Páginas con texto.

        Returns:
            tuple[list[str], list[list[float]], list[dict]]: Fragmentos, sus vectores y sus
                metadatos.
        """
        chunks: list[str] = []
        metadatas: list[dict] = []
        for page in pages:
            page_chunks = split_into_chunks(page.content)
            chunks.extend(page_chunks)
            metadatas.extend(
                {"source": page.url, "title": page.title, "depth": page.depth, "chunk_index": idx}
                for idx in range(len(page_chunks))
            )
        return chunks, self.embeddings.embed_documents(chunks), metadatas

    async def _scrape(self, normalized_url: str, options: CrawlOptions) -> list[Page]:
        """
        Rastrea la web con la configuración indicada.

        Args:
            normalized_url (str): URL normalizada.
            options (CrawlOptions): Configuración del rastreo.

        Returns:
            list[Page]: Páginas con texto.

        Raises:
            IngestError: Si no se pudo acceder a la URL o no se extrajo contenido.
        """
        try:
            pages = await self.scraper.scrape_url_with_depth(
                normalized_url,
                max_depth=options.max_depth,
                max_pages=options.max_pages,
                describe_media=options.describe_media,
                max_links_per_page=options.max_links_per_page,
            )
        except RobotsDisallowedError as e:
            raise IngestError("index.error_robots") from e
        except SiteUnreachableError as e:
            raise IngestError("index.error_scrape") from e
        except UnsafeURLError as e:
            raise IngestError("index.error_unsafe_url") from e
        except Exception as e:
            logger.exception("Error rastreando la URL %s", normalized_url)
            raise IngestError("index.error_scrape") from e

        if not any(page.content for page in pages):
            raise IngestError("index.error_no_content")
        return pages

    def _build_and_store(
        self,
        scraped_pages: list[Page],
        session_id: str,
        root_url_id: int,
        owner: str,
        is_anonymous: bool,
    ) -> None:
        """
        Calcula los embeddings de las páginas y los guarda en ChromaDB, etiquetados con el ID
        de la URL raíz en url.db. Si algo falla, borra la sesión de chat creada para esta
        ingesta, para que la URL pueda volver a procesarse.

        Args:
            scraped_pages (list[Page]): Páginas rastreadas.
            session_id (str): Sesión creada para esta ingesta.
            root_url_id (int): ID en url.db de la URL raíz.
            owner (str): Email del usuario o ID del visitante anónimo.
            is_anonymous (bool): Si el dueño es un visitante anónimo.

        Raises:
            IngestError: Si no se pudieron generar o guardar los embeddings.
        """
        try:
            chunks, embeddings, metadatas = self._embed_pages(scraped_pages)
            self.chunk_repository.add(
                chunks, embeddings, metadatas, owner, root_url_id, is_anonymous
            )
        except Exception as e:
            logger.exception("Error generando embeddings para la URL con id %s", root_url_id)
            # Sin vectores la sesión no sirve: se borra para permitir reintentar la ingesta
            self.chat.delete_session(session_id, owner)
            raise IngestError("index.error_embeddings") from e

    def _register_pages(self, scraped_pages: list[Page], owner: str) -> None:
        """
        Guarda en url.db las páginas rastreadas con su profundidad y página padre,
        para mostrar el árbol del rastreo en el panel de administración.

        Args:
            scraped_pages (list[Page]): Páginas rastreadas.
            owner (str): Email del usuario o ID del visitante anónimo.
        """
        created_at = datetime.now(timezone.utc).isoformat()
        for page in scraped_pages:
            self.url_repository.create_url(
                owner,
                page.url,
                page.title or page.url,
                created_at,
                depth=page.depth,
                parent_url=page.parent_url,
            )

    async def ingest_url(
        self, url: str, owner: str, is_anonymous: bool, options: Optional[CrawlOptions] = None
    ) -> str:
        """
        Rastrea la URL, crea la sesión de chat y genera los embeddings antes de devolver, para
        que el chat nunca se abra con los datos a medio guardar.

        Args:
            url (str): URL introducida.
            owner (str): Email del usuario o ID del visitante anónimo.
            is_anonymous (bool): Si es un visitante anónimo, que solo puede analizar la página
                indicada.
            options (Optional[CrawlOptions]): Configuración del rastreo; sin ella, la de por
                defecto.

        Returns:
            str: URL normalizada, para abrir su chat.

        Raises:
            IngestError: Si no se pudo acceder a la URL, no se extrajo contenido
                o fallaron los embeddings.
        """
        normalized_url = normalize_url(url)

        session_already_ingested = self.chat.get_session_by_url(owner, normalized_url)
        if session_already_ingested:
            return normalized_url

        options = options or CrawlOptions()
        if is_anonymous:
            options = replace(options, max_depth=1)
        scraped_pages = await self._scrape(normalized_url, options)

  
        url_existed = self.url_repository.get_by_url(owner, normalized_url) is not None
        title = scraped_pages[0].title or normalized_url
        session = self.chat.get_or_create_session(owner, title, normalized_url, is_anonymous)

        try:
            await run_in_threadpool(
                self._build_and_store,
                scraped_pages,
                session.id,
                session.url_id,
                owner,
                is_anonymous,
            )
        except IngestError:
            if not url_existed:
                self.url_repository.delete_by_id(session.url_id)
            raise
        if not is_anonymous:
            self._register_pages(scraped_pages, owner)
        self.url_repository.mark_synced(
            session.url_id, datetime.now(timezone.utc).isoformat(), options
        )

        return normalized_url

    async def resync_url(self, url: str, user_email: str) -> int:
        """
        Vuelve a rastrear una web ya procesada, con la misma configuración, y sustituye su
        contenido por el actual. El chat y sus mensajes se conservan.

        Si el rastreo o los embeddings fallan, el chat sigue respondiendo con el contenido
        anterior. No se permiten dos resincronizaciones de la misma web a la vez, porque cada
        una dejaría sus fragmentos y se duplicaría el contenido. Los chats anónimos no se
        resincronizan.

        Args:
            url (str): URL de la web.
            user_email (str): Email del usuario.

        Returns:
            int: Número de páginas rastreadas.

        Raises:
            IngestError: Si la web no es del usuario, ya se está resincronizando, no se
                pudo rastrear, fallaron los embeddings o el chat se borró mientras tanto.
        """
        normalized_url = normalize_url(url)
        record = (
            None
            if is_document_url(normalized_url)
            else self.url_repository.get_by_url(user_email, normalized_url)
        )
        if not record:
            raise IngestError("mis_chats.resync_not_found")
        if record.id in _resyncing:
            raise IngestError("mis_chats.resync_in_progress")

        _resyncing.add(record.id)
        try:
            options = record.crawl_options or CrawlOptions()
            pages = await self._scrape(normalized_url, options)

            try:
                chunks, embeddings, metadatas = await run_in_threadpool(self._embed_pages, pages)
                await run_in_threadpool(
                    self.chunk_repository.replace,
                    chunks,
                    embeddings,
                    metadatas,
                    user_email,
                    record.id,
                    False,
                )
            except Exception as e:
                logger.exception("Error resincronizando la URL %s", normalized_url)
                raise IngestError("index.error_embeddings") from e

            if self.url_repository.get_by_id(record.id) is None:
                self.chunk_repository.delete(user_email, record.id)
                raise IngestError("mis_chats.resync_deleted")

            self._register_pages(pages, user_email)
            self.url_repository.mark_synced(
                record.id, datetime.now(timezone.utc).isoformat(), options
            )
            return len(pages)
        finally:
            _resyncing.discard(record.id)

    async def ingest_document(self, upload: UploadFile, name: str, user_email: str) -> str:
        """
        Guarda un documento subido por un usuario, extrae su texto y genera los embeddings,
        igual que con una web. El documento queda identificado por la URL desde la que se
        descarga, que es también la URL de su chat. Los visitantes anónimos no pueden subir
        documentos.

        Args:
            upload (UploadFile): Fichero subido, ya validado.
            name (str): Nombre original del fichero.
            user_email (str): Email del usuario.

        Returns:
            str: URL del documento, para abrir su chat.

        Raises:
            IngestError: Si el fichero es demasiado grande, no se puede leer, no tiene
                texto o fallaron los embeddings.
        """
        try:
            url = await run_in_threadpool(
                self.document_files.save, upload, Path(name).suffix.lower()
            )
        except FileTooLargeError as e:
            raise IngestError("index.error_document_too_large") from e

        try:
            path = self.document_files.path(url)
            try:
                pages = await run_in_threadpool(extract_pages, path, url, name)
            except Exception as e:
                logger.exception("Error leyendo el documento %s", name)
                raise IngestError("index.error_document_invalid") from e

            if not pages:
                raise IngestError("index.error_document_empty")

            session = self.chat.get_or_create_session(user_email, name, url, False)
            try:
                await run_in_threadpool(
                    self._build_and_store, pages, session.id, session.url_id, user_email, False
                )
            except IngestError:
                self.url_repository.delete_by_id(session.url_id)
                raise
        except IngestError:
            self.document_files.delete(url)
            raise

        return url
