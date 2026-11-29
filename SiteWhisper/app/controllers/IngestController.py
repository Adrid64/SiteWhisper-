from typing import Annotated, Optional

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.templating import templates
from app.dependencies import get_ingest_service
from app.i18n import translate
from app.models.URLModel import CrawlOptions
from app.notices import set_notice
from app.schemas.ingest_schema import IngestForm
from app.security import Owner, require_login, resolve_owner
from app.services.IngestService import IngestError, IngestService
from app.utils.documents import document_name
from app.utils.url import chat_url
from app.validators.document_validator import MAX_DOCUMENT_BYTES, validate_document

router = APIRouter()


def _render_index(request: Request, error_key: Optional[str] = None, **params) -> HTMLResponse:
    """
    Muestra la página de inicio, con el mensaje de error traducido si lo hay.

    Args:
        request (Request): Petición actual.
        error_key (Optional[str]): Clave i18n del error, si lo hay.
        **params: Valores del mensaje de error.

    Returns:
        HTMLResponse: Página de inicio.
    """
    error = translate(request, error_key, **params) if error_key else None
    return templates.TemplateResponse(request=request, name="index.html", context={"error": error})


def _render_error(request: Request, origin: str, error_key: str, **params) -> Response:
    """
    Muestra el error donde se envió el formulario: en la pantalla de chat nuevo o en el inicio.

    Args:
        request (Request): Petición actual.
        origin (str): Pantalla desde la que se envió el formulario ("chat" o "index").
        error_key (str): Clave i18n del error.
        **params: Valores del mensaje de error.

    Returns:
        Response: Redirección al chat nuevo con un aviso, o la página de inicio con el error.
    """
    if origin == "chat":
        set_notice(request, "danger", error_key, **params)
        return RedirectResponse(url="/chat", status_code=303)
    return _render_index(request, error_key, **params)


def _redirect_to_chat(url: str) -> RedirectResponse:
    """
    Redirige al chat de la URL.

    Args:
        url (str): URL normalizada del chat.

    Returns:
        RedirectResponse: Redirección al chat.
    """
    return RedirectResponse(url=chat_url(url), status_code=303)


@router.get("/", response_class=HTMLResponse)
async def get_index(request: Request):
    """
    Muestra la página de inicio con los formularios para procesar una web o subir un documento.

    Args:
        request (Request): Petición actual.

    Returns:
        HTMLResponse: Página de inicio.
    """
    return _render_index(request)


@router.post("/url", response_class=HTMLResponse)
async def ingest_url(
    request: Request,
    ingest_data: Annotated[IngestForm, Form()],
    owner: Owner = Depends(resolve_owner),
    ingest_service: IngestService = Depends(get_ingest_service),
):
    """
    Rastrea la URL introducida, genera sus embeddings y redirige al chat.

    Args:
        request (Request): Petición actual.
        ingest_data (IngestForm): Datos del formulario.
        owner (Owner): Dueño de los chats de la petición.
        ingest_service (IngestService): Servicio de análisis de fuentes.

    Returns:
        Response: Redirección al chat, o el error.
    """
    options = CrawlOptions(
        max_depth=ingest_data.crawl_depth,
        max_pages=ingest_data.max_pages,
        max_links_per_page=ingest_data.max_links_per_page,
        describe_media=ingest_data.describe_media,
    )
    try:
        normalized_url = await ingest_service.ingest_url(
            str(ingest_data.url), owner.id, owner.is_anonymous, options
        )
    except IngestError as e:
        return _render_error(request, ingest_data.origin, e.message_key)
    return _redirect_to_chat(normalized_url)


@router.post("/documents", response_class=HTMLResponse, dependencies=[Depends(require_login)])
async def ingest_document(
    request: Request,
    document: UploadFile | None = File(None),
    origin: str = Form("index"),
    owner: Owner = Depends(resolve_owner),
    ingest_service: IngestService = Depends(get_ingest_service),
):
    """
    Procesa un documento subido por un usuario registrado y redirige a su chat.

    Args:
        request (Request): Petición actual.
        document (UploadFile | None): Fichero subido, si lo hay.
        origin (str): Pantalla desde la que se envió el formulario ("chat" o "index").
        owner (Owner): Dueño de los chats de la petición.
        ingest_service (IngestService): Servicio de análisis de fuentes.

    Returns:
        Response: Redirección al chat, o el error.
    """
    max_mb = MAX_DOCUMENT_BYTES // (1024 * 1024)
    error_key = validate_document(document)
    if error_key:
        return _render_error(request, origin, error_key, max_mb=max_mb)

    try:
        url = await ingest_service.ingest_document(document, document_name(document), owner.email)
    except IngestError as e:
        return _render_error(request, origin, e.message_key, max_mb=max_mb)
    return _redirect_to_chat(url)
