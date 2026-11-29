from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from app.llm.catalog import DEFAULT_MODEL
from app.models.RagModel import Source
from app.utils.url import is_document_url


@dataclass
class ChatSessionModel:
    """
    Chat sobre una URL: una web o un documento.

    El dueño es el email del usuario o, si es un visitante anónimo, su ID anónimo.
    """
    id: str
    owner: str
    url_id: int
    title: str
    created_at: str
    llm_model: str = DEFAULT_MODEL
    is_anonymous: bool = False
    url: Optional[str] = None
    synced_at: Optional[str] = None

    @property
    def is_document(self) -> bool:
        """
        Indica si el chat es sobre un documento subido en lugar de una web.

        Returns:
            bool: True si es un documento, False si es una web.
        """
        return bool(self.url) and is_document_url(self.url)


@dataclass
class ChatMessageModel:
    """
    Pregunta del usuario con su respuesta y las páginas que cita. El dueño del mensaje es
    el de su sesión.
    """
    id: str
    chat_session_id: str
    question: str
    answer: str
    created_at: str
    llm_model: Optional[str] = None
    sources: list[Source] = field(default_factory=list)


@dataclass
class ChatTurn:
    """Todo lo que hace falta para responder una pregunta en un chat."""
    owner: str
    is_anonymous: bool
    url: str
    url_id: Optional[int]
    model_id: str
    api_key: Optional[str]
    history: list[ChatMessageModel]


@dataclass
class ChatView:
    """Datos de la pantalla del chat."""
    messages: list[ChatMessageModel]
    sessions: list[ChatSessionModel]
    available_models: list[str]
    current_model: str
    subject: str
    can_resync: bool = False
