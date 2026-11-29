"""Formulario para analizar una web, con los límites de la configuración del rastreo."""

from typing import Any

from pydantic import BaseModel, HttpUrl, field_validator

from app.models.URLModel import CrawlOptions

# Límites de lo que se puede elegir en «Configuración del análisis»
MAX_CRAWL_DEPTH = 3
MAX_PAGES = 200
MAX_LINKS_PER_PAGE = 200

# Valores por defecto
DEFAULTS = CrawlOptions()


def _clamp(value: Any, low: int, high: int, fallback: int) -> int:
    """
    Convierte el valor en un entero dentro de un rango.

    Args:
        value (Any): Valor recibido.
        low (int): Mínimo.
        high (int): Máximo.
        fallback (int): Resultado si no es un número.

    Returns:
        int: Entero dentro del rango, o fallback.
    """
    try:
        return max(low, min(int(value), high))
    except (TypeError, ValueError):
        return fallback


class IngestForm(BaseModel):
    """
    Datos del formulario para analizar una web.

    Los números fuera de los límites se ajustan al más cercano en lugar de dar un error:
    el formulario ya los limita, así que solo llegan si se envían a mano.
    """

    url: HttpUrl
    crawl_depth: int = DEFAULTS.max_depth
    max_pages: int = DEFAULTS.max_pages
    max_links_per_page: int = DEFAULTS.max_links_per_page
    describe_media: bool = DEFAULTS.describe_media
    # Página desde la que se envía ("index" o "chat"), para mostrar allí los errores
    origin: str = "index"

    @field_validator("crawl_depth", mode="before")
    @classmethod
    def clamp_depth(cls, v: Any) -> int:
        """
        Ajusta la profundidad al rango de 1 a MAX_CRAWL_DEPTH.

        Args:
            v (Any): Profundidad recibida.

        Returns:
            int: Profundidad ajustada, o 1 si no es un número.
        """
        return _clamp(v, 1, MAX_CRAWL_DEPTH, fallback=1)

    @field_validator("max_pages", mode="before")
    @classmethod
    def clamp_max_pages(cls, v: Any) -> int:
        """
        Ajusta el máximo de páginas al rango de 1 a MAX_PAGES.

        Args:
            v (Any): Máximo recibido.

        Returns:
            int: Máximo ajustado, o el valor por defecto si no es un número.
        """
        return _clamp(v, 1, MAX_PAGES, fallback=DEFAULTS.max_pages)

    @field_validator("max_links_per_page", mode="before")
    @classmethod
    def clamp_links_per_page(cls, v: Any) -> int:
        """
        Ajusta el máximo de enlaces por página al rango de 0 a MAX_LINKS_PER_PAGE.

        Args:
            v (Any): Máximo recibido.

        Returns:
            int: Máximo ajustado, o 0 si no es un número.
        """
        # 0 significa sin límite
        return _clamp(v, 0, MAX_LINKS_PER_PAGE, fallback=0)
