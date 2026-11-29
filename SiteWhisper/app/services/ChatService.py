import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from app.models.ChatModel import ChatMessageModel, ChatSessionModel, ChatTurn, ChatView
from app.models.RagModel import RagAnswer, Source
from app.repositories.ChatRepository import ChatRepository
from app.repositories.ChunkRepository import ChunkRepository
from app.repositories.URLRepository import URLRepository
from app.services.FileService import FileService
from app.services.LLMSelectionService import LLMSelectionService
from app.utils.text import strip_markdown
from app.utils.url import is_document_url, normalize_url

logger = logging.getLogger(__name__)

MAX_TITLE_LENGTH = 80

HISTORY_LENGTH = 10

MAX_SHOWN_MESSAGES = 200


class ChatService:
    """
    Gestiona los chats sobre las URLs procesadas y los documentos subidos.

    Todo pertenece a un dueño : el email del usuario o, si es un
    visitante anónimo, su ID anónimo.
    """

    def __init__(
        self,
        chat_repository: ChatRepository,
        url_repository: URLRepository,
        chunk_repository: ChunkRepository,
        document_files: FileService,
        llm_selection: LLMSelectionService,
    ):
        """
        Prepara el servicio de chats.

        Args:
            chat_repository (ChatRepository): Repositorio de chats.
            url_repository (URLRepository): Repositorio de URLs.
            chunk_repository (ChunkRepository): Repositorio de fragmentos.
            document_files (FileService): Ficheros de los documentos subidos.
            llm_selection (LLMSelectionService): Selección de modelo.
        """
        self.chat_repository = chat_repository
        self.url_repository = url_repository
        self.chunk_repository = chunk_repository
        self.document_files = document_files
        self.llm_selection = llm_selection


    def get_url_id(self, owner: str, url: str) -> Optional[int]:
        """
        Busca el ID en url.db de la URL de un chat, que es el que etiqueta sus fragmentos en
        ChromaDB.

        Args:
            owner (str): Email del usuario o ID del visitante anónimo.
            url (str): URL de la web o del documento.

        Returns:
            Optional[int]: El ID, o None si el dueño no tiene esa URL.
        """
        url_record = self.url_repository.get_by_url(owner, url)
        return url_record.id if url_record else None

    def get_sessions_by_user(self, user_email: str) -> list[ChatSessionModel]:
        """
        Lista los chats de un usuario.

        Args:
            user_email (str): Email del usuario.

        Returns:
            list[ChatSessionModel]: Chats con su URL y la fecha de su último rastreo, del más
                reciente al más antiguo.
        """
        sessions = self.chat_repository.get_sessions(user_email)
        urls = self.url_repository.get_by_ids(list({s.url_id for s in sessions}))
        sessions = [session for session in sessions if session.url_id in urls]
        for session in sessions:
            session.url = urls[session.url_id].url
            session.synced_at = urls[session.url_id].last_synced_at
        return sessions

    def get_session_by_url(self, owner: str, url: str) -> Optional[ChatSessionModel]:
        """
        Busca la sesión de chat de un dueño sobre una URL.

        Args:
            owner (str): Email del usuario o ID del visitante anónimo.
            url (str): URL de la web o del documento.

        Returns:
            Optional[ChatSessionModel]: La sesión con su URL, o None si no existe.
        """
        url_record = self.url_repository.get_by_url(owner, url)
        if not url_record:
            return None
        session = self.chat_repository.get_session_by_url(owner, url_record.id)
        if session:
            session.url = url_record.url
        return session

    def get_messages_by_url(
        self, owner: str, url: str, limit: int = MAX_SHOWN_MESSAGES
    ) -> list[ChatMessageModel]:
        """
        Lee los últimos mensajes de un dueño sobre una URL.

        Args:
            owner (str): Email del usuario o ID del visitante anónimo.
            url (str): URL de la web o del documento.
            limit (int): Número máximo de mensajes.

        Returns:
            list[ChatMessageModel]: Mensajes en orden cronológico.
        """
        url_id = self.get_url_id(owner, url)
        if url_id is None:
            return []
        return self.chat_repository.get_messages_by_url(owner, url_id, limit)

    def can_access(self, user_email: Optional[str], owner: str, url: str) -> bool:
        """
        Indica si el usuario o visitante puede usar el chat de una URL.

        Un usuario solo puede acceder a las URLs de su historial, y un visitante anónimo solo a
        las que ha procesado. Sin URL se muestra el chat vacío, así que siempre hay acceso.

        Args:
            user_email (Optional[str]): Email del usuario, o None si es un visitante anónimo.
            owner (str): Email del usuario o ID del visitante anónimo.
            url (str): URL del chat; vacía si es uno nuevo.

        Returns:
            bool: True si puede usarlo.
        """
        if not url:
            return True
        if user_email:
            return self.get_session_by_url(user_email, url) is not None
        url_id = self.get_url_id(owner, url)
        return url_id is not None and (
            self.chat_repository.has_session_for_url(owner, url_id)
            or self.chunk_repository.exists(owner, url_id)
        )

    def get_chat_view(self, user_email: Optional[str], owner: str, url: str) -> ChatView:
        """
        Reúne los datos de la pantalla del chat: los mensajes, el historial, los modelos y lo
        que se muestra como tema del chat (la URL de la web o el nombre del documento).

        Args:
            user_email (Optional[str]): Email del usuario, o None si es un visitante anónimo.
            owner (str): Email del usuario o ID del visitante anónimo.
            url (str): URL del chat; vacía si es uno nuevo.

        Returns:
            ChatView: Datos de la pantalla.
        """
        sessions = self.get_sessions_by_user(user_email) if user_email else []
        session = self.get_session_by_url(owner, url) if url else None
        current_model, _ = self.llm_selection.resolve(user_email, session)
        subject = session.title if session and is_document_url(url) else url
        return ChatView(
            messages=self.get_messages_by_url(owner, url) if url else [],
            sessions=sessions,
            available_models=self.llm_selection.available_models(user_email),
            current_model=current_model,
            subject=subject,
            can_resync=bool(user_email and session and not is_document_url(url)),
        )

    def get_document_file(self, user_email: str, url: str) -> Optional[tuple[Path, str]]:
        """
        Busca en disco un documento subido por el usuario.

        Args:
            user_email (str): Email del usuario.
            url (str): URL pública del documento.

        Returns:
            Optional[tuple[Path, str]]: Ruta y nombre original, o None si no existe o es de
                otro usuario.
        """
        url_record = (
            self.url_repository.get_by_url(user_email, url) if is_document_url(url) else None
        )
        if not url_record:
            return None
        path = self.document_files.path(url)
        return (path, url_record.title) if path.is_file() else None


    def start_turn(
        self,
        user_email: Optional[str],
        owner: str,
        url: str,
        model_id_override: Optional[str] = None,
    ) -> ChatTurn:
        """
        Prepara lo que necesita el RAG para responder una pregunta: el modelo con su API key,
        el historial y el rastreo.

        Args:
            user_email (Optional[str]): Email del usuario, o None si es un visitante anónimo.
            owner (str): Email del usuario o ID del visitante anónimo.
            url (str): URL del chat.
            model_id_override (Optional[str]): Modelo elegido en el chat, si lo hay.

        Returns:
            ChatTurn: Datos del turno.
        """
        session = self.get_session_by_url(owner, url)
        model_id, api_key = self.llm_selection.resolve(user_email, session, model_id_override)
        return ChatTurn(
            owner=owner,
            is_anonymous=user_email is None,
            url=url,
            url_id=self.get_url_id(owner, url),
            model_id=model_id,
            api_key=api_key,
            history=self.get_messages_by_url(owner, url, HISTORY_LENGTH),
        )

    def save_answer(
        self, turn: ChatTurn, question: str, answer: RagAnswer
    ) -> Optional[ChatMessageModel]:
        """
        Guarda la pregunta y la respuesta del RAG, con las fuentes que cita.

        Args:
            turn (ChatTurn): Datos del turno.
            question (str): Pregunta del usuario.
            answer (RagAnswer): Respuesta del RAG.

        Returns:
            Optional[ChatMessageModel]: El mensaje guardado, o None si no se pudo guardar.
        """
        return self.save_message(
            turn.owner,
            turn.is_anonymous,
            turn.url,
            question,
            answer.text,
            turn.model_id,
            answer.sources,
        )


    def get_or_create_session(
        self, owner: str, title: str, url: str, is_anonymous: bool
    ) -> ChatSessionModel:
        """
        Crea la sesión de chat de una URL (una web o un documento) si no existe.

        Args:
            owner (str): Email del usuario o ID del visitante anónimo.
            title (str): Título del chat en el historial.
            url (str): URL de la web o del documento.
            is_anonymous (bool): Si el dueño es un visitante anónimo.

        Returns:
            ChatSessionModel: La sesión nueva o la que ya existía, con su URL.
        """
        normalized_url = normalize_url(url)
        safe_title = title.strip() if title else normalized_url
        created_at = datetime.now(timezone.utc).isoformat()

        url_record = self.url_repository.create_url(
            owner, normalized_url, safe_title, created_at, is_anonymous=is_anonymous
        )
        session = self.chat_repository.get_session_by_url(owner, url_record.id)
        if not session:
            session = self.chat_repository.create_session(
                str(uuid.uuid4()), url_record.id, safe_title, owner, is_anonymous, created_at
            )
        session.url = url_record.url
        return session

    def save_message(
        self,
        owner: str,
        is_anonymous: bool,
        url: str,
        question: str,
        answer: str,
        model_id: str,
        sources: Optional[list[Source]] = None,
    ) -> Optional[ChatMessageModel]:
        """
        Guarda la pregunta del usuario y la respuesta, sin formato Markdown. Si el chat no
        existía, se crea con la pregunta como título.

        Args:
            owner (str): Email del usuario o ID del visitante anónimo.
            is_anonymous (bool): Si el dueño es un visitante anónimo.
            url (str): URL de la web o del documento.
            question (str): Pregunta del usuario.
            answer (str): Texto de la respuesta.
            model_id (str): Modelo que respondió.
            sources (Optional[list[Source]]): Fuentes citadas.

        Returns:
            Optional[ChatMessageModel]: El mensaje, o None si no se pudo guardar.
        """
        try:
            session = self.get_or_create_session(
                owner, question[:MAX_TITLE_LENGTH], url, is_anonymous
            )
            return self.chat_repository.create_message(
                str(uuid.uuid4()),
                session.id,
                question,
                strip_markdown(answer),
                datetime.now(timezone.utc).isoformat(),
                model_id,
                sources,
            )
        except Exception:
            logger.exception("Error guardando el mensaje del chat")
            return None

    def delete_message(self, message_id: str, owner: str) -> bool:
        """
        Borra un mensaje si pertenece al dueño indicado.

        Args:
            message_id (str): ID del mensaje.
            owner (str): Email del usuario o ID del visitante anónimo.

        Returns:
            bool: True si se borró.
        """
        return self.chat_repository.delete_message_owner(message_id, owner)

    def delete_session(self, session_id: str, owner: str) -> bool:
        """
        Borra una sesión y sus mensajes si pertenece al dueño indicado.

        Args:
            session_id (str): ID de la sesión de chat.
            owner (str): Email del usuario o ID del visitante anónimo.

        Returns:
            bool: True si se borró.
        """
        return self.chat_repository.delete_session(session_id, owner)

    def delete_url_context(self, session_id: str, user_email: str) -> bool:
        """
        Borra todo lo que un usuario tiene de una web: sus chats, sus fragmentos en ChromaDB y
        la URL con sus subpáginas en url.db. Si es un documento, borra también el fichero.

        Args:
            session_id (str): ID de la sesión de chat.
            user_email (str): Email del usuario.

        Returns:
            bool: False si la sesión no existe o no es del usuario.
        """
        session = self.chat_repository.get_session_by_id(session_id)
        if not session or session.owner != user_email:
            return False

        url_record = self.url_repository.get_by_id(session.url_id)
        if not url_record:
            return self.chat_repository.delete_session(session_id, user_email)

        self.chunk_repository.delete(user_email, url_record.id)
        self.chat_repository.delete_sessions_by_url(user_email, url_record.id)
        self.url_repository.delete_by_root_url(user_email, url_record.url)
        if is_document_url(url_record.url):
            self.document_files.delete(url_record.url)
        return True

    def migrate_anon_to_user(self, anon_id: str, user_email: str, target_url: str) -> int:
        """
        Pasa a la cuenta del usuario el chat y los fragmentos que tenía como visitante anónimo
        sobre una URL, al registrarse o iniciar sesión.

        Si el usuario ya tenía un chat de esa web, los mensajes se añaden a ese chat para no
        dejar dos chats de la misma web.

        Args:
            anon_id (str): ID del visitante anónimo.
            user_email (str): Email del usuario.
            target_url (str): URL del chat.

        Returns:
            int: Número de sesiones pasadas.
        """
        normalized_url = normalize_url(target_url)
        anon_url = self.url_repository.get_by_url(anon_id, normalized_url)
        if not anon_url:
            return 0
        session_ids = self.chat_repository.get_session_ids(anon_id, anon_url.id)
        if not session_ids:
            return 0

        user_url = self.url_repository.get_by_url(user_email, normalized_url)
        target_url_id = user_url.id if user_url else anon_url.id
        user_session = (
            self.chat_repository.get_session_by_url(user_email, target_url_id)
            if user_url
            else None
        )
        if user_session:
            self.chat_repository.merge_sessions(session_ids, user_session.id)
        else:
            self.chat_repository.reassign_sessions(session_ids, user_email, target_url_id)

        if not user_url:
  
            self.url_repository.transfer_to_user(anon_url.id, user_email)
            self.chunk_repository.reassign(anon_id, user_email, anon_url.id, anon_url.id)
        else:
            if self.chunk_repository.exists(user_email, user_url.id):
                self.chunk_repository.delete(anon_id, anon_url.id)
            else:
                self.chunk_repository.reassign(anon_id, user_email, anon_url.id, user_url.id)
            self.url_repository.delete_by_id(anon_url.id)
        return len(session_ids)
