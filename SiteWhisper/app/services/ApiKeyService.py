"""Claves de API que guardan los usuarios para usar otros modelos de lenguaje."""

import logging
from datetime import datetime, timezone

from cryptography.fernet import Fernet, InvalidToken

from app.llm.catalog import is_supported_model
from app.llm.factory import get_chat_model
from app.models.UserModel import APIKeyModel
from app.repositories.UserRepository import UserRepository

logger = logging.getLogger(__name__)


class ApiKeyError(Exception):
    """Error que se muestra al usuario, con la clave i18n del mensaje y sus parámetros."""

    def __init__(self, message_key: str, **params):
        """
        Crea el error.

        Args:
            message_key (str): Clave del mensaje que se muestra.
            **params: Valores del mensaje.
        """
        super().__init__(message_key)
        self.message_key = message_key
        self.params = params


class ApiKeyService:
    """Guarda cifradas las claves de API de los usuarios y comprueba que funcionan."""

    def __init__(self, user_repository: UserRepository, cipher: Fernet):
        """
        Prepara el servicio de claves de API.

        Args:
            user_repository (UserRepository): Repositorio de usuarios.
            cipher (Fernet): Cifrador con el que se guardan las claves.
        """
        self.user_repository = user_repository
        self._fernet = cipher

    def get_api_keys(self, user_email: str) -> list[APIKeyModel]:
        """
        Lee las claves de API del usuario y las descifra.

        Las que no se pueden descifrar se omiten.

        Args:
            user_email (str): Email del usuario.

        Returns:
            list[APIKeyModel]: Claves descifradas.
        """
        result = []
        for row in self.user_repository.get_api_keys(user_email):
            try:
                plain_key = self._fernet.decrypt(row.api_key.encode()).decode()
            except InvalidToken:
                logger.warning(
                    "No se puede descifrar la API key de %s para %s", user_email, row.model_id
                )
                continue
            result.append(
                APIKeyModel(model_id=row.model_id, api_key=plain_key, created_at=row.created_at)
            )
        return result

    def add_api_key(self, user_email: str, model_id: str, api_key: str) -> None:
        """
        Guarda cifrada la clave de un modelo, o sustituye la que hubiera.

        Args:
            user_email (str): Email del usuario.
            model_id (str): Identificador del modelo.
            api_key (str): Clave en plano.
        """
        created_at = datetime.now(timezone.utc).isoformat()
        encrypted_key = self._fernet.encrypt(api_key.encode()).decode()
        self.user_repository.add_api_key(user_email, model_id, encrypted_key, created_at)

    async def validate_and_add_api_key(self, user_email: str, model_id: str, api_key: str) -> None:
        """
        Comprueba la clave con una pregunta corta al modelo y, si responde, la guarda. La
        llamada al proveedor es asíncrona, así que no bloquea el servidor mientras responde.

        Args:
            user_email (str): Email del usuario.
            model_id (str): Identificador del modelo.
            api_key (str): Clave en plano.

        Raises:
            ApiKeyError: Si el modelo no está en el catálogo, la clave está vacía o el proveedor
                la rechaza (sin saldo, sin permisos o no válida).
        """
        if not is_supported_model(model_id):
            raise ApiKeyError("profile.errors.unsupported_model")
        api_key = (api_key or "").strip()
        if not api_key:
            raise ApiKeyError("profile.errors.empty_api_key")

        try:
            await get_chat_model(model_id, api_key).ainvoke("Hola")
        except Exception as e:
            code = getattr(e, "status_code", None) or getattr(e, "code", None)
            error = f"{type(e).__name__} ({code})" if code else type(e).__name__
            raise ApiKeyError("profile.errors.api_key_validation", error=error) from e

        self.add_api_key(user_email, model_id, api_key)

    def delete_api_key(self, user_email: str, model_id: str) -> None:
        """
        Borra la clave que el usuario guardó para un modelo.

        Args:
            user_email (str): Email del usuario.
            model_id (str): Identificador del modelo.
        """
        self.user_repository.delete_api_key(user_email, model_id)
