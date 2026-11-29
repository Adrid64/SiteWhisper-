"""EmbeddingsService con un modelo falso."""

import pytest

import app.services.EmbeddingsService as embeddings_module


class FakeSentenceTransformer:
    """Registra lo que se le pide vectorizar en lugar de cargar un modelo real."""

    def __init__(self, model_name: str):
        """Guarda el nombre del modelo pedido y las llamadas que recibe."""
        self.model_name = model_name
        self.calls = []

    def encode(self, texts, normalize_embeddings=False):
        """Anota los textos recibidos y devuelve un vector igual para cada uno."""
        self.calls.append((list(texts), normalize_embeddings))

        class Vectors:
            def tolist(self):
                """Los vectores como listas, como los da numpy."""
                return [[1.0, 0.0] for _ in texts]

        return Vectors()


@pytest.fixture(autouse=True)
def fake_model(monkeypatch):
    """Sustituye el modelo de SentenceTransformers por el falso en todas las pruebas."""
    monkeypatch.setattr(embeddings_module, "SentenceTransformer", FakeSentenceTransformer)


def test_e5_models_get_their_query_and_passage_prefixes():
    """
    Con un modelo E5, la pregunta lleva "query: " y los fragmentos "passage: ", como se entrenó.
    """
    service = embeddings_module.EmbeddingsService("intfloat/multilingual-e5-small")

    service.embed_query("¿Qué es?")
    service.embed_documents(["uno", "dos"])

    assert service.model.calls[0][0] == ["query: ¿Qué es?"]
    assert service.model.calls[1][0] == ["passage: uno", "passage: dos"]


def test_other_models_get_no_prefixes():
    """Los modelos que no los necesitan reciben el texto tal cual."""
    service = embeddings_module.EmbeddingsService("all-MiniLM-L6-v2")

    service.embed_query("¿Qué es?")

    assert service.model.calls[0][0] == ["¿Qué es?"]


def test_vectors_are_normalized():
    """Los vectores se normalizan, para que ChromaDB ordene igual que la similitud del coseno."""
    service = embeddings_module.EmbeddingsService("all-MiniLM-L6-v2")

    service.embed_documents(["uno"])

    assert service.model.calls[0][1] is True
