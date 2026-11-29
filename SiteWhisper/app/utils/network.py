"""Protección contra SSRF: el rastreador solo descarga direcciones de internet.
"""

import asyncio
import ipaddress
import socket
from urllib.parse import urlparse

from aiohttp.abc import AbstractResolver, ResolveResult
from aiohttp.resolver import ThreadedResolver


class UnsafeURLError(Exception):
    """La URL apunta a una red privada o local, o no es una dirección web."""


def is_public_address(address: str) -> bool:
    """
    Indica si una IP es de internet: descarta loopback, redes privadas, link-local,
    0.0.0.0, multicast y demás rangos reservados.

    Args:
        address (str): Dirección IP.

    Returns:
        bool: True si es pública.
    """
    ip = ipaddress.ip_address(address.split("%")[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        # ::ffff:127.0.0.1 es la misma dirección que 127.0.0.1
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def _all_public(addresses: list) -> bool:
    """
    Indica si todas las direcciones resueltas son públicas.

    Args:
        addresses (list): Resultado de ``socket.getaddrinfo``.

    Returns:
        bool: True si lo son.
    """
    return all(is_public_address(info[4][0]) for info in addresses)


def _host_and_port(url: str) -> tuple[str, int]:
    """
    Extrae el host y el puerto de una URL.

    Args:
        url (str): URL que se comprueba.

    Returns:
        tuple[str, int]: Host y puerto.

    Raises:
        UnsafeURLError: Si no es http(s), no tiene host o el puerto no es válido.
    """
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise UnsafeURLError(url)
    try:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError as e:
        raise UnsafeURLError(url) from e
    return parsed.hostname, port


def check_public_url(url: str) -> None:
    """
    Versión síncrona de ensure_public_url, para el código que no es asíncrono.

    Args:
        url (str): URL que se comprueba.

    Raises:
        UnsafeURLError: Si no es http(s) o resuelve a una IP que no es pública.
    """
    host, port = _host_and_port(url)
    try:
        addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return
    if not _all_public(addresses):
        raise UnsafeURLError(url)


async def ensure_public_url(url: str) -> None:
    """
    Comprueba que la URL es http(s) y que su dominio solo resuelve a IPs públicas.

    Un dominio que no existe no se considera peligroso, porque el rastreo fallará después con
    su error normal.

    Args:
        url (str): URL que se comprueba.

    Raises:
        UnsafeURLError: Si no es http(s) o resuelve a una IP que no es pública.
    """
    host, port = _host_and_port(url)
    try:
        addresses = await asyncio.get_running_loop().getaddrinfo(
            host, port, type=socket.SOCK_STREAM
        )
    except socket.gaierror:
        return
    if not _all_public(addresses):
        raise UnsafeURLError(url)


class PublicResolver(AbstractResolver):
    """
    Resolvedor DNS para aiohttp que descarta las IPs que no son públicas.

    La comprobación se hace al conectar, así que también cubre las redirecciones
    y que el dominio cambie de IP entre la comprobación y la descarga (DNS rebinding).
    """

    def __init__(self):
        """Usa el resolvedor de aiohttp que consulta el DNS del sistema en otro hilo."""
        self._resolver = ThreadedResolver()

    async def resolve(
        self, host: str, port: int = 0, family: socket.AddressFamily = socket.AF_INET
    ) -> list[ResolveResult]:
        """
        Resuelve el host y se queda con las IP públicas.

        Args:
            host (str): Nombre que se resuelve.
            port (int): Puerto.
            family (socket.AddressFamily): Familia de direcciones.

        Returns:
            list[ResolveResult]: Direcciones públicas.

        Raises:
            OSError: Si no queda ninguna.
        """
        results = [
            r
            for r in await self._resolver.resolve(host, port, family)
            if is_public_address(r["host"])
        ]
        if not results:
            raise OSError(f"{host} no resuelve a ninguna dirección pública")
        return results

    async def close(self) -> None:
        """Cierra el resolvedor interno."""
        await self._resolver.close()
