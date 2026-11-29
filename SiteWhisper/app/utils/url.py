"""Normalización de las URL y direcciones de la aplicación que dependen de ellas."""

from urllib.parse import parse_qsl, unquote, urlencode, urlparse, urlunparse

from app.config import DOCUMENTS_URL

# Parámetros que sirven para medir de dónde viene la visita
TRACKING_PARAMS = {"fbclid", "gclid", "msclkid", "yclid", "mc_cid", "mc_eid", "_ga", "ref_src"}

DEFAULT_PORTS = {"http": 80, "https": 443}


def is_document_url(url: str) -> bool:
    """
    Indica si la URL es la de un documento subido por un usuario, no la de una web.

    Args:
        url (str): URL que se comprueba.

    Returns:
        bool: True si es de un documento.
    """
    return url.startswith(f"{DOCUMENTS_URL}/")


def chat_url(url: str) -> str:
    """
    Construye la dirección de la pantalla del chat sobre una URL.

    Args:
        url (str): URL del chat.

    Returns:
        str: Dirección con la URL codificada.
    """
    return f"/chat?{urlencode({'url': url})}"


def site_key(url: str) -> str:
    """
    Obtiene el sitio de una URL, porque example.com y www.example.com son el mismo.

    Args:
        url (str): URL de la página.

    Returns:
        str: Dominio sin ``www.``.
    """
    return urlparse(url).netloc.removeprefix("www.")


def _is_tracking_param(name: str) -> bool:
    """
    Indica si un parámetro de la URL es de seguimiento (utm_* o de TRACKING_PARAMS).

    Args:
        name (str): Nombre del parámetro.

    Returns:
        bool: True si lo es.
    """
    return name.lower().startswith("utm_") or name.lower() in TRACKING_PARAMS


def normalize_url(url: str) -> str:
    """
    Normaliza una dirección web, con o sin esquema, para que la misma página tenga siempre la
    misma URL. Pasa a minúsculas el esquema y el dominio, y quita el puerto por defecto, el
    fragmento (#) y los parámetros de seguimiento.

    Args:
        url (str): Dirección con o sin esquema.

    Returns:
        str: URL normalizada.
    """
    url = url.strip()
    if is_document_url(url):
        return url
    if not url.lower().startswith(("http://", "https://")):
        url = "http://" + url

    parsed = urlparse(url)
    scheme = parsed.scheme.lower()
    netloc = parsed.netloc.lower()
    try:
        if parsed.port is not None and parsed.port == DEFAULT_PORTS.get(scheme):
            netloc = netloc.rsplit(":", 1)[0]
    except ValueError:
        # Puerto no válido: la URL se deja como está y el rastreo dará su error
        pass

    path = unquote(parsed.path) or "/"

    # Los valores se decodifican y se vuelven a codificar
    params = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if not _is_tracking_param(k)
    ]
    return urlunparse((scheme, netloc, path, "", urlencode(params), ""))
