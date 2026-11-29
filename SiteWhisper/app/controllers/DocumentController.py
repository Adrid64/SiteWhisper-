from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse

from app import config
from app.dependencies import get_chat_service
from app.security import get_current_user_email
from app.services.ChatService import ChatService
from app.utils.documents import DOCUMENT_MEDIA_TYPES

router = APIRouter()


@router.get(f"{config.DOCUMENTS_URL}/{{file_name}}")
async def get_document(
    request: Request,
    file_name: str,
    chat_service: ChatService = Depends(get_chat_service),
):
    """
    Abre un documento subido por el usuario con su nombre original. Se abre en el navegador, de
    modo que los enlaces #page=n de las citas llevan a la página citada.

    Args:
        request (Request): Petición actual.
        file_name (str): Nombre del fichero en disco.
        chat_service (ChatService): Servicio de chats.

    Returns:
        FileResponse: El documento.

    Raises:
        HTTPException: 404 si no existe o es de otro usuario.
    """
    url = f"{config.DOCUMENTS_URL}/{file_name}"
    document = chat_service.get_document_file(get_current_user_email(request), url)
    if not document:
        raise HTTPException(status_code=404)

    path, name = document
    return FileResponse(
        path,
        media_type=DOCUMENT_MEDIA_TYPES[Path(path).suffix.lower()],
        filename=name,
        content_disposition_type="inline",
    )
