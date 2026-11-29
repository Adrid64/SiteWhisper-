"""Formulario de análisis, utilidades de URL y texto, y variables de entorno."""

import pytest

from app.config import require_env
from app.schemas.ingest_schema import IngestForm
from app.utils.text import split_into_chunks, strip_markdown
from app.utils.url import normalize_url


class TestUrlUtils:
    @pytest.mark.parametrize("url, expected", [
        ("HTTPS://A.com/Ruta", "https://a.com/Ruta"),
        ("https://a.com", "https://a.com/"),
        ("a.com/x#seccion", "http://a.com/x"),
        ("https://a.com:443/x", "https://a.com/x"),
        ("http://a.com:8080/x", "http://a.com:8080/x"),
        ("https://a.com/x?", "https://a.com/x"),
    ])
    def test_normalize_url(self, url, expected):
        """
        Las URLs se normalizan: esquema y dominio en minúsculas, sin ancla ni puerto por defecto.
        """
        assert normalize_url(url) == expected

    def test_trailing_slash_is_kept(self):
        """
        La barra final se conserva: /a y /a/ son URLs distintas para el servidor y para robots.txt.
        """
        assert normalize_url("https://a.com/eltiempo/") == "https://a.com/eltiempo/"
        assert normalize_url("https://a.com/eltiempo") == "https://a.com/eltiempo"

    def test_query_parameters_are_kept(self):
        """Los parámetros se conservan, en su orden: ?page=2 es otra página."""
        assert normalize_url("https://a.com/lista/?page=2&orden=precio#top") == "https://a.com/lista/?page=2&orden=precio"

    def test_tracking_parameters_are_removed(self):
        """Los parámetros de seguimiento se quitan: no cambian el contenido de la página."""
        url = "https://a.com/p?utm_source=news&id=5&fbclid=abc&UTM_Campaign=x"

        assert normalize_url(url) == "https://a.com/p?id=5"

    def test_encoded_characters_in_values_are_kept(self):
        """
        Un & codificado dentro de un valor sigue siendo parte del valor, no un parámetro nuevo.
        """
        assert normalize_url("https://a.com/b?q=a%26b&vacio=") == "https://a.com/b?q=a%26b&vacio="

    def test_invalid_port_does_not_fail(self):
        """Un puerto no válido no rompe la normalización: el rastreo dará después su error."""
        assert normalize_url("https://a.com:99999/x") == "https://a.com:99999/x"


class TestIngestForm:
    @staticmethod
    def form(**fields) -> IngestForm:
        """Formulario de análisis de una URL con esos campos."""
        return IngestForm(url="https://a.com/", **fields)

    def test_defaults_are_those_of_crawl_options(self):
        """Sin opciones, el rastreo usa la configuración por defecto: 2 niveles y 20 páginas."""
        form = self.form()

        assert (form.crawl_depth, form.max_pages, form.max_links_per_page) == (2, 20, 0)

    @pytest.mark.parametrize("value, expected", [(0, 1), (2, 2), (9, 3), ("x", 1), (None, 1)])
    def test_crawl_depth_is_clamped(self, value, expected):
        """
        La profundidad del formulario se limita entre 1 y 3, y los valores no válidos pasan a 1.
        """
        assert self.form(crawl_depth=value).crawl_depth == expected

    @pytest.mark.parametrize(
        "value, expected", [(7, 7), ("50", 50), (999, 200), (0, 1), ("x", 20), (None, 20)]
    )
    def test_max_pages_is_clamped(self, value, expected):
        """El máximo de páginas se limita entre 1 y 200, y los valores no válidos pasan a 20."""
        assert self.form(max_pages=value).max_pages == expected

    @pytest.mark.parametrize(
        "value, expected", [(5, 5), ("12", 12), (999, 200), (-3, 0), ("x", 0), (None, 0)]
    )
    def test_links_per_page_is_clamped(self, value, expected):
        """
        El máximo de enlaces por página se limita entre 0 y 200, y los valores no válidos pasan a 0
        (sin límite).
        """
        assert self.form(max_links_per_page=value).max_links_per_page == expected


class TestSplitIntoChunks:
    @staticmethod
    def chunk_words(text: str) -> list[list[str]]:
        """Palabras de cada fragmento en que se divide el texto."""
        return [chunk.split() for chunk in split_into_chunks(text)]

    def test_consecutive_chunks_share_the_overlap(self):
        """
        Dos fragmentos seguidos comparten las 30 últimas palabras del primero, y ninguno pasa de
        150.
        """
        chunks = self.chunk_words(" ".join(f"p{i}" for i in range(400)))

        assert all(len(chunk) <= 150 for chunk in chunks)
        for previous, current in zip(chunks, chunks[1:]):
            assert previous[-30:] == current[:30]

    def test_no_word_is_lost(self):
        """Juntando los fragmentos sin las palabras repetidas se obtiene el texto original."""
        words = [f"p{i}" for i in range(400)]

        chunks = self.chunk_words(" ".join(words))

        assert chunks[0] + [w for chunk in chunks[1:] for w in chunk[30:]] == words

    def test_no_chunk_is_contained_in_the_previous_one(self):
        """Si el texto acaba dentro del solapamiento, no se crea un último fragmento repetido."""
        assert len(split_into_chunks(" ".join(["palabra"] * 150))) == 1
        assert len(split_into_chunks(" ".join(["palabra"] * 270))) == 2

    def test_empty_text_has_no_chunks(self):
        """Un texto vacío o solo con espacios no genera fragmentos."""
        assert split_into_chunks("   \n ") == []


def test_strip_markdown():
    """Se quita el formato Markdown y queda el texto."""
    assert (
        strip_markdown("## Título\n**negrita**, *cursiva* y `código`")
        == "Título\nnegrita, cursiva y código"
    )


@pytest.mark.parametrize("text", ["usa max_links_per_page y __init__", "a * b * c", "2*3*4"])
def test_strip_markdown_keeps_names_and_operations(text):
    """Los guiones bajos de los nombres y los asteriscos sueltos no son formato: se conservan."""
    assert strip_markdown(text) == text


class TestRequireEnv:
    def test_returns_the_value(self, monkeypatch):
        """Una variable de entorno obligatoria que existe devuelve su valor."""
        monkeypatch.setenv("VARIABLE_DE_PRUEBA", "valor")

        assert require_env("VARIABLE_DE_PRUEBA") == "valor"

    def test_missing_variable_raises(self, monkeypatch):
        """Una variable de entorno obligatoria que falta da un error claro."""
        monkeypatch.delenv("VARIABLE_DE_PRUEBA", raising=False)

        with pytest.raises(RuntimeError):
            require_env("VARIABLE_DE_PRUEBA")
