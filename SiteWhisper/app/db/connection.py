"""
Gestiona las conexiones SQLite. Cada petición abre una por base de datos y las cierra al
terminar.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from pathlib import Path
from typing import Iterator

_local_connections: ContextVar[dict[str, sqlite3.Connection]] = ContextVar("local_connections")


def get_connection(db_path: Path) -> sqlite3.Connection:
    """
    Obtiene la conexión de la petición actual con una base de datos. Se abre la primera vez y
    se reutiliza durante el resto de la petición.

    Args:
        db_path (Path): Fichero de la base de datos.

    Returns:
        sqlite3.Connection: Conexión abierta.
    """
    key = str(db_path.resolve())

    try:
        conns = _local_connections.get()
    except LookupError:
        conns = {}
        _local_connections.set(conns)

    if key not in conns:
        conn = sqlite3.connect(db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row

        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=5000")

        conns[key] = conn

    return conns[key]


def close_all_request_connections() -> None:
    """Cierra todas las conexiones abiertas durante la petición actual."""
    try:
        conns = _local_connections.get()
    except LookupError:
        return

    for conn in conns.values():
        with suppress(sqlite3.Error):
            conn.close()
    conns.clear()


@contextmanager
def request_connections() -> Iterator[None]:
    """
    Marca el inicio y el final de una petición, o de una tarea fuera de ellas, como la limpieza
    periódica. Empieza sin conexiones abiertas y, al salir, cierra las que se hayan abierto.

    Yields:
        None: Nada: el bloque ``with`` se ejecuta con sus propias conexiones.
    """
    _local_connections.set({})
    try:
        yield
    finally:
        close_all_request_connections()


def placeholders(values: list) -> str:
    """
    Genera los marcadores de una cláusula IN.

    Args:
        values (list): Valores de la cláusula.

    Returns:
        str: Marcadores «?, ?, ?», uno por valor.
    """
    return ", ".join("?" * len(values))
