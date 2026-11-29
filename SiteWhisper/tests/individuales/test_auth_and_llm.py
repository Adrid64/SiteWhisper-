"""Fábrica de modelos LLM, AuthService (contraseñas) y ApiKeyService (claves cifradas)."""

import asyncio

import pytest
from cryptography.fernet import Fernet

import app.services.ApiKeyService as api_keys_module
from app.llm.catalog import DEFAULT_MODEL, is_supported_model
from app.llm.factory import MissingAPIKeyError, UnsupportedModelError, get_chat_model
from app.services.ApiKeyService import ApiKeyError, ApiKeyService
from app.services.AuthService import AuthError, AuthService


class TestGetChatModel:
    def test_unknown_model_is_rejected_instead_of_replaced(self):
        """
        Un modelo que no está en el catálogo da error en vez de cambiarse por Gemini sin avisar.
        """
        with pytest.raises(UnsupportedModelError):
            get_chat_model("modelo-inventado", "k")

    def test_non_default_model_requires_a_user_key(self, monkeypatch):
        """La clave del servidor no sirve para modelos distintos del de por defecto."""
        monkeypatch.setenv("GEMINI_API_KEY", "clave-servidor")

        with pytest.raises(MissingAPIKeyError):
            get_chat_model("gemini-3.1-pro-preview")

    def test_default_model_uses_the_server_key(self, monkeypatch):
        """El modelo por defecto funciona con la clave del servidor si el usuario no tiene una."""
        monkeypatch.setenv("GEMINI_API_KEY", "clave-servidor")

        client = get_chat_model(DEFAULT_MODEL)

        assert client.google_api_key.get_secret_value() == "clave-servidor"

    def test_default_model_without_server_key_fails(self, monkeypatch):
        """Sin clave del usuario ni del servidor, el modelo por defecto da error."""
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)

        with pytest.raises(MissingAPIKeyError):
            get_chat_model(DEFAULT_MODEL)

    @pytest.mark.parametrize("model_id, client", [
        ("gemini-3.1-pro-preview", "ChatGoogleGenerativeAI"),
        ("openai/gpt-oss-20b", "ChatOpenAI"),
    ])
    def test_each_provider_gets_its_client(self, model_id, client):
        """Cada modelo usa el cliente LangChain de su proveedor (Google o Groq)."""
        assert type(get_chat_model(model_id, "k")).__name__ == client

    @pytest.mark.parametrize("model_id, supported", [
        (DEFAULT_MODEL, True),
        ("modelo-inventado", False),
        (None, False),
    ])
    def test_catalog_recognises_supported_models(self, model_id, supported):
        """El catálogo reconoce los modelos soportados y rechaza los demás."""
        assert is_supported_model(model_id) is supported


@pytest.fixture
def auth_service(user_repo) -> AuthService:
    """AuthService sobre una auth.db temporal."""
    return AuthService(user_repo)


@pytest.fixture
def api_key_service(user_repo) -> ApiKeyService:
    """ApiKeyService con una clave de cifrado nueva."""
    return ApiKeyService(user_repo, Fernet(Fernet.generate_key()))


@pytest.fixture
def registered_user(auth_service):
    """Correo de un usuario ya registrado."""
    asyncio.run(auth_service.signup("Ana", "ana@x.com", "secreta"))
    return "ana@x.com"


class TestAuthService:
    def test_login_with_correct_password(self, auth_service, registered_user):
        """Un usuario registrado puede iniciar sesión con su contraseña."""
        user = asyncio.run(auth_service.login(registered_user, "secreta"))

        assert user.email == registered_user

    def test_login_with_wrong_password_fails(self, auth_service, registered_user):
        """Con una contraseña incorrecta no se inicia sesión."""
        assert asyncio.run(auth_service.login(registered_user, "incorrecta")) is None

    def test_login_of_unknown_user_fails(self, auth_service):
        """Un email que no está registrado no puede iniciar sesión."""
        assert asyncio.run(auth_service.login("nadie@x.com", "secreta")) is None

    def test_password_is_not_stored_in_plain_text(self, registered_user, user_repo):
        """La contraseña se guarda con hash, nunca en texto plano."""
        stored = user_repo.get_by_email(registered_user)

        assert "secreta" not in stored.password_hash

    def test_signup_racing_another_one_shows_the_duplicate_email_error(
        self, auth_service, registered_user, user_repo, monkeypatch
    ):
        """
        Si otra petición registra el mismo email mientras se calcula el hash, se muestra el
        error de email duplicado en lugar de un error del servidor.
        """
        monkeypatch.setattr(user_repo, "email_exists", lambda email: False)

        with pytest.raises(AuthError) as error:
            asyncio.run(auth_service.signup("Ana", registered_user, "secreta"))

        assert error.value.message_key == "auth.errors.email_exists"


class TestApiKeyService:
    def test_api_keys_are_stored_encrypted(self, api_key_service, user_repo):
        """Las API keys se guardan cifradas en la base de datos."""
        api_key_service.add_api_key("ana@x.com", "gemini-3.1-pro-preview", "mi-clave")

        [stored] = user_repo.get_api_keys("ana@x.com")
        assert stored.api_key != "mi-clave"

    def test_api_keys_are_returned_decrypted(self, api_key_service):
        """Al leer las API keys, el servicio las devuelve descifradas."""
        api_key_service.add_api_key("ana@x.com", "gemini-3.1-pro-preview", "mi-clave")

        [key] = api_key_service.get_api_keys("ana@x.com")

        assert (key.model_id, key.api_key) == ("gemini-3.1-pro-preview", "mi-clave")

    @pytest.mark.parametrize("model_id, api_key, message_key", [
        ("modelo-inventado", "k", "profile.errors.unsupported_model"),
        (DEFAULT_MODEL, "   ", "profile.errors.empty_api_key"),
    ])
    def test_invalid_model_or_key_is_rejected_before_calling_the_llm(
        self, api_key_service, model_id, api_key, message_key
    ):
        """
        Un modelo no soportado o una clave vacía se rechazan sin llamar al LLM ni guardar nada.
        """
        with pytest.raises(ApiKeyError) as error:
            asyncio.run(api_key_service.validate_and_add_api_key("ana@x.com", model_id, api_key))

        assert error.value.message_key == message_key
        assert api_key_service.get_api_keys("ana@x.com") == []

    def test_working_api_key_is_saved(self, api_key_service, monkeypatch):
        """Una API key con la que el LLM responde se guarda, sin espacios sobrantes."""
        class WorkingLLM:
            async def ainvoke(self, prompt):
                """Responde como un modelo que acepta la clave."""
                return "Hola"

        monkeypatch.setattr(
            api_keys_module, "get_chat_model", lambda model_id, api_key: WorkingLLM()
        )

        asyncio.run(api_key_service.validate_and_add_api_key(
            "ana@x.com", "gemini-3.1-pro-preview", " mi-clave "
        ))

        [key] = api_key_service.get_api_keys("ana@x.com")
        assert (key.model_id, key.api_key) == ("gemini-3.1-pro-preview", "mi-clave")

    def test_api_key_rejected_by_the_provider_is_not_saved(self, api_key_service, monkeypatch):
        """Si el proveedor rechaza la clave, se informa del motivo y no se guarda."""
        class RejectedKey(Exception):
            status_code = 401

        def failing_llm(model_id, api_key):
            """Modelo cuyo proveedor rechaza la clave."""
            raise RejectedKey()
        monkeypatch.setattr(api_keys_module, "get_chat_model", failing_llm)

        with pytest.raises(ApiKeyError) as error:
            asyncio.run(api_key_service.validate_and_add_api_key(
                "ana@x.com", "gemini-3.1-pro-preview", "clave-mala"
            ))

        assert error.value.message_key == "profile.errors.api_key_validation"
        assert error.value.params == {"error": "RejectedKey (401)"}
        assert api_key_service.get_api_keys("ana@x.com") == []
