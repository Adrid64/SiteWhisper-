"""Registro e inicio de sesión de los usuarios."""

from datetime import datetime, timezone
from typing import Optional

from starlette.concurrency import run_in_threadpool

from app.models.UserModel import UserModel
from app.repositories.UserRepository import UserRepository
from app.utils.passwords import hash_password, verify_password


class AuthError(Exception):
    """Error que se muestra al usuario, con la clave i18n del mensaje."""

    def __init__(self, message_key: str):
        """
        Crea el error.

        Args:
            message_key (str): Clave del mensaje de error que se muestra al usuario.
        """
        super().__init__(message_key)
        self.message_key = message_key


class AuthService:
    """Registro e inicio de sesión de los usuarios."""

    def __init__(self, user_repository: UserRepository):
        """
        Prepara el servicio de autenticación.

        Args:
            user_repository (UserRepository): Repositorio de usuarios.
        """
        self.user_repository = user_repository

    async def signup(self, name: str, email: str, password: str) -> UserModel:
        """
        Registra a un usuario nuevo, guardando solo el hash de su contraseña.

        Args:
            name (str): Nombre, ya normalizado.
            email (str): Email, ya normalizado.
            password (str): Contraseña en plano.

        Returns:
            UserModel: El usuario creado.

        Raises:
            AuthError: Si ya hay una cuenta con ese email.
        """
        if self.user_repository.email_exists(email):
            raise AuthError("auth.errors.email_exists")

        password_hash = await run_in_threadpool(hash_password, password)
        created_at = datetime.now(timezone.utc).isoformat()
        user = self.user_repository.create_user(name, email, password_hash, created_at)
        if user is None:
            # Otra petición ha registrado el mismo email mientras se calculaba el hash
            raise AuthError("auth.errors.email_exists")
        return user

    async def login(self, email: str, password: str) -> Optional[UserModel]:
        """
        Comprueba las credenciales de un usuario.

        Args:
            email (str): Email del usuario.
            password (str): Contraseña en plano.

        Returns:
            Optional[UserModel]: El usuario, o None si el email o la contraseña no son
                correctos.
        """
        user = self.user_repository.get_by_email(email)
        if not user or not await run_in_threadpool(verify_password, password, user.password_hash):
            return None
        return user
