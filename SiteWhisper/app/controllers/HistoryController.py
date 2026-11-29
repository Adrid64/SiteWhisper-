from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.templating import templates
from app.dependencies import get_chat_service, get_ingest_service
from app.notices import pop_notice, set_notice
from app.security import get_current_user_email
from app.services.ChatService import ChatService
from app.services.IngestService import IngestError, IngestService
from app.utils.url import chat_url, normalize_url

router = APIRouter()


@router.get("/historial", response_class=HTMLResponse)
async def get_history(request: Request, chat_service: ChatService = Depends(get_chat_service)):
    """
    Muestra el historial con todos los chats del usuario, tanto de webs como de documentos.

    Args:
        request (Request): Petición actual.
        chat_service (ChatService): Servicio de chats.

    Returns:
        HTMLResponse: Pantalla del historial.
    """
    sessions = chat_service.get_sessions_by_user(get_current_user_email(request))
    return templates.TemplateResponse(
        request=request,
        name="mis_chats.html",
        context={"sessions": sessions, "notice": pop_notice(request)},
    )


@router.post("/chats/{session_id}/delete", response_class=RedirectResponse)
async def delete_chat(
    request: Request,
    session_id: str,
    next_page: str = Form("historial", alias="next"),
    current_url: str = Form(""),
    chat_service: ChatService = Depends(get_chat_service),
):
    """
    Borra el chat de una web junto con sus fragmentos y las páginas rastreadas. Desde el
    chat se vuelve al chat que estaba abierto o, si era el borrado, a uno nuevo.

    Args:
        request (Request): Petición actual.
        session_id (str): ID del chat que se borra.
        next_page (str): Página a la que se vuelve ("chat" o "historial").
        current_url (str): URL del chat abierto, si se borra desde el chat.
        chat_service (ChatService): Servicio de chats.

    Returns:
        RedirectResponse: Redirección a esa página.
    """
    user_email = get_current_user_email(request)
    chat_service.delete_url_context(session_id, user_email)
    if next_page != "chat":
        return RedirectResponse(url="/historial", status_code=303)
    current = (
        chat_service.get_session_by_url(user_email, normalize_url(current_url))
        if current_url
        else None
    )
    return RedirectResponse(url=chat_url(current.url) if current else "/chat", status_code=303)


@router.post("/historial/resync", response_class=RedirectResponse)
async def resync_context(
    request: Request,
    url: str = Form(...),
    next_page: str = Form("historial", alias="next"),
    chat_service: ChatService = Depends(get_chat_service),
    ingest_service: IngestService = Depends(get_ingest_service),
):
    """
    Vuelve a rastrear una web del historial. Se vuelve a la página desde la que se pidió
    (el historial o el chat de esa web), que muestra el resultado.

    Args:
        request (Request): Petición actual.
        url (str): URL de la web.
        next_page (str): Página a la que se vuelve ("chat" o "historial").
        chat_service (ChatService): Servicio de chats.
        ingest_service (IngestService): Servicio de análisis de fuentes.

    Returns:
        RedirectResponse: Redirección a esa página, que muestra el resultado.
    """
    user_email = get_current_user_email(request)
    session = chat_service.get_session_by_url(user_email, normalize_url(url))
    if session is None:
        return RedirectResponse(url="/historial", status_code=303)

    try:
        pages = await ingest_service.resync_url(session.url, user_email)
        set_notice(request, "success", "mis_chats.resync_done", title=session.title, pages=pages)
    except IngestError as e:
        set_notice(request, "danger", e.message_key)
    destination = chat_url(session.url) if next_page == "chat" else "/historial"
    return RedirectResponse(url=destination, status_code=303)
