from dataclasses import asdict

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse

from app.templating import templates
from app.dependencies import get_admin_service
from app.i18n import translate
from app.services.AdminService import AdminService

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/db", response_class=HTMLResponse)
async def database_view(
    request: Request,
    db: str = Query(""),
    table: str = Query(""),
    limit: int = Query(100),
    admin_service: AdminService = Depends(get_admin_service),
):
    """
    Muestra el panel de administración para explorar las tablas de las bases de datos.

    Args:
        request (Request): Petición actual.
        db (str): Base de datos elegida.
        table (str): Tabla elegida.
        limit (int): Número de filas que se muestran.
        admin_service (AdminService): Servicio del panel de administración.

    Returns:
        HTMLResponse: Panel con la tabla elegida.
    """
    view = admin_service.get_table_view(db, table, limit)
    context = asdict(view)
    if view.error_key:
        context["error"] = translate(request, view.error_key, **view.error_params)
    return templates.TemplateResponse(request=request, name="db_view.html", context=context)
