import logging
import urllib.error
import urllib.request
from typing import Optional
from urllib.parse import urlparse

from protego import Protego

from app.utils.network import UnsafeURLError, check_public_url

logger = logging.getLogger(__name__)

ROBOTS_TIMEOUT_S = 10


class _PublicRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Solo sigue redirecciones a direcciones públicas."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        """
        Comprueba que la redirección lleva a una dirección pública antes de seguirla.

        Args:
            req (Request): Petición original.
            fp (IO): Respuesta de la redirección.
            code (int): Código HTTP.
            msg (str): Mensaje HTTP.
            headers (Message): Cabeceras de la respuesta.
            newurl (str): URL de destino.

        Returns:
            Optional[Request]: La petición a la nueva URL.

        Raises:
            UnsafeURLError: Si el destino no es público.
        """
        check_public_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class RobotsRules:
    """
    Reglas de robots.txt de un sitio.

    Se interpretan con Protego, que sigue el RFC 9309: admite los comodines «*» y «$»
    y, si varias reglas coinciden, gana la más específica (y Allow en caso de empate).
    urllib.robotparser no hace ninguna de las dos cosas.
    """

    def __init__(
        self, parser: Optional[Protego] = None, allow_all: bool = False, reachable: bool = True
    ):
        """
        Prepara las reglas de un sitio.

        Args:
            parser (Optional[Protego]): Reglas del fichero.
            allow_all (bool): Sin ``parser``, si se permite todo o nada.
            reachable (bool): False si el sitio no respondió.
        """
        self._parser = parser
        self._allow_all = allow_all
        # False si no se pudo descargar el fichero porque el sitio no respondía
        self.reachable = reachable

    @classmethod
    def parse(cls, content: str) -> "RobotsRules":
        """
        Crea las reglas a partir del contenido de un robots.txt.

        Args:
            content (str): Contenido del fichero.

        Returns:
            RobotsRules: Las reglas.
        """
        return cls(Protego.parse(content))

    @classmethod
    def allow_everything(cls) -> "RobotsRules":
        """
        Crea unas reglas que lo permiten todo, como cuando el sitio no tiene robots.txt.

        Returns:
            RobotsRules: Las reglas.
        """
        return cls(allow_all=True)

    @classmethod
    def disallow_everything(cls) -> "RobotsRules":
        """
        Crea unas reglas que no permiten nada, como cuando robots.txt redirige a una red
        privada.

        Returns:
            RobotsRules: Las reglas.
        """
        return cls(allow_all=False)

    @classmethod
    def unreachable(cls) -> "RobotsRules":
        """
        Crea las reglas de un sitio que no respondía. Se prohíbe todo, aunque no lo diga su
        robots.txt.

        Returns:
            RobotsRules: Las reglas.
        """
        return cls(allow_all=False, reachable=False)

    def can_fetch(self, user_agent: str, url: str) -> bool:
        """
        Indica si el user agent puede rastrear la URL.

        Args:
            user_agent (str): User agent del rastreador.
            url (str): URL que se comprueba.

        Returns:
            bool: True si puede.
        """
        if self._parser is None:
            return self._allow_all
        return self._parser.can_fetch(url, user_agent)


def robots_origin(url: str) -> str:
    """
    Obtiene el origen de la URL, porque cada uno tiene su propio robots.txt.

    Args:
        url (str): URL de la página.

    Returns:
        str: Esquema y dominio.
    """
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}"


def load_robots(
    url: str,
    user_agent: str,
    timeout: float = ROBOTS_TIMEOUT_S,
    allow_private_networks: bool = False,
) -> RobotsRules:
    """
    Descarga y analiza el robots.txt del dominio de la URL, siguiendo el RFC 9309.

    Según el estándar:
    - 4xx (no existe, prohibido...): el fichero "no está disponible" y se permite todo.
    - 5xx, timeout o error de red: el sitio "no es alcanzable" y se prohíbe todo.

    Args:
        url (str): URL del sitio; solo se usan el esquema y el dominio.
        user_agent (str): User agent de las peticiones.
        timeout (float): Tiempo máximo, en segundos.
        allow_private_networks (bool): Permite que robots.txt redirija a una red privada o
            local; solo se usa en las pruebas.

    Returns:
        RobotsRules: Reglas del sitio.
    """
    robots_url = robots_origin(url) + "/robots.txt"
    try:
        request = urllib.request.Request(robots_url, headers={"User-Agent": user_agent})
        handlers = [] if allow_private_networks else [_PublicRedirectHandler()]
        with urllib.request.build_opener(*handlers).open(request, timeout=timeout) as response:
            return RobotsRules.parse(response.read().decode("utf-8", errors="ignore"))
    except urllib.error.HTTPError as e:
        if 400 <= e.code < 500:
            return RobotsRules.allow_everything()
        logger.warning("%s respondió %s; se prohíbe el rastreo", robots_url, e.code)
    except UnsafeURLError:
        logger.warning("%s redirige a una red privada o local; se prohíbe el rastreo", robots_url)
        return RobotsRules.disallow_everything()
    except Exception:
        logger.warning("No se pudo leer %s; se prohíbe el rastreo", robots_url, exc_info=True)
    return RobotsRules.unreachable()
