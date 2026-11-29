"""KeywordSearchService: búsqueda BM25 sobre los fragmentos de ChromaDB en memoria."""

import pytest

from app.services.KeywordSearchService import KeywordSearchService

OWNER = "u@x.com"
VECTOR = [1.0, 0.0]


def add(store, texts, owner=OWNER, root_id=1):
    """Guarda unos fragmentos de un propietario y una fuente."""
    metadatas = [{"source": f"https://a.com/{i}"} for i in range(len(texts))]
    store.add(texts, [VECTOR] * len(texts), metadatas, owner, root_id, False)


def found(service, question, owner=OWNER, root_id=1, n=5) -> list[str]:
    """Textos de los fragmentos que encuentra BM25 para la pregunta."""
    return [chunk.text for chunk in service.search(question, owner, root_id, n)]


@pytest.fixture
def keyword_search(chunk_repo) -> KeywordSearchService:
    """Búsqueda BM25 sobre el repositorio de fragmentos en memoria."""
    return KeywordSearchService(chunk_repo)


TEXTS = [
    "Los envíos son gratuitos a toda España.",
    "El error REF-492-X indica que la tarjeta ha caducado.",
    "La garantía de los productos es de dos años.",
    "Nuestra tienda abre de lunes a viernes.",
]


def test_finds_exact_codes(chunk_repo, keyword_search):
    """Un código como REF-492-X encuentra el fragmento que lo contiene."""
    add(chunk_repo, TEXTS)

    assert found(keyword_search, "¿Qué significa el error REF-492-X?")[0] == TEXTS[1]


def test_ignores_accents_and_case(chunk_repo, keyword_search):
    """Las tildes y las mayúsculas no impiden encontrar la palabra."""
    add(chunk_repo, TEXTS)

    assert found(keyword_search, "GARANTIA") == [TEXTS[2]]


def test_finds_other_forms_of_the_same_word(chunk_repo, keyword_search):
    """Al reducir las palabras a su raíz, "envío" encuentra "envíos"."""
    add(chunk_repo, TEXTS)

    assert found(keyword_search, "¿Cuánto cuesta el envío?") == [TEXTS[0]]


def test_only_fragments_sharing_a_word_are_returned(chunk_repo, keyword_search):
    """No se devuelven fragmentos sin ninguna palabra en común con la pregunta."""
    add(chunk_repo, TEXTS)

    assert found(keyword_search, "horario del viernes") == [TEXTS[3]]


def test_question_with_only_stopwords_finds_nothing(chunk_repo, keyword_search):
    """Una pregunta hecha solo de palabras vacías ("de", "la", "que") no devuelve nada."""
    add(chunk_repo, TEXTS)

    assert found(keyword_search, "¿Qué es la de?") == []


def test_search_is_isolated_by_owner_and_root(chunk_repo, keyword_search):
    """Solo se busca en los fragmentos del dueño y del rastreo indicados."""
    add(chunk_repo, ["garantía propia"])
    add(chunk_repo, ["garantía de otro"], owner="otro@x.com")
    add(chunk_repo, ["garantía de otra web"], root_id=2)

    assert found(keyword_search, "garantía") == ["garantía propia"]


def test_root_without_fragments_finds_nothing(keyword_search):
    """Un rastreo sin fragmentos no da error: no devuelve nada."""
    assert found(keyword_search, "garantía") == []


def test_index_is_reused_while_fragments_do_not_change(chunk_repo, keyword_search, monkeypatch):
    """El índice se construye una vez y se reutiliza en las siguientes preguntas."""
    add(chunk_repo, TEXTS)
    calls = []
    original = chunk_repo.get_all
    monkeypatch.setattr(
        chunk_repo, "get_all", lambda *args: calls.append(args) or original(*args)
    )

    found(keyword_search, "garantía")
    found(keyword_search, "envíos")

    assert len(calls) == 1


def test_index_is_rebuilt_after_a_resync(chunk_repo, keyword_search):
    """Si los fragmentos cambian (resincronización), el índice se reconstruye."""
    add(chunk_repo, TEXTS)
    found(keyword_search, "garantía")

    chunk_repo.replace(
        ["Nueva garantía de tres años."], [VECTOR], [{"source": "https://a.com/"}], OWNER, 1, False
    )

    assert found(keyword_search, "garantía") == ["Nueva garantía de tres años."]
