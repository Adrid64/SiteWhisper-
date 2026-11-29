"""Construcción de la aplicación web: rutas, middlewares y manejo de errores."""

from fastapi import Depends, FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

from app import config
from app.controllers import (
    AdminController,
    ChatController,
    DocumentController,
    HistoryController,
    IngestController,
    ProfileController,
    UserController,
)
from app.db.connection import request_connections
from app.security import AccessDenied, require_login, require_role


class RequestConnectionsMiddleware:
    """
    Cierra las conexiones SQLite abiertas durante cada petición cuando termina de enviarse la
    respuesta.

    """

    def __init__(self, app: ASGIApp):
        """
        Envuelve la aplicación.

        Args:
            app (ASGIApp): Aplicación ASGI que atiende las peticiones.
        """
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """
        Atiende cada petición HTTP dentro de ``request_connections``, que cierra al
        terminar las conexiones SQLite que haya abierto.

        Args:
            scope (Scope): Datos de la petición ASGI.
            receive (Receive): Canal para recibir mensajes.
            send (Send): Canal para enviar mensajes.
        """
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        with request_connections():
            await self.app(scope, receive, send)


def create_app(session_secret: str, lifespan=None) -> FastAPI:
    """
    Crea la aplicación FastAPI con sus rutas, middlewares y manejo de errores.

    No carga recursos ni lanza tareas: eso se hace al arrancar, en main.py. Así los tests
    pueden crear la aplicación y sustituir sus dependencias.

    Args:
        session_secret (str): Clave con la que se firman las cookies de sesión.
        lifespan (Optional[Callable]): Función de arranque y parada, si la hay.

    Returns:
        FastAPI: La aplicación.
    """
    app = FastAPI(title="SiteWhisper", lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=config.APP_DIR / "static"), name="static")
    app.add_middleware(SessionMiddleware, secret_key=session_secret, https_only=config.HTTPS_ONLY)
    app.add_middleware(RequestConnectionsMiddleware)

    @app.exception_handler(AccessDenied)
    async def access_denied_handler(request: Request, exc: AccessDenied):
        """
        Convierte AccessDenied en una redirección 303.

        Args:
            request (Request): Petición actual.
            exc (AccessDenied): Error con la página de destino.

        Returns:
            RedirectResponse: Redirección a esa página.
        """
        return RedirectResponse(url=exc.redirect_url, status_code=303)

    login_required = [Depends(require_login)]
    app.include_router(IngestController.router)
    app.include_router(ChatController.router)
    app.include_router(UserController.router)
    app.include_router(ProfileController.router, dependencies=login_required)
    app.include_router(HistoryController.router, dependencies=login_required)
    app.include_router(DocumentController.router, dependencies=login_required)
    app.include_router(AdminController.router, dependencies=[Depends(require_role("admin"))])
    return app
