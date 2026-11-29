from pathlib import Path

from fastapi import UploadFile

from app.utils.documents import DOCUMENT_MEDIA_TYPES

MAX_DOCUMENT_BYTES = 20 * 1024 * 1024


def validate_document(upload: UploadFile | None) -> str | None:
    """
    Comprueba que el fichero subido sea un documento admitido.

    Como con las fotos de perfil, no se fía del content_type del navegador: comprueba la
    extensión, el tamaño y que el contenido corresponda al tipo.

    Args:
        upload (UploadFile | None): Fichero subido, si lo hay.

    Returns:
        str | None: Clave i18n del error, o None si es válido.
    """
    if not upload or not upload.filename:
        return "index.error_document_missing"

    extension = Path(upload.filename).suffix.lower()
    if extension not in DOCUMENT_MEDIA_TYPES:
        return "index.error_document_type"

    # FileService vuelve a comprobar el tamaño al escribir
    if upload.size is not None and upload.size > MAX_DOCUMENT_BYTES:
        return "index.error_document_too_large"

    header = upload.file.read(1024)
    upload.file.seek(0)
    if not header:
        return "index.error_document_empty"
    if extension == ".pdf" and not header.startswith(b"%PDF-"):
        return "index.error_document_invalid"
    if extension != ".pdf" and b"\x00" in header:
        return "index.error_document_invalid"
    return None
