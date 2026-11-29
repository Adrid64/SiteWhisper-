"""
Pruebas de accesibilidad (PAC-01 a PAC-12): pasan axe-core por cada pantalla de la aplicación en
marcha y comprueban que no hay infracciones de las pautas WCAG 2.2 de nivel A y AA. Las últimas
comprueban a mano lo que axe no ve: el reflow a 320 px, el enlace de salto con el teclado y que la
respuesta del chat se anuncia a los lectores de pantalla.

Necesitan la aplicación arrancada y acceso a internet:

    SITEWHISPER_URL=http://localhost:8000 pytest tests/aceptacion/test_accesibilidad.py
"""

import os
import time

import pytest

BASE = os.getenv("SITEWHISPER_URL", "").rstrip("/")
if not BASE:
    pytest.skip("Pruebas de accesibilidad: falta SITEWHISPER_URL", allow_module_level=True)

sync_api = pytest.importorskip("playwright.sync_api")
axe_module = pytest.importorskip("axe_playwright_python.sync_playwright")

pytestmark = pytest.mark.acceptance

WIKI = "https://es.wikipedia.org/wiki/Sistema_solar"
WCAG = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]
AXE = axe_module.Axe()


def violations(page):
    """Infracciones de WCAG 2.2 A y AA de la página, como texto legible."""
    result = AXE.run(page, options={"runOnly": {"type": "tag", "values": WCAG}})
    return [f"{v['id']} ({v['impact']}): {v['nodes'][0]['html'][:120]}"
            for v in result.response["violations"]]


@pytest.fixture(scope="module")
def browser():
    """Navegador Chromium compartido por las pruebas del módulo."""
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        yield browser
        browser.close()


@pytest.fixture(scope="module")
def visitor(browser):
    """Página de un visitante sin sesión, con 1280 píxeles de ancho."""
    page = browser.new_page(viewport={"width": 1280, "height": 800}, locale="es-ES")
    yield page
    page.close()


@pytest.fixture(scope="module")
def user(browser):
    """Página de un usuario recién registrado, con 1280 píxeles de ancho."""
    page = browser.new_page(viewport={"width": 1280, "height": 800}, locale="es-ES")
    page.goto(BASE + "/signup")
    page.fill("input[name=name]", "Lucía García")
    page.fill("input[name=email]", f"accesibilidad.{int(time.time())}@sitewhisper.es")
    page.fill("input[name=password]", "ClavePrueba1")
    page.click("form[action='/signup'] button[type=submit]")
    page.wait_for_load_state("networkidle")
    yield page
    page.close()


@pytest.mark.parametrize("path", ["/", "/login", "/signup"], ids=["PAC-01 inicio", "PAC-02 login",
                                                                    "PAC-03 registro"])
def test_pantallas_publicas(visitor, path):
    """PAC-01 a PAC-03: inicio, inicio de sesión y registro sin infracciones de WCAG 2.2 AA."""
    visitor.goto(BASE + path)
    assert violations(visitor) == []


def test_pac04_chat_temporal(visitor):
    """PAC-04: el chat temporal de un visitante no tiene infracciones de WCAG 2.2 AA."""
    visitor.goto(BASE + "/")
    visitor.fill("#ingesta-form input[name=url]", WIKI)
    visitor.click("#ingesta-form button[type=submit]")
    visitor.wait_for_url("**/chat?url=**", timeout=180_000)
    assert violations(visitor) == []


@pytest.mark.parametrize("path", ["/", "/historial", "/profile", "/chat"],
                         ids=["PAC-05 inicio con sesión", "PAC-06 Mis Chats", "PAC-07 perfil",
                              "PAC-08 chat nuevo"])
def test_pantallas_con_sesion(user, path):
    """PAC-05 a PAC-08: inicio, Mis Chats, perfil y chat nuevo, con sesión, sin infracciones."""
    user.goto(BASE + path)
    assert violations(user) == []


def test_pac09_movil(browser):
    """PAC-09: la página de inicio con el ancho de un móvil no tiene infracciones."""
    page = browser.new_page(viewport={"width": 390, "height": 844}, locale="es-ES")
    page.goto(BASE + "/")
    try:
        assert violations(page) == []
    finally:
        page.close()


@pytest.mark.parametrize("path", ["/", "/login", "/signup"], ids=["inicio", "login", "registro"])
def test_pac10_reflow(browser, path):
    """Criterio 1.4.10: a 320 px de ancho no aparece scroll horizontal."""
    page = browser.new_page(viewport={"width": 320, "height": 640}, locale="es-ES")
    page.goto(BASE + path)
    try:
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    finally:
        page.close()


def test_pac11_enlace_de_salto(browser):
    """PAC-11: el primer Tab muestra «Saltar al contenido» y Enter lleva el foco al contenido."""
    page = browser.new_page(viewport={"width": 1280, "height": 800}, locale="es-ES")
    page.goto(BASE + "/")
    try:
        page.keyboard.press("Tab")
        assert page.evaluate("document.activeElement.classList.contains('skip-link')")
        page.keyboard.press("Enter")
        assert page.evaluate("document.activeElement.id") == "contenido"
    finally:
        page.close()


def test_pac12_respuesta_anunciada(visitor):
    """La respuesta completa queda en la región que leen los lectores de pantalla."""
    if "/chat" not in visitor.url:
        pytest.skip("Necesita el chat temporal de PAC-04")
    visitor.fill("#chat-form input[name=question]", "¿Qué es el sistema solar?")
    visitor.click("#chat-form button[type=submit]")
    visitor.wait_for_function(
        "document.querySelector('#chat-form button[type=submit]').disabled === false"
        " && document.getElementById('chat-announcer').textContent.length > 40",
        timeout=120_000)
    assert visitor.get_attribute("#chat-announcer", "role") == "status"
