"""Datos personales y foto de perfil de los usuarios."""

from typing import Optional

from fastapi import UploadFile
from starlette.concurrency import run_in_threadpool

from app.models.UserModel import UserModel
from app.repositories.UserRepository import UserRepository
from app.services.FileService import FileService


class ProfileService:
    """Datos personales y foto de perfil de los usuarios."""

    def __init__(self, user_repository: UserRepository, file_service: FileService):
        """
        Recibe el repositorio de usuarios y el servicio que guarda las fotos de perfil.

        Args:
            user_repository (UserRepository): Repositorio de usuarios.
            file_service (FileService): Ficheros de las fotos de perfil.
        """
        self.user_repository = user_repository
        self.file_service = file_service

    def get_user(self, email: str) -> Optional[UserModel]:
        """
        Busca los datos del usuario.

        Args:
            email (str): Email del usuario.

        Returns:
            Optional[UserModel]: El usuario, o None si ya no existe.
        """
        return self.user_repository.get_by_email(email)

    async def update_profile(
        self,
        email: str,
        name: str,
        last_name: Optional[str],
        picture: Optional[UploadFile] = None,
        extension: str = "",
    ) -> Optional[str]:
        """
        Actualiza el nombre, los apellidos y, si se sube una, la foto de perfil.

        La foto antigua solo se borra cuando la BD ya apunta a la nueva; si falla la BD, se
        borra la nueva y el perfil queda como estaba.

        Args:
            email (str): Email del usuario.
            name (str): Nombre del usuario.
            last_name (Optional[str]): Apellidos, si los hay.
            picture (Optional[UploadFile]): Foto nueva, ya validada.
            extension (str): Extensión de la foto.

        Returns:
            Optional[str]: URL de la foto nueva, o None si no ha cambiado.

        Raises:
            FileTooLargeError: Si la foto supera el tamaño máximo.
        """
        user = self.user_repository.get_by_email(email)
        old_picture = user.profile_picture if user else None

        new_picture = None
        if picture and picture.filename:
            new_picture = await run_in_threadpool(self.file_service.save, picture, extension)

        try:
            self.user_repository.update_user_profile(
                email, name, last_name, new_picture or old_picture
            )
        except Exception:
            if new_picture:
                self.file_service.delete(new_picture)
            raise

        if new_picture and old_picture:
            self.file_service.delete(old_picture)
        return new_picture
