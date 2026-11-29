"""Modelos de lenguaje que admite la aplicación, el proveedor de cada uno y el de por defecto.

"""

from dataclasses import dataclass

DEFAULT_MODEL = "gemini-2.5-flash"

PROVIDER_GOOGLE = "google"
PROVIDER_GROQ = "groq"


@dataclass(frozen=True)
class ModelInfo:
    """Descripción de un modelo disponible para el usuario."""
    label: str
    provider: str


SUPPORTED_MODELS: dict[str, ModelInfo] = {
    "gemini-3.7-flash": ModelInfo("Google Gemini 3.7 Flash", PROVIDER_GOOGLE),
    "gemini-2.5-flash": ModelInfo("Google Gemini 2.5 Flash", PROVIDER_GOOGLE),
    "gemini-3.1-pro-preview": ModelInfo("Google Gemini 3.1 Pro (preview)", PROVIDER_GOOGLE),
    "gemini-2.5-flash-lite": ModelInfo("Google Gemini 2.5 Flash Lite", PROVIDER_GOOGLE),
    "openai/gpt-oss-20b": ModelInfo("Groq: OpenAI GPT-OSS 20B", PROVIDER_GROQ),
}


def is_supported_model(model_id: str | None) -> bool:
    """
    Indica si el identificador corresponde a un modelo del catálogo.

    Args:
        model_id (str | None): Identificador del modelo, si lo hay.

    Returns:
        bool: True si está en el catálogo.
    """
    return bool(model_id) and model_id in SUPPORTED_MODELS
