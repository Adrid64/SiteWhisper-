"""Lectura de cualquier tabla de una base de datos SQLite, para el panel de administración."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from app.db.connection import get_connection


class AdminRepository:
    """Lista las tablas de una base de datos SQLite y lee sus columnas y filas, sin cambiarlas."""

    def __init__(self, db_path: Path) -> None:
        """
        Prepara el acceso a una base de datos.

        Args:
            db_path (Path): Base de datos SQLite que se consulta.
        """
        self.db_path = db_path

    def exists(self) -> bool:
        """
        Indica si el fichero de la base de datos existe.

        Returns:
            bool: True si existe.
        """
        return self.db_path.exists()

    def _connect(self) -> sqlite3.Connection:
        """
        Obtiene la conexión SQLite de la petición actual.

        Returns:
            sqlite3.Connection: Conexión de la petición actual.
        """
        return get_connection(self.db_path)

    def list_tables(self) -> list[str]:
        """
        Lista las tablas de la base de datos.

        Returns:
            list[str]: Nombres de las tablas, en orden alfabético.
        """
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
                ORDER BY name ASC
                """
            ).fetchall()
        return [row["name"] for row in rows]

    def count_rows(self, table: str) -> int:
        """
        Cuenta las filas de una tabla.

        Args:
            table (str): Nombre de la tabla.

        Returns:
            int: Número de filas.

        Raises:
            ValueError: Si la tabla no existe.
        """
        self._validate_table(table)
        with self._connect() as conn:
            row = conn.execute(f"SELECT COUNT(*) AS count FROM {table}").fetchone()
        return int(row["count"]) if row else 0

    def get_columns(self, table: str) -> list[str]:
        """
        Lista las columnas de una tabla.

        Args:
            table (str): Nombre de la tabla.

        Returns:
            list[str]: Nombres de las columnas.

        Raises:
            ValueError: Si la tabla no existe.
        """
        self._validate_table(table)
        with self._connect() as conn:
            cols = conn.execute(f"PRAGMA table_info({table})").fetchall()
        return [col["name"] for col in cols]

    def get_rows(self, table: str, limit: int = 100) -> list[dict]:
        """
        Lee las últimas filas de una tabla, por rowid.

        Args:
            table (str): Nombre de la tabla.
            limit (int): Número máximo de filas.

        Returns:
            list[dict]: Filas como diccionarios.

        Raises:
            ValueError: Si la tabla no existe.
        """
        self._validate_table(table)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM {table} ORDER BY rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def _validate_table(self, table: str) -> None:
        """
        Comprueba que la tabla existe. El nombre de una tabla no puede ir como parámetro de la
        consulta, así que solo se admiten los de la base de datos, para evitar la inyección de
        SQL.

        Args:
            table (str): Nombre de la tabla.

        Raises:
            ValueError: Si la tabla no existe.
        """
        known = self.list_tables()
        if table not in known:
            raise ValueError(f"Tabla desconocida: '{table}'. Tablas válidas: {known}")
