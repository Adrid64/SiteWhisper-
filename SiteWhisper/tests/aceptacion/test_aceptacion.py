"""
Pruebas de aceptación (PA-01 a PA-29): recorren la aplicación en marcha con un navegador,
con webs reales y respuestas reales del modelo de lenguaje.

Necesitan la aplicación arrancada, una cuenta de administrador y acceso a internet, así que
solo se ejecutan si se indica la dirección de la aplicación:

    SITEWHISPER_URL=http://localhost:8000 ADMIN_EMAIL=... ADMIN_PASSWORD=... pytest tests/aceptacion

Los casos se ejecutan en orden sobre la misma página, porque cada uno parte del estado que deja
el anterior (por ejemplo, PA-10 analiza de nuevo la web que analizó PA-09).
"""  # noqa: E501

import os
import re
import time

import pytest

BASE = os.getenv("SITEWHISPER_URL", "").rstrip("/")
if not BASE:
    pytest.skip("Pruebas de aceptación: falta SITEWHISPER_URL", allow_module_level=True)

pymupdf = pytest.importorskip("pymupdf")
sync_api = pytest.importorskip("playwright.sync_api")

pytestmark = pytest.mark.acceptance

WIKI = "https://es.wikipedia.org/wiki/Sistema_solar"
WIKI_EN = "https://en.wikipedia.org/wiki/Solar_System"
TUTORIAL = "https://docs.python.org/es/3/tutorial/"
# Correos nuevos en cada ejecución, para poder repetirlas sin borrar las bases de datos
RUN = int(time.time())
USER, PASSWORD = f"lucia.{RUN}@sitewhisper.es", "ClavePrueba1"
ANON_USER = f"pablo.{RUN}@sitewhisper.es"
ADMIN, ADMIN_PASSWORD = os.getenv("ADMIN_EMAIL", ""), os.getenv("ADMIN_PASSWORD", "")
ERROR = ".alert, .auth-error, [role=alert]"


@pytest.fixture(scope="module")
def page():
    """Página del navegador que comparten todos los casos, que se ejecutan en orden."""
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch(
            channel="chromium", ignore_default_args=["--disable-back-forward-cache"]
        )
        page = browser.new_page(viewport={"width": 1280, "height": 800}, locale="es-ES")
        yield page
        browser.close()


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    """Un PDF con los plazos del proyecto y un fichero que dice ser PDF pero no lo es."""
    folder = tmp_path_factory.mktemp("aceptacion")
    pdf = folder / "plazos_proyecto.pdf"
    document = pymupdf.open()
    for text in ("Calendario del proyecto SiteWhisper.",
                 "La entrega final del proyecto es el 15 de junio de 2026 en la secretaria."):
        document.new_page().insert_text((72, 72), text)
    document.save(str(pdf))
    fake = folder / "falso.pdf"
    fake.write_bytes(b"esto no es un pdf")
    return {"pdf": pdf, "fake": fake}



def logout(page):
    """Cierra la sesión."""
    page.goto(BASE + "/logout")


def login(page, email, password):
    """Inicia sesión con ese correo y esa contraseña."""
    page.goto(BASE + "/login")
    page.fill("input[name=email]", email)
    page.fill("input[name=password]", password)
    page.click("form[action='/login'] button[type=submit]")
    page.wait_for_load_state("networkidle")


def signup(page, name, email, password):
    """Rellena y envía el formulario de registro que está abierto."""
    page.fill("input[name=name]", name)
    page.fill("input[name=email]", email)
    page.fill("input[name=password]", password)
    page.click("form[action='/signup'] button[type=submit]")


def analyze(page, url, **options):
    """
    Analiza una URL desde el inicio, con las opciones de rastreo si se dan, y espera al chat o
    al error.
    """
    page.goto(BASE + "/")
    page.fill("#ingesta-form input[name=url]", url)
    if options:
        page.click("#ingesta-config-toggle")
        page.select_option("#crawl-depth", str(options.get("depth", 1)))
        page.fill("#max-pages", str(options.get("pages", 20)))
        page.fill("#max-links-per-page", str(options.get("links", 0)))

    page.click("#ingesta-form button[type=submit]", timeout=240_000)
    page.wait_for_url(re.compile(r"/chat\?url=|/url"), timeout=240_000)
    page.wait_for_load_state("networkidle")


def ask(page, question):
    """Envía la pregunta y espera a que termine de llegar la respuesta."""
    page.fill("input[name=question]", question)
    page.click("#chat-form button[type=submit]")
    page.wait_for_function(
        """() => {
            const button = document.querySelector('#chat-form button[type=submit]');
            const bubbles = document.querySelectorAll('.chat-message.bot .chat-bubble');
            const last = bubbles[bubbles.length - 1];
            return button && !button.disabled && last
                && !last.classList.contains('chat-loading-bubble')
                && last.textContent.trim().length > 0;
        }""",
        timeout=180_000,
    )
    bubbles = page.locator(".chat-message.bot .chat-bubble")
    return bubbles.nth(bubbles.count() - 1)


def confirm_dialog(page):
    """Acepta la ventana de confirmación."""
    page.locator("#app-dialog [data-dialog-confirm]").click(timeout=10_000)


def set_language(page, lang):
    """Cambia el idioma de la interfaz con el formulario del selector."""
    page.evaluate("""lang => {
        const form = document.querySelector("form[action='/language']");
        form.querySelector("[name=lang]").value = lang;
        form.submit();
    }""", lang)
    page.wait_for_load_state("networkidle")



def test_pa01_registro_con_datos_validos(page):
    """CU1: se crea la cuenta y se inicia sesión."""
    page.goto(BASE + "/signup")
    signup(page, "Lucía García", USER, PASSWORD)
    page.wait_for_url(BASE + "/")
    assert page.locator("a[href='/historial']").count() > 0


def test_pa02_registro_con_contrasena_demasiado_corta(page):
    """CU1: error de longitud mínima; no se crea la cuenta."""
    logout(page)
    page.goto(BASE + "/signup")
    signup(page, "Usuario Prueba", f"corta.{RUN}@sitewhisper.es", "123")
    page.wait_for_load_state("networkidle")
    # El campo tiene minlength: el navegador avisa sin enviar el formulario
    too_short = page.eval_on_selector("input[name=password]", "el => el.validity.tooShort")
    assert "/signup" in page.url and (too_short or page.locator(ERROR).count() > 0)


def test_pa03_registro_con_un_correo_ya_registrado(page):
    """CU1: error de correo ya registrado."""
    page.goto(BASE + "/signup")
    signup(page, "Lucía Duplicada", USER, PASSWORD)
    page.wait_for_load_state("networkidle")
    assert "/signup" in page.url and page.locator(ERROR).count() > 0


def test_pa04_inicio_de_sesion_con_contrasena_incorrecta(page):
    """CU2: se deniega el acceso con un mensaje genérico."""
    login(page, USER, "incorrecta")
    assert "/login" in page.url and page.locator(ERROR).count() > 0


def test_pa05_inicio_y_cierre_de_sesion(page):
    """
    CU2/CU3: se entra al inicio y, al cerrar sesión, se vuelve a la pantalla de inicio de sesión.
    """
    login(page, USER, PASSWORD)
    assert page.url.rstrip("/") == BASE and page.locator("a[href='/historial']").count() > 0
    logout(page)
    page.wait_for_load_state("networkidle")
    assert "/login" in page.url


def test_pa06_analisis_de_una_pagina_como_visitante_anonimo(page):
    """CU6: se abre el chat temporal, sin opciones de rastreo."""
    page.goto(BASE + "/")
    assert page.locator("#ingesta-config-toggle").count() == 0
    analyze(page, WIKI)
    assert "/chat?url=" in page.url
    assert page.locator(".chat-save-btn").count() == 1


def test_pa07_pregunta_con_respuesta_y_citas(page):
    """CU7: respuesta correcta, mostrada progresivamente y con citas enlazadas."""
    bubble = ask(page, "¿Cuántos planetas tiene el sistema solar?")
    text = bubble.inner_text()
    assert "ocho" in text.lower() or "8" in text, text
    assert bubble.locator("a.chat-citation").count() > 0


def test_pa08_registro_desde_el_chat_anonimo(page):
    """GU-5: el chat anónimo pasa a la cuenta y aparece en «Mis Chats»."""
    page.click("a.anon-cta-signup")
    signup(page, "Pablo Martín", ANON_USER, PASSWORD)
    page.wait_for_url(re.compile(r"/chat\?url="))
    assert page.locator(".chat-message.bot .chat-bubble").count() >= 1
    page.goto(BASE + "/historial")
    assert "Sistema solar" in page.content()
    logout(page)


def test_pa09_analisis_de_una_web_con_opciones_de_rastreo(page):
    """CU6: se rastrea con los límites indicados y se abre el chat."""
    login(page, USER, PASSWORD)
    analyze(page, TUTORIAL, depth=2, pages=4, links=3)
    assert "/chat?url=" in page.url


def test_pa10_analisis_de_una_url_ya_analizada(page):
    """CU6: se abre el chat existente sin volver a rastrear."""
    start = time.time()
    analyze(page, TUTORIAL)
    assert "/chat?url=" in page.url
    assert time.time() - start < 15


def test_pa11_analisis_de_una_url_de_una_red_privada(page):
    """CU6: se rechaza porque la dirección apunta a una red privada."""
    analyze(page, "http://127.0.0.1:8000/")
    assert "/chat" not in page.url
    assert "red privada" in page.content()


def test_pa12_analisis_de_una_url_prohibida_por_robots_txt(page):
    """CU6: se rechaza porque robots.txt no permite rastrear la URL."""
    analyze(page, "https://www.elcomercio.es/eltiempo/")
    assert "/chat" not in page.url
    assert "robots.txt" in page.content()


def test_pa13_pregunta_cuya_respuesta_no_esta_en_la_fuente(page):
    """CU7: el asistente indica que no dispone de esa información."""
    page.goto(BASE + "/chat?url=" + TUTORIAL)
    text = ask(page, "¿Quién ganó el mundial de fútbol de 2010?").inner_text().lower()
    assert "error" not in text and "españa" not in text, text
    assert any(
        phrase in text
        for phrase in ("no encuentro", "no dispongo", "no se menciona", "no aparece")
    ), text


def test_pa14_subida_de_un_pdf_y_pregunta_sobre_el(page, files):
    """CU11: responde con el dato del PDF y la cita enlaza a su página."""
    page.goto(BASE + "/")
    page.set_input_files("#document-input", str(files["pdf"]))
    page.click("#document-form button[type=submit]", timeout=120_000)
    page.wait_for_url(re.compile(r"/chat\?url="), timeout=120_000)
    bubble = ask(page, "¿Cuándo es la entrega final del proyecto?")
    link = bubble.locator("a.chat-citation").first.get_attribute("href") or ""
    assert "15 de junio" in bubble.inner_text()
    assert "/documents/" in link and "page=2" in link, link


def test_pa15_subida_de_un_fichero_que_no_es_un_pdf_valido(page, files):
    """CU11: se rechaza el fichero."""
    page.goto(BASE + "/")
    page.set_input_files("#document-input", str(files["fake"]))
    page.click("#document-form button[type=submit]")
    page.wait_for_load_state("networkidle")
    assert (
        "/chat" not in page.url
        and page.locator(".alert, [role=alert], .ingesta-error").count() > 0
    )


def test_pa16_consulta_del_historial_de_chats(page):
    """CU8: aparecen los chats; solo las webs tienen «Actualizar web»."""
    page.goto(BASE + "/historial")
    assert page.locator("table tbody tr").count() == 2
    assert page.locator("form.resync-form").count() == 1


def test_pa17_resincronizacion_de_una_web(page):
    """CU10: se vuelve a rastrear la web y se informa de la actualización."""
    page.goto(BASE + "/historial")
    page.click("form.resync-form button[type=submit]", timeout=240_000)
    if page.locator("#app-dialog.show").count():
        confirm_dialog(page)
    page.wait_for_url(re.compile(r"/historial"), timeout=240_000)
    page.wait_for_load_state("networkidle")
    notice = page.locator(".alert[role=status]").inner_text(timeout=240_000)
    assert "actualizado" in notice.lower(), notice


def test_pa18_eliminacion_de_un_mensaje_del_chat(page):
    """Se pide confirmación y se borra la pregunta con su respuesta."""
    page.goto(BASE + "/chat?url=" + TUTORIAL)
    before = page.locator(".delete-msg-btn").count()
    page.locator(".chat-message.user").first.hover()
    page.locator(".delete-msg-btn").first.click()
    confirm_dialog(page)
    page.wait_for_function(
        f"document.querySelectorAll('.delete-msg-btn').length === {before - 1}", timeout=15_000
    )


def test_pa19_eliminacion_de_un_chat(page):
    """CU9: se pide confirmación y el chat desaparece."""
    page.goto(BASE + "/historial")
    before = page.locator("table tbody tr").count()
    page.locator("form[action$='/delete'] button[type=submit]").last.click()
    confirm_dialog(page)
    page.wait_for_load_state("networkidle")
    assert page.locator("table tbody tr").count() == before - 1


def test_pa20_edicion_del_perfil(page):
    """CU4: se guardan los cambios del perfil."""
    page.goto(BASE + "/profile")
    page.fill("#last_name", "García López")
    page.click("form[action='/profile/update'] button[type=submit]")
    page.wait_for_load_state("networkidle")
    assert page.input_value("#last_name") == "García López"


def test_pa21_clave_de_api_no_valida(page):
    """CU5: se rechaza la clave tras comprobarla con el proveedor."""
    page.goto(BASE + "/profile")
    page.select_option("#model_id", index=1)
    page.fill("#api_key", "clave-no-valida")
    page.click("form[action='/profile/add-model'] button[type=submit]")
    page.wait_for_load_state("networkidle", timeout=60_000)
    assert page.locator(".alert-danger, [role=alert]").count() > 0


def test_pa22_modelos_disponibles_sin_claves_propias(page):
    """CGR-4: solo se ofrece el modelo por defecto."""
    page.goto(BASE + "/historial")
    page.locator("a.btn-outline-primary").first.click()
    assert page.locator("#model-select option").count() == 1


def test_pa23_acceso_al_panel_como_administrador(page):
    """CU12: se muestran las tablas de las bases de datos."""
    if not ADMIN:
        pytest.skip("Falta ADMIN_EMAIL y ADMIN_PASSWORD")
    logout(page)
    login(page, ADMIN, ADMIN_PASSWORD)
    page.goto(BASE + "/admin/db?db=chat&table=chat_sessions")
    assert "/admin/db" in page.url and page.locator("table").count() > 0


def test_pa24_acceso_al_panel_sin_rol_de_administrador(page):
    """CU12: un usuario sin rol de administrador se redirige al inicio."""
    logout(page)
    login(page, USER, PASSWORD)
    page.goto(BASE + "/admin/db")
    assert "/admin" not in page.url


def test_pa25_cambio_de_idioma(page):
    """RNF-USA-5: la interfaz cambia al inglés."""
    page.goto(BASE + "/")
    set_language(page, "en")
    assert "My Chats" in page.content()
    set_language(page, "es")


def test_pa26_uso_en_la_pantalla_de_un_movil(page):
    """RNF-USA-2: no hay desplazamiento horizontal con 390 px de ancho."""
    page.set_viewport_size({"width": 390, "height": 844})
    try:
        for path in ("/", "/historial", "/profile", "/chat?url=" + TUTORIAL):
            page.goto(BASE + path)
            overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            assert overflow <= 1, (path, overflow)
    finally:
        page.set_viewport_size({"width": 1280, "height": 800})


def test_pa27_volver_atras_despues_de_analizar_una_url(page):
    """CU6: al volver atrás desde el chat, el formulario del inicio se puede usar de nuevo."""
    logout(page)
    analyze(page, WIKI)

    page.go_back(wait_until="commit")
    page.wait_for_function("document.readyState === 'complete'")
    assert page.locator("#ingesta-loading").is_hidden()
    assert page.locator("#ingesta-form button[type=submit]").is_enabled()


def test_pa28_web_y_pregunta_en_ingles(page):
    """
    CU6/CU7: con la interfaz en inglés, una página en inglés se responde en inglés y con citas.
    """
    page.goto(BASE + "/")
    set_language(page, "en")
    try:
        analyze(page, WIKI_EN)
        bubble = ask(page, "How many planets are there in the Solar System?")
        text = bubble.inner_text().lower()
        assert "eight" in text or "8" in text, text
        assert "planets" in text, text
        assert bubble.locator("a.chat-citation").count() > 0
        assert "Generated by" in page.content()
    finally:
        page.goto(BASE + "/")
        set_language(page, "es")


def test_pa29_pregunta_en_ingles_sobre_una_pagina_en_espanol(page):
    """CU7: una pregunta en inglés encuentra la respuesta en una página en español."""
    page.goto(BASE + "/chat?url=" + WIKI)
    bubble = ask(page, "How many planets does the solar system have?")
    text = bubble.inner_text().lower()
    assert "eight" in text or "ocho" in text or "8" in text, text
    assert bubble.locator("a.chat-citation").count() > 0
