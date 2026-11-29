"""Cálculo de los vectores (embeddings) de los fragmentos y de las preguntas."""

from sentence_transformers import SentenceTransformer

from app.config import EMBEDDING_MODEL


MODEL_PREFIXES = {
    "intfloat/multilingual-e5-small": ("query: ", "passage: "),
}


class EmbeddingsService:
    """Calcula los vectores con un modelo de sentence-transformers, en el propio servidor."""

    def __init__(self, model_name: str = EMBEDDING_MODEL):
        """
        Carga el modelo. Tarda varios segundos, así que se crea una sola vez, al arrancar.

        Args:
            model_name (str): Modelo de sentence-transformers.
        """
        self.model = SentenceTransformer(model_name)
        self._query_prefix, self._document_prefix = MODEL_PREFIXES.get(model_name, ("", ""))

    def _encode(self, texts: list[str]) -> list[list[float]]:
        """
        Calcula los vectores normalizados de los textos, que ya llevan su prefijo.

        Args:
            texts (list[str]): Textos con su prefijo.

        Returns:
            list[list[float]]: Vector normalizado de cada texto.
        """
        return self.model.encode(texts, normalize_embeddings=True).tolist()

    def embed_query(self, question: str) -> list[float]:
        """
        Calcula el vector de una pregunta.

        Args:
            question (str): Pregunta del usuario.

        Returns:
            list[float]: Vector de la pregunta.
        """
        return self._encode([self._query_prefix + question])[0]

    def embed_documents(self, chunks: list[str]) -> list[list[float]]:
        """
        Calcula el vector de cada fragmento de texto que se guarda para buscar en él.

        Args:
            chunks (list[str]): Textos de los fragmentos.

        Returns:
            list[list[float]]: Vector de cada fragmento.
        """
        return self._encode([self._document_prefix + chunk for chunk in chunks])
