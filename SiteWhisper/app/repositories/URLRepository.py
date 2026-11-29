from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Optional

from app.db.connection import get_connection, placeholders
from app.models.URLModel import CrawlOptions, URLModel

_COLUMNS = (
    "id, owner, url, title, created_at, depth, parent_url, is_anonymous, "
    "synced_at, crawl_options"
)


def _to_model(row: sqlite3.Row) -> URLModel:
    """
    Crea la URL a partir de una fila, con su configuración de rastreo si la tiene.

    Args:
        row (sqlite3.Row): Fila de urls.

    Returns:
        URLModel: La URL.
    """
    return URLModel(
        id=row["id"],
        owner=row["owner"],
        url=row["url"],
        title=row["title"],
        created_at=row["created_at"],
        depth=row["depth"],
        parent_url=row["parent_url"],
        is_anonymous=bool(row["is_anonymous"]),
        synced_at=row["synced_at"],
        crawl_options=CrawlOptions.from_json(row["crawl_options"])
        if row["crawl_options"]
        else None,
    )


class URLRepository:
    """Guarda en url.db las URLs procesadas: webs, sus subpáginas y documentos subidos."""

    def __init__(self, db_path: Path):
        """
        Prepara el repositorio de URLs.

        Args:
            db_path (Path): Fichero url.db; si su carpeta no existe, se crea.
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
        """Crea la tabla urls y su índice si no existen. Se llama al arrancar la aplicación."""
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS urls (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    owner TEXT NOT NULL,
                    url TEXT NOT NULL,
                    title TEXT,
                    created_at TEXT NOT NULL,
                    depth INTEGER NOT NULL DEFAULT 1,
                    parent_url TEXT,
                    is_anonymous INTEGER NOT NULL DEFAULT 0,
                    synced_at TEXT,
                    crawl_options TEXT,
                    UNIQUE(owner, url)
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_urls_owner ON urls(owner)")

    def create_url(
        self,
        owner: str,
        url: str,
        title: str,
        created_at: str,
        depth: int = 1,
        parent_url: Optional[str] = None,
        is_anonymous: bool = False,
    ) -> URLModel:
        """
        Crea el registro de una URL ya normalizada, si el dueño no la tiene.

        Args:
            owner (str): Email del usuario o ID del visitante anónimo.
            url (str): URL normalizada.
            title (str): Título de la página.
            created_at (str): Fecha de creación en ISO 8601.
            depth (int): Nivel en el rastreo (1 = raíz).
            parent_url (Optional[str]): Página desde la que se llegó a ella.
            is_anonymous (bool): Si el dueño es un visitante anónimo.

        Returns:
            URLModel: El registro nuevo o el que ya existía.
        """
        try:
            with self._connect() as conn:
                cursor = conn.execute(
                    """
                    INSERT INTO urls
                        (owner, url, title, created_at, depth, parent_url, is_anonymous)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (owner, url, title, created_at, depth, parent_url, int(is_anonymous)),
                )
                return URLModel(
                    id=int(cursor.lastrowid),
                    owner=owner,
                    url=url,
                    title=title,
                    created_at=created_at,
                    depth=depth,
                    parent_url=parent_url,
                    is_anonymous=is_anonymous,
                )
        except sqlite3.IntegrityError:
            return self.get_by_url(owner, url)

    def get_by_url(self, owner: str, url: str) -> Optional[URLModel]:
        """
        Busca una URL normalizada de un dueño.

        Args:
            owner (str): Email del usuario o ID del visitante anónimo.
            url (str): URL normalizada.

        Returns:
            Optional[URLModel]: El registro, o None si no la tiene.
        """
        with self._connect() as conn:
            row = conn.execute(
                f"SELECT {_COLUMNS} FROM urls WHERE owner = ? AND url = ?",
                (owner, url),
            ).fetchone()
            return _to_model(row) if row else None

    def get_by_id(self, url_id: int) -> Optional[URLModel]:
        """
        Busca una URL por su ID.

        Args:
            url_id (int): ID de la URL en url.db.

        Returns:
            Optional[URLModel]: El registro, o None si no existe.
        """
        with self._connect() as conn:
            row = conn.execute(f"SELECT {_COLUMNS} FROM urls WHERE id = ?", (url_id,)).fetchone()
            return _to_model(row) if row else None

    def get_by_ids(self, url_ids: list[int]) -> dict[int, URLModel]:
        """
        Busca varias URLs en una sola consulta, en lugar de hacer una por ID.

        Args:
            url_ids (list[int]): IDs de las URLs.

        Returns:
            dict[int, URLModel]: URLs indexadas por ID.
        """
        if not url_ids:
            return {}

        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT {_COLUMNS} FROM urls WHERE id IN ({placeholders(url_ids)})",
                url_ids,
            ).fetchall()
            return {row["id"]: _to_model(row) for row in rows}

    def transfer_to_user(self, url_id: int, user_email: str) -> None:
        """
        Pasa una URL de un visitante anónimo a un usuario registrado, conservando su ID.

        Args:
            url_id (int): ID de la URL en url.db.
            user_email (str): Email del nuevo dueño.
        """
        with self._connect() as conn:
            conn.execute(
                "UPDATE urls SET owner = ?, is_anonymous = 0 WHERE id = ?",
                (user_email, url_id),
            )

    def mark_synced(self, url_id: int, synced_at: str, crawl_options: CrawlOptions) -> None:
        """
        Guarda la fecha (ISO 8601) del último rastreo de una URL raíz y la configuración usada.

        Si la URL estaba registrada como subpágina de otro rastreo, pasa a ser raíz: así,
        al borrar aquel rastreo no se borra con él.

        Args:
            url_id (int): ID de la URL raíz.
            synced_at (str): Fecha del rastreo en ISO 8601.
            crawl_options (CrawlOptions): Configuración usada.
        """
        with self._connect() as conn:
            conn.execute(
                "UPDATE urls SET synced_at = ?, crawl_options = ?, depth = 1, parent_url = NULL "
                "WHERE id = ?",
                (synced_at, crawl_options.to_json(), url_id),
            )

    def delete_by_id(self, url_id: int) -> None:
        """
        Borra una URL por su ID.

        Args:
            url_id (int): ID de la URL en url.db.
        """
        with self._connect() as conn:
            conn.execute("DELETE FROM urls WHERE id = ?", (url_id,))

    def delete_by_root_url(self, owner: str, root_url: str) -> int:
        """
        Borra la URL raíz de un dueño y todas las subpáginas rastreadas a partir de ella.

        Args:
            owner (str): Email del usuario o ID del visitante anónimo.
            root_url (str): URL raíz.

        Returns:
            int: Número de registros borrados.
        """
        with self._connect() as conn:
            cursor = conn.execute(
                """
                WITH RECURSIVE descendants AS (
                    SELECT url FROM urls WHERE owner = ? AND url = ?
                    UNION ALL
                    SELECT u.url FROM urls u
                    INNER JOIN descendants d ON u.parent_url = d.url
                    WHERE u.owner = ?
                )
                DELETE FROM urls
                WHERE owner = ? AND url IN descendants
                """,
                (owner, root_url, owner, owner),
            )
            return cursor.rowcount

    def delete_anon_older_than(self, limit_date: str) -> int:
        """
        Borra las URLs de visitantes anónimos creadas antes de una fecha.

        Args:
            limit_date (str): Fecha límite en ISO 8601.

        Returns:
            int: Número de URLs borradas.
        """
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM urls WHERE is_anonymous = 1 AND created_at < ?",
                (limit_date,),
            )
            return cursor.rowcount
