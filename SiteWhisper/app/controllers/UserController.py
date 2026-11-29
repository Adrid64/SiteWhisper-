from typing import Annotated, Optional
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.templating import templates
from app.dependencies import get_auth_service, get_chat_service
from app.i18n import set_locale, translate
from app.models.UserModel import UserModel
from app.schemas.auth_schema import LoginForm, SignupForm
from app.security import get_current_user_email
from app.services.AuthService import AuthError, AuthService
from app.services.ChatService import ChatService
from app.utils.url import chat_url
from app.validators.auth_validator import validate_signup

router = APIRouter()


def _render_form(
    request: Request, page: str, migrate_url: Optional[str], error_key: Optional[str] = None
):
    """
    Muestra el formulario de inicio de sesión o de registro, con el error traducido si lo hay.

    Args:
        request (Request): Petición actual.
        page (str): Plantilla del formulario.
        migrate_url (Optional[str]): URL del chat anónimo que pasará a la cuenta, si lo hay.
        error_key (Optional[str]): Clave i18n del error, si lo hay.

    Returns:
        HTMLResponse: El formulario.
    """
    error = translate(request, error_key) if error_key else None
    return templates.TemplateResponse(
        request=request, name=page, context={"migrate_url": migrate_url, "error": error}
    )


def _start_session(
    request: Request, user: UserModel, migrate_url: Optional[str], chat_service: ChatService
) -> RedirectResponse:
    """
    Inicia la sesión del usuario y, si venía de un chat anónimo, se lo pasa a su cuenta
    y le lleva a ese chat.

    Args:
        request (Request): Petición actual.
        user (UserModel): Usuario que entra.
        migrate_url (Optional[str]): URL del chat anónimo que pasará a la cuenta, si lo hay.
        chat_service (ChatService): Servicio de chats.

    Returns:
        RedirectResponse: Redirección a ese chat o al inicio.
    """
    anon_id = request.session.pop("anon_id", None)
    request.session["user_email"] = user.email
    request.session["user_name"] = user.name
    request.session["role"] = user.role
    if user.profile_picture:
        request.session["profile_picture"] = user.profile_picture

    redirect_url = "/"
    if (
        anon_id
        and migrate_url
        and chat_service.migrate_anon_to_user(anon_id, user.email, migrate_url)
    ):
        redirect_url = chat_url(migrate_url)
    return RedirectResponse(url=redirect_url, status_code=303)


@router.get("/signup", response_class=HTMLResponse)
async def get_signup(request: Request, migrate_url: Optional[str] = None):
    """
    Muestra el formulario de registro. Si ya hay una sesión iniciada, lleva al inicio.

    Args:
        request (Request): Petición actual.
        migrate_url (Optional[str]): URL del chat anónimo que pasará a la cuenta, si lo hay.

    Returns:
        Response: El formulario, o una redirección al inicio.
    """
    if get_current_user_email(request):
        return RedirectResponse(url="/", status_code=303)
    return _render_form(request, "signup.html", migrate_url)


@router.post("/signup", response_class=HTMLResponse)
async def post_signup(
    request: Request,
    form_data: Annotated[SignupForm, Form()],
    auth_service: AuthService = Depends(get_auth_service),
    chat_service: ChatService = Depends(get_chat_service),
):
    """
    Crea la cuenta e inicia sesión con ella.

    Args:
        request (Request): Petición actual.
        form_data (SignupForm): Datos del formulario.
        auth_service (AuthService): Servicio de autenticación.
        chat_service (ChatService): Servicio de chats.

    Returns:
        Response: Redirección tras iniciar la sesión, o el formulario con el error.
    """
    error_key = validate_signup(form_data)
    if error_key:
        return _render_form(request, "signup.html", form_data.migrate_url, error_key)
    try:
        user = await auth_service.signup(form_data.name, form_data.email, form_data.password)
    except AuthError as e:
        return _render_form(request, "signup.html", form_data.migrate_url, e.message_key)
    return _start_session(request, user, form_data.migrate_url, chat_service)


@router.get("/login", response_class=HTMLResponse)
async def get_login(request: Request, migrate_url: Optional[str] = None):
    """
    Muestra el formulario de inicio de sesión. Si ya hay una sesión iniciada, lleva al inicio.

    Args:
        request (Request): Petición actual.
        migrate_url (Optional[str]): URL del chat anónimo que pasará a la cuenta, si lo hay.

    Returns:
        Response: El formulario, o una redirección al inicio.
    """
    if get_current_user_email(request):
        return RedirectResponse(url="/", status_code=303)
    return _render_form(request, "login.html", migrate_url)


@router.post("/login", response_class=HTMLResponse)
async def post_login(
    request: Request,
    form_data: Annotated[LoginForm, Form()],
    auth_service: AuthService = Depends(get_auth_service),
    chat_service: ChatService = Depends(get_chat_service),
):
    """
    Comprueba las credenciales e inicia la sesión.

    Args:
        request (Request): Petición actual.
        form_data (LoginForm): Datos del formulario.
        auth_service (AuthService): Servicio de autenticación.
        chat_service (ChatService): Servicio de chats.

    Returns:
        Response: Redirección tras iniciar la sesión, o el formulario con el error.
    """
    user = await auth_service.login(form_data.email, form_data.password)
    if not user:
        return _render_form(
            request, "login.html", form_data.migrate_url, "auth.errors.invalid_credentials"
        )
    return _start_session(request, user, form_data.migrate_url, chat_service)


@router.get("/logout")
async def logout(request: Request):
    """
    Cierra la sesión conservando el idioma elegido.

    Args:
        request (Request): Petición actual.

    Returns:
        RedirectResponse: Redirección al login.
    """
    lang = request.session.get("lang")
    request.session.clear()
    if lang:
        request.session["lang"] = lang
    return RedirectResponse(url="/login", status_code=303)


def _previous_page(request: Request) -> str:
    """
    Obtiene la ruta de la página anterior a partir de la cabecera Referer. Quita el dominio
    porque esa cabecera la envía el navegador y la redirección nunca debe llevar a otra web.

    Args:
        request (Request): Petición actual.

    Returns:
        str: Ruta de la página anterior, o «/» si la cabecera no sirve.
    """
    referer = urlparse(request.headers.get("referer", ""))
    if not referer.path.startswith("/") or referer.path.startswith(("//", "/\\")):
        return "/"
    return f"{referer.path}?{referer.query}" if referer.query else referer.path


@router.post("/language")
async def set_language(request: Request, lang: str = Form(...)):
    """
    Cambia el idioma de la sesión y vuelve a la página anterior.

    Args:
        request (Request): Petición actual.
        lang (str): Idioma elegido.

    Returns:
        RedirectResponse: Redirección a la página anterior.
    """
    set_locale(request, lang)
    return RedirectResponse(url=_previous_page(request), status_code=303)
