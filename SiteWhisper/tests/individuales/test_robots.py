"""Lectura de robots.txt según el RFC 9309."""

import pytest

from app.utils.robots import RobotsRules, load_robots, robots_origin

RULES = b"User-agent: *\nDisallow: /privado/\n"

# Fragmento real del robots.txt de elcomercio.es: el grupo genérico y uno para bots de IA
ELCOMERCIO = """
User-agent: *
Disallow: */prensa/
Disallow: /*preview.html
Allow: /eltiempo/principado-de-asturias/
Disallow: */gl-d$
Disallow: /eltiempo/
Disallow: /hemeroteca/*.html?*

User-agent: GPTBot
User-agent: ClaudeBot
Disallow: /
"""


class TestRfc9309Rules:
    """Interpretación de las reglas según el RFC 9309."""

    @pytest.fixture
    def rules(self):
        """Reglas del robots.txt de elcomercio.es."""
        return RobotsRules.parse(ELCOMERCIO)

    def can(self, rules, path, agent="*"):
        """Indica si las reglas permiten a ese agente rastrear esa ruta de elcomercio.es."""
        return rules.can_fetch(agent, "https://www.elcomercio.es" + path)

    def test_the_most_specific_rule_wins(self, rules):
        """
        Si coinciden un Allow y un Disallow, gana el más largo, esté donde esté en el fichero.
        """
        assert self.can(rules, "/eltiempo/principado-de-asturias/oviedo.html")

    def test_wildcards(self, rules):
        """«*» equivale a cualquier secuencia de caracteres."""
        assert not self.can(rules, "/deportes/prensa/noticia.html")
        assert not self.can(rules, "/hemeroteca/2020.html?pagina=2")
        assert self.can(rules, "/hemeroteca/2020.html")

    def test_allow_and_disallow_everything(self):
        """Las reglas que lo permiten todo y las que no permiten nada se comportan así."""
        url = "https://a.com/x"
        assert RobotsRules.allow_everything().can_fetch("*", url)
        assert not RobotsRules.disallow_everything().can_fetch("*", url)


def test_each_scheme_and_domain_is_a_different_origin():
    """Cada combinación de esquema y dominio tiene su propio robots.txt."""
    assert robots_origin("https://a.com/x/y?z=1") == "https://a.com"
    assert robots_origin("https://www.a.com/") != robots_origin("https://a.com/")


def robots_for(site, status, body=RULES, timeout=2):
    """Reglas que se leen cuando el robots.txt del sitio responde con ``status`` y ``body``."""
    site.routes["/robots.txt"] = (status, "text/plain", body)
    return load_robots(site.url + "/cualquier/pagina", "test-agent", timeout=timeout)


def test_follows_rules_when_available(local_site):
    """Si robots.txt existe, se respetan sus reglas."""
    robots = robots_for(local_site, 200)

    assert robots.can_fetch("*", local_site.url + "/pagina")
    assert not robots.can_fetch("*", local_site.url + "/privado/x")


@pytest.mark.parametrize("status", [401, 403, 404])
def test_4xx_means_unavailable_and_allows_everything(local_site, status):
    """Un error 4xx significa que no hay robots.txt y se permite todo (RFC 9309)."""
    robots = robots_for(local_site, status)

    assert robots.can_fetch("*", local_site.url + "/privado/x")


@pytest.mark.parametrize("status", [500, 503])
def test_5xx_means_unreachable_and_disallows_everything(local_site, status):
    """Un error 5xx significa que el sitio no está disponible y no se permite nada (RFC 9309)."""
    robots = robots_for(local_site, status)

    assert not robots.can_fetch("*", local_site.url + "/pagina")
    assert not robots.reachable


def test_timeout_disallows_everything(local_site):
    """Si robots.txt no responde a tiempo, no se permite nada."""
    robots = robots_for(local_site, "timeout", timeout=1)

    assert not robots.can_fetch("*", local_site.url + "/pagina")
    assert not robots.reachable


def test_rules_that_disallow_do_not_mean_unreachable(local_site):
    """Un sitio que responde y prohíbe el rastreo no se confunde con uno que no responde."""
    robots = robots_for(local_site, 200, b"User-agent: *\nDisallow: /\n")

    assert not robots.can_fetch("*", local_site.url + "/pagina")
    assert robots.reachable


def test_uses_the_domain_of_any_url(local_site):
    """robots.txt se pide a la raíz del dominio, sea cual sea la URL."""
    robots_for(local_site, 200)

    assert local_site.hits == ["/robots.txt"]


class TestRedirects:
    @pytest.fixture
    def redirecting_site(self, local_site):
        """robots.txt redirige a otra ruta del mismo servidor local (una red privada)."""
        local_site.routes["/robots.txt"] = (
            302,
            "text/plain",
            b"",
            {"Location": local_site.url + "/reglas"},
        )
        local_site.routes["/reglas"] = (200, "text/plain", RULES)
        return local_site

    def test_redirect_to_a_private_network_is_not_followed(self, redirecting_site):
        """
        Si robots.txt redirige a una red privada, no se sigue la redirección y se prohíbe todo.
        """
        robots = load_robots(redirecting_site.url + "/", "test-agent", timeout=2)

        assert "/reglas" not in redirecting_site.hits
        assert not robots.can_fetch("*", redirecting_site.url + "/pagina")

    def test_redirects_are_followed_when_private_networks_are_allowed(self, redirecting_site):
        """En pruebas con redes privadas permitidas, la redirección se sigue con normalidad."""
        robots = load_robots(
            redirecting_site.url + "/", "test-agent", timeout=2, allow_private_networks=True
        )

        assert robots.can_fetch("*", redirecting_site.url + "/pagina")
        assert not robots.can_fetch("*", redirecting_site.url + "/privado/x")
