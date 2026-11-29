"""RagService con un LLM falso: contexto, citas de fuentes, errores y streaming."""

import asyncio
from types import SimpleNamespace

import pytest

import app.services.RagService as rag_module
from app.i18n import translate
from app.models.RagModel import RagAnswer, RetrievedChunk, Source
from app.services.KeywordSearchService import KeywordSearchService
from app.services.RagService import RagService

OWNER = "u@x.com"
PAGE_URL = "https://a.com/"
PAGE_SOURCE = Source(number=1, url=PAGE_URL, title="Inicio")


class FakeLLM:
    """LLM que responde en streaming con los trozos de ``stream_parts``."""

    def __init__(self):
        """Por defecto responde «Hola mundo» en dos trozos."""
        self.stream_parts = ["Hola ", "mundo"]
        self.received = None

    async def astream(self, messages):
        """Guarda los mensajes recibidos y devuelve la respuesta por trozos."""
        self.received = messages
        for part in self.stream_parts:
            yield SimpleNamespace(content=part)


def use_llm(monkeypatch, get_model):
    """Hace que RagService obtenga el modelo de lenguaje con ``get_model``."""
    monkeypatch.setattr(rag_module, "get_chat_model", get_model)


@pytest.fixture
def llm(monkeypatch):
    """Modelo de lenguaje falso que usará RagService."""
    fake = FakeLLM()
    use_llm(monkeypatch, lambda model_id, api_key: fake)
    return fake


@pytest.fixture
def rag(chunk_repo, embeddings) -> RagService:
    """RagService con un fragmento guardado de la web de prueba."""
    chunk_repo.add(
        ["contexto de la web"],
        [[1.0, 0.0]],
        [{"source": PAGE_URL, "title": "Inicio"}],
        OWNER,
        1,
        False,
    )
    return RagService(chunk_repo, embeddings)


def collect(stream) -> list:
    """Todo lo que devuelve un generador asíncrono, en una lista."""
    async def run():
        """Recorre el generador asíncrono."""
        return [item async for item in stream]
    return asyncio.run(run())


def answer_of(rag, *args, **kwargs) -> RagAnswer:
    """Respuesta completa del streaming: el RagAnswer con el que termina."""
    return collect(rag.generate_answer_stream(*args, **kwargs))[-1]


class TestAnswer:
    def test_llm_receives_numbered_sources_history_and_question(self, rag, llm):
        """
        El LLM recibe las instrucciones con las fuentes numeradas, el historial y la pregunta, en
        ese orden.
        """
        history = [SimpleNamespace(question="antes", answer="respuesta anterior")]

        answer_of(rag, "¿Qué es?", OWNER, 1, "m", chat_history=history, lang="en")

        assert [type(m).__name__ for m in llm.received] == [
            "SystemMessage",
            "HumanMessage",
            "AIMessage",
            "HumanMessage",
        ]
        assert [m.content for m in llm.received[1:]] == ["antes", "respuesta anterior", "¿Qué es?"]
        expected_context = f"[1] Inicio ({PAGE_URL})\ncontexto de la web"
        assert llm.received[0].content == translate("en", "rag.system", context=expected_context)

    def test_previous_citations_are_removed_from_the_history(self, rag, llm):
        """
        Las citas de respuestas anteriores no se envían al LLM, porque su numeración ya no vale.
        """
        history = [
            SimpleNamespace(question="antes", answer="Es una tienda [1]. Vende libros [2, 3].")
        ]

        answer_of(rag, "¿Qué es?", OWNER, 1, "m", chat_history=history)

        assert llm.received[2].content == "Es una tienda. Vende libros."

    def test_cited_sources_are_returned(self, rag, llm):
        """La respuesta incluye las páginas que el LLM cita en el texto."""
        llm.stream_parts = ["Vende libros [1]."]

        answer = answer_of(rag, "¿Qué vende?", OWNER, 1, "m")

        assert answer.sources == [PAGE_SOURCE]

    @pytest.mark.parametrize("url_id", [None, 99])
    def test_without_fragments_asks_to_process_the_url_first(self, rag, llm, url_id):
        """Sin fragmentos de la URL no se llama al LLM y se pide procesarla primero."""
        answer = answer_of(rag, "q", OWNER, url_id, "m", lang="es")

        assert answer == RagAnswer(text=translate("es", "chat.first_process_url"))
        assert llm.received is None

    def test_provider_errors_do_not_leak_internal_details(self, rag, monkeypatch):
        """
        Los errores del proveedor se muestran solo por su tipo, sin datos internos ni fuentes.
        """

        def provider_error(model_id, api_key):
            """Modelo que falla con un mensaje que incluye un dato interno."""
            raise RuntimeError("clave-secreta-123 en la respuesta del proveedor")
        use_llm(monkeypatch, provider_error)

        answer = answer_of(rag, "q", OWNER, 1, "m")

        assert "RuntimeError" in answer.text
        assert "clave-secreta" not in answer.text
        assert answer.sources == []


class TestSources:
    def test_fragments_are_grouped_by_page_and_numbered_by_relevance(self):
        """
        Los fragmentos de una misma página forman una sola fuente, numerada por su primer
        fragmento.
        """
        chunks = [
            RetrievedChunk("a1", "https://a.com/a", "Página A"),
            RetrievedChunk("b1", "https://a.com/b", None),
            RetrievedChunk("a2", "https://a.com/a", "Página A"),
        ]

        context = rag_module.number_sources(chunks)

        assert context.sources == [
            Source(1, "https://a.com/a", "Página A"),
            Source(2, "https://a.com/b", None),
        ]
        assert context.text == (
            "[1] Página A (https://a.com/a)\na1\n\na2\n\n"
            "[2] https://a.com/b (https://a.com/b)\nb1"
        )

    def test_footnotes_of_the_web_are_not_in_the_context(self):
        """
        Las notas al pie de la web no llegan al LLM: se confundirían con los números de fuente.
        """
        chunks = [RetrievedChunk("Tiene ocho planetas[6].", "https://a.com/", "Inicio")]

        context = rag_module.number_sources(chunks)

        assert context.text == "[1] Inicio (https://a.com/)\nTiene ocho planetas."

    @pytest.mark.parametrize("answer, cited", [
        ("Uno [2]. Dos [1].", [1, 2]),
        ("Ambos [1, 2].", [1, 2]),
        ("Seguidos [2][1].", [1, 2]),
        ("Sin citas.", []),
        ("Inventada [9].", []),
    ])
    def test_cited_sources_are_extracted_from_the_answer(self, answer, cited):
        """Se reconocen las citas sueltas, agrupadas y seguidas, en orden de número."""
        sources = [Source(1, "https://a.com/a"), Source(2, "https://a.com/b")]

        result = rag_module.cited_sources(answer, sources)

        assert [source.number for source in result] == cited


class TestStream:
    def test_stream_yields_chunks_and_then_the_complete_answer(self, rag, llm):
        """
        El streaming devuelve los fragmentos en orden y, al final, la respuesta completa con sus
        fuentes.
        """
        llm.stream_parts = ["Vende ", "libros [1]."]

        items = collect(rag.generate_answer_stream("q", OWNER, 1, "m"))

        assert items[:-1] == ["Vende ", "libros [1]."]
        assert items[-1] == RagAnswer(text="Vende libros [1].", sources=[PAGE_SOURCE])


class TestHybridSearch:
    CODE = "El error REF-492-X indica que la tarjeta ha caducado."

    @pytest.fixture
    def store(self, chunk_repo):
        """Muchos fragmentos con el mismo vector y uno solo con el código buscado."""
        texts = [f"Texto genérico número {i}" for i in range(40)] + [self.CODE]
        metadatas = [{"source": f"https://a.com/{i}"} for i in range(len(texts))]
        chunk_repo.add(texts, [[1.0, 0.0]] * len(texts), metadatas, OWNER, 1, False)
        return chunk_repo

    def test_exact_match_reaches_the_context(self, store, embeddings):
        """Con búsqueda híbrida, el fragmento con el código exacto llega al contexto aunque
        la búsqueda por vectores no lo distinga de los demás."""
        rag = RagService(store, embeddings, KeywordSearchService(store))

        chunks = rag.retrieve_chunks("¿Qué es el error REF-492-X?", OWNER, 1)

        assert self.CODE in [chunk.text for chunk in chunks][:2]
        assert len(chunks) == rag_module.N_CONTEXT_CHUNKS
