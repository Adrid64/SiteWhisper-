"""Recuperación de los fragmentos de una pregunta y generación de la respuesta (RAG)."""

import logging
from dataclasses import dataclass
from typing import AsyncIterator, Optional, Sequence

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from starlette.concurrency import run_in_threadpool

from app.i18n import translate
from app.llm.factory import MissingAPIKeyError, UnsupportedModelError, get_chat_model
from app.models.ChatModel import ChatMessageModel
from app.models.RagModel import RagAnswer, RetrievedChunk, Source
from app.repositories.ChunkRepository import ChunkRepository
from app.services.EmbeddingsService import EmbeddingsService
from app.services.KeywordSearchService import KeywordSearchService
from app.utils.citations import cited_numbers, remove_citations, remove_footnotes
from app.utils.ranking import reciprocal_rank_fusion

logger = logging.getLogger(__name__)

# Número de fragmentos que se pasan como contexto al LLM. En la búsqueda híbrida, cada
# búsqueda aporta otros tantos candidatos y la fusión se queda con los mejores
N_CONTEXT_CHUNKS = 20


@dataclass
class _Context:
    """Contexto para el LLM: el texto con las fuentes numeradas y la lista de esas fuentes."""
    text: str
    sources: list[Source]


def number_sources(chunks: Sequence[RetrievedChunk]) -> _Context:
    """
    Agrupa los fragmentos por página y numera cada página como una fuente.

    Se cita por página y no por fragmento: varios fragmentos de la misma página son una sola
    fuente. Las notas al pie de las webs, como las [6] de Wikipedia, se quitan para que no se
    confundan con los números de fuente. La numeración sigue el orden de relevancia del primer
    fragmento de cada página.

    Args:
        chunks (Sequence[RetrievedChunk]): Fragmentos ordenados por relevancia.

    Returns:
        _Context: Texto para el prompt, con cada página encabezada por su número, y sus
            fuentes.
    """
    texts_by_url: dict[str, list[str]] = {}
    titles: dict[str, Optional[str]] = {}
    for chunk in chunks:
        # Sin las notas al pie de la web
        texts_by_url.setdefault(chunk.url, []).append(remove_footnotes(chunk.text))
        titles.setdefault(chunk.url, chunk.title)

    sources = [
        Source(number=number, url=url, title=titles[url])
        for number, url in enumerate(texts_by_url, start=1)
    ]
    blocks = [
        f"[{source.number}] {source.title or source.url} ({source.url})\n"
        + "\n\n".join(texts_by_url[source.url])
        for source in sources
    ]
    return _Context(text="\n\n".join(blocks), sources=sources)


def cited_sources(answer: str, sources: Sequence[Source]) -> list[Source]:
    """
    Busca las fuentes que cita la respuesta.

    Los números que no corresponden a ninguna fuente se ignoran.

    Args:
        answer (str): Texto de la respuesta.
        sources (Sequence[Source]): Fuentes del contexto.

    Returns:
        list[Source]: Fuentes citadas, en orden de número.
    """
    cited = cited_numbers(answer)
    return [source for source in sources if source.number in cited]


def _build_messages(
    question: str,
    context: str,
    chat_history: Optional[Sequence[ChatMessageModel]],
    lang: str,
) -> list[BaseMessage]:
    """
    Construye la conversación para el LLM: las instrucciones con el contexto, el historial y la
    pregunta actual.

    Las respuestas del historial van sin sus citas, porque cada pregunta recupera fuentes
    nuevas con otra numeración y el LLM no debe copiar números antiguos.

    Args:
        question (str): Pregunta del usuario.
        context (str): Texto de los fragmentos numerados.
        chat_history (Optional[Sequence[ChatMessageModel]]): Mensajes anteriores del chat.
        lang (str): Idioma de las instrucciones y de los mensajes.

    Returns:
        list[BaseMessage]: Mensajes para el LLM.
    """
    messages: list[BaseMessage] = [
        SystemMessage(content=translate(lang, "rag.system", context=context))
    ]
    for msg in chat_history or []:
        messages.append(HumanMessage(content=msg.question))
        messages.append(AIMessage(content=remove_citations(msg.answer)))
    messages.append(HumanMessage(content=question))
    return messages


def _extract_text(content) -> str:
    """
    Obtiene el texto de la respuesta del LLM, que puede venir como str o como lista de bloques.

    Args:
        content (Any): Contenido de la respuesta.

    Returns:
        str: El texto.
    """
    if isinstance(content, list):
        return "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in content)
    return str(content or "")


def _error_message(error: Exception, model_id: str, lang: str) -> str:
    """
    Traduce un error del LLM a un mensaje para el usuario.

    Los errores propios tienen su mensaje traducido. Los del proveedor se muestran solo por su
    tipo, porque su texto puede incluir detalles internos de la petición.

    Args:
        error (Exception): Error del LLM.
        model_id (str): Identificador del modelo.
        lang (str): Idioma de las instrucciones y de los mensajes.

    Returns:
        str: Mensaje traducido.
    """
    if isinstance(error, MissingAPIKeyError):
        return translate(lang, "chat.missing_api_key", model=model_id)
    if isinstance(error, UnsupportedModelError):
        return translate(lang, "chat.unsupported_model", model=model_id)
    return translate(lang, "chat.internal_error", error=type(error).__name__)


class RagService:
    """Responde a las preguntas con los fragmentos de la fuente del chat (RAG)."""

    def __init__(
        self,
        chunk_repository: ChunkRepository,
        embeddings_service: EmbeddingsService,
        keyword_search: Optional[KeywordSearchService] = None,
    ):
        """
        Prepara el servicio RAG.

        Args:
            chunk_repository (ChunkRepository): Repositorio de fragmentos.
            embeddings_service (EmbeddingsService): Servicio de embeddings.
            keyword_search (Optional[KeywordSearchService]): Búsqueda por palabras clave. Si se
                pasa, la búsqueda es híbrida; si no, solo se busca por vectores.
        """
        self.chunk_repository = chunk_repository
        self.embeddings_service = embeddings_service
        self.keyword_search = keyword_search

    def retrieve_chunks(self, question: str, owner: str, url_id: int) -> list[RetrievedChunk]:
        """
        Busca los fragmentos más relevantes para la pregunta.

        En la búsqueda híbrida se combinan los más parecidos por significado (vectores) con los
        que contienen las palabras exactas de la pregunta (BM25). Es público para poder medir
        la calidad de la búsqueda sin llamar al LLM.

        Args:
            question (str): Pregunta del usuario.
            owner (str): Email del usuario o ID del visitante anónimo.
            url_id (int): ID de la URL en url.db.

        Returns:
            list[RetrievedChunk]: Fragmentos del más al menos relevante.
        """
        query_vector = self.embeddings_service.embed_query(question)
        chunks = self.chunk_repository.search(query_vector, owner, url_id, N_CONTEXT_CHUNKS)
        if not chunks or self.keyword_search is None:
            return chunks

        keyword_chunks = self.keyword_search.search(question, owner, url_id, N_CONTEXT_CHUNKS)
        return reciprocal_rank_fusion(
            [chunks, keyword_chunks], key=lambda chunk: chunk.id, limit=N_CONTEXT_CHUNKS
        )

    def _retrieve_context(
        self, question: str, owner: str, url_id: Optional[int]
    ) -> Optional[_Context]:
        """
        Recupera el contexto numerado por fuentes para la pregunta.

        Args:
            question (str): Pregunta del usuario.
            owner (str): Email del usuario o ID del visitante anónimo.
            url_id (Optional[int]): ID de la URL en url.db, o None si no se ha procesado.

        Returns:
            Optional[_Context]: El contexto, o None si la URL no tiene fragmentos.
        """
        if url_id is None:
            return None
        chunks = self.retrieve_chunks(question, owner, url_id)
        return number_sources(chunks) if chunks else None

    async def generate_answer_stream(
        self,
        question: str,
        owner: str,
        url_id: Optional[int],
        model_id: str,
        api_key: Optional[str] = None,
        chat_history: Optional[Sequence[ChatMessageModel]] = None,
        lang: str = "es",
    ) -> AsyncIterator[str | RagAnswer]:
        """
        Ejecuta el proceso RAG y devuelve la respuesta en streaming.

        Cada fragmento se envía al cliente en cuanto lo genera el LLM. La llamada al proveedor
        es asíncrona, así que no bloquea el servidor y, si el cliente se
        desconecta, se cancela y se deja de pedir texto.

        Args:
            question (str): Pregunta del usuario.
            owner (str): Email del usuario o ID del visitante anónimo.
            url_id (Optional[int]): ID de la URL en url.db, o None si no se ha procesado.
            model_id (str): Identificador del modelo.
            api_key (Optional[str]): API key del modelo; None si se usa la del servidor.
            chat_history (Optional[Sequence[ChatMessageModel]]): Mensajes anteriores del chat.
            lang (str): Idioma de las instrucciones y de los mensajes.

        Yields:
            str | RagAnswer: Fragmentos de texto según llegan y, al final, un RagAnswer
                con el texto completo y las fuentes que cita.
        """
        context = await run_in_threadpool(self._retrieve_context, question, owner, url_id)
        if context is None:
            text = translate(lang, "chat.first_process_url")
            yield text
            yield RagAnswer(text=text)
            return

        messages = _build_messages(question, context.text, chat_history, lang)
        collected: list[str] = []
        try:
            async for chunk in get_chat_model(model_id, api_key).astream(messages):
                text = _extract_text(getattr(chunk, "content", ""))
                if text:
                    collected.append(text)
                    yield text
        except Exception as e:
            logger.exception("Error en el streaming del modelo %s", model_id)
            error = _error_message(e, model_id, lang)
            yield error
            yield RagAnswer(text="".join(collected) + error)
            return

        full_text = "".join(collected)
        yield RagAnswer(text=full_text, sources=cited_sources(full_text, context.sources))
