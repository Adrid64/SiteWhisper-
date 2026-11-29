"""Avisos que se muestran una sola vez en la página a la que se redirige tras una acción."""

from typing import Optional

from fastapi import Request

from app.i18n import translate

_SESSION_KEY = "notice"


def set_notice(request: Request, kind: str, key: str, **params) -> None:
    """
    Guarda en la sesión un aviso para mostrarlo en la siguiente página.

    Args:
        request (Request): Petición actual.
        kind (str): Tipo de alerta de Bootstrap ("success", "danger"...).
        key (str): Clave del mensaje traducido.
        **params: Valores del mensaje.
    """
    request.session[_SESSION_KEY] = {"type": kind, "key": key, "params": params}


def pop_notice(request: Request) -> Optional[dict]:
    """
    Saca de la sesión el aviso pendiente.

    Args:
        request (Request): Petición actual.

    Returns:
        Optional[dict]: El aviso, con su mensaje traducido, o None si no hay.
    """
    notice = request.session.pop(_SESSION_KEY, None)
    if not notice:
        return None
    return {"type": notice["type"], "text": translate(request, notice["key"], **notice["params"])}
