"""ChunkRepository sobre una colección de ChromaDB en memoria."""

import pytest

import app.repositories.ChunkRepository as chunk_module
from tests.helpers import found_texts

VECTOR = [1.0, 0.0]


def add(store, owner, root_id, texts, is_anonymous=False, extra_meta=None):
    """Guarda unos fragmentos de un propietario y una fuente."""
    metadatas = [
        {"source": "https://a.com/", "chunk_index": i, **(extra_meta or {})}
        for i in range(len(texts))
    ]
    store.add(texts, [VECTOR] * len(texts), metadatas, owner, root_id, is_anonymous)


def test_add_in_several_batches_and_search(chunk_repo):
    """Los fragmentos se guardan en varios lotes y se encuentran todos al buscar."""
    add(chunk_repo, "u@x", 1, ["a", "b", "c", "d", "e"])

    found = found_texts(chunk_repo, "u@x", 1)

    assert found == ["a", "b", "c", "d", "e"]


def test_search_is_isolated_by_owner_and_root(chunk_repo):
    """La búsqueda solo devuelve fragmentos del dueño y del rastreo indicados."""
    add(chunk_repo, "u@x", 1, ["mio"])
    add(chunk_repo, "otro@x", 1, ["de otro"])
    add(chunk_repo, "u@x", 2, ["otra web"])

    found = found_texts(chunk_repo, "u@x", 1)

    assert found == ["mio"]


def test_search_returns_the_page_of_each_fragment(chunk_repo):
    """Cada fragmento encontrado indica la página de la que procede y su título."""
    add(chunk_repo, "u@x", 1, ["texto"], extra_meta={"title": "Portada"})

    [chunk] = chunk_repo.search(VECTOR, "u@x", 1, 10)

    assert (chunk.text, chunk.url, chunk.title) == ("texto", "https://a.com/", "Portada")


def test_none_metadata_values_are_accepted(chunk_repo):
    """
    Los metadatos con valor None se descartan en lugar de hacer fallar a ChromaDB, que no los
    admite.
    """
    add(chunk_repo, "u@x", 1, ["a"], extra_meta={"parent_url": None})

    assert chunk_repo.exists("u@x", 1)


@pytest.mark.parametrize("owner, root_id, expected", [
    ("u@x", 1, True),
    ("u@x", 2, False),
    ("otro@x", 1, False),
])
def test_exists_distinguishes_owner_and_root(chunk_repo, owner, root_id, expected):
    """exists solo encuentra fragmentos del dueño y del rastreo indicados."""
    add(chunk_repo, "u@x", 1, ["a"])

    assert chunk_repo.exists(owner, root_id) is expected


def test_reassign_changes_owner_and_root(chunk_repo):
    """Reasignar cambia el dueño y la URL raíz de todos los fragmentos de un rastreo."""
    add(chunk_repo, "anon-1", 1, ["a", "b", "c"], is_anonymous=True)

    reassigned = chunk_repo.reassign("anon-1", "u@x", 1, 7)

    assert reassigned == 3
    assert not chunk_repo.exists("anon-1", 1)
    assert found_texts(chunk_repo, "u@x", 7) == ["a", "b", "c"]


def test_delete_only_that_root(chunk_repo):
    """Borrar un rastreo no afecta a los demás del mismo dueño."""
    add(chunk_repo, "u@x", 1, ["a"])
    add(chunk_repo, "u@x", 2, ["b"])

    chunk_repo.delete("u@x", 1)

    assert not chunk_repo.exists("u@x", 1)
    assert chunk_repo.exists("u@x", 2)


def test_delete_expired_anon_keeps_recent_and_registered(chunk_repo, monkeypatch):
    """
    Solo se borran los fragmentos anónimos caducados; los recientes y los de usuarios se conservan.
    """
    monkeypatch.setattr(chunk_module, "_now", lambda: 1_000)
    add(chunk_repo, "anon-1", 1, ["viejo"], is_anonymous=True)
    add(chunk_repo, "u@x", 2, ["usuario"])
    # Una hora después
    monkeypatch.setattr(chunk_module, "_now", lambda: 1_000 + 3600)
    add(chunk_repo, "anon-2", 3, ["reciente"], is_anonymous=True)

    deleted = chunk_repo.delete_expired_anon(max_age_seconds=60)

    assert deleted == 1
    assert not chunk_repo.exists("anon-1", 1)
    assert chunk_repo.exists("anon-2", 3)
    assert chunk_repo.exists("u@x", 2)


class FailingCollection:
    """Colección que falla al añadir el lote indicado, como si ChromaDB se cayera a mitad."""

    def __init__(self, collection, fail_on_batch: int):
        """Envuelve la colección real y falla al guardar el lote número ``fail_on_batch``."""
        self._collection = collection
        self._fail_on_batch = fail_on_batch
        self._batches = 0

    def add(self, **kwargs):
        """Guarda el lote en la colección real, salvo el que debe fallar."""
        self._batches += 1
        if self._batches == self._fail_on_batch:
            raise RuntimeError("ChromaDB no responde")
        self._collection.add(**kwargs)

    def __getattr__(self, name):
        """El resto de operaciones van a la colección real."""
        return getattr(self._collection, name)


def test_failed_add_leaves_no_fragments(chunk_repo):
    """Si falla un lote a mitad, se quitan los lotes ya guardados: no quedan fragmentos sueltos."""
    chunk_repo._collection = FailingCollection(chunk_repo._collection, fail_on_batch=2)

    with pytest.raises(RuntimeError):
        add(chunk_repo, "u@x", 1, ["a", "b", "c", "d"])

    assert found_texts(chunk_repo, "u@x", 1) == []


def test_replace_swaps_the_fragments_of_that_root(chunk_repo):
    """Sustituir un rastreo deja solo sus fragmentos nuevos, sin tocar los de otras webs."""
    add(chunk_repo, "u@x", 1, ["viejo 1", "viejo 2", "viejo 3"])
    add(chunk_repo, "u@x", 2, ["otra web"])

    chunk_repo.replace(["nuevo"], [VECTOR], [{"source": "https://a.com/"}], "u@x", 1, False)

    assert found_texts(chunk_repo, "u@x", 1) == ["nuevo"]
    assert found_texts(chunk_repo, "u@x", 2) == ["otra web"]


def test_failed_replace_keeps_the_previous_fragments(chunk_repo):
    """Si la sustitución falla, el rastreo conserva sus fragmentos anteriores."""
    add(chunk_repo, "u@x", 1, ["viejo"])
    chunk_repo._collection = FailingCollection(chunk_repo._collection, fail_on_batch=2)

    with pytest.raises(RuntimeError):
        chunk_repo.replace(
            ["n1", "n2", "n3"], [VECTOR] * 3, [{"source": "https://a.com/"}] * 3, "u@x", 1, False
        )

    assert found_texts(chunk_repo, "u@x", 1) == ["viejo"]
