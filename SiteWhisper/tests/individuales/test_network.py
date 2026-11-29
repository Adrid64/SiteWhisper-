"""Protección contra SSRF: solo se descargan direcciones de internet."""

import asyncio
import socket

import pytest

from app.utils import network
from app.utils.network import (
    PublicResolver,
    UnsafeURLError,
    check_public_url,
    ensure_public_url,
    is_public_address,
)


@pytest.mark.parametrize("address", [
    "127.0.0.1",          # loopback
    "10.0.0.5",           # red privada
    "172.18.0.2",         # red privada (la que usa Docker)
    "192.168.1.10",       # red privada doméstica
    "169.254.169.254",    # metadatos de las nubes
    "0.0.0.0",
    "100.64.0.1",         # CGNAT
    "224.0.0.1",          # multicast
    "::1",
    "fe80::1%eth0",       # link-local con interfaz
    "fc00::1",            # red privada IPv6
    "::ffff:127.0.0.1",   # IPv4 dentro de IPv6
])
def test_private_and_local_addresses_are_not_public(address):
    """Las IPs de loopback, redes privadas, link-local y rangos reservados no son públicas."""
    assert not is_public_address(address)


@pytest.mark.parametrize("address", ["8.8.8.8", "151.101.1.69", "2606:4700:4700::1111"])
def test_internet_addresses_are_public(address):
    """Las IPs de internet sí son públicas."""
    assert is_public_address(address)


@pytest.mark.parametrize("url", [
    "http://localhost/",
    "http://127.0.0.1:8000/api",
    "http://2130706433/",       # 127.0.0.1 escrito como número
    "http://0x7f.1/",           # 127.0.0.1 en hexadecimal abreviado
    "http://[::1]/",
    "http://169.254.169.254/latest/meta-data/",
    "ftp://8.8.8.8/fichero",    # esquema que no es web
    "http://8.8.8.8:99999/",    # puerto no válido
])
def test_urls_to_private_networks_are_rejected(url):
    """Se rechazan las URLs a redes locales, aunque la IP esté escrita de forma rebuscada."""
    with pytest.raises(UnsafeURLError):
        asyncio.run(ensure_public_url(url))
    with pytest.raises(UnsafeURLError):
        check_public_url(url)


def test_url_to_a_public_ip_is_accepted():
    """Una URL a una IP de internet se acepta."""
    asyncio.run(ensure_public_url("https://8.8.8.8/"))
    check_public_url("https://8.8.8.8/")


def test_unknown_domain_is_left_to_fail_later():
    """
    Un dominio que no existe no es peligroso: se deja pasar y el rastreo fallará con su error.
    """
    asyncio.run(ensure_public_url("https://no-existe.invalid/"))


def test_domain_with_one_private_address_is_rejected(monkeypatch):
    """Si un dominio resuelve a una IP pública y a otra privada, se rechaza."""
    def getaddrinfo(host, port, **kwargs):
        """DNS falso: el dominio resuelve a una IP pública y a otra privada."""
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 0, "", (ip, port))
            for ip in ("8.8.8.8", "10.0.0.5")
        ]

    monkeypatch.setattr(network.socket, "getaddrinfo", getaddrinfo)

    with pytest.raises(UnsafeURLError):
        check_public_url("https://mezcla.example/")


class TestPublicResolver:
    @staticmethod
    def resolve_with(monkeypatch, addresses: list[str]):
        """Resuelve un dominio con PublicResolver, haciendo que el DNS devuelva ``addresses``."""
        async def fake_resolve(self, host, port=0, family=socket.AF_INET):
            """DNS falso que devuelve las direcciones indicadas."""
            return [
                {
                    "hostname": host,
                    "host": ip,
                    "port": port,
                    "family": family,
                    "proto": 0,
                    "flags": 0,
                }
                for ip in addresses
            ]

        monkeypatch.setattr(network.ThreadedResolver, "resolve", fake_resolve)

        async def run():
            """Resuelve el dominio y cierra el resolvedor."""
            resolver = PublicResolver()
            try:
                return await resolver.resolve("web.example", 443)
            finally:
                await resolver.close()

        return asyncio.run(run())

    def test_private_addresses_are_dropped(self, monkeypatch):
        """Al conectar, el resolvedor descarta las IPs privadas y se queda con las públicas."""
        results = self.resolve_with(monkeypatch, ["10.0.0.5", "8.8.8.8"])

        assert [r["host"] for r in results] == ["8.8.8.8"]

    def test_only_private_addresses_fail_the_connection(self, monkeypatch):
        """Si el dominio solo resuelve a IPs privadas, la conexión falla."""
        with pytest.raises(OSError):
            self.resolve_with(monkeypatch, ["127.0.0.1"])
