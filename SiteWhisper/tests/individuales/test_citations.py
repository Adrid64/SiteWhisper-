"""Citas [n] de las respuestas: reconocimiento y conversión en enlaces."""

from app.models.RagModel import Source
from app.utils.citations import cited_numbers, link_citations, remove_citations, remove_footnotes

SOURCES = [Source(1, "https://a.com/", "Inicio"), Source(2, "https://a.com/precios", None)]


def link(number: int, url: str, title: str) -> str:
    """Enlace que debe generar una cita con esa fuente."""
    return (
        f'<a class="chat-citation" href="{url}" target="_blank" '
        f'rel="noopener noreferrer" title="{title}">[{number}]</a>'
    )


def test_remove_citations():
    """Al quitar las citas, el texto queda sin espacios antes del punto."""
    assert (
        remove_citations("Es una tienda [1]. Vende libros [2, 3] [4].")
        == "Es una tienda. Vende libros."
    )


def test_cited_numbers_expands_ranges():
    """Los números citados incluyen los de los rangos."""
    assert cited_numbers("A [1-3]. B [5, 7].") == {1, 2, 3, 5, 7}


def test_remove_footnotes_of_the_web():
    """Las notas al pie de una web, como las de Wikipedia, se quitan del texto."""
    text = "Tiene ocho planetas[6] y un cinturón[nota 2] de asteroides[cita requerida]."

    assert remove_footnotes(text) == "Tiene ocho planetas y un cinturón de asteroides."


class TestLinkCitations:
    def test_each_citation_links_to_its_source(self):
        """Cada cita [n] se convierte en un enlace a su fuente, con el título como descripción."""
        html = link_citations("Vende libros [1].", SOURCES)

        assert html == f"Vende libros {link(1, 'https://a.com/', 'Inicio')}."

    def test_grouped_citation_gets_one_link_per_source(self):
        """Una cita agrupada [1, 2] se muestra como [1][2], con un enlace a cada fuente."""
        html = link_citations("Precios [1, 2].", SOURCES)

        assert html == (
            f"Precios {link(1, 'https://a.com/', 'Inicio')}"
            f"{link(2, 'https://a.com/precios', 'https://a.com/precios')}."
        )

    def test_number_without_source_is_removed(self):
        """Un número que no corresponde a ninguna fuente se quita, junto con su espacio."""
        assert link_citations("Inventada [9].", SOURCES) == "Inventada."

    def test_consecutive_citations_are_merged_without_repeats(self):
        """Las citas seguidas se juntan en orden y sin números repetidos ni inventados."""
        html = link_citations("Precios [2][1] [2, 9].", SOURCES)

        assert html == (
            f"Precios {link(1, 'https://a.com/', 'Inicio')}"
            f"{link(2, 'https://a.com/precios', 'https://a.com/precios')}."
        )

    def test_same_citation_in_a_paragraph_is_shown_once_at_the_end(self):
        """Si varias frases seguidas de un párrafo citan lo mismo, la cita sale solo al final."""
        html = link_citations(
            "- Mercurio [1]\n- Venus [1]\n- Tierra [1]\n\nOtro párrafo [1]. Precios [2].", SOURCES
        )

        assert html == (
            f"- Mercurio\n- Venus\n- Tierra {link(1, 'https://a.com/', 'Inicio')}\n\n"
            f"Otro párrafo {link(1, 'https://a.com/', 'Inicio')}. "
            f"Precios {link(2, 'https://a.com/precios', 'https://a.com/precios')}."
        )

    def test_citation_range_links_each_source(self):
        """Un rango [1-2] enlaza cada fuente del rango."""
        html = link_citations("Todo [1-2].", SOURCES)

        assert html.count('class="chat-citation"') == 2

    def test_answer_text_is_escaped(self):
        """El texto de la respuesta se escapa: el LLM no puede inyectar HTML en la página."""
        html = link_citations("<script>alert(1)</script> [1]", SOURCES)

        assert "<script>" not in html
        assert html.startswith("&lt;script&gt;")

    def test_only_web_urls_are_linked(self):
        """Solo se enlazan URLs http(s): nunca se crea un enlace javascript:."""
        sources = [Source(1, "javascript:alert(1)", "Malicioso")]

        assert link_citations("Texto [1].", sources) == "Texto."

    def test_document_pages_are_linked(self):
        """Las citas a un documento subido enlazan a su página."""
        sources = [Source(1, "/documents/abc.pdf#page=3", "apuntes.pdf, p. 3")]

        html = link_citations("Texto [1].", sources)

        assert html == f"Texto {link(1, '/documents/abc.pdf#page=3', 'apuntes.pdf, p. 3')}."

    def test_source_title_is_escaped(self):
        """El título de la página se escapa dentro del atributo del enlace."""
        sources = [Source(1, "https://a.com/", 'Título "con" <comillas>')]

        html = link_citations("Texto [1].", sources)

        assert 'title="Título &#34;con&#34; &lt;comillas&gt;"' in html
