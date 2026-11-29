"""Traducciones de la interfaz (español e inglés) y el idioma de cada sesión."""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from fastapi.templating import Jinja2Templates

from app.config import APP_DIR

MESSAGES_PATH = APP_DIR / "locales" / "messages.json"
DEFAULT_LOCALE = "es"
SUPPORTED_LOCALES = {"es", "en"}


@lru_cache(maxsize=1)
def _load_messages() -> dict[str, dict[str, Any]]:
    """
    Carga las traducciones de cada idioma. El JSON se lee la primera vez y después se usa la
    caché.

    Returns:
        dict[str, dict[str, Any]]: Mensajes de cada idioma.
    """
    with MESSAGES_PATH.open("r", encoding="utf-8") as file:
        return json.load(file)


def normalize_locale(locale: str | None) -> str:
    """
    Reduce un código de idioma, como "es-ES", a uno soportado de dos letras.

    Args:
        locale (str | None): Código de idioma, si lo hay.

    Returns:
        str: Idioma soportado, o DEFAULT_LOCALE si no lo está.
    """
    if not locale:
        return DEFAULT_LOCALE
    short_locale = locale.split("-", 1)[0].lower()
    return short_locale if short_locale in SUPPORTED_LOCALES else DEFAULT_LOCALE


def get_locale(request_or_locale: Any) -> str:
    """
    Obtiene el idioma de una petición de FastAPI, guardado en su sesión, o de un código de
    idioma.

    Args:
        request_or_locale (Any): Petición o código de idioma.

    Returns:
        str: Idioma soportado, o DEFAULT_LOCALE si no lo está.
    """
    if isinstance(request_or_locale, str):
        return normalize_locale(request_or_locale)
    session = getattr(request_or_locale, "session", None)
    if isinstance(session, dict):
        return normalize_locale(session.get("lang"))
    return DEFAULT_LOCALE


def _lookup(locale: str, key: str) -> Any:
    """
    Busca una clave separada por puntos en las traducciones de un idioma.

    Args:
        locale (str): Idioma.
        key (str): Clave.

    Returns:
        Any: Su valor, o None si no existe.
    """
    value: Any = _load_messages().get(locale, {})
    for part in key.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


def translate(locale_or_request: Any, key: str, **params: Any) -> str:
    """
    Traduce una clave al idioma de la petición o al indicado, o al idioma por defecto si en ese
    no existe.

    Args:
        locale_or_request (Any): Petición o código de idioma.
        key (str): Clave separada por puntos, p. ej. "auth.errors.invalid".
        **params (Any): Valores que se sustituyen en los {} del texto.

    Returns:
        str: Texto traducido, o la propia clave si no existe.
    """
    value = _lookup(get_locale(locale_or_request), key)
    if value is None:
        value = _lookup(DEFAULT_LOCALE, key)
    if value is None:
        return key
    if params and isinstance(value, str):
        return value.format(**params)
    return str(value)


def register_template_helpers(templates: Jinja2Templates) -> None:
    """
    Registra las funciones t y current_lang para usarlas en las plantillas.

    Args:
        templates (Jinja2Templates): Plantillas de la aplicación.
    """
    templates.env.globals["t"] = translate
    templates.env.globals["current_lang"] = get_locale


def set_locale(request: Any, locale: str) -> None:
    """
    Guarda en la sesión el idioma elegido por el usuario.

    Args:
        request (Any): Petición actual.
        locale (str): Idioma elegido.
    """
    request.session["lang"] = normalize_locale(locale)
