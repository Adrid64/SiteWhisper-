"""Servicio de almacenamiento de los archivos subidos por el usuario."""

import logging
import uuid
from pathlib import Path

from fastapi import UploadFile

logger = logging.getLogger(__name__)

CHUNK_SIZE = 1024 * 1024


class FileTooLargeError(Exception):
    """El fichero supera el tamaño máximo permitido."""


class FileService:
    """Guarda en disco los ficheros subidos, con un nombre aleatorio, y los borra."""

    def __init__(self, upload_dir: Path, url_prefix: str, max_size: int):
        """
        Prepara el almacenamiento de ficheros.

        Args:
            upload_dir (Path): Carpeta donde se guardan.
            url_prefix (str): Prefijo público con el que se sirven.
            max_size (int): Tamaño máximo, en bytes.
        """
        self.upload_dir = Path(upload_dir)
        self.url_prefix = url_prefix.rstrip("/")
        self.max_size = max_size

    def save(self, upload_file: UploadFile, extension: str) -> str:
        """
        Guarda el fichero subido, ya validado, con un nombre aleatorio, escribiéndolo por
        bloques.

        Args:
            upload_file (UploadFile): Fichero subido.
            extension (str): Extensión del fichero.

        Returns:
            str: URL pública del fichero.

        Raises:
            FileTooLargeError: Si el fichero supera max_size. No queda nada escrito en disco.
        """
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        new_filename = f"{uuid.uuid4().hex}{extension}"
        destination = self.upload_dir / new_filename

        written = 0
        try:
            with open(destination, "wb") as buffer:
                while chunk := upload_file.file.read(CHUNK_SIZE):
                    written += len(chunk)

                    if written > self.max_size:
                        raise FileTooLargeError()
                    buffer.write(chunk)
        except Exception:
            destination.unlink(missing_ok=True)
            raise

        return f"{self.url_prefix}/{new_filename}"

    def path(self, public_url: str) -> Path:
        """
        Calcula la ruta en disco de un fichero.

        Solo se usa el nombre del fichero para evitar path traversal.

        Args:
            public_url (str): URL pública del fichero.

        Returns:
            Path: Ruta en disco.
        """
        return self.upload_dir / Path(public_url).name

    def delete(self, public_url: str | None) -> bool:
        """
        Borra un fichero de las subidas.

        Args:
            public_url (str | None): URL pública o nombre del fichero, si lo hay.

        Returns:
            bool: True si se ha borrado.
        """
        if not public_url:
            return False

        target_file = self.path(public_url)
        try:
            if target_file.is_file():
                target_file.unlink(missing_ok=True)
                return True
        except OSError:
            logger.warning("No se pudo borrar el archivo %s", target_file, exc_info=True)
        return False
