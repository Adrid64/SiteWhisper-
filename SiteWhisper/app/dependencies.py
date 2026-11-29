"""
Define cómo se construye cada servicio y repositorio para inyectarlo con FastAPI.

Los controladores reciben los servicios con Depends, y los tests los sustituyen con
app.dependency_overrides.
"""

from functools import lru_cache

import chromadb
from cryptography.fernet import Fernet
from fastapi import Depends

from app import config
from app.repositories.AdminRepository import AdminRepository
from app.repositories.ChatRepository import ChatRepository
from app.repositories.ChunkRepository import ChunkRepository
from app.repositories.URLRepository import URLRepository
from app.repositories.UserRepository import UserRepository
from app.services.AdminService import AdminService
from app.services.ApiKeyService import ApiKeyService
from app.services.AuthService import AuthService
from app.services.ChatService import ChatService
from app.services.EmbeddingsService import EmbeddingsService
from app.services.FileService import FileService
from app.services.IngestService import IngestService
from app.services.KeywordSearchService import KeywordSearchService
from app.services.LLMSelectionService import LLMSelectionService
from app.services.ProfileService import ProfileService
from app.services.RagService import RagService
from app.services.ScraperService import ScraperService
from app.validators.document_validator import MAX_DOCUMENT_BYTES
from app.validators.profile_validator import MAX_PROFILE_PICTURE_BYTES


# Repositorios


def get_user_repository() -> UserRepository:
    """
    Proveedor de UserRepository.

    Returns:
        UserRepository: Repositorio de usuarios.
    """
    return UserRepository(config.USERS_DB)


def get_url_repository() -> URLRepository:
    """
    Proveedor de URLRepository.

    Returns:
        URLRepository: Repositorio de URLs.
    """
    return URLRepository(config.URL_DB)


def get_chat_repository() -> ChatRepository:
    """
    Proveedor de ChatRepository.

    Returns:
        ChatRepository: Repositorio de chats.
    """
    return ChatRepository(config.CHAT_DB)


# Objetos compartidos por toda la aplicación: se crean una sola vez. Los que cargan
# recursos se crean al arrancar,
# en main.py, para que la primera petición no pague ese tiempo.


@lru_cache()
def get_embeddings_service() -> EmbeddingsService:
    """
    Proveedor de EmbeddingsService.

    Returns:
        EmbeddingsService: Servicio de embeddings.
    """
    return EmbeddingsService()


@lru_cache()
def get_chunk_repository() -> ChunkRepository:
    """
    Proveedor de ChunkRepository, conectado al contenedor de ChromaDB.

    Returns:
        ChunkRepository: Repositorio de fragmentos.
    """
    client = chromadb.HttpClient(host=config.CHROMA_HOST, port=config.CHROMA_PORT)
    return ChunkRepository(client, collection_name=config.CHROMA_COLLECTION)


@lru_cache()
def get_keyword_search_service() -> KeywordSearchService:
    """
    Proveedor de KeywordSearchService. Es único para que su caché de índices dure entre
    peticiones.

    Returns:
        KeywordSearchService: Búsqueda por palabras clave.
    """
    return KeywordSearchService(get_chunk_repository())


@lru_cache()
def get_api_key_cipher() -> Fernet:
    """
    Crea el cifrador de las API keys de los usuarios.

    Returns:
        Fernet: El cifrador.
    """
    return Fernet(config.require_env("API_KEY_ENCRYPTION_KEY").encode())


@lru_cache()
def get_file_service() -> FileService:
    """
    Proveedor de FileService para las fotos de perfil.

    Returns:
        FileService: Ficheros de las fotos de perfil.
    """
    return FileService(
        upload_dir=config.PROFILE_UPLOADS_DIR,
        url_prefix=config.PROFILE_UPLOADS_URL,
        max_size=MAX_PROFILE_PICTURE_BYTES,
    )


@lru_cache()
def get_document_file_service() -> FileService:
    """
    Proveedor de FileService para los documentos subidos.

    Returns:
        FileService: Ficheros de los documentos subidos.
    """
    return FileService(
        upload_dir=config.DOCUMENTS_DIR,
        url_prefix=config.DOCUMENTS_URL,
        max_size=MAX_DOCUMENT_BYTES,
    )


# Servicios por petición


def get_admin_service() -> AdminService:
    """
    Proveedor de AdminService, con las bases de datos que se pueden explorar.

    Returns:
        AdminService: Servicio del panel de administración.
    """
    return AdminService(
        {"chat": AdminRepository(config.CHAT_DB), "url": AdminRepository(config.URL_DB)}
    )


def get_scraper_service() -> ScraperService:
    """
    Proveedor de ScraperService.

    Returns:
        ScraperService: Rastreador de webs.
    """
    return ScraperService()


def get_rag_service(
    chunk_repository: ChunkRepository = Depends(get_chunk_repository),
    embeddings: EmbeddingsService = Depends(get_embeddings_service),
    keyword_search: KeywordSearchService = Depends(get_keyword_search_service),
) -> RagService:
    """
    Proveedor de RagService, con búsqueda híbrida.

    Args:
        chunk_repository (ChunkRepository): Repositorio de fragmentos.
        embeddings (EmbeddingsService): Servicio de embeddings.
        keyword_search (KeywordSearchService): Búsqueda por palabras clave.

    Returns:
        RagService: Servicio RAG.
    """
    return RagService(
        chunk_repository=chunk_repository,
        embeddings_service=embeddings,
        keyword_search=keyword_search,
    )


def get_auth_service(user_repo: UserRepository = Depends(get_user_repository)) -> AuthService:
    """
    Proveedor de AuthService.

    Args:
        user_repo (UserRepository): Repositorio de usuarios.

    Returns:
        AuthService: Servicio de autenticación.
    """
    return AuthService(user_repository=user_repo)


def get_api_key_service(
    user_repo: UserRepository = Depends(get_user_repository),
    cipher: Fernet = Depends(get_api_key_cipher),
) -> ApiKeyService:
    """
    Proveedor de ApiKeyService.

    Args:
        user_repo (UserRepository): Repositorio de usuarios.
        cipher (Fernet): Cifrador de las API keys.

    Returns:
        ApiKeyService: Servicio de claves de API.
    """
    return ApiKeyService(user_repository=user_repo, cipher=cipher)


def get_profile_service(
    user_repo: UserRepository = Depends(get_user_repository),
    file_service: FileService = Depends(get_file_service),
) -> ProfileService:
    """
    Proveedor de ProfileService.

    Args:
        user_repo (UserRepository): Repositorio de usuarios.
        file_service (FileService): Ficheros de las fotos de perfil.

    Returns:
        ProfileService: Servicio del perfil.
    """
    return ProfileService(user_repository=user_repo, file_service=file_service)


def get_llm_selection_service(
    api_keys: ApiKeyService = Depends(get_api_key_service),
    chat_repo: ChatRepository = Depends(get_chat_repository),
) -> LLMSelectionService:
    """
    Proveedor de LLMSelectionService.

    Args:
        api_keys (ApiKeyService): Servicio de claves de API.
        chat_repo (ChatRepository): Repositorio de chats.

    Returns:
        LLMSelectionService: Selección de modelo.
    """
    return LLMSelectionService(api_keys=api_keys, chat_repository=chat_repo)


def get_chat_service(
    chat_repo: ChatRepository = Depends(get_chat_repository),
    url_repo: URLRepository = Depends(get_url_repository),
    chunk_repository: ChunkRepository = Depends(get_chunk_repository),
    document_files: FileService = Depends(get_document_file_service),
    llm_selection: LLMSelectionService = Depends(get_llm_selection_service),
) -> ChatService:
    """
    Proveedor de ChatService.

    Args:
        chat_repo (ChatRepository): Repositorio de chats.
        url_repo (URLRepository): Repositorio de URLs.
        chunk_repository (ChunkRepository): Repositorio de fragmentos.
        document_files (FileService): Ficheros de los documentos subidos.
        llm_selection (LLMSelectionService): Selección de modelo.

    Returns:
        ChatService: Servicio de chats.
    """
    return ChatService(
        chat_repository=chat_repo,
        url_repository=url_repo,
        chunk_repository=chunk_repository,
        document_files=document_files,
        llm_selection=llm_selection,
    )


def get_ingest_service(
    chunk_repository: ChunkRepository = Depends(get_chunk_repository),
    chat: ChatService = Depends(get_chat_service),
    scraper: ScraperService = Depends(get_scraper_service),
    embeddings: EmbeddingsService = Depends(get_embeddings_service),
    url_repo: URLRepository = Depends(get_url_repository),
    document_files: FileService = Depends(get_document_file_service),
) -> IngestService:
    """
    Proveedor de IngestService.

    Args:
        chunk_repository (ChunkRepository): Repositorio de fragmentos.
        chat (ChatService): Servicio de chats.
        scraper (ScraperService): Rastreador de webs.
        embeddings (EmbeddingsService): Servicio de embeddings.
        url_repo (URLRepository): Repositorio de URLs.
        document_files (FileService): Ficheros de los documentos subidos.

    Returns:
        IngestService: Servicio de análisis de fuentes.
    """
    return IngestService(
        chunk_repository=chunk_repository,
        chat_service=chat,
        scraper_service=scraper,
        embeddings_service=embeddings,
        url_repository=url_repo,
        document_files=document_files,
    )
