from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Optional

from app.db.connection import get_connection, placeholders
from app.llm.catalog import DEFAULT_MODEL
from app.models.ChatModel import ChatMessageModel, ChatSessionModel
from app.models.RagModel import Source

_SESSION_COLUMNS = "id, owner, is_anonymous, url_id, title, created_at, llm_model"
_MESSAGE_COLUMNS = "id, chat_session_id, question, answer, created_at, llm_model, sources"


def _to_session(row: sqlite3.Row) -> ChatSessionModel:
    """
    Crea la sesión a partir de una fila. Si no tiene modelo, usa el de por defecto.

    Args:
        row (sqlite3.Row): Fila de chat_sessions.

    Returns:
        ChatSessionModel: La sesión.
    """
    return ChatSessionModel(
        id=row["id"],
        owner=row["owner"],
        is_anonymous=bool(row["is_anonymous"]),
        url_id=row["url_id"],
        title=row["title"],
        created_at=row["created_at"],
        llm_model=row["llm_model"] or DEFAULT_MODEL,
    )


def _to_message(row: sqlite3.Row) -> ChatMessageModel:
    """
    Crea el mensaje a partir de una fila.

    Args:
        row (sqlite3.Row): Fila de chat_messages.

    Returns:
        ChatMessageModel: El mensaje, con sus fuentes leídas del JSON.
    """
    return ChatMessageModel(
        id=row["id"],
        chat_session_id=row["chat_session_id"],
        question=row["question"],
        answer=row["answer"],
        created_at=row["created_at"],
        llm_model=row["llm_model"],
        sources=[Source.from_dict(item) for item in json.loads(row["sources"] or "[]")],
    )


def _delete_sessions(conn: sqlite3.Connection, session_ids: list[str]) -> None:
    """
    Borra sesiones junto con sus mensajes, sin hacer commit.

    Args:
        conn (sqlite3.Connection): Conexión abierta.
        session_ids (list[str]): IDs de las sesiones.
    """
    marks = placeholders(session_ids)
    conn.execute(f"DELETE FROM chat_messages WHERE chat_session_id IN ({marks})", session_ids)
    conn.execute(f"DELETE FROM chat_sessions WHERE id IN ({marks})", session_ids)


class ChatRepository:
    """Chats y mensajes, en chat.db."""

    def __init__(self, db_path: Path):
        """
        Prepara el repositorio de chats.

        Args:
            db_path (Path): Fichero chat.db; si su carpeta no existe, se crea.
        """
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    def _connect(self) -> sqlite3.Connection:
        """
        Obtiene la conexión SQLite de la petición actual.

        Returns:
            sqlite3.Connection: Conexión de la petición actual.
        """
        return get_connection(self.db_path)

    def create_schema(self) -> None:
        """Crea las tablas y los índices si no existen. Se llama al arrancar la aplicación."""
        with self._connect() as conn:
            conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS chat_sessions (
                    id TEXT PRIMARY KEY,
                    owner TEXT NOT NULL,
                    is_anonymous INTEGER NOT NULL DEFAULT 0,
                    url_id INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    llm_model TEXT DEFAULT '{DEFAULT_MODEL}'
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS chat_messages (
                    id TEXT PRIMARY KEY,
                    chat_session_id TEXT NOT NULL,
                    question TEXT NOT NULL,
                    answer TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    llm_model TEXT,
                    sources TEXT
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_chat_sessions_owner ON chat_sessions(owner)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_chat_sessions_url_id ON chat_sessions(url_id)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_chat_messages_session_id "
                "ON chat_messages(chat_session_id)"
            )

    def get_session_by_id(self, session_id: str) -> Optional[ChatSessionModel]:
        """
        Busca una sesión por su ID.

        Args:
            session_id (str): ID de la sesión de chat.

        Returns:
            Optional[ChatSessionModel]: La sesión, o None si no existe.
        """
        with self._connect() as conn:
            row = conn.execute(
                f"SELECT {_SESSION_COLUMNS} FROM chat_sessions WHERE id = ?",
                (session_id,),
            ).fetchone()
            return _to_session(row) if row else None

    def get_session_by_url(self, owner: str, url_id: int) -> Optional[ChatSessionModel]:
        """
        Busca la sesión más reciente del propietario sobre una fuente.

        Args:
            owner (str): Email del usuario o ID del visitante anónimo.
            url_id (int): ID de la URL en url.db.

        Returns:
            Optional[ChatSessionModel]: La sesión, o None si no tiene ninguna.
        """
        with self._connect() as conn:
            row = conn.execute(
                f"""
                SELECT {_SESSION_COLUMNS} FROM chat_sessions
                WHERE owner = ? AND url_id = ?
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (owner, url_id),
            ).fetchone()
            return _to_session(row) if row else None

    def get_sessions(self, owner: str) -> list[ChatSessionModel]:
        """
        Lista las sesiones del propietario.

        Args:
            owner (str): Email del usuario o ID del visitante anónimo.

        Returns:
            list[ChatSessionModel]: Sesiones de la más reciente a la más antigua.
        """
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT {_SESSION_COLUMNS} FROM chat_sessions
                WHERE owner = ?
                ORDER BY created_at DESC
                """,
                (owner,),
            ).fetchall()
        return [_to_session(row) for row in rows]

    def create_session(
        self,
        session_id: str,
        url_id: int,
        title: str,
        owner: str,
        is_anonymous: bool,
        created_at: str,
        llm_model: str = DEFAULT_MODEL,
    ) -> ChatSessionModel:
        """
        Crea una sesión de chat sobre una fuente.

        Args:
            session_id (str): ID de la sesión nueva.
            url_id (int): ID de la URL en url.db.
            title (str): Título del chat.
            owner (str): Email del usuario o ID del visitante anónimo.
            is_anonymous (bool): Si el dueño es un visitante anónimo.
            created_at (str): Fecha de creación en ISO 8601.
            llm_model (str): Modelo de lenguaje de la sesión.

        Returns:
            ChatSessionModel: La sesión creada.
        """
        with self._connect() as conn:
            conn.execute(
                f"INSERT INTO chat_sessions ({_SESSION_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (session_id, owner, int(is_anonymous), url_id, title, created_at, llm_model),
            )
        return ChatSessionModel(
            id=session_id,
            owner=owner,
            is_anonymous=is_anonymous,
            url_id=url_id,
            title=title,
            created_at=created_at,
            llm_model=llm_model,
        )

    def update_session_model(self, session_id: str, new_model_id: str) -> bool:
        """
        Cambia el modelo de lenguaje de la sesión.

        Args:
            session_id (str): ID de la sesión de chat.
            new_model_id (str): Modelo nuevo.

        Returns:
            bool: False si la sesión no existe.
        """
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE chat_sessions SET llm_model = ? WHERE id = ?",
                (new_model_id, session_id),
            )
            return cursor.rowcount > 0

    def has_session_for_url(self, owner: str, url_id: int) -> bool:
        """
        Indica si el propietario tiene alguna sesión sobre esa fuente.

        Args:
            owner (str): Email del usuario o ID del visitante anónimo.
            url_id (int): ID de la URL en url.db.

        Returns:
            bool: True si tiene alguna.
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM chat_sessions WHERE owner = ? AND url_id = ? LIMIT 1",
                (owner, url_id),
            ).fetchone()
            return row is not None

    def delete_sessions_by_url(self, owner: str, url_id: int) -> int:
        """
        Borra las sesiones del propietario sobre una fuente, con sus mensajes.

        Args:
            owner (str): Email del usuario o ID del visitante anónimo.
            url_id (int): ID de la URL en url.db.

        Returns:
            int: Número de sesiones borradas.
        """
        session_ids = self.get_session_ids(owner, url_id)
        if session_ids:
            with self._connect() as conn:
                _delete_sessions(conn, session_ids)
        return len(session_ids)

    def delete_session(self, session_id: str, owner: str) -> bool:
        """
        Borra la sesión y sus mensajes si es del propietario.

        Args:
            session_id (str): ID de la sesión de chat.
            owner (str): Email del usuario o ID del visitante anónimo.

        Returns:
            bool: False si no lo es o no existe.
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM chat_sessions WHERE id = ? AND owner = ?",
                (session_id, owner),
            ).fetchone()
            if row is None:
                return False
            _delete_sessions(conn, [session_id])
            return True

    def delete_anon_sessions_older_than(self, limit_date: str) -> int:
        """
        Borra las sesiones anónimas creadas antes de una fecha, con sus mensajes.

        Args:
            limit_date (str): Fecha límite en ISO 8601.

        Returns:
            int: Número de sesiones borradas.
        """
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id FROM chat_sessions WHERE is_anonymous = 1 AND created_at < ?",
                (limit_date,),
            ).fetchall()
            session_ids = [row["id"] for row in rows]
            if session_ids:
                _delete_sessions(conn, session_ids)
            return len(session_ids)

    def get_session_ids(self, owner: str, url_id: int) -> list[str]:
        """
        Lista los IDs de las sesiones de un dueño sobre una URL.

        Args:
            owner (str): Email del usuario o ID del visitante anónimo.
            url_id (int): ID de la URL en url.db.

        Returns:
            list[str]: IDs de las sesiones.
        """
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id FROM chat_sessions WHERE owner = ? AND url_id = ?",
                (owner, url_id),
            ).fetchall()
        return [row["id"] for row in rows]

    def merge_sessions(self, session_ids: list[str], target_session_id: str) -> None:
        """
        Mueve los mensajes de varias sesiones a otra y borra las sesiones vacías.

        Args:
            session_ids (list[str]): Sesiones de origen.
            target_session_id (str): Sesión que recibe los mensajes.
        """
        with self._connect() as conn:
            conn.execute(
                "UPDATE chat_messages SET chat_session_id = ? "
                f"WHERE chat_session_id IN ({placeholders(session_ids)})",
                [target_session_id, *session_ids],
            )
            conn.execute(
                f"DELETE FROM chat_sessions WHERE id IN ({placeholders(session_ids)})",
                session_ids,
            )

    def reassign_sessions(self, session_ids: list[str], owner: str, url_id: int) -> None:
        """
        Pasa varias sesiones a otro dueño registrado y a otra URL.

        Args:
            session_ids (list[str]): IDs de las sesiones.
            owner (str): Dueño nuevo.
            url_id (int): ID de la URL nueva.
        """
        with self._connect() as conn:
            conn.execute(
                "UPDATE chat_sessions SET owner = ?, is_anonymous = 0, url_id = ? "
                f"WHERE id IN ({placeholders(session_ids)})",
                [owner, url_id, *session_ids],
            )


    def create_message(
        self,
        message_id: str,
        session_id: str,
        question: str,
        answer: str,
        created_at: str,
        llm_model: Optional[str] = None,
        sources: Optional[list[Source]] = None,
    ) -> ChatMessageModel:
        """
        Guarda un par pregunta-respuesta con sus fuentes y lo devuelve.

        Args:
            message_id (str): ID del mensaje nuevo.
            session_id (str): ID de la sesión de chat.
            question (str): Pregunta del usuario.
            answer (str): Respuesta.
            created_at (str): Fecha de creación en ISO 8601.
            llm_model (Optional[str]): Modelo que respondió.
            sources (Optional[list[Source]]): Fuentes citadas.

        Returns:
            ChatMessageModel: El mensaje creado.
        """
        sources = sources or []
        with self._connect() as conn:
            conn.execute(
                f"INSERT INTO chat_messages ({_MESSAGE_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    message_id, session_id, question, answer, created_at, llm_model,
                    json.dumps([source.to_dict() for source in sources], ensure_ascii=False),
                ),
            )
        return ChatMessageModel(
            id=message_id,
            chat_session_id=session_id,
            question=question,
            answer=answer,
            created_at=created_at,
            llm_model=llm_model,
            sources=sources,
        )

    def get_messages_by_url(self, owner: str, url_id: int, limit: int) -> list[ChatMessageModel]:
        """
        Lee los últimos mensajes de un dueño sobre una URL.

        Los mensajes con la misma fecha quedan en el orden en que se guardaron (rowid).

        Args:
            owner (str): Email del usuario o ID del visitante anónimo.
            url_id (int): ID de la URL en url.db.
            limit (int): Número máximo de mensajes.

        Returns:
            list[ChatMessageModel]: Mensajes del más antiguo al más reciente.
        """
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT m.id, m.chat_session_id, m.question, m.answer, m.created_at,
                       m.llm_model, m.sources
                FROM chat_messages m
                JOIN chat_sessions s ON s.id = m.chat_session_id
                WHERE s.owner = ? AND s.url_id = ?
                ORDER BY m.created_at DESC, m.rowid DESC
                LIMIT ?
                """,
                (owner, url_id, limit),
            ).fetchall()
        return [_to_message(row) for row in reversed(rows)]

    def delete_message_owner(self, message_id: str, owner: str) -> bool:
        """
        Borra un mensaje solo si pertenece a una sesión del dueño indicado.

        Args:
            message_id (str): ID del mensaje.
            owner (str): Email del usuario o ID del visitante anónimo.

        Returns:
            bool: True si se borró.
        """
        with self._connect() as conn:
            cursor = conn.execute(
                """
                DELETE FROM chat_messages
                WHERE id = ?
                  AND chat_session_id IN (SELECT id FROM chat_sessions WHERE owner = ?)
                """,
                (message_id, owner),
            )
            return cursor.rowcount > 0
