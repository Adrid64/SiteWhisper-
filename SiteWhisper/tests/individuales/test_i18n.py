"""Traducciones: ficheros de mensajes, función translate y textos de las plantillas."""

import json
import re
from html.parser import HTMLParser

import pytest

from app.config import APP_DIR
from app.i18n import translate

LANGUAGES = ("es", "en")
TEMPLATES = sorted((APP_DIR / "templates").glob("*.html"))

# Textos que no se traducen a propósito: la marca, el nombre de cada idioma en su propia
# lengua y el formato de ejemplo de una API key
UNTRANSLATED = {"SiteWhisper", "Español", "English", "URL", "sk-..."}


def messages() -> dict:
    """Contenido del fichero de traducciones."""
    return json.loads((APP_DIR / "locales" / "messages.json").read_text(encoding="utf-8"))


def lookup(tree: dict, key: str):
    """Texto de una clave con puntos (p. ej. «chat.first_process_url»), o None si no existe."""
    for part in key.split("."):
        tree = tree.get(part) if isinstance(tree, dict) else None
    return tree


def keys(tree: dict, prefix: str = ""):
    """Todas las claves del árbol de traducciones, con sus niveles separados por puntos."""
    for key, value in tree.items():
        if isinstance(value, dict):
            yield from keys(value, f"{prefix}{key}.")
        else:
            yield f"{prefix}{key}"


class HardcodedTextFinder(HTMLParser):
    """Encuentra textos visibles y atributos de texto que no pasan por t() en una plantilla."""

    ATTRIBUTES = {"title", "alt", "placeholder", "aria-label"}

    def __init__(self):
        """Empieza sin textos encontrados y fuera de cualquier script o estilo."""
        super().__init__()
        self.found: list[str] = []
        self._in_script = False

    @staticmethod
    def _is_text(value: str) -> bool:
        """Indica si el valor, sin las expresiones de Jinja, es texto visible para el usuario."""
        without_jinja = re.sub(r"\{\{.*?\}\}|\{%.*?%\}|\{#.*?#\}", "", value, flags=re.S).strip()
        if without_jinja in UNTRANSLATED or re.fullmatch(r"[a-z0-9_-]+", without_jinja):

            return False
        return bool(re.search(r"[A-Za-zÁÉÍÓÚáéíóúñ]{2,}", without_jinja))

    def handle_starttag(self, tag, attrs):
        """Anota los atributos visibles (title, alt, placeholder, aria-label) sin traducir."""
        self._in_script = tag in ("script", "style")
        for name, value in attrs:
            if name in self.ATTRIBUTES and value and self._is_text(value):
                self.found.append(f'<{tag} {name}="{value}">')

    def handle_endtag(self, tag):
        """Marca el final de un bloque de script o de estilo."""
        if tag in ("script", "style"):
            self._in_script = False

    def handle_data(self, data):
        """Anota el texto visible escrito sin traducir, fuera de los scripts y estilos."""
        if not self._in_script and self._is_text(data):
            self.found.append(" ".join(data.split()))


def test_both_languages_have_the_same_keys():
    """Español e inglés tienen exactamente las mismas claves de traducción."""
    all_messages = messages()

    assert set(keys(all_messages["es"])) == set(keys(all_messages["en"]))


@pytest.mark.parametrize("template", TEMPLATES, ids=lambda p: p.name)
def test_every_key_used_in_a_template_exists(template):
    """Todas las claves que usa una plantilla existen en los dos idiomas."""
    used = set(re.findall(r"t\(\s*request\s*,\s*'([^']+)'", template.read_text(encoding="utf-8")))

    missing = [key for key in used for lang in LANGUAGES if lookup(messages()[lang], key) is None]

    assert missing == []


@pytest.mark.parametrize("template", TEMPLATES, ids=lambda p: p.name)
def test_templates_have_no_untranslated_text(template):
    """Las plantillas no tienen textos visibles escritos directamente: todo pasa por t()."""
    finder = HardcodedTextFinder()

    finder.feed(template.read_text(encoding="utf-8"))

    assert finder.found == []


def test_parameters_are_replaced():
    """Las traducciones sustituyen sus parámetros por los valores indicados."""
    message = translate("en", "profile.errors.too_large", max_mb=2)

    assert "2 MB" in message
    assert "{max_mb}" not in message


def test_parameter_values_with_braces_are_shown_as_they_are():
    """Un valor con llaves se muestra tal cual, sin duplicarlas."""
    assert translate("es", "chat.internal_error", error="{detalle}") == "Error interno: {detalle}"


def test_unknown_language_falls_back_to_spanish():
    """Un idioma sin traducciones usa los textos en español."""
    assert translate("fr", "index.error_robots") == translate("es", "index.error_robots")


def test_unknown_key_returns_the_key():
    """Una clave que no existe se devuelve tal cual, para que se note el error."""
    assert translate("es", "clave.inexistente") == "clave.inexistente"
