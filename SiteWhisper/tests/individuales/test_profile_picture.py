"""Validación de la foto de perfil y almacenamiento en FileService."""

import io

import pytest
from fastapi import UploadFile

from app.services.FileService import FileService, FileTooLargeError
from app.validators.profile_validator import MAX_PROFILE_PICTURE_BYTES, validate_profile_picture

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 10
JPEG = b"\xff\xd8\xff" + b"x" * 10
WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 "


def upload(name: str, data: bytes, size: int | None = None) -> UploadFile:
    """Fichero subido con ese nombre y ese contenido."""
    return UploadFile(file=io.BytesIO(data), filename=name, size=size)


class TestValidation:
    @pytest.mark.parametrize(
        "name, data", [("a.png", PNG), ("a.JPG", JPEG), ("a.jpeg", JPEG), ("a.webp", WEBP)]
    )
    def test_accepts_real_images(self, name, data):
        """Se aceptan imágenes JPEG, PNG y WebP cuyo contenido corresponde a su extensión."""
        assert validate_profile_picture(upload(name, data)) is None

    @pytest.mark.parametrize("file", [None, upload("", b"")])
    def test_no_file_is_valid(self, file):
        """No subir ninguna foto es válido."""
        assert validate_profile_picture(file) is None

    def test_rejects_extension_not_allowed(self):
        """Se rechazan las extensiones no permitidas."""
        assert (
            validate_profile_picture(upload("a.gif", b"GIF89a"))
            == "profile.errors.invalid_extension"
        )

    def test_rejects_content_that_does_not_match_extension(self):
        """Se rechaza un fichero cuyo contenido no es la imagen que dice su extensión."""
        assert (
            validate_profile_picture(upload("a.png", b"<html>")) == "profile.errors.invalid_image"
        )

    def test_rejects_declared_size_over_limit(self):
        """Se rechaza una imagen que declara un tamaño mayor que el máximo."""
        big = upload("a.png", PNG, size=MAX_PROFILE_PICTURE_BYTES + 1)

        assert validate_profile_picture(big) == "profile.errors.too_large"

@pytest.fixture
def file_service(tmp_path) -> FileService:
    """FileService sobre una carpeta temporal, con un máximo de 100 bytes."""
    return FileService(tmp_path, "/static/x", max_size=100)


class TestFileService:
    def test_save_returns_public_url_with_random_name(self, file_service, tmp_path):
        """Guardar devuelve la URL pública del fichero con un nombre aleatorio."""
        url = file_service.save(upload("a.png", PNG), ".png")

        assert url.startswith("/static/x/") and url.endswith(".png")
        assert len(list(tmp_path.iterdir())) == 1

    def test_save_over_limit_leaves_nothing_on_disk(self, file_service, tmp_path):
        """Si el fichero supera el tamaño máximo al escribirlo, no queda nada en disco."""
        too_big = upload("a.png", PNG + b"x" * 500)

        with pytest.raises(FileTooLargeError):
            file_service.save(too_big, ".png")

        assert list(tmp_path.iterdir()) == []

    def test_delete_removes_saved_file(self, file_service, tmp_path):
        """Borrar elimina el fichero guardado."""
        url = file_service.save(upload("a.png", PNG), ".png")

        deleted = file_service.delete(url)

        assert deleted
        assert list(tmp_path.iterdir()) == []

    def test_delete_ignores_path_traversal(self, file_service, tmp_path):
        """Una ruta con ../ no permite borrar ficheros fuera de la carpeta de subidas."""
        outside = tmp_path.parent / "secreto.txt"
        outside.write_text("no borrar")

        deleted = file_service.delete("/static/x/../../secreto.txt")

        assert not deleted
        assert outside.exists()

    @pytest.mark.parametrize("public_url", [None, "/static/x/no-existe.png"])
    def test_delete_of_missing_file_returns_false(self, file_service, public_url):
        """Borrar un fichero que no existe no falla y devuelve False."""
        assert not file_service.delete(public_url)
