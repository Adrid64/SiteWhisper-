"""Configuración de la aplicación: rutas de datos y variables de entorno."""

import os
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent

CHAT_DB = APP_DIR / "chat.db"
URL_DB = APP_DIR / "url.db"
USERS_DB = APP_DIR / "auth.db"

PROFILE_UPLOADS_DIR = APP_DIR / "static" / "uploads" / "profiles"
PROFILE_UPLOADS_URL = "/static/uploads/profiles"

# Los documentos se guardan fuera de static
DOCUMENTS_DIR = APP_DIR / "uploads" / "documents"
DOCUMENTS_URL = "/documents"

EMBEDDING_MODEL = "intfloat/multilingual-e5-small"

CHROMA_COLLECTION = "sitewhisper_intfloat_multilingual-e5-small"

CHROMA_HOST = os.getenv("CHROMA_HOST", "chromadb")
CHROMA_PORT = int(os.getenv("CHROMA_PORT", "8000"))

# HTTPS_ONLY=1 en producción: la cookie de sesión solo se envía por HTTPS. En local y en los
# tests la aplicación va por http, así que está desactivado por defecto.
HTTPS_ONLY = os.getenv("HTTPS_ONLY") == "1"

ANON_RETENTION_HOURS = 24
ANON_CLEANUP_INTERVAL_SECONDS = 3600


def require_env(name: str) -> str:
    """
    Lee una variable de entorno obligatoria.

    Args:
        name (str): Nombre de la variable.

    Returns:
        str: Su valor.

    Raises:
        RuntimeError: Si falta o está vacía.
    """
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Falta la variable de entorno obligatoria {name}")
    return value
