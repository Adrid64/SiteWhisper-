"""Endpoints HTTP de principio a fin: rutas, sesiones, reglas de acceso y plantillas.

Cada TestClient hace de un navegador distinto, con sus propias cookies. Solo se
sustituyen el rastreo web y el LLM; el resto de la aplicación es real, con bases
de datos temporales.
"""

import html
import io
import json
import re
import sqlite3
from types import SimpleNamespace
from urllib.parse import parse_qs, quote, urlparse

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

import app.services.RagService as rag_module
from app import dependencies
from app.i18n import translate
from app.repositories.AdminRepository import AdminRepository
from app.services.AdminService import AdminService
from app.services.ApiKeyService import ApiKeyService
from app.services.AuthService import AuthService
from app.services.ChatService import ChatService
from app.services.FileService import FileService
from app.services.IngestService import IngestService
from app.services.KeywordSearchService import KeywordSearchService
from app.services.LLMSelectionService import LLMSelectionService
from app.services.ProfileService import ProfileService
from app.services.RagService import RagService
from app.validators.profile_validator import MAX_PROFILE_PICTURE_BYTES
from app.web import create_app
from tests.helpers import FakeEmbeddings, FakeScraper, pdf_bytes, site_pages

URL = "https://a.com/"
PASSWORD = "secreta1"
ANSWER = "Respuesta de prueba [1]."


@pytest.fixture
def scraper() -> FakeScraper:
    """Rastreador falso que devuelve una página con texto de la web de prueba."""
    return FakeScraper(site_pages(URL, ["Contenido de la web"]))


@pytest.fixture
def app(chat_repo, url_repo, user_repo, chunk_repo, scraper, documents, tmp_path, monkeypatch):
    """Aplicación real con bases de datos temporales, rastreo falso y LLM falso."""
    auth_service = AuthService(user_repo)
    api_key_service = ApiKeyService(user_repo, Fernet(Fernet.generate_key()))
    chat_service = ChatService(
        chat_repo, url_repo, chunk_repo, documents, LLMSelectionService(api_key_service, chat_repo)
    )
    embeddings = FakeEmbeddings()
    ingest_service = IngestService(
        scraper, chunk_repo, chat_service, embeddings, url_repo, documents
    )
    rag_service = RagService(chunk_repo, embeddings, KeywordSearchService(chunk_repo))
    file_service = FileService(
        tmp_path / "uploads", "/static/uploads/profiles", MAX_PROFILE_PICTURE_BYTES
    )
    profile_service = ProfileService(user_repo, file_service)

    async def answer_stream(messages):
        """Respuesta del modelo falso, en un solo trozo."""
        yield SimpleNamespace(content=ANSWER)

    fake_llm = SimpleNamespace(astream=answer_stream)
    monkeypatch.setattr(rag_module, "get_chat_model", lambda model_id, api_key: fake_llm)
    admin_service = AdminService(
        {
            "chat": AdminRepository(tmp_path / "chat.db"),
            "url": AdminRepository(tmp_path / "url.db"),
        }
    )

    application = create_app(session_secret="secreto-de-prueba")
    application.dependency_overrides.update({
        dependencies.get_auth_service: lambda: auth_service,
        dependencies.get_chat_service: lambda: chat_service,
        dependencies.get_ingest_service: lambda: ingest_service,
        dependencies.get_rag_service: lambda: rag_service,
        dependencies.get_api_key_service: lambda: api_key_service,
        dependencies.get_profile_service: lambda: profile_service,
        dependencies.get_admin_service: lambda: admin_service,
    })
    application.state.services = SimpleNamespace(
        auth=auth_service, chat=chat_service, profile=profile_service
    )
    return application


@pytest.fixture
def new_client(app):
    """Crea un navegador nuevo, con sus propias cookies."""
    return lambda: TestClient(app, follow_redirects=False)


@pytest.fixture
def visitor(new_client) -> TestClient:
    """Visitante anónimo."""
    return new_client()


def signup(client: TestClient, email: str, migrate_url: str | None = None):
    """Registra un usuario; con ``migrate_url``, desde el chat anónimo de esa URL."""
    data = {"name": "Usuario de prueba", "email": email, "password": PASSWORD}
    if migrate_url:
        data["migrate_url"] = migrate_url
    return client.post("/signup", data=data)


@pytest.fixture
def user(new_client) -> TestClient:
    """Navegador de un usuario registrado y con la sesión iniciada."""
    client = new_client()
    signup(client, "ana@x.com")
    return client


def ingest(client: TestClient, url: str = URL):
    """Pide el análisis de una URL."""
    return client.post("/url", data={"url": url})


def chat_url(url: str = URL) -> str:
    """Dirección del chat de una URL."""
    return f"/chat?url={quote(url, safe='')}"


def shows(response, text: str) -> bool:
    """Indica si la página muestra el texto (escapado como lo hace la plantilla)."""
    return html.escape(text) in response.text


def url_count(tmp_path) -> int:
    """Número de filas de la tabla urls."""
    with sqlite3.connect(tmp_path / "url.db") as conn:
        return conn.execute("SELECT COUNT(*) FROM urls").fetchone()[0]


def is_closed(connection: sqlite3.Connection) -> bool:
    """Indica si la conexión SQLite está cerrada."""
    try:
        connection.execute("SELECT 1")
    except sqlite3.ProgrammingError:
        return True
    return False


class TestAuthentication:
    def test_signup_logs_the_user_in(self, new_client):
        """Al registrarse, el usuario queda con la sesión iniciada."""
        client = new_client()

        response = signup(client, "ana@x.com")

        assert response.status_code == 303
        assert client.get("/historial").status_code == 200

    def test_signup_with_short_password_shows_the_error(self, visitor):
        """Un registro con contraseña demasiado corta muestra el error traducido."""
        response = visitor.post(
            "/signup", data={"name": "Usuario de prueba", "email": "ana@x.com", "password": "123"}
        )

        assert response.status_code == 200
        assert shows(response, translate("es", "auth.errors.password_min"))

    @pytest.mark.parametrize("email", ["ana@correo", "ana@prueba.test"])
    def test_signup_with_invalid_email_shows_the_error(self, visitor, email):
        """
        Un email que el navegador acepta pero no es válido muestra el error en el formulario, no un
        error 422.
        """
        response = visitor.post(
            "/signup", data={"name": "Usuario de prueba", "email": email, "password": "secreta1"}
        )

        assert response.status_code == 200
        assert shows(response, translate("es", "auth.errors.invalid_email"))
        assert (
            visitor.post("/login", data={"email": email, "password": "secreta1"}).status_code
            == 200
        )

    def test_login_with_malformed_email_shows_invalid_credentials(self, visitor):
        """Un email mal formado al iniciar sesión se trata como unas credenciales incorrectas."""
        response = visitor.post("/login", data={"email": "ana@correo", "password": "x"})

        assert response.status_code == 200
        assert shows(response, translate("es", "auth.errors.invalid_credentials"))

    def test_login_with_wrong_password_shows_the_error(self, user, new_client):
        """Un inicio de sesión con contraseña incorrecta muestra el error traducido."""
        response = new_client().post(
            "/login", data={"email": "ana@x.com", "password": "incorrecta"}
        )

        assert response.status_code == 200
        assert shows(response, translate("es", "auth.errors.invalid_credentials"))

    def test_login_starts_a_session(self, user, new_client):
        """Con las credenciales correctas se inicia sesión."""
        client = new_client()

        client.post("/login", data={"email": "ana@x.com", "password": PASSWORD})

        assert client.get("/historial").status_code == 200

    def test_logout_ends_the_session(self, user):
        """Al cerrar sesión, las páginas privadas vuelven a pedir iniciarla."""
        user.get("/logout")

        assert user.get("/historial").headers["location"] == "/login"

    def test_errors_are_shown_in_the_chosen_language(self, visitor):
        """Tras elegir inglés, los errores se muestran en inglés."""
        visitor.post("/language", data={"lang": "en"})

        response = visitor.post("/login", data={"email": "nadie@x.com", "password": "x"})

        assert shows(response, translate("en", "auth.errors.invalid_credentials"))

    def test_language_change_never_leaves_the_app(self, visitor):
        """Tras cambiar el idioma se vuelve a la página anterior, pero nunca a otra web."""
        def back_to(referer: str) -> str:
            """Página a la que se vuelve tras cambiar de idioma desde ``referer``."""
            response = visitor.post(
                "/language", data={"lang": "en"}, headers={"referer": referer}
            )
            return response.headers["location"]

        assert back_to("http://testserver/chat?url=https%3A%2F%2Fa.com%2F") == (
            "/chat?url=https%3A%2F%2Fa.com%2F"
        )
        assert back_to("https://otra.example/pagina") == "/pagina"
        assert back_to("https://otra.example//otra.example/") == "/"


class TestPrivatePages:
    @pytest.mark.parametrize("path, redirect", [
        ("/historial", "/login"),
        ("/profile", "/login"),
        ("/admin/db", "/login"),
    ])
    def test_anonymous_visitors_are_redirected(self, visitor, path, redirect):
        """Las páginas privadas redirigen a los visitantes sin sesión."""
        response = visitor.get(path)

        assert response.status_code == 303
        assert response.headers["location"] == redirect

    def test_admin_panel_requires_the_admin_role(self, user):
        """Un usuario sin rol de administrador no puede ver el panel de administración."""
        response = user.get("/admin/db")

        assert response.headers["location"] == "/"

    @pytest.fixture
    def admin(self, app, user) -> TestClient:
        """Navegador de un usuario con rol de administrador (el rol se carga al iniciar sesión)."""
        app.state.services.auth.user_repository.set_role("ana@x.com", "admin")
        user.get("/logout")
        user.post("/login", data={"email": "ana@x.com", "password": PASSWORD})
        return user

    def test_admin_can_see_the_admin_panel(self, admin):
        """Un administrador puede ver el panel de administración."""
        response = admin.get("/admin/db")

        assert response.status_code == 200

    def test_missing_database_error_is_translated(self, admin, app, tmp_path):
        """Si una base de datos no existe, el panel lo indica con un mensaje traducido."""
        missing = tmp_path / "no-existe.db"
        app.dependency_overrides[dependencies.get_admin_service] = lambda: AdminService(
            {"chat": AdminRepository(missing)}
        )

        response = admin.get("/admin/db")

        assert shows(response, translate("es", "db.error_missing_db", path=missing))

    def test_url_tree_groups_pages_by_owner(self, admin, app):
        """El árbol de URLs del panel cuelga cada subpágina de la raíz de su mismo dueño."""
        urls = app.state.services.chat.url_repository
        for owner in ("ana@x.com", "otro@x.com"):
            urls.create_url(owner, URL, "Inicio", "t")
        urls.create_url("otro@x.com", URL + "sub", "Sub", "t", depth=2, parent_url=URL)

        tree = (
            AdminService({"url": AdminRepository(urls.db_path)})
            .get_table_view("url", "urls", 50)
            .url_tree
        )

        children = {root["owner"]: [c["url"] for c in root["children"]] for root in tree}
        assert children == {"ana@x.com": [], "otro@x.com": [URL + "sub"]}


class TestIngest:
    def test_processing_a_url_redirects_to_its_chat(self, visitor):
        """Procesar una URL lleva al chat de esa URL, con la URL codificada."""
        response = ingest(visitor)

        assert response.status_code == 303
        assert response.headers["location"] == chat_url()

    def test_ingest_errors_are_shown_on_the_home_page(self, visitor, scraper):
        """Si el rastreo falla, la página de inicio muestra el error traducido."""
        scraper.error = TimeoutError()

        response = ingest(visitor)

        assert response.status_code == 200
        assert shows(response, translate("es", "index.error_scrape"))


class TestDocuments:
    @staticmethod
    def upload(client: TestClient, name: str = "apuntes.pdf", data: bytes | None = None):
        """Sube un documento; por defecto, un PDF con texto."""
        data = pdf_bytes("Tema uno: introducción") if data is None else data
        return client.post(
            "/documents", files={"document": (name, io.BytesIO(data), "application/pdf")}
        )

    def test_visitors_cannot_upload_documents(self, visitor, tmp_path):
        """Un visitante sin sesión no puede subir documentos: se le manda a iniciar sesión."""
        response = self.upload(visitor)

        assert response.headers["location"] == "/login"
        assert not (tmp_path / "documents").exists()

    def test_home_page_offers_the_upload_only_to_users(self, visitor, user):
        """El formulario de subida solo aparece con la sesión iniciada."""
        assert 'id="document-form"' not in visitor.get("/").text
        assert 'id="document-form"' in user.get("/").text

    def test_uploading_a_document_opens_its_chat(self, user):
        """Subir un documento lleva a su chat, que muestra el nombre del fichero."""
        response = self.upload(user, name="contrato.pdf")

        chat = user.get(response.headers["location"])
        assert response.status_code == 303
        assert chat.status_code == 200
        assert shows(chat, "contrato.pdf")

    def test_answers_cite_the_document_pages(self, user):
        """Las citas de las respuestas enlazan a la página del documento."""
        document_url = parse_qs(urlparse(self.upload(user).headers["location"]).query)["url"][0]

        user.post("/chat/stream", data={"question": "¿Qué es?", "url": document_url})

        assert f'href="{document_url}#page=1"' in user.get(chat_url(document_url)).text

    def test_invalid_document_shows_the_translated_error(self, user):
        """Un fichero de tipo no admitido muestra el error traducido."""
        response = self.upload(user, name="foto.png", data=PNG)

        assert response.status_code == 200
        assert shows(response, translate("es", "index.error_document_type"))

    def test_owner_can_open_the_document(self, user):
        """El dueño puede abrir el documento en el navegador, con su nombre original."""
        document_url = parse_qs(urlparse(self.upload(user).headers["location"]).query)["url"][0]

        response = user.get(document_url)

        assert response.status_code == 200
        assert response.headers["content-type"] == "application/pdf"
        assert response.headers["content-disposition"] == 'inline; filename="apuntes.pdf"'

    def test_other_users_cannot_open_the_document(self, user, new_client):
        """Ni otro usuario ni un visitante pueden abrir un documento ajeno."""
        document_url = parse_qs(urlparse(self.upload(user).headers["location"]).query)["url"][0]
        other = new_client()
        signup(other, "otro@x.com")

        assert other.get(document_url).status_code == 404
        assert new_client().get(document_url).headers["location"] == "/login"


class TestResync:
    def test_history_offers_resync_only_for_websites(self, user):
        """En el historial, las webs tienen botón de resincronizar y los documentos no."""
        ingest(user)
        TestDocuments.upload(user)

        page = user.get("/historial").text

        assert page.count('class="resync-form') == 1
        assert f'name="url" value="{URL}"' in page

    def test_resync_shows_the_result_once(self, user, scraper):
        """Tras resincronizar se vuelve al historial, que muestra el resultado una sola vez."""
        ingest(user)
        scraper.pages = site_pages(URL, ["Contenido nuevo", "Otra página"])

        response = user.post("/historial/resync", data={"url": URL})

        message = translate("es", "mis_chats.resync_done", title="Inicio", pages=2)
        assert response.headers["location"] == "/historial"
        assert shows(user.get("/historial"), message)
        assert not shows(user.get("/historial"), message)

    def test_failed_resync_shows_the_error(self, user, scraper):
        """Si la web no responde, el historial muestra el error traducido."""
        ingest(user)
        scraper.error = TimeoutError()

        user.post("/historial/resync", data={"url": URL})

        assert shows(user.get("/historial"), translate("es", "index.error_scrape"))

    def test_visitors_cannot_resync(self, visitor, scraper):
        """Un visitante sin sesión no puede resincronizar: se le manda a iniciar sesión."""
        ingest(visitor)

        response = visitor.post("/historial/resync", data={"url": URL})

        assert response.headers["location"] == "/login"
        assert scraper.calls == 1

    def test_users_cannot_resync_a_website_outside_their_history(self, user, new_client, scraper):
        """Un usuario no puede resincronizar una web que no está en su historial."""
        other = new_client()
        signup(other, "otro@x.com")
        ingest(other)

        response = user.post("/historial/resync", data={"url": URL})

        assert response.headers["location"] == "/historial"
        assert scraper.calls == 1

    def test_resync_from_the_chat_returns_to_the_chat(self, user, scraper):
        """
        Al actualizar la web desde su chat se vuelve al chat, que muestra el resultado una sola
        vez.
        """
        ingest(user)
        scraper.pages = site_pages(URL, ["Contenido nuevo"])

        response = user.post("/historial/resync", data={"url": URL, "next": "chat"})

        message = translate("es", "mis_chats.resync_done", title="Inicio", pages=1)
        assert response.headers["location"] == chat_url()
        assert shows(user.get(chat_url()), message)
        assert not shows(user.get(chat_url()), message)

    def test_resync_only_returns_to_known_pages(self, user, scraper):
        """
        El destino tras actualizar no puede ser una dirección cualquiera enviada por el cliente.
        """
        ingest(user)

        response = user.post("/historial/resync", data={"url": URL, "next": "https://otra.com/"})

        assert response.headers["location"] == "/historial"


class TestChatPage:
    def test_users_can_update_a_website_from_its_chat(self, user):
        """En el chat de una web, el usuario tiene el botón de actualizarla, que vuelve al chat."""
        ingest(user)

        page = user.get(chat_url()).text

        assert 'class="resync-form"' in page
        assert 'name="next" value="chat"' in page

    def test_documents_and_visitors_cannot_update_from_the_chat(self, user, visitor):
        """Ni el chat de un documento ni el de un visitante ofrecen actualizar la fuente."""
        document_url = parse_qs(urlparse(TestDocuments.upload(user).headers["location"]).query)[
            "url"
        ][0]
        ingest(visitor)

        assert 'class="resync-form"' not in user.get(chat_url(document_url)).text
        assert 'class="resync-form"' not in visitor.get(chat_url()).text

    def test_a_new_chat_is_started_from_the_sidebar(self, user, visitor):
        """
        Usuario y visitante empiezan un chat nuevo desde la barra lateral, que lleva a la pantalla
        de chat nuevo.
        """
        ingest(user)
        ingest(visitor)

        for client in (user, visitor):
            page = client.get(chat_url()).text
            assert re.search(r'class="chat-item chat-item-add\s*" href="/chat"', page)

    def test_users_start_a_new_chat_without_leaving_the_chat_screen(self, user):
        """
        Sin URL, el chat del usuario muestra sus chats y los formularios para empezar uno nuevo.
        """
        ingest(user)

        page = user.get("/chat").text

        assert 'class="chat-sidebar-list"' in page
        assert 'id="ingesta-form"' in page and 'id="document-form"' in page
        assert 'name="origin" value="chat"' in page
        assert 'id="chat-form"' not in page

    def test_errors_of_a_new_chat_are_shown_in_the_chat_screen(self, user, scraper):
        """
        Si falla el análisis pedido desde el chat, se vuelve a la pantalla de chat nuevo con el
        error.
        """
        scraper.error = TimeoutError()

        response = user.post("/url", data={"url": URL, "origin": "chat"})

        assert response.headers["location"] == "/chat"
        assert shows(user.get("/chat"), translate("es", "index.error_scrape"))

    def test_visitors_start_a_new_chat_with_just_the_url(self, visitor):
        """
        El visitante ve la misma pantalla de chat nuevo, solo con la URL: sin configuración ni
        documentos.
        """
        page = visitor.get("/chat").text

        assert 'id="ingesta-form"' in page and 'name="origin" value="chat"' in page
        assert 'id="ingesta-config-toggle"' not in page and 'id="document-form"' not in page
        assert 'id="chat-form"' not in page

    def test_errors_sent_from_the_home_page_stay_there(self, visitor, scraper):
        """Si el formulario se envió desde el inicio, el error se sigue mostrando en el inicio."""
        scraper.error = TimeoutError()

        response = visitor.post("/url", data={"url": URL})

        assert response.status_code == 200
        assert shows(response, translate("es", "index.error_scrape"))

    def test_visitors_are_told_how_to_keep_the_chat(self, user, visitor):
        """
        Encima del campo de pregunta se avisa al visitante de que el chat es temporal y cómo
        guardarlo.
        """
        ingest(user)
        ingest(visitor)

        assert shows(visitor.get(chat_url()), translate("es", "chat.guest_notice"))
        assert not shows(user.get(chat_url()), translate("es", "chat.guest_notice"))


class TestChatAccess:
    def test_visitor_can_open_the_chat_of_a_url_they_processed(self, visitor):
        """Un anónimo puede abrir el chat de una URL que ha procesado."""
        ingest(visitor)

        response = visitor.get(chat_url())

        assert response.status_code == 200

    def test_visitor_cannot_open_the_chat_of_someone_else(self, visitor, new_client):
        """Un anónimo no puede abrir el chat de una URL que procesó otro visitante."""
        ingest(visitor)

        response = new_client().get(chat_url())

        assert response.headers["location"] == "/"

    def test_user_cannot_open_a_url_outside_their_history(self, user):
        """Un usuario no puede abrir el chat de una URL que no está en su historial."""
        response = user.get(chat_url("https://otra.com/"))

        assert response.headers["location"] == "/historial"

    def test_visitor_cannot_ask_about_a_url_they_did_not_process(
        self, visitor, new_client, tmp_path
    ):
        """
        Un anónimo no puede preguntar sobre una URL que no ha procesado, ni se le crea un chat.
        """
        ingest(visitor)

        response = new_client().post("/chat/stream", data={"question": "¿Qué es?", "url": URL})

        assert response.status_code == 303
        assert response.headers["location"] == "/"
        assert url_count(tmp_path) == 1


class TestChat:
    def test_chat_links_to_the_home_page(self, visitor):
        """Desde el chat se puede volver al inicio, también sin cuenta."""
        ingest(visitor)

        assert 'class="chat-app-name" href="/"' in visitor.get(chat_url()).text

    def test_question_is_answered_and_saved(self, visitor):
        """Una pregunta recibe la respuesta del LLM y queda guardada en el chat."""
        ingest(visitor)

        visitor.post("/chat/stream", data={"question": "¿Qué es?", "url": URL})

        page = visitor.get(chat_url())
        assert "¿Qué es?" in page.text and "Respuesta de prueba" in page.text

    @pytest.mark.parametrize("lang", ["es", "en"])
    def test_chat_page_is_shown_in_the_chosen_language(self, visitor, lang):
        """
        La página del chat muestra sus textos en el idioma elegido, también bajo cada respuesta.
        """
        visitor.post("/language", data={"lang": lang})
        ingest(visitor)
        visitor.post("/chat/stream", data={"question": "¿Qué es?", "url": URL})

        page = visitor.get(chat_url())

        assert shows(page, translate(lang, "chat.generated_by"))
        assert shows(page, translate(lang, "chat.save_chat"))
        assert shows(page, translate(lang, "chat.guest_notice"))

    def test_visitor_can_save_the_open_chat_by_signing_up(self, visitor):
        """
        El visitante tiene un botón para guardar el chat abierto, que lleva al registro con ese
        chat.
        """
        ingest(visitor)

        assert (
            f'class="chat-save-btn" href="/signup?migrate_url={quote(URL)}"'
            in visitor.get(chat_url()).text
        )
        assert 'class="chat-save-btn"' not in visitor.get("/chat").text

    def test_streaming_sends_the_answer_and_the_saved_message(self, visitor):
        """El streaming envía la respuesta por partes y, al final, el ID del mensaje guardado."""
        ingest(visitor)

        response = visitor.post("/chat/stream", data={"question": "¿Qué es?", "url": URL})

        assert response.headers["content-type"].startswith("text/event-stream")
        assert f'data: "{ANSWER}"' in response.text
        assert "event: complete" in response.text

    def test_streaming_sends_the_answer_with_linked_citations(self, visitor):
        """
        Antes del ID del mensaje, el streaming envía la respuesta en HTML con cada cita enlazada a
        su página.
        """
        ingest(visitor)

        response = visitor.post("/chat/stream", data={"question": "¿Qué es?", "url": URL})

        sources_event = response.text.split("event: sources", 1)[1].split("event: complete", 1)[0]
        html = json.loads(sources_event.split("data: ", 1)[1])
        assert f'class="chat-citation" href="{URL}"' in html
        assert 'title="Inicio">[1]</a>' in html

    def test_citations_in_saved_answers_are_links(self, visitor):
        """Al volver al chat, cada cita [n] de una respuesta es un enlace a la página citada."""
        ingest(visitor)
        visitor.post("/chat/stream", data={"question": "¿Qué es?", "url": URL})

        page = visitor.get(chat_url())

        assert f'class="chat-citation" href="{URL}"' in page.text
        assert 'title="Inicio">[1]</a>' in page.text

    def test_streaming_closes_its_database_connections(self, visitor, monkeypatch):
        """
        Las conexiones SQLite que se abren mientras se envía la respuesta, para guardarla, se
        cierran al terminar.
        """
        ingest(visitor)
        opened = []
        connect = sqlite3.connect

        def tracked_connect(database, *args, **kwargs):
            """Abre la conexión y la anota si es de una base de datos de la aplicación."""
            connection = connect(database, *args, **kwargs)
            # Solo las bases de datos de la aplicación: ChromaDB en memoria también usa SQLite
            if str(database).endswith(".db"):
                opened.append(connection)
            return connection

        monkeypatch.setattr(sqlite3, "connect", tracked_connect)
        visitor.post("/chat/stream", data={"question": "¿Qué es?", "url": URL})

        assert opened
        assert all(is_closed(connection) for connection in opened)


class TestDeletion:
    @pytest.fixture
    def message_id(self, visitor) -> str:
        """Pregunta en el chat del visitante y devuelve el ID del mensaje guardado."""
        ingest(visitor)
        stream = visitor.post("/chat/stream", data={"question": "¿Qué es?", "url": URL}).text
        return stream.split("event: complete", 1)[1].split("data: ", 1)[1].strip()

    def test_visitor_can_delete_their_message(self, visitor, message_id):
        """Un anónimo puede borrar un mensaje suyo."""
        response = visitor.post(f"/messages/{message_id}/delete")

        assert response.status_code == 204
        assert "¿Qué es?" not in visitor.get(chat_url()).text

    def test_visitor_cannot_delete_a_message_of_someone_else(
        self, visitor, new_client, message_id
    ):
        """Otro visitante no puede borrar un mensaje ajeno."""
        response = new_client().post(f"/messages/{message_id}/delete")

        assert response.status_code == 404
        assert "¿Qué es?" in visitor.get(chat_url()).text

    def test_user_can_delete_a_processed_website(self, app, user):
        """Un usuario puede borrar una web procesada desde su historial."""
        ingest(user)
        [session] = app.state.services.chat.get_sessions_by_user("ana@x.com")

        user.post(f"/chats/{session.id}/delete")

        assert app.state.services.chat.get_sessions_by_user("ana@x.com") == []

    def test_user_cannot_delete_a_website_of_someone_else(self, app, user, new_client):
        """Otro usuario no puede borrar una web que no es suya."""
        ingest(user)
        [session] = app.state.services.chat.get_sessions_by_user("ana@x.com")
        other = new_client()
        signup(other, "otro@x.com")

        other.post(f"/chats/{session.id}/delete")

        assert len(app.state.services.chat.get_sessions_by_user("ana@x.com")) == 1

    def test_chat_sidebar_has_a_delete_button_for_each_chat(self, app, user):
        """Cada chat de la barra lateral tiene su botón de borrar, con confirmación."""
        ingest(user)
        [session] = app.state.services.chat.get_sessions_by_user("ana@x.com")

        page = user.get(chat_url()).text

        assert f'action="/chats/{session.id}/delete"' in page
        assert "data-confirm=" in page

    def test_deleting_another_chat_from_the_chat_keeps_the_open_one(self, app, user, scraper):
        """Al borrar otro chat desde la barra lateral se sigue en el chat abierto."""
        other_url = "https://b.com/"
        ingest(user)
        scraper.pages = site_pages(other_url, ["Otra web"])
        ingest(user, other_url)
        other = next(
            s
            for s in app.state.services.chat.get_sessions_by_user("ana@x.com")
            if s.url == other_url
        )

        response = user.post(
            f"/chats/{other.id}/delete",
            data={"next": "chat", "current_url": URL},
            follow_redirects=False,
        )

        assert response.headers["location"] == chat_url()
        assert [s.url for s in app.state.services.chat.get_sessions_by_user("ana@x.com")] == [URL]

    def test_deleting_the_open_chat_goes_to_a_new_chat(self, app, user):
        """Al borrar el chat abierto se pasa a la pantalla de chat nuevo."""
        ingest(user)
        [session] = app.state.services.chat.get_sessions_by_user("ana@x.com")

        response = user.post(
            f"/chats/{session.id}/delete",
            data={"next": "chat", "current_url": URL},
            follow_redirects=False,
        )

        assert response.headers["location"] == "/chat"
        assert app.state.services.chat.get_sessions_by_user("ana@x.com") == []


class TestAnonymousToUser:
    # La segunda URL lleva un "&" en la ruta: si la redirección no la codifica, se corta
    @pytest.mark.parametrize("url", [URL, "https://a.com/precios&ofertas"])
    def test_signup_moves_the_visitor_chat_to_the_new_account(self, visitor, scraper, url):
        """Al registrarse desde el chat, el visitante sigue en su chat, ahora como usuario."""
        scraper.pages = site_pages(url, ["Contenido de la web"])
        ingest(visitor, url)

        response = signup(visitor, "nuevo@x.com", migrate_url=url)

        assert response.headers["location"] == chat_url(url)
        assert visitor.get(chat_url(url)).status_code == 200


PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 10


class TestProfile:
    def test_name_can_be_updated_without_picture(self, app, user):
        """
        El perfil se puede actualizar sin subir ninguna foto, y el aviso de cambios guardados se
        muestra una sola vez.
        """
        response = user.post("/profile/update", data={"name": "Ana María", "last_name": "Pérez"})

        assert response.headers["location"] == "/profile"
        assert app.state.services.profile.get_user("ana@x.com").name == "Ana María"
        assert shows(user.get("/profile"), translate("es", "profile.success"))
        assert not shows(user.get("/profile"), translate("es", "profile.success"))

    def test_new_picture_replaces_the_previous_one(self, app, user, tmp_path):
        """Al subir una foto nueva, se guarda y se borra la anterior."""
        def upload():
            """Formulario con una foto de perfil PNG."""
            return {"profile_picture": ("foto.png", io.BytesIO(PNG), "image/png")}

        user.post("/profile/update", data={"name": "Ana López"}, files=upload())
        first = app.state.services.profile.get_user("ana@x.com").profile_picture

        user.post("/profile/update", data={"name": "Ana López"}, files=upload())

        second = app.state.services.profile.get_user("ana@x.com").profile_picture
        assert second != first
        assert [f.name for f in (tmp_path / "uploads").iterdir()] == [second.rsplit("/", 1)[1]]

    def test_picture_is_shown_after_logging_in_again(self, app, user, new_client):
        """La foto de perfil aparece en el menú también al volver a iniciar sesión."""
        user.post("/profile/update", data={"name": "Ana López"},
                  files={"profile_picture": ("foto.png", io.BytesIO(PNG), "image/png")})
        picture = app.state.services.profile.get_user("ana@x.com").profile_picture
        client = new_client()

        client.post("/login", data={"email": "ana@x.com", "password": PASSWORD})

        assert f'src="{picture}"' in client.get("/").text

    @pytest.mark.parametrize("name", ["A", "x" * 51])
    def test_invalid_name_shows_the_error_in_the_form(self, user, name):
        """Un nombre demasiado corto o largo muestra el error en el formulario, no un error 422."""
        response = user.post("/profile/update", data={"name": name})

        assert response.status_code == 200
        assert 'class="alert alert-danger' in response.text

    def test_invalid_picture_shows_the_translated_error(self, user):
        """Una foto con formato no permitido muestra el error traducido."""
        files = {"profile_picture": ("foto.gif", io.BytesIO(b"GIF89a"), "image/gif")}

        response = user.post("/profile/update", data={"name": "Ana López"}, files=files)

        assert response.status_code == 200
        assert shows(
            response,
            translate(
                "es", "profile.errors.invalid_extension", extensions=".jpeg, .jpg, .png, .webp"
            ),
        )

    def test_unsupported_model_cannot_be_added(self, user):
        """
        No se puede añadir una API key para un modelo que no está en el catálogo, y se explica por
        qué.
        """
        response = user.post(
            "/profile/add-model", data={"model_id": "modelo-inventado", "api_key": "k"}
        )

        assert response.status_code == 200
        assert shows(response, translate("es", "profile.errors.unsupported_model"))

    def test_api_key_errors_are_shown_in_the_chosen_language(self, user):
        """Los errores al añadir una API key se muestran en el idioma elegido."""
        user.post("/language", data={"lang": "en"})

        response = user.post(
            "/profile/add-model", data={"model_id": "modelo-inventado", "api_key": "k"}
        )

        assert shows(response, translate("en", "profile.errors.unsupported_model"))
