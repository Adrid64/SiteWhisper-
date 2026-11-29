import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager

from dotenv import load_dotenv

load_dotenv()

from app import config
from app.db.connection import request_connections
from app.dependencies import (
    get_api_key_cipher,
    get_chat_repository,
    get_chunk_repository,
    get_embeddings_service,
    get_url_repository,
    get_user_repository,
)
from app.services.CleanupService import CleanupService
from app.web import create_app

logger = logging.getLogger(__name__)


async def _anon_cleanup_loop() -> None:
    """Borra periódicamente los chats, URLs y fragmentos de visitantes anónimos caducados."""
    while True:
        try:
            with request_connections():
                cleanup = CleanupService(
                    get_chat_repository(), get_url_repository(), get_chunk_repository()
                )
                cleanup.delete_expired_anon_data(config.ANON_RETENTION_HOURS)
        except Exception:
            logger.exception("Error limpiando los datos anónimos")

        await asyncio.sleep(config.ANON_CLEANUP_INTERVAL_SECONDS)


@asynccontextmanager
async def lifespan(app):
    """
    Crea las tablas, carga los recursos compartidos y lanza la limpieza periódica.

    El modelo de embeddings tarda varios segundos en cargarse: se hace aquí para
    que no lo pague la primera petición. Si falta una variable de entorno
    obligatoria, la aplicación no llega a arrancar.

    Args:
        app (FastAPI): Aplicación que arranca.

    Yields:
        None: Nada: la aplicación atiende peticiones hasta que se cierra.

    Raises:
        RuntimeError: Si falta una variable de entorno obligatoria.
    """
    with request_connections():
        for repository in (get_url_repository(), get_chat_repository(), get_user_repository()):
            repository.create_schema()

    get_api_key_cipher()
    get_chunk_repository()
    get_embeddings_service()

    cleanup_task = asyncio.create_task(_anon_cleanup_loop())
    yield
    cleanup_task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await cleanup_task


app = create_app(session_secret=config.require_env("SESSION_SECRET_KEY"), lifespan=lifespan)
