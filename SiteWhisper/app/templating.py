"""Plantillas Jinja compartidas por todos los controladores."""

from fastapi.templating import Jinja2Templates

from app import config
from app.i18n import register_template_helpers
from app.llm.catalog import SUPPORTED_MODELS
from app.schemas.ingest_schema import DEFAULTS, MAX_CRAWL_DEPTH, MAX_LINKS_PER_PAGE, MAX_PAGES
from app.utils.citations import link_citations
from app.utils.documents import DOCUMENT_MEDIA_TYPES
from app.validators.auth_validator import MIN_NAME_LENGTH, MIN_PASSWORD_LENGTH
from app.validators.document_validator import MAX_DOCUMENT_BYTES
from app.validators.profile_validator import ALLOWED_EXTENSIONS, MAX_NAME_LENGTH

templates = Jinja2Templates(directory=config.APP_DIR / "templates")
register_template_helpers(templates)
templates.env.filters["link_citations"] = link_citations
templates.env.globals["supported_models"] = SUPPORTED_MODELS
# Valores por defecto y límites de los formularios, los mismos que comprueba el servidor, para
# que el navegador avise antes de enviar
templates.env.globals["form_limits"] = {
    "name_min": MIN_NAME_LENGTH,
    "name_max": MAX_NAME_LENGTH,
    "password_min": MIN_PASSWORD_LENGTH,
    "picture_types": ",".join(ALLOWED_EXTENSIONS),
    "depth_default": DEFAULTS.max_depth,
    "depth_max": MAX_CRAWL_DEPTH,
    "pages_default": DEFAULTS.max_pages,
    "pages_max": MAX_PAGES,
    "links_default": DEFAULTS.max_links_per_page,
    "links_max": MAX_LINKS_PER_PAGE,
    "document_types": ",".join(DOCUMENT_MEDIA_TYPES),
    "document_max_mb": MAX_DOCUMENT_BYTES // (1024 * 1024),
}
