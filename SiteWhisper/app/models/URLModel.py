from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from typing import Optional


@dataclass
class CrawlOptions:
    """Configuración con la que se rastreó una web, para repetirla al resincronizar."""
    max_depth: int = 2
    max_pages: int = 20
    max_links_per_page: int = 0
    describe_media: bool = False

    def to_json(self) -> str:
        """
        Convierte la configuración en JSON.

        Returns:
            str: JSON que se guarda en la columna crawl_options de url.db.
        """
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, data: str) -> CrawlOptions:
        """
        Crea la configuración a partir del JSON guardado en url.db.

        Args:
            data (str): JSON guardado en url.db.

        Returns:
            CrawlOptions: La configuración.
        """
        return cls(**json.loads(data))


@dataclass
class Page:
    """
    Página con texto de una web rastreada o de un documento. Es lo que después se divide en
    fragmentos.

    depth es su nivel en el rastreo (1 = la URL inicial) y parent_url es la página
    desde la que se llegó a ella.
    """
    url: str
    title: str
    content: str
    depth: int = 1
    parent_url: Optional[str] = None


@dataclass
class URLModel:
    """
    URL procesada, que puede ser una web rastreada, una de sus subpáginas o un documento
    subido.

    Guarda su posición en el rastreo (nivel y página padre) y su dueño, que es el email del
    usuario o el ID anónimo del visitante.
    """
    id: int
    owner: str
    url: str
    title: str
    created_at: str
    depth: int = 1
    parent_url: Optional[str] = None
    is_anonymous: bool = False
    synced_at: Optional[str] = None
    crawl_options: Optional[CrawlOptions] = None

    @property
    def last_synced_at(self) -> str:
        """
        Calcula la fecha del último rastreo.

        Returns:
            str: Fecha de la última resincronización o, si no la hay, la de creación.
        """
        return self.synced_at or self.created_at
