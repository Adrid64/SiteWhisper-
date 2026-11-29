from pathlib import Path
from typing import Optional

from fastapi import UploadFile

from app.validators.auth_validator import MIN_NAME_LENGTH

MAX_PROFILE_PICTURE_BYTES = 2 * 1024 * 1024

MAX_NAME_LENGTH = 50


def _is_jpeg(header: bytes) -> bool:
    """
    Indica si la cabecera del fichero es la de un JPEG.

    Args:
        header (bytes): Primeros bytes del fichero.

    Returns:
        bool: True si lo es.
    """
    return header.startswith(b"\xff\xd8\xff")


def _is_png(header: bytes) -> bool:
    """
    Indica si la cabecera del fichero es la de un PNG.

    Args:
        header (bytes): Primeros bytes del fichero.

    Returns:
        bool: True si lo es.
    """
    return header.startswith(b"\x89PNG\r\n\x1a\n")


def _is_webp(header: bytes) -> bool:
    """
    Indica si la cabecera del fichero es la de un WebP.

    Args:
        header (bytes): Primeros bytes del fichero.

    Returns:
        bool: True si lo es.
    """
    return header[:4] == b"RIFF" and header[8:12] == b"WEBP"


# Comprobación del contenido real según la extensión declarada
IMAGE_SIGNATURES = {
    ".jpg": _is_jpeg,
    ".jpeg": _is_jpeg,
    ".png": _is_png,
    ".webp": _is_webp,
}
ALLOWED_EXTENSIONS = sorted(IMAGE_SIGNATURES)


def get_extension(upload: UploadFile) -> str:
    """
    Obtiene la extensión del fichero subido en minúsculas.

    Args:
        upload (UploadFile): Fichero subido.

    Returns:
        str: Extensión, p. ej. ".png".
    """
    return Path(upload.filename or "").suffix.lower()


def validate_profile_picture(profile_picture: UploadFile | None) -> str | None:
    """
    Comprueba que el fichero subido sea una imagen permitida.

    No se fía del content_type, que lo envía el navegador y puede falsearse: comprueba la
    extensión, que el contenido real coincida con ella y el tamaño.

    Args:
        profile_picture (UploadFile | None): Foto subida, si la hay.

    Returns:
        str | None: Clave i18n del error, o None si es válida o no se subió nada.
    """
    if not profile_picture or not profile_picture.filename:
        return None

    extension = get_extension(profile_picture)
    if extension not in IMAGE_SIGNATURES:
        return "profile.errors.invalid_extension"


    if profile_picture.size is not None and profile_picture.size > MAX_PROFILE_PICTURE_BYTES:
        return "profile.errors.too_large"

    header = profile_picture.file.read(12)
    profile_picture.file.seek(0)
    if not IMAGE_SIGNATURES[extension](header):
        return "profile.errors.invalid_image"

    return None


def validate_profile_names(name: str, last_name: Optional[str]) -> Optional[str]:
    """
    Comprueba el nombre y los apellidos del perfil, con la misma longitud mínima del nombre que
    en el registro.

    Args:
        name (str): Nombre del usuario.
        last_name (Optional[str]): Apellidos, si los hay.

    Returns:
        Optional[str]: Clave i18n del error, o None si son válidos.
    """
    if len(name) < MIN_NAME_LENGTH:
        return "auth.errors.name_min"
    if len(name) > MAX_NAME_LENGTH or len(last_name or "") > MAX_NAME_LENGTH:
        return "profile.errors.name_too_long"
    return None
