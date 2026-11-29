"""Autenticación y autorización de las rutas: sesión, roles y visitantes anónimos."""

import uuid
from dataclasses import dataclass
from typing import Optional

from fastapi import Request


class AccessDenied(Exception):
    """
    El usuario no puede ver la página. La aplicación lo convierte en una redirección
    en lugar de en un error HTTP.
    """

    def __init__(self, redirect_url: str):
        """
        Prepara la redirección de un acceso denegado.

        Args:
            redirect_url (str): Página a la que se envía al usuario.
        """
        super().__init__(f"Acceso denegado; se redirige a {redirect_url}")
        self.redirect_url = redirect_url


@dataclass(frozen=True)
class Owner:
    """Dueño de los chats de la petición: un usuario registrado o un visitante anónimo."""
    id: str
    email: Optional[str]

    @property
    def is_anonymous(self) -> bool:
        """
        Indica si el propietario es un visitante sin cuenta.

        Returns:
            bool: True si no tiene cuenta.
        """
        return self.email is None


def get_current_user_email(request: Request) -> Optional[str]:
    """
    Obtiene el email del usuario con la sesión iniciada.

    Args:
        request (Request): Petición actual.

    Returns:
        Optional[str]: El email, o None si es un visitante anónimo.
    """
    return request.session.get("user_email")


def require_login(request: Request) -> None:
    """
    Dependencia de FastAPI que exige haber iniciado sesión. A los anónimos los lleva al login.

    Args:
        request (Request): Petición actual.

    Raises:
        AccessDenied: Si no hay sesión iniciada.
    """
    if not get_current_user_email(request):
        raise AccessDenied("/login")


def require_role(role: str):
    """
    Crea una dependencia de FastAPI que exige un rol.

    Args:
        role (str): Rol exigido.

    Returns:
        Callable[[Request], None]: La dependencia, que lanza AccessDenied si no hay sesión o el
            rol no coincide.
    """

    def dependency(request: Request) -> None:
        """
        Exige sesión iniciada y el rol pedido; si no, redirige al inicio.

        Args:
            request (Request): Petición actual.

        Raises:
            AccessDenied: Si no hay sesión o el rol no coincide.
        """
        require_login(request)
        if request.session.get("role") != role:
            raise AccessDenied("/")

    return dependency


def resolve_owner(request: Request) -> Owner:
    """
    Dependencia de FastAPI que obtiene el dueño de los chats de la petición.

    A un visitante anónimo se le asigna un identificador temporal en la sesión la primera vez,
    para que sus chats sigan siendo suyos entre peticiones.

    Args:
        request (Request): Petición actual.

    Returns:
        Owner: El usuario o el visitante anónimo.
    """
    email = get_current_user_email(request)
    if email:
        return Owner(id=email, email=email)

    anon_id = request.session.get("anon_id")
    if not anon_id:
        anon_id = str(uuid.uuid4())
        request.session["anon_id"] = anon_id
    return Owner(id=anon_id, email=None)
