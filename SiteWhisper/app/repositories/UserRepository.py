"""Usuarios y claves de API (auth.db)."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Optional

from app.db.connection import get_connection
from app.models.UserModel import APIKeyModel, UserModel


class UserRepository:
    """Usuarios y sus claves de API, en auth.db."""

    def __init__(self, db_path: Path):
        """
        Prepara el repositorio de usuarios.

        Args:
            db_path (Path): Fichero auth.db; si su carpeta no existe, se crea.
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
        """Crea las tablas de usuarios y de API keys si no existen. Se llama al arrancar."""
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    email TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    last_name TEXT,
                    profile_picture TEXT,
                    role TEXT DEFAULT 'user'
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS user_api_keys (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_email TEXT NOT NULL,
                    model_id TEXT NOT NULL,
                    api_key TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(user_email, model_id)
                )
                """
            )

    def create_user(
        self, name: str, email: str, password_hash: str, created_at: str
    ) -> Optional[UserModel]:
        """
        Guarda un usuario nuevo.

        Args:
            name (str): Nombre del usuario.
            email (str): Email del usuario.
            password_hash (str): Hash de la contraseña, ya calculado.
            created_at (str): Fecha de creación en ISO 8601.

        Returns:
            Optional[UserModel]: El usuario, o None si ya hay una cuenta con ese email.
        """
        try:
            with self._connect() as conn:
                cursor = conn.execute(
                    """
                    INSERT INTO users (name, email, password_hash, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (name, email, password_hash, created_at),
                )
        except sqlite3.IntegrityError:
            return None
        return UserModel(
            id=int(cursor.lastrowid),
            name=name,
            email=email,
            password_hash=password_hash,
            created_at=created_at,
        )

    def get_by_email(self, email: str) -> Optional[UserModel]:
        """
        Busca un usuario por su email.

        Args:
            email (str): Email del usuario.

        Returns:
            Optional[UserModel]: El usuario, o None si no existe.
        """
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, name, email, password_hash, created_at, last_name, profile_picture, role
                FROM users
                WHERE email = ?
                """,
                (email,),
            ).fetchone()

            if row is None:
                return None

            return UserModel(
                id=row["id"],
                name=row["name"],
                email=row["email"],
                password_hash=row["password_hash"],
                created_at=row["created_at"],
                last_name=row["last_name"],
                profile_picture=row["profile_picture"],
                role=row["role"] or "user",
            )

    def email_exists(self, email: str) -> bool:
        """
        Indica si ya hay una cuenta con ese email.

        Args:
            email (str): Email del usuario.

        Returns:
            bool: True si existe.
        """
        return self.get_by_email(email) is not None

    def set_role(self, email: str, role: str) -> None:
        """
        Cambia el rol de un usuario, por ejemplo a «admin».

        Args:
            email (str): Email del usuario.
            role (str): Rol nuevo.
        """
        with self._connect() as conn:
            conn.execute("UPDATE users SET role = ? WHERE email = ?", (role, email))

    def add_api_key(self, email: str, model_id: str, api_key: str, created_at: str) -> None:
        """
        Guarda la clave, ya cifrada, de un usuario para un modelo; sustituye la anterior.

        Args:
            email (str): Email del usuario.
            model_id (str): Identificador del modelo.
            api_key (str): Clave ya cifrada.
            created_at (str): Fecha de creación en ISO 8601.
        """
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO user_api_keys (user_email, model_id, api_key, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(user_email, model_id) DO UPDATE SET
                    api_key=excluded.api_key,
                    created_at=excluded.created_at
                """,
                (email, model_id, api_key, created_at)
            )

    def get_api_keys(self, email: str) -> list[APIKeyModel]:
        """
        Lee las claves de API del usuario, todavía cifradas. Las descifra ApiKeyService.

        Args:
            email (str): Email del usuario.

        Returns:
            list[APIKeyModel]: Claves cifradas del usuario.
        """
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT model_id, api_key, created_at
                FROM user_api_keys
                WHERE user_email = ?
                ORDER BY created_at DESC
                """,
                (email,)
            ).fetchall()

        return [
            APIKeyModel(
                model_id=row["model_id"], api_key=row["api_key"], created_at=row["created_at"]
            )
            for row in rows
        ]

    def update_user_profile(
        self, email: str, name: str, last_name: Optional[str], profile_picture: Optional[str]
    ) -> None:
        """
        Cambia el nombre, los apellidos y la foto de perfil del usuario.

        Args:
            email (str): Email del usuario.
            name (str): Nombre del usuario.
            last_name (Optional[str]): Apellidos, si los hay.
            profile_picture (Optional[str]): URL de la foto, si la hay.
        """
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE users
                SET name = ?, last_name = ?, profile_picture = ?
                WHERE email = ?
                """,
                (name, last_name, profile_picture, email)
            )

    def delete_api_key(self, email: str, model_id: str) -> None:
        """
        Borra la clave de API del usuario para un modelo.

        Args:
            email (str): Email del usuario.
            model_id (str): Identificador del modelo.
        """
        with self._connect() as conn:
            conn.execute(
                """
                DELETE FROM user_api_keys
                WHERE user_email = ? AND model_id = ?
                """,
                (email, model_id)
            )

