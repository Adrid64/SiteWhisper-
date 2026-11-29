"""Fixtures compartidas por los tests.

Cada test usa bases de datos SQLite temporales y una colección de ChromaDB en
memoria, así que no toca los datos reales de la aplicación. El modelo de
embeddings y el LLM se sustituyen por dobles deterministas.
"""

import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import chromadb
import pytest

from app.db.connection import request_connections
from app.repositories.ChatRepository import ChatRepository
from app.repositories.URLRepository import URLRepository
from app.repositories.UserRepository import UserRepository
from app.services.ChatService import ChatService
from app.services.FileService import FileService
from app.services.LLMSelectionService import LLMSelectionService
from app.repositories.ChunkRepository import ChunkRepository
from app.validators.document_validator import MAX_DOCUMENT_BYTES
from tests.helpers import FakeApiKeys, FakeEmbeddings


@pytest.fixture(autouse=True)
def db_connections():
    """Simula el ciclo de una petición: conexiones propias que se cierran al terminar."""
    with request_connections():
        yield


@pytest.fixture
def url_repo(tmp_path) -> URLRepository:
    """Repositorio de URL sobre una url.db temporal."""
    repo = URLRepository(tmp_path / "url.db")
    repo.create_schema()
    return repo


@pytest.fixture
def chat_repo(tmp_path) -> ChatRepository:
    """Repositorio de chats sobre una chat.db temporal."""
    repo = ChatRepository(tmp_path / "chat.db")
    repo.create_schema()
    return repo


@pytest.fixture
def user_repo(tmp_path) -> UserRepository:
    """Repositorio de usuarios sobre una auth.db temporal."""
    repo = UserRepository(tmp_path / "auth.db")
    repo.create_schema()
    return repo


@pytest.fixture
def chunk_repo() -> ChunkRepository:
    """Repositorio de fragmentos sobre una colección nueva de ChromaDB en memoria."""
    store = ChunkRepository(
        chromadb.EphemeralClient(), collection_name=f"test_{uuid.uuid4().hex}"
    )
    store._batch_size = 2  # fuerza varios lotes aunque haya pocos fragmentos
    return store


@pytest.fixture
def embeddings() -> FakeEmbeddings:
    """Modelo de embeddings falso, que no carga ningún modelo."""
    return FakeEmbeddings()


@pytest.fixture
def api_keys() -> FakeApiKeys:
    """Claves de API falsas; al principio, ninguna."""
    return FakeApiKeys()


@pytest.fixture
def documents(tmp_path) -> FileService:
    """Almacenamiento de documentos subidos en un directorio temporal."""
    return FileService(tmp_path / "documents", "/documents", MAX_DOCUMENT_BYTES)


@pytest.fixture
def chat_service(chat_repo, api_keys, url_repo, chunk_repo, documents) -> ChatService:
    """ChatService con los repositorios temporales y la selección de modelo real."""
    return ChatService(
        chat_repo, url_repo, chunk_repo, documents, LLMSelectionService(api_keys, chat_repo)
    )


@pytest.fixture
def local_site():
    """
    Servidor HTTP local con rutas configurables por el test.

    Uso: ``local_site.routes["/ruta"] = (status, content_type, body)``, con un cuarto
    elemento opcional para cabeceras extra, por ejemplo ``{"Location": "/otra"}``.
    Devuelve un objeto con ``url`` (base) y ``hits`` (rutas pedidas).
    """
    site = SimpleNamespace(routes={}, hits=[], url="")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            """Responde con la ruta configurada, 404 si no lo está, o nada si es «timeout»."""
            site.hits.append(self.path)
            status, content_type, body, *extra = site.routes.get(
                self.path, (404, "text/plain", b"")
            )
            if status == "timeout":
                threading.Event().wait(5)
                return
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            for name, value in (extra[0] if extra else {}).items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            """No escribe cada petición en la salida de las pruebas."""
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    site.url = f"http://127.0.0.1:{server.server_address[1]}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield site
    server.shutdown()
