"""Fábrica de clientes LangChain para los modelos del catálogo."""

import os
from typing import Optional

from langchain_core.language_models.chat_models import BaseChatModel

from app.llm.catalog import DEFAULT_MODEL, PROVIDER_GOOGLE, PROVIDER_GROQ, SUPPORTED_MODELS
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_openai import ChatOpenAI

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
REQUEST_TIMEOUT_SECONDS = 30
MAX_RETRIES = 2

SERVER_API_KEY_ENV = "GEMINI_API_KEY"


class UnsupportedModelError(ValueError):
    """El modelo solicitado no está en el catálogo."""


class MissingAPIKeyError(ValueError):
    """No hay API key disponible para el modelo solicitado."""


def get_chat_model(model_id: str = DEFAULT_MODEL, api_key: Optional[str] = None) -> BaseChatModel:
    """
    Crea el cliente de LangChain del proveedor de un modelo del catálogo.

    La clave del servidor (variable de entorno) solo se usa para el modelo por defecto;
    cualquier otro modelo requiere la API key del usuario.

    Args:
        model_id (str): Identificador del modelo.
        api_key (Optional[str]): API key del usuario, si la hay.

    Returns:
        BaseChatModel: Cliente de LangChain del modelo.

    Raises:
        UnsupportedModelError: Si el modelo no está en el catálogo.
        MissingAPIKeyError: Si no hay API key utilizable para el modelo.
    """
    info = SUPPORTED_MODELS.get(model_id)
    if info is None:
        raise UnsupportedModelError(f"Modelo no soportado: {model_id}")

    final_key = api_key
    if not final_key:
        if model_id != DEFAULT_MODEL:
            raise MissingAPIKeyError(f"El modelo {model_id} requiere una API key propia")
        final_key = os.getenv(SERVER_API_KEY_ENV)
        if not final_key:
            raise MissingAPIKeyError(
                f"No hay API key configurada en la variable {SERVER_API_KEY_ENV}"
            )

    if info.provider == PROVIDER_GOOGLE:
        return ChatGoogleGenerativeAI(
            model=model_id,
            google_api_key=final_key,
            timeout=REQUEST_TIMEOUT_SECONDS,
            max_retries=MAX_RETRIES,
        )

    if info.provider == PROVIDER_GROQ:

        return ChatOpenAI(
            model=model_id,
            api_key=final_key,
            base_url=GROQ_BASE_URL,
            timeout=REQUEST_TIMEOUT_SECONDS,
            max_retries=MAX_RETRIES,
        )

    raise UnsupportedModelError(f"Proveedor no soportado: {info.provider}")
