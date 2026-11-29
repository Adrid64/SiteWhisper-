from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.dependencies import get_api_key_service, get_profile_service
from app.i18n import translate
from app.notices import pop_notice, set_notice
from app.schemas.profile_schema import ProfileUpdateForm
from app.security import get_current_user_email
from app.services.ApiKeyService import ApiKeyError, ApiKeyService
from app.services.FileService import FileTooLargeError
from app.services.ProfileService import ProfileService
from app.templating import templates
from app.validators.profile_validator import (
    ALLOWED_EXTENSIONS,
    MAX_PROFILE_PICTURE_BYTES,
    MAX_NAME_LENGTH,
    get_extension,
    validate_profile_names,
    validate_profile_picture,
)

router = APIRouter()


def _render_profile(
    request: Request,
    profile_service: ProfileService,
    api_keys: ApiKeyService,
    error: Optional[str] = None,
) -> HTMLResponse:
    """
    Muestra la página del perfil con los datos y las claves de API del usuario y, si lo hay, un
    error.

    Args:
        request (Request): Petición actual.
        profile_service (ProfileService): Servicio del perfil.
        api_keys (ApiKeyService): Servicio de claves de API.
        error (Optional[str]): Mensaje de error ya traducido, si lo hay.

    Returns:
        HTMLResponse: Página del perfil.
    """
    email = get_current_user_email(request)
    return templates.TemplateResponse(
        request=request,
        name="profile.html",
        context={
            "user": profile_service.get_user(email),
            "models": api_keys.get_api_keys(email),
            "error": error,
            "notice": pop_notice(request),
        },
    )


def _picture_error(request: Request, error_key: str) -> str:
    """
    Traduce un error de la foto de perfil.

    Args:
        request (Request): Petición actual.
        error_key (str): Clave i18n del error.

    Returns:
        str: Mensaje con las extensiones admitidas y el tamaño máximo.
    """
    return translate(
        request,
        error_key,
        extensions=", ".join(ALLOWED_EXTENSIONS),
        max_mb=MAX_PROFILE_PICTURE_BYTES // (1024 * 1024),
    )


def _saved(request: Request) -> RedirectResponse:
    """
    Vuelve al perfil, que muestra una vez el aviso de cambios guardados.

    Args:
        request (Request): Petición actual.

    Returns:
        RedirectResponse: Redirección al perfil.
    """
    set_notice(request, "success", "profile.success")
    return RedirectResponse(url="/profile", status_code=303)


@router.get("/profile", response_class=HTMLResponse)
async def get_profile(
    request: Request,
    profile_service: ProfileService = Depends(get_profile_service),
    api_keys: ApiKeyService = Depends(get_api_key_service),
):
    """
    Muestra la página de perfil con los datos del usuario y sus API keys guardadas.

    Args:
        request (Request): Petición actual.
        profile_service (ProfileService): Servicio del perfil.
        api_keys (ApiKeyService): Servicio de claves de API.

    Returns:
        Response: Página del perfil, o una redirección al login si la cuenta ya no existe.
    """
    if profile_service.get_user(get_current_user_email(request)) is None:
        request.session.clear()
        return RedirectResponse(url="/login", status_code=303)
    return _render_profile(request, profile_service, api_keys)


@router.post("/profile/update", response_class=HTMLResponse)
async def post_update_profile(
    request: Request,
    form_data: Annotated[ProfileUpdateForm, Form()],
    profile_service: ProfileService = Depends(get_profile_service),
    api_keys: ApiKeyService = Depends(get_api_key_service),
):
    """
    Actualiza el nombre, los apellidos y, opcionalmente, la foto de perfil.

    Args:
        request (Request): Petición actual.
        form_data (ProfileUpdateForm): Datos del formulario.
        profile_service (ProfileService): Servicio del perfil.
        api_keys (ApiKeyService): Servicio de claves de API.

    Returns:
        Response: Redirección al perfil, o la página del perfil con el error.
    """
    error_key = validate_profile_names(form_data.name, form_data.last_name)
    if error_key:
        error = translate(request, error_key, max_length=MAX_NAME_LENGTH)
        return _render_profile(request, profile_service, api_keys, error)

    picture = form_data.profile_picture
    error_key = validate_profile_picture(picture)
    if error_key:
        return _render_profile(
            request, profile_service, api_keys, _picture_error(request, error_key)
        )

    try:
        new_picture = await profile_service.update_profile(
            get_current_user_email(request),
            form_data.name,
            form_data.last_name,
            picture,
            get_extension(picture) if picture else "",
        )
    except FileTooLargeError:
        error = _picture_error(request, "profile.errors.too_large")
        return _render_profile(request, profile_service, api_keys, error)

    request.session["user_name"] = form_data.name
    if new_picture:
        request.session["profile_picture"] = new_picture
    return _saved(request)


@router.post("/profile/add-model", response_class=HTMLResponse)
async def post_add_model(
    request: Request,
    model_id: str = Form(...),
    api_key: str = Form(...),
    profile_service: ProfileService = Depends(get_profile_service),
    api_keys: ApiKeyService = Depends(get_api_key_service),
):
    """
    Añade una API key para un modelo tras comprobar que funciona contra el LLM.

    Args:
        request (Request): Petición actual.
        model_id (str): Identificador del modelo.
        api_key (str): Clave de API del modelo.
        profile_service (ProfileService): Servicio del perfil.
        api_keys (ApiKeyService): Servicio de claves de API.

    Returns:
        Response: Redirección al perfil, o la página del perfil con el error.
    """
    try:
        await api_keys.validate_and_add_api_key(get_current_user_email(request), model_id, api_key)
    except ApiKeyError as e:
        error = translate(request, e.message_key, **e.params)
        return _render_profile(request, profile_service, api_keys, error)
    return _saved(request)


@router.post("/profile/delete-model", response_class=RedirectResponse)
async def post_delete_model(
    request: Request,
    model_id: str = Form(...),
    api_keys: ApiKeyService = Depends(get_api_key_service),
):
    """
    Borra una de las API keys guardadas por el usuario.

    Args:
        request (Request): Petición actual.
        model_id (str): Identificador del modelo.
        api_keys (ApiKeyService): Servicio de claves de API.

    Returns:
        RedirectResponse: Redirección al perfil.
    """
    api_keys.delete_api_key(get_current_user_email(request), model_id)
    return _saved(request)
