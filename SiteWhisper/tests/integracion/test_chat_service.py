"""ChatService con repositorios SQLite temporales y ChromaDB en memoria."""

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from app.llm.catalog import DEFAULT_MODEL
from app.models.RagModel import Source
import app.repositories.ChunkRepository as chunk_module
import app.services.ChatService as chat_module
from app.services.CleanupService import CleanupService
from tests.helpers import api_key, found_texts, ingest

URL = "https://a.com/"
USER = "u@x.com"


class TestSessionsAndMessages:
    def test_session_stores_owner_and_type(self, chat_service):
        """La sesión guarda su dueño y si es de un visitante anónimo."""
        session = chat_service.get_or_create_session("anon-1", "Título", URL, is_anonymous=True)

        assert (session.owner, session.is_anonymous, session.url) == ("anon-1", True, URL)

    def test_same_owner_and_url_reuses_session(self, chat_service):
        """El mismo dueño sobre la misma URL reutiliza su sesión en vez de crear otra."""
        first = chat_service.get_or_create_session(USER, "Título", URL, is_anonymous=False)

        second = chat_service.get_or_create_session(USER, "Otro", URL, is_anonymous=False)

        assert first.id == second.id

    def test_empty_title_uses_the_url(self, chat_service):
        """Si el título está vacío, se usa la URL como título del chat."""
        session = chat_service.get_or_create_session(USER, "", URL, is_anonymous=False)

        assert session.title == URL

    def test_answers_are_saved_without_markdown(self, chat_service):
        """Las respuestas se guardan sin formato Markdown."""
        message = chat_service.save_message(USER, False, URL, "¿Qué es?", "**Es** una web", "m")

        assert message.answer == "Es una web"

    def test_saved_messages_are_listed_by_url(self, chat_service):
        """Los mensajes guardados se recuperan a partir de la URL del chat."""
        chat_service.save_message(USER, False, URL, "¿Qué es?", "Una web", "m")

        messages = chat_service.get_messages_by_url(USER, URL)

        assert [m.question for m in messages] == ["¿Qué es?"]

    def test_cited_sources_are_saved_with_the_message(self, chat_service):
        """Las fuentes que cita una respuesta se guardan con el mensaje y se recuperan con él."""
        sources = [Source(1, "https://a.com/", "Inicio"), Source(3, "https://a.com/precios", None)]
        chat_service.save_message(USER, False, URL, "¿Qué vende?", "Libros [1][3].", "m", sources)

        [message] = chat_service.get_messages_by_url(USER, URL)

        assert message.sources == sources

    def test_each_anonymous_visitor_only_sees_their_own_data(self, chat_service):
        """Dos anónimos con la misma URL tienen registros separados y no ven los datos del otro."""
        ingest(chat_service, "anon-1", URL, ["uno"], is_anonymous=True)
        ingest(chat_service, "anon-2", URL, ["dos"], is_anonymous=True)

        chat_service.save_message("anon-1", True, URL, "p1", "r1", "m")

        assert chat_service.get_url_id("anon-1", URL) != chat_service.get_url_id("anon-2", URL)
        assert [m.question for m in chat_service.get_messages_by_url("anon-1", URL)] == ["p1"]
        assert chat_service.get_messages_by_url("anon-2", URL) == []

    def test_new_chat_is_named_after_its_first_question(self, chat_service):
        """Un chat creado al guardar un mensaje toma como título su pregunta, recortada."""
        chat_service.save_message(USER, False, URL, "x" * 200, "r", "m")

        assert (
            chat_service.get_session_by_url(USER, URL).title == "x" * chat_module.MAX_TITLE_LENGTH
        )

    def test_anonymous_visitors_have_no_session_list(self, chat_service):
        """Los anónimos no tienen historial de sesiones en la página de chat."""
        ingest(chat_service, "anon-1", URL, ["uno"], is_anonymous=True)

        view = chat_service.get_chat_view(None, "anon-1", URL)

        assert view.sessions == []

    def test_document_chat_shows_the_file_name(self, chat_service):
        """En el chat de un documento se muestra su nombre en lugar de su URL interna."""
        chat_service.get_or_create_session(
            USER, "contrato.pdf", "/documents/abc.pdf", is_anonymous=False
        )

        assert (
            chat_service.get_chat_view(USER, USER, "/documents/abc.pdf").subject == "contrato.pdf"
        )

    def test_turn_carries_only_the_latest_messages(self, chat_service, monkeypatch):
        """El historial que se envía al LLM son solo los últimos mensajes."""
        monkeypatch.setattr(chat_module, "HISTORY_LENGTH", 2)
        for i in range(5):
            chat_service.save_message(USER, False, URL, f"p{i}", "r", "m")

        turn = chat_service.start_turn(USER, USER, URL)

        assert [m.question for m in turn.history] == ["p3", "p4"]

    def test_only_the_latest_messages_are_returned(self, chat_service):
        """Con un límite se devuelven los últimos mensajes, en orden cronológico."""
        for i in range(5):
            chat_service.save_message(USER, False, URL, f"p{i}", "r", "m")

        messages = chat_service.get_messages_by_url(USER, URL, limit=3)

        assert [m.question for m in messages] == ["p2", "p3", "p4"]

    def test_messages_with_the_same_date_keep_their_order(self, chat_service, chat_repo):
        """Los mensajes guardados en el mismo instante quedan en el orden en que se guardaron."""
        session = chat_service.get_or_create_session(USER, "T", URL, is_anonymous=False)
        same_date = "2026-01-01T00:00:00+00:00"
        for i in range(3):
            chat_repo.create_message(f"m{i}", session.id, f"p{i}", "r", same_date)

        messages = chat_service.get_messages_by_url(USER, URL, limit=2)

        assert [m.question for m in messages] == ["p1", "p2"]


class TestAccess:
    def test_visitor_can_open_the_chat_of_a_url_they_processed(self, chat_service):
        """Un visitante puede abrir el chat de una URL que ha procesado."""
        ingest(chat_service, "anon-1", URL, ["uno"], is_anonymous=True)

        assert chat_service.can_access(None, "anon-1", URL)

    def test_other_visitors_cannot_open_it(self, chat_service):
        """Otro visitante no puede abrir el chat de una URL que no ha procesado."""
        ingest(chat_service, "anon-1", URL, ["uno"], is_anonymous=True)

        assert not chat_service.can_access(None, "anon-2", URL)

    def test_users_can_only_open_urls_in_their_history(self, chat_service):
        """Un usuario solo puede abrir los chats de su historial."""
        ingest(chat_service, USER, URL, ["uno"], is_anonymous=False)

        assert chat_service.can_access(USER, USER, URL)
        assert not chat_service.can_access("otro@x.com", "otro@x.com", URL)

    def test_users_can_open_all_their_chats(self, chat_service):
        """Un usuario puede abrir cualquiera de sus chats, y todos aparecen en su lista."""
        urls = [f"https://web-{i}.com/" for i in range(101)]
        for url in urls:
            chat_service.get_or_create_session(USER, "T", url, is_anonymous=False)

        assert len(chat_service.get_sessions_by_user(USER)) == len(urls)
        assert all(chat_service.can_access(USER, USER, url) for url in urls)

    def test_empty_chat_is_always_accessible(self, chat_service):
        """Sin URL se muestra el chat vacío, al que siempre se puede acceder."""
        assert chat_service.can_access(None, "anon-1", "")


class TestDeletion:
    def test_other_owner_cannot_delete_a_message(self, chat_service):
        """Un mensaje no lo puede borrar alguien que no es su dueño."""
        message = chat_service.save_message("anon-1", True, URL, "p", "r", "m")

        deleted = chat_service.delete_message(message.id, "anon-2")

        assert not deleted
        assert len(chat_service.get_messages_by_url("anon-1", URL)) == 1

    def test_owner_can_delete_a_message(self, chat_service):
        """El dueño de un mensaje puede borrarlo."""
        message = chat_service.save_message("anon-1", True, URL, "p", "r", "m")

        deleted = chat_service.delete_message(message.id, "anon-1")

        assert deleted
        assert chat_service.get_messages_by_url("anon-1", URL) == []

    def test_other_owner_cannot_delete_a_session(self, chat_service):
        """Una sesión no la puede borrar alguien que no es su dueño."""
        session = chat_service.get_or_create_session(USER, "T", URL, is_anonymous=False)

        assert not chat_service.delete_session(session.id, "otro@x.com")

    def test_owner_can_delete_a_session(self, chat_service):
        """El dueño de una sesión puede borrarla."""
        session = chat_service.get_or_create_session(USER, "T", URL, is_anonymous=False)

        assert chat_service.delete_session(session.id, USER)

    def test_other_user_cannot_delete_a_website(self, chat_service):
        """Una web procesada no la puede borrar otro usuario."""
        session = ingest(chat_service, USER, URL, ["uno"], is_anonymous=False)

        deleted = chat_service.delete_url_context(session.id, "otro@x.com")

        assert not deleted
        assert chat_service.chunk_repository.exists(USER, session.url_id)

    def test_deleting_a_website_removes_chats_fragments_and_urls(self, chat_service, url_repo):
        """Borrar una web elimina sus chats, sus fragmentos y la URL con sus subpáginas."""
        session = ingest(chat_service, USER, URL, ["uno"], is_anonymous=False)
        url_repo.create_url(USER, URL + "sub", "Sub", "t", depth=2, parent_url=URL)
        chat_service.save_message(USER, False, URL, "p", "r", "m")

        deleted = chat_service.delete_url_context(session.id, USER)

        assert deleted
        assert chat_service.get_sessions_by_user(USER) == []
        assert not chat_service.chunk_repository.exists(USER, session.url_id)
        assert url_repo.get_by_url(USER, URL) is None
        assert url_repo.get_by_url(USER, URL + "sub") is None

    def test_deleting_a_website_keeps_the_chat_of_its_subpage(self, chat_service):
        """
        Si una subpágina de la web se procesó también como chat propio, ese chat se conserva al
        borrar la web, con su URL y sus fragmentos.
        """
        website = ingest(chat_service, USER, URL, ["inicio", "subpágina"], is_anonymous=False)
        subpage_url = f"{URL}pagina-1"
        subpage = ingest(chat_service, USER, subpage_url, ["la subpágina"], is_anonymous=False)

        chat_service.delete_url_context(website.id, USER)

        assert [s.url for s in chat_service.get_sessions_by_user(USER)] == [subpage_url]
        assert chat_service.can_access(USER, USER, subpage_url)
        assert chat_service.chunk_repository.exists(USER, subpage.url_id)

    def test_chats_whose_url_no_longer_exists_are_not_listed(self, chat_service, url_repo):
        """Un chat sin su URL no se puede abrir, así que no aparece en la lista."""
        session = ingest(chat_service, USER, URL, ["uno"], is_anonymous=False)
        url_repo.delete_by_id(session.url_id)

        assert chat_service.get_sessions_by_user(USER) == []


class TestAnonymousMigration:
    def test_url_passes_to_the_user_keeping_its_id(self, chat_service, url_repo):
        """
        Al iniciar sesión, la URL, el chat y los fragmentos del anónimo pasan a la cuenta
        conservando el ID.
        """
        anon_session = ingest(chat_service, "anon-1", URL, ["uno", "dos"], is_anonymous=True)
        chat_service.save_message("anon-1", True, URL, "p1", "r1", "m")

        migrated = chat_service.migrate_anon_to_user("anon-1", USER, URL)

        assert migrated == 1
        user_url = url_repo.get_by_url(USER, URL)
        assert user_url.id == anon_session.url_id and not user_url.is_anonymous
        assert url_repo.get_by_url("anon-1", URL) is None
        [session] = chat_service.get_sessions_by_user(USER)
        assert session.owner == USER and not session.is_anonymous
        assert [m.question for m in chat_service.get_messages_by_url(USER, URL)] == ["p1"]
        assert found_texts(chat_service.chunk_repository, USER, user_url.id) == ["dos", "uno"]

    def test_second_visitor_is_merged_into_the_existing_chat(self, chat_service, url_repo):
        """
        Si el usuario ya tenía esa URL, el chat del anónimo se funde con el suyo sin duplicar
        fragmentos.
        """
        ingest(chat_service, "anon-1", URL, ["uno"], is_anonymous=True)
        chat_service.save_message("anon-1", True, URL, "p1", "r", "m")
        chat_service.migrate_anon_to_user("anon-1", USER, URL)
        anon2 = ingest(chat_service, "anon-2", URL, ["dos"], is_anonymous=True)
        chat_service.save_message("anon-2", True, URL, "p2", "r", "m")

        migrated = chat_service.migrate_anon_to_user("anon-2", USER, URL)

        assert migrated == 1
        assert len(chat_service.get_sessions_by_user(USER)) == 1
        assert sorted(m.question for m in chat_service.get_messages_by_url(USER, URL)) == [
            "p1",
            "p2",
        ]
        user_url_id = chat_service.get_url_id(USER, URL)
        assert found_texts(chat_service.chunk_repository, USER, user_url_id) == ["uno"]
        assert url_repo.get_by_id(anon2.url_id) is None

    def test_fragments_are_reassigned_when_user_has_the_url_but_no_fragments(
        self, chat_service, url_repo
    ):
        """Si el usuario tenía la URL sin fragmentos propios, recibe los del anónimo."""
        # La URL existe para el usuario porque era subpágina de otro rastreo
        user_url = url_repo.create_url(USER, URL, "T", "t", depth=2, parent_url="https://b.com/")
        ingest(chat_service, "anon-1", URL, ["uno"], is_anonymous=True)
        chat_service.save_message("anon-1", True, URL, "p", "r", "m")

        chat_service.migrate_anon_to_user("anon-1", USER, URL)

        assert found_texts(chat_service.chunk_repository, USER, user_url.id) == ["uno"]

    def test_other_visitors_are_not_affected(self, chat_service):
        """Migrar a un anónimo no afecta a otros anónimos con la misma URL."""
        ingest(chat_service, "anon-1", URL, ["uno"], is_anonymous=True)
        ingest(chat_service, "anon-2", URL, ["dos"], is_anonymous=True)
        chat_service.save_message("anon-1", True, URL, "p", "r", "m")

        chat_service.migrate_anon_to_user("anon-1", USER, URL)

        assert chat_service.can_access(None, "anon-2", URL)

    def test_nothing_to_migrate(self, chat_service):
        """Si el anónimo no tiene esa URL, no se migra nada."""
        assert chat_service.migrate_anon_to_user("anon-1", USER, URL) == 0


class TestExpiredAnonymousData:
    @pytest.fixture
    def cleanup(self, chat_service) -> CleanupService:
        """CleanupService sobre los mismos repositorios que el servicio de chat."""
        return CleanupService(
            chat_service.chat_repository,
            chat_service.url_repository,
            chat_service.chunk_repository,
        )

    @pytest.fixture
    def expired_and_user_data(self, chat_service, tmp_path, monkeypatch):
        """
        Datos de un anónimo con 48 horas de antigüedad y datos de un usuario sobre la misma URL.
        """
        expired = ingest(chat_service, "anon-1", URL, ["viejo"], is_anonymous=True)
        chat_service.save_message("anon-1", True, URL, "p", "r", "m")
        user_session = ingest(chat_service, USER, URL, ["usuario"], is_anonymous=False)

        old = (datetime.now(timezone.utc) - timedelta(hours=48)).isoformat()
        for db, table in [("chat.db", "chat_sessions"), ("url.db", "urls")]:
            with sqlite3.connect(tmp_path / db) as conn:
                conn.execute(f"UPDATE {table} SET created_at = ? WHERE owner = 'anon-1'", (old,))
        # Los fragmentos guardan la hora en segundos: la limpieza se hace un rato después
        later = chunk_module._now() + 10
        monkeypatch.setattr(chunk_module, "_now", lambda: later)
        return expired, user_session

    def test_expired_anonymous_data_is_deleted(
        self, chat_service, cleanup, url_repo, expired_and_user_data
    ):
        """La limpieza borra los mensajes, la URL y los fragmentos del anónimo caducado."""
        expired, _ = expired_and_user_data

        cleanup.delete_expired_anon_data(hours=0)

        assert chat_service.get_messages_by_url("anon-1", URL) == []
        assert url_repo.get_by_id(expired.url_id) is None
        assert not chat_service.chunk_repository.exists("anon-1", expired.url_id)

    def test_user_data_is_not_touched(
        self, chat_service, cleanup, url_repo, expired_and_user_data
    ):
        """La limpieza de anónimos no toca los datos de los usuarios registrados."""
        _, user_session = expired_and_user_data

        cleanup.delete_expired_anon_data(hours=0)

        assert chat_service.chunk_repository.exists(USER, user_session.url_id)
        assert url_repo.get_by_url(USER, URL) is not None


class TestModelSelection:
    @pytest.fixture
    def session(self, chat_service):
        """Sesión de chat de un usuario registrado."""
        return chat_service.get_or_create_session(USER, "T", URL, is_anonymous=False)

    @pytest.mark.parametrize("user_email", [None, USER])
    def test_anonymous_and_users_without_keys_use_the_default_model(
        self, chat_service, user_email
    ):
        """
        Anónimos y usuarios sin API keys usan el modelo por defecto con la clave del servidor.
        """
        assert chat_service.llm_selection.resolve(user_email, None) == (DEFAULT_MODEL, None)

    def test_chosen_model_is_used_when_there_is_a_key_for_it(
        self, chat_service, api_keys, session
    ):
        """Elegir en el chat un modelo con clave propia hace que se use ese modelo."""
        api_keys.keys = [api_key("gemini-3.1-pro-preview", "k-pro")]

        model = chat_service.llm_selection.resolve(USER, session, "gemini-3.1-pro-preview")

        assert model == ("gemini-3.1-pro-preview", "k-pro")

    def test_chosen_model_is_remembered_in_the_session(self, chat_service, api_keys, session):
        """El modelo elegido se guarda en la sesión y se reutiliza en las siguientes preguntas."""
        api_keys.keys = [api_key("gemini-3.1-pro-preview", "k-pro")]
        chat_service.start_turn(USER, USER, URL, model_id_override="gemini-3.1-pro-preview")

        turn = chat_service.start_turn(USER, USER, URL)

        assert (turn.model_id, turn.api_key) == ("gemini-3.1-pro-preview", "k-pro")

    def test_without_key_for_the_session_model_the_default_model_is_used(
        self, chat_service, api_keys, session
    ):
        """Sin clave para el modelo de la sesión, se vuelve al modelo por defecto con la clave del
        servidor, nunca a la clave de otro proveedor."""
        chat_service.chat_repository.update_session_model(session.id, "gemini-3.1-pro-preview")
        api_keys.keys = [api_key("openai/gpt-oss-20b", "k-groq")]
        session = chat_service.get_session_by_url(USER, URL)

        model = chat_service.llm_selection.resolve(USER, session)

        assert model == (DEFAULT_MODEL, None)

    def test_default_model_is_always_available(self, chat_service, api_keys):
        """
        El modelo por defecto se puede elegir siempre, también después de guardar claves de otros
        modelos.
        """
        api_keys.keys = [api_key("gemini-3.1-pro-preview", "k-pro")]

        assert chat_service.llm_selection.available_models(USER) == [
            DEFAULT_MODEL,
            "gemini-3.1-pro-preview",
        ]
        assert chat_service.llm_selection.available_models(None) == [DEFAULT_MODEL]

    def test_user_can_go_back_to_the_default_model(self, chat_service, api_keys, session):
        """
        Con claves propias, elegir el modelo por defecto usa la clave del servidor y se recuerda.
        """
        api_keys.keys = [api_key("gemini-3.1-pro-preview", "k-pro")]
        chat_service.chat_repository.update_session_model(session.id, "gemini-3.1-pro-preview")
        session = chat_service.get_session_by_url(USER, URL)

        model = chat_service.llm_selection.resolve(USER, session, DEFAULT_MODEL)

        assert model == (DEFAULT_MODEL, None)
        assert chat_service.get_session_by_url(USER, URL).llm_model == DEFAULT_MODEL

    @pytest.mark.parametrize("override", [None, "gemini-3.1-pro-preview"])
    def test_override_without_key_is_ignored(self, chat_service, override):
        """Elegir un modelo para el que el usuario no tiene clave no cambia nada."""
        selection = chat_service.llm_selection

        assert selection.resolve(USER, None, override) == (DEFAULT_MODEL, None)
