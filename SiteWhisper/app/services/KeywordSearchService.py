"""Búsqueda por palabras clave (BM25) sobre los fragmentos de un rastreo."""

import re
import threading
import unicodedata
from collections import OrderedDict
from dataclasses import dataclass

import bm25s
import Stemmer
from bm25s.stopwords import STOPWORDS_EN, STOPWORDS_SPANISH

from app.models.RagModel import RetrievedChunk
from app.repositories.ChunkRepository import ChunkRepository

CACHE_SIZE = 32


def _fold(text: str) -> str:
    """
    Pasa el texto a minúsculas y le quita las tildes.

    Args:
        text (str): Texto de entrada.

    Returns:
        str: Texto normalizado.
    """
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


_STOPWORDS = {_fold(word) for word in (*STOPWORDS_SPANISH, *STOPWORDS_EN)}


@dataclass
class _Index:
    ids: frozenset[str]
    chunks: list[RetrievedChunk]
    retriever: bm25s.BM25


class KeywordSearchService:
    """
    Busca fragmentos por las palabras exactas de la pregunta, con el ranking BM25.

    Complementa a la búsqueda por vectores en lo que esta hace peor: códigos,
    nombres propios, cifras y siglas.

    Los fragmentos se leen de ChromaDB, que es donde se
    guardan. El índice de cada rastreo se construye la primera vez que se pregunta
    y se reutiliza mientras sus fragmentos no cambien.
    """

    def __init__(self, chunk_repository: ChunkRepository):
        """
        Prepara el stemmer del español y la caché de índices BM25, compartida entre
        peticiones.

        Args:
            chunk_repository (ChunkRepository): Repositorio de fragmentos.
        """
        self.chunk_repository = chunk_repository
        self._stemmer = Stemmer.Stemmer("spanish")
        self._indexes: OrderedDict[tuple[str, int], _Index] = OrderedDict()
        self._lock = threading.Lock()

    def tokenize(self, text: str) -> list[str]:
        """
        Separa el texto en palabras normalizadas, sin las que no aportan significado.

        Args:
            text (str): Texto de entrada.

        Returns:
            list[str]: Palabras normalizadas.
        """
        words = [w for w in re.findall(r"\w+", _fold(text)) if w not in _STOPWORDS]
        return self._stemmer.stemWords(words)

    def _get_index(self, owner: str, root_id: int) -> _Index | None:
        """
        Obtiene el índice BM25 de la fuente.

        El índice se guarda en caché y se rehace si cambian sus fragmentos. Cuando hay más de
        CACHE_SIZE, se descarta el que lleva más tiempo sin usarse.

        Args:
            owner (str): Email del usuario o ID del visitante anónimo.
            root_id (int): ID en url.db de la URL raíz del rastreo.

        Returns:
            _Index | None: El índice, o None si no tiene fragmentos.
        """
        ids = frozenset(self.chunk_repository.get_ids(owner, root_id))
        if not ids:
            return None

        cache_key = (owner, root_id)
        with self._lock:
            index = self._indexes.get(cache_key)
            if index is None or index.ids != ids:
                chunks = self.chunk_repository.get_all(owner, root_id)
                retriever = bm25s.BM25()
                retriever.index(
                    [self.tokenize(chunk.text) for chunk in chunks], show_progress=False
                )
                index = _Index(frozenset(chunk.id for chunk in chunks), chunks, retriever)
                self._indexes[cache_key] = index
            self._indexes.move_to_end(cache_key)
            while len(self._indexes) > CACHE_SIZE:
                self._indexes.popitem(last=False)
            return index

    def search(
        self, question: str, owner: str, root_id: int, n_results: int
    ) -> list[RetrievedChunk]:
        """
        Busca los fragmentos de un rastreo que mejor coinciden con las palabras de la pregunta.

        Args:
            question (str): Pregunta del usuario.
            owner (str): Email del usuario o ID del visitante anónimo.
            root_id (int): ID en url.db de la URL raíz del rastreo.
            n_results (int): Número máximo de fragmentos.

        Returns:
            list[RetrievedChunk]: Fragmentos que contienen alguna palabra, del más al menos
                relevante.
        """
        query = self.tokenize(question)
        index = self._get_index(owner, root_id)
        if not query or index is None:
            return []

        positions, scores = index.retriever.retrieve(
            [query], k=min(n_results, len(index.chunks)), show_progress=False
        )
        # Devuelve fragmentos sin ninguna palabra en común, con puntuación 0
        return [index.chunks[p] for p, score in zip(positions[0], scores[0]) if score > 0]
