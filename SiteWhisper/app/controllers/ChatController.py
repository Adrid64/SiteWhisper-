import json
import logging
from typing import AsyncIterator, Optional

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response, StreamingResponse

from app.templating import templates
from app.dependencies import get_chat_service, get_rag_service
from app.i18n import get_locale, translate
from app.models.ChatModel import ChatTurn
from app.models.RagModel import RagAnswer
from app.notices import pop_notice
from app.security import Owner, resolve_owner
from app.services.ChatService import ChatService
from app.services.RagService import RagService
from app.utils.citations import link_citations
from app.utils.url import normalize_url

logger = logging.getLogger(__name__)

router = APIRouter()


def _redirect_without_access(
    chat_service: ChatService, owner: Owner, url: str
) -> Optional[RedirectResponse]:
    """
    Redirige al historial (usuarios) o al inicio (anónimos) si no puede usar el chat de la URL.

    Args:
        chat_service (ChatService): Servicio de chats.
        owner (Owner): Dueño de los chats de la petición.
        url (str): URL del chat.

    Returns:
        Optional[RedirectResponse]: La redirección, o None si tiene acceso.
    """
    if chat_service.can_access(owner.email, owner.id, url):
        return None
    return RedirectResponse(url="/historial" if owner.email else "/", status_code=303)


async def _answer_events(
    question: str, turn: ChatTurn, lang: str, chat_service: ChatService, rag_service: RagService
) -> AsyncIterator[str]:
    """
    Genera los eventos Server-Sent Events de una respuesta.

    Primero envía cada fragmento de texto en un evento data. Al terminar, envía en un
    evento sources la respuesta completa en HTML, con las citas enlazadas a sus páginas, y
    en un evento complete el ID del mensaje guardado.

    Args:
        question (str): Pregunta del usuario.
        turn (ChatTurn): Datos del turno de chat.
        lang (str): Idioma de la respuesta.
        chat_service (ChatService): Servicio de chats.
        rag_service (RagService): Servicio RAG.

    Yields:
        str: Cada evento, ya formateado.
    """
    answer = RagAnswer(text="")
    try:
        async for item in rag_service.generate_answer_stream(
            question,
            owner=turn.owner,
            url_id=turn.url_id,
            model_id=turn.model_id,
            api_key=turn.api_key,
            chat_history=turn.history,
            lang=lang,
        ):
            if isinstance(item, RagAnswer):
                answer = item
            else:
                yield f"data: {json.dumps(item)}\n\n"
    except Exception as e:
        logger.exception("Error en el streaming RAG")
        answer = RagAnswer(text=translate(lang, "chat.internal_error", error=type(e).__name__))
        yield f"data: {json.dumps(answer.text)}\n\n"

    saved = chat_service.save_answer(turn, question, answer)
    html = str(link_citations(answer.text, answer.sources))
    yield f"event: sources\ndata: {json.dumps(html, ensure_ascii=False)}\n\n"
    if saved:
        yield f"event: complete\ndata: {saved.id}\n\n"


@router.get("/chat", response_class=HTMLResponse)
async def get_chat(
    request: Request,
    url: str = "",
    owner: Owner = Depends(resolve_owner),
    chat_service: ChatService = Depends(get_chat_service),
):
    """
    Muestra la pantalla del chat con los mensajes anteriores sobre la URL indicada.

    Args:
        request (Request): Petición actual.
        url (str): URL del chat; vacía para empezar uno nuevo.
        owner (Owner): Dueño de los chats de la petición.
        chat_service (ChatService): Servicio de chats.

    Returns:
        Response: Pantalla del chat, o una redirección si no tiene acceso.
    """
    normalized_url = normalize_url(url) if url else ""
    redirect = _redirect_without_access(chat_service, owner, normalized_url)
    if redirect:
        return redirect

    view = chat_service.get_chat_view(owner.email, owner.id, normalized_url)
    new_chat = not normalized_url
    return templates.TemplateResponse(
        request=request,
        name="chat.html",
        context={"url": url, "view": view, "new_chat": new_chat, "notice": pop_notice(request)},
    )


@router.post("/chat/stream")
async def post_chat_stream(
    request: Request,
    question: str = Form(...),
    url: str = Form(...),
    model_id_override: Optional[str] = Form(None),
    owner: Owner = Depends(resolve_owner),
    chat_service: ChatService = Depends(get_chat_service),
    rag_service: RagService = Depends(get_rag_service),
):
    """
    Responde una pregunta en streaming a medida que el LLM la genera.

    Args:
        request (Request): Petición actual.
        question (str): Pregunta del usuario.
        url (str): URL del chat.
        model_id_override (Optional[str]): Modelo elegido en el chat, si lo hay.
        owner (Owner): Dueño de los chats de la petición.
        chat_service (ChatService): Servicio de chats.
        rag_service (RagService): Servicio RAG.

    Returns:
        Response: Respuesta en streaming, o una redirección si no tiene acceso.
    """
    normalized_url = normalize_url(url)
    redirect = _redirect_without_access(chat_service, owner, normalized_url)
    if redirect:
        return redirect

    turn = chat_service.start_turn(owner.email, owner.id, normalized_url, model_id_override)
    lang = get_locale(request)

    events = _answer_events(question, turn, lang, chat_service, rag_service)
    return StreamingResponse(events, media_type="text/event-stream")


@router.post("/messages/{message_id}/delete")
async def delete_message(
    message_id: str,
    owner: Owner = Depends(resolve_owner),
    chat_service: ChatService = Depends(get_chat_service),
):
    """
    Borra un mensaje del chat si pertenece al usuario o visitante actual.

    Args:
        message_id (str): ID del mensaje.
        owner (Owner): Dueño de los chats de la petición.
        chat_service (ChatService): Servicio de chats.

    Returns:
        Response: 204 si se borró, 404 si no existe o no es suyo.
    """
    deleted = chat_service.delete_message(message_id, owner.id)
    return Response(status_code=204 if deleted else 404)
