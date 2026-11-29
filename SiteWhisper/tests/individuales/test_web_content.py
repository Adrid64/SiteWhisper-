"""Interpretación del resultado de crawl4ai: multimedia, título y tipo de enlace."""

from types import SimpleNamespace

import pytest

from app.utils.web_content import extract_title, is_media_url, summarize_media


class TestSummarizeMedia:
    def test_keeps_images_and_videos_with_alt_text(self):
        """Las imágenes y vídeos con texto alternativo se describen, cada uno con su tipo."""
        media = {
            "images": [{"alt": "Zapatillas rojas de running", "format": "jpg"}],
            "videos": [{"alt": "Tráiler de la película"}],
        }

        assert summarize_media(media).splitlines() == [
            "- Imagen: Zapatillas rojas de running",
            "- Vídeo: Tráiler de la película",
        ]

    def test_discards_items_without_alt_decorative_formats_and_duplicates(self):
        """
        Se descartan los elementos sin texto alternativo, los iconos (SVG, GIF, ICO) y los
        repetidos.
        """
        media = {
            "images": [
                {"alt": "", "format": "jpg"},
                {"alt": "Ver y modificar los datos en Wikidata", "format": "svg"},
                {"alt": "Portada del libro", "format": "jpg"},
                {"alt": "Portada   del libro", "format": "webp"},
            ],
            "videos": [{"alt": None, "src": "video.mp4"}],
        }

        assert summarize_media(media) == "- Imagen: Portada del libro"

    def test_is_limited_per_page(self):
        """Se describen como mucho 30 elementos por página."""
        media = {"images": [{"alt": f"Producto número {i}", "format": "jpg"} for i in range(100)]}

        assert len(summarize_media(media).splitlines()) == 30

    def test_empty_media(self):
        """Sin multimedia no se añade nada."""
        assert summarize_media({}) == ""


@pytest.mark.parametrize("url, expected", [
    ("https://a.com/foto.jpg", True),
    ("https://a.com/foto.JPG?w=300", True),
    ("https://a.com/video.mp4", True),
    ("https://a.com/doc.pdf", False),
    ("https://a.com/jpg-guia", False),
])
def test_is_media_url(url, expected):
    """
    Los ficheros multimedia se reconocen por su extensión, aunque lleven parámetros; los PDF no
    cuentan.
    """
    assert is_media_url(url) is expected


class TestExtractTitle:
    @staticmethod
    def result(metadata=None, html="", markdown=None):
        """Resultado de crawl4ai con esos metadatos, HTML y Markdown."""
        return SimpleNamespace(metadata=metadata, html=html, markdown=markdown)

    def test_prefers_metadata(self):
        """El título de los metadatos de crawl4ai tiene prioridad sobre el del HTML."""
        assert (
            extract_title(self.result({"title": " Hola "}, "<title>Otro</title>"), "x") == "Hola"
        )

    def test_unescapes_html_title(self):
        """Las entidades HTML del título se decodifican."""
        assert (
            extract_title(self.result({}, "<title>Preguntas &amp; respuestas</title>"), "x")
            == "Preguntas & respuestas"
        )

    def test_uses_first_markdown_line_when_there_is_no_title(self):
        """Sin título, se usa la primera línea con texto del contenido."""
        markdown = SimpleNamespace(raw_markdown="\n## Bienvenidos a la tienda\nTexto")

        assert extract_title(self.result(markdown=markdown), "x") == "Bienvenidos a la tienda"

    def test_falls_back_to_default(self):
        """Si no hay nada, se usa el valor por defecto."""
        assert extract_title(self.result(), "https://a.com/") == "https://a.com/"
