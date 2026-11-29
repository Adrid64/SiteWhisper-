"""Documentos subidos por los usuarios: validación, extracción del texto, ingesta y borrado."""

import asyncio
import io

import pytest
from fastapi import UploadFile

from app.models.URLModel import Page
from app.services.IngestService import IngestError, IngestService
from app.utils.documents import extract_pages
from app.utils.url import is_document_url, normalize_url
from app.validators.document_validator import MAX_DOCUMENT_BYTES, validate_document
from tests.helpers import FakeEmbeddings, FakeScraper, found_texts, pdf_bytes

USER = "ana@x.com"


def upload(data: bytes, filename: str, size: int | None = None) -> UploadFile:
    """Fichero subido con ese contenido y ese nombre."""
    return UploadFile(file=io.BytesIO(data), filename=filename, size=size)


class FailingEmbeddings(FakeEmbeddings):
    def embed_documents(self, texts):
        """Falla como si el modelo de embeddings no pudiera calcular los vectores."""
        raise RuntimeError("fallo del modelo")


def make_service(chat_service, embeddings=None) -> IngestService:
    """IngestService con los repositorios del servicio de chat y un rastreador falso."""
    return IngestService(
        FakeScraper(),
        chat_service.chunk_repository,
        chat_service,
        embeddings or FakeEmbeddings(),
        chat_service.url_repository,
        chat_service.document_files,
    )


def ingest_document(chat_service, data: bytes, name: str = "apuntes.pdf", embeddings=None) -> str:
    """Sube un documento del usuario de prueba y devuelve su URL."""
    service = make_service(chat_service, embeddings)
    return asyncio.run(service.ingest_document(upload(data, name), name, USER))


def stored_files(chat_service) -> list:
    """Ficheros que hay en la carpeta de documentos subidos."""
    folder = chat_service.document_files.upload_dir
    return list(folder.iterdir()) if folder.exists() else []


class TestExtractPages:
    def test_each_pdf_page_is_a_source_pointing_to_that_page(self, tmp_path):
        """Cada página del PDF es una página propia, con su número en la URL y en el título."""
        path = tmp_path / "doc.pdf"
        path.write_bytes(pdf_bytes("Primera página", "Segunda página"))

        pages = extract_pages(path, "/documents/doc.pdf", "apuntes.pdf")

        assert [(p.url, p.title) for p in pages] == [
            ("/documents/doc.pdf#page=1", "apuntes.pdf, p. 1"),
            ("/documents/doc.pdf#page=2", "apuntes.pdf, p. 2"),
        ]
        assert "Segunda" in pages[1].content

    def test_blank_pdf_pages_are_skipped(self, tmp_path):
        """Las páginas en blanco no generan páginas vacías."""
        path = tmp_path / "doc.pdf"
        path.write_bytes(pdf_bytes("", "Texto"))

        pages = extract_pages(path, "/documents/doc.pdf", "apuntes.pdf")

        assert [p.url for p in pages] == ["/documents/doc.pdf#page=2"]

    def test_text_file_is_a_single_page(self, tmp_path):
        """Un fichero de texto es una sola página con la URL del documento."""
        path = tmp_path / "doc.md"
        path.write_text("# Manual\n\nContenido", encoding="utf-8")

        [page] = extract_pages(path, "/documents/doc.md", "manual.md")

        assert page == Page("/documents/doc.md", "manual.md", "# Manual\n\nContenido")

    def test_text_file_not_in_utf8_is_read(self, tmp_path):
        """Un texto guardado con la codificación clásica de Windows se lee sin errores."""
        path = tmp_path / "doc.txt"
        path.write_bytes("Cláusula del contrato".encode("cp1252"))

        [page] = extract_pages(path, "/documents/doc.txt", "contrato.txt")

        assert page.content == "Cláusula del contrato"


class TestValidateDocument:
    @pytest.mark.parametrize("filename, data, error", [
        ("", b"", "index.error_document_missing"),
        ("foto.png", b"\x89PNG", "index.error_document_type"),
        ("falso.pdf", b"no es un pdf", "index.error_document_invalid"),
        ("binario.txt", b"texto\x00binario", "index.error_document_invalid"),
        ("vacio.txt", b"", "index.error_document_empty"),
    ])
    def test_invalid_documents_are_rejected(self, filename, data, error):
        """Se rechazan los ficheros sin nombre, de otro tipo, falsos o vacíos."""
        assert validate_document(upload(data, filename)) == error

    def test_too_large_document_is_rejected(self):
        """Un documento que supera el tamaño máximo se rechaza sin leerlo."""
        document = upload(pdf_bytes("Texto"), "apuntes.pdf", size=MAX_DOCUMENT_BYTES + 1)

        assert validate_document(document) == "index.error_document_too_large"

    @pytest.mark.parametrize("filename, data", [
        ("apuntes.PDF", pdf_bytes("Texto")),
        ("notas.txt", "Texto con tildes: canción".encode("utf-8")),
        ("manual.md", b"# Manual"),
    ])
    def test_supported_documents_are_accepted(self, filename, data):
        """Los PDF, TXT y Markdown válidos se aceptan, sin importar mayúsculas en la extensión."""
        document = upload(data, filename)

        assert validate_document(document) is None
        assert document.file.read() == data


def test_document_urls_are_not_normalized_as_websites():
    """La URL de un documento se conserva tal cual, sin añadirle esquema ni dominio."""
    assert is_document_url("/documents/abc.pdf")
    assert normalize_url("/documents/abc.pdf") == "/documents/abc.pdf"
    assert not is_document_url("https://a.com/documents/abc.pdf")


class TestIngestDocument:
    def test_creates_a_chat_named_after_the_file(self, chat_service):
        """El documento se guarda y se crea su chat, con el nombre del fichero como título."""
        url = ingest_document(chat_service, pdf_bytes("Texto"))

        session = chat_service.get_session_by_url(USER, url)
        assert is_document_url(url) and url.endswith(".pdf")
        assert session.title == "apuntes.pdf"
        assert len(stored_files(chat_service)) == 1

    def test_stores_one_fragment_per_page(self, chat_service):
        """Los fragmentos de cada página se guardan en ChromaDB para el usuario."""
        url = ingest_document(chat_service, pdf_bytes("Tema uno", "Tema dos"))

        url_id = chat_service.get_url_id(USER, url)
        texts = found_texts(chat_service.chunk_repository, USER, url_id)
        assert texts == ["Tema dos", "Tema uno"]

    def test_each_upload_is_a_separate_chat(self, chat_service):
        """Subir dos veces el mismo fichero crea dos chats distintos."""
        first = ingest_document(chat_service, pdf_bytes("Texto"))
        second = ingest_document(chat_service, pdf_bytes("Texto"))

        assert first != second

    def test_unreadable_pdf_is_rejected_and_not_kept(self, chat_service):
        """Si el PDF no se puede abrir, se avisa y el fichero no se conserva."""
        with pytest.raises(IngestError) as error:
            ingest_document(chat_service, b"%PDF-1.7 roto")

        assert error.value.message_key == "index.error_document_invalid"
        assert stored_files(chat_service) == []

    def test_document_without_text_is_rejected_and_not_kept(self, chat_service, url_repo):
        """Un PDF sin texto (escaneado) se rechaza sin dejar fichero ni chat."""
        with pytest.raises(IngestError) as error:
            ingest_document(chat_service, pdf_bytes(""))

        assert error.value.message_key == "index.error_document_empty"
        assert stored_files(chat_service) == []
        assert chat_service.get_sessions_by_user(USER) == []

    def test_embeddings_failure_leaves_nothing_behind(self, chat_service):
        """Si fallan los embeddings, no quedan ni el fichero, ni el chat, ni su registro."""
        with pytest.raises(IngestError) as error:
            ingest_document(chat_service, pdf_bytes("Texto"), embeddings=FailingEmbeddings())

        assert error.value.message_key == "index.error_embeddings"
        assert stored_files(chat_service) == []
        assert chat_service.get_sessions_by_user(USER) == []
        assert chat_service.url_repository.get_by_ids([1]) == {}


class TestDocumentAccess:
    def test_owner_gets_the_file_and_its_name(self, chat_service):
        """El dueño obtiene la ruta del fichero y su nombre original."""
        url = ingest_document(chat_service, pdf_bytes("Texto"), name="contrato.pdf")

        path, name = chat_service.get_document_file(USER, url)

        assert path.is_file()
        assert name == "contrato.pdf"

    def test_other_user_cannot_get_the_file(self, chat_service):
        """Otro usuario no puede acceder a un documento ajeno."""
        url = ingest_document(chat_service, pdf_bytes("Texto"))

        assert chat_service.get_document_file("otro@x.com", url) is None

    def test_deleting_the_chat_deletes_the_file(self, chat_service):
        """Al borrar el chat de un documento desde el historial, se borra también el fichero."""
        url = ingest_document(chat_service, pdf_bytes("Texto"))
        session = chat_service.get_session_by_url(USER, url)

        chat_service.delete_url_context(session.id, USER)

        assert stored_files(chat_service) == []
        assert chat_service.get_document_file(USER, url) is None
