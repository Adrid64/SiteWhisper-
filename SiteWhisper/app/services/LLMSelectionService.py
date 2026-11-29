"""Elección del modelo de lenguaje y de la clave de API de cada chat."""

from typing import Optional

from app.llm.catalog import DEFAULT_MODEL
from app.models.ChatModel import ChatSessionModel
from app.repositories.ChatRepository import ChatRepository
from app.services.ApiKeyService import ApiKeyService


class LLMSelectionService:
    """
    Decide qué modelo y qué API key usa cada chat.

    El modelo por defecto está siempre disponible, con la clave del servidor si el
    usuario no ha guardado una propia. Los demás modelos necesitan la clave del
    usuario. Cada chat recuerda el último modelo elegido.
    """

    def __init__(self, api_keys: ApiKeyService, chat_repository: ChatRepository):
        """
        Recibe las claves de API de los usuarios y el repositorio de chats, donde se guarda
        el modelo de cada chat.

        Args:
            api_keys (ApiKeyService): Servicio de claves de API.
            chat_repository (ChatRepository): Repositorio de chats.
        """
        self.api_keys = api_keys
        self.chat_repository = chat_repository

    def _user_keys(self, user_email: Optional[str]) -> dict[str, str]:
        """
        Lee las API keys del usuario.

        Args:
            user_email (Optional[str]): Email del usuario, o None si es un visitante anónimo.

        Returns:
            dict[str, str]: Clave de cada modelo; ninguna si es anónimo.
        """
        if not user_email:
            return {}
        return {key.model_id: key.api_key for key in self.api_keys.get_api_keys(user_email)}

    def available_models(self, user_email: Optional[str]) -> list[str]:
        """
        Lista los modelos que el usuario puede elegir.

        Args:
            user_email (Optional[str]): Email del usuario, o None si es un visitante anónimo.

        Returns:
            list[str]: El modelo por defecto y aquellos cuya API key ha guardado.
        """
        return [DEFAULT_MODEL] + [
            model for model in self._user_keys(user_email) if model != DEFAULT_MODEL
        ]

    def _key_for(
        self, model_id: str, user_keys: dict[str, str]
    ) -> Optional[tuple[str, Optional[str]]]:
        """
        Busca la clave con la que se puede usar un modelo.

        Args:
            model_id (str): Identificador del modelo.
            user_keys (dict[str, str]): Claves del usuario por modelo.

        Returns:
            Optional[tuple[str, Optional[str]]]: Modelo y clave, o None si no se puede usar. La
                clave None significa que se usa la del servidor, que solo vale para el modelo
                por defecto.
        """
        if model_id in user_keys:
            return model_id, user_keys[model_id]
        if model_id == DEFAULT_MODEL:
            return DEFAULT_MODEL, None
        return None

    def resolve(
        self,
        user_email: Optional[str],
        session: Optional[ChatSessionModel],
        model_id_override: Optional[str] = None,
    ) -> tuple[str, Optional[str]]:
        """
        Elige el modelo y la API key con los que responde un chat.

        Si el usuario ha elegido un modelo en el chat y puede usarlo, se usa ese y se guarda en
        la sesión para las siguientes preguntas. Si no, se usa el de la sesión. Si el usuario
        ya no tiene la clave de ese modelo porque la borró, se pasa al modelo por defecto, para
        no usar nunca la clave de un proveedor con el modelo de otro.

        Args:
            user_email (Optional[str]): Email del usuario, o None si es un visitante anónimo.
            session (Optional[ChatSessionModel]): Sesión del chat, si existe.
            model_id_override (Optional[str]): Modelo elegido en el chat, si lo hay.

        Returns:
            tuple[str, Optional[str]]: Modelo y API key descifrada; la clave es None si se usa
                la del servidor.
        """
        user_keys = self._user_keys(user_email)
        chosen = self._key_for(model_id_override, user_keys) if model_id_override else None
        if chosen:
            if session and session.llm_model != model_id_override:
                self.chat_repository.update_session_model(session.id, model_id_override)
            return chosen
        model_id = session.llm_model if session else DEFAULT_MODEL
        return self._key_for(model_id, user_keys) or self._key_for(DEFAULT_MODEL, user_keys)
