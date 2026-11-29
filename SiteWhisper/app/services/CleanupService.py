from datetime import datetime, timedelta, timezone

from app.repositories.ChatRepository import ChatRepository
from app.repositories.ChunkRepository import ChunkRepository
from app.repositories.URLRepository import URLRepository


class CleanupService:
    """Borra los datos de los visitantes anónimos cuando caducan."""

    def __init__(
        self,
        chat_repository: ChatRepository,
        url_repository: URLRepository,
        chunk_repository: ChunkRepository,
    ):
        """
        Prepara la limpieza de los datos anónimos.

        Args:
            chat_repository (ChatRepository): Repositorio de chats.
            url_repository (URLRepository): Repositorio de URLs.
            chunk_repository (ChunkRepository): Repositorio de fragmentos.
        """
        self.chat_repository = chat_repository
        self.url_repository = url_repository
        self.chunk_repository = chunk_repository

    def delete_expired_anon_data(self, hours: int) -> None:
        """
        Borra los chats, las URLs y los fragmentos de los visitantes anónimos que han caducado.

        Args:
            hours (int): Antigüedad máxima, en horas.
        """
        limit_date = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
        self.chat_repository.delete_anon_sessions_older_than(limit_date)
        self.url_repository.delete_anon_older_than(limit_date)
        self.chunk_repository.delete_expired_anon(max_age_seconds=hours * 3600)
