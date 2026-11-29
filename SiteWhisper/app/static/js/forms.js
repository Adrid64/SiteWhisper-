// Formularios de análisis: opciones del rastreo y botones bloqueados mientras se procesan
(() => {
    // Opciones del análisis de una web: el botón muestra u oculta el panel
    const configToggle = document.getElementById("ingesta-config-toggle");
    const configPanel = document.getElementById("ingesta-config-panel");
    if (configToggle && configPanel) {
        configToggle.addEventListener("click", () => {
            const expanded = configToggle.getAttribute("aria-expanded") !== "true";
            configToggle.setAttribute("aria-expanded", String(expanded));
            configPanel.hidden = !expanded;
        });
    }

    // Formularios que tardan en responder: procesar una web o un documento, y volver a descargar
    // una web. Al enviar uno se bloquean los botones de todos los de su grupo , para no
    // lanzar dos a la vez, y se muestra el aviso de data-busy-indicator, si lo tiene
    const forms = [...document.querySelectorAll("form[data-busy]")];
    const submitButton = (form) => form.querySelector("button[type='submit']");
    /** Aviso que el formulario muestra mientras se procesa, o null si no tiene. */
    const indicator = (form) =>
        form.dataset.busyIndicator ? document.getElementById(form.dataset.busyIndicator) : null;

    for (const form of forms) {
        form.addEventListener("submit", () => {
            for (const other of forms.filter((f) => f.dataset.busy === form.dataset.busy)) {
                submitButton(other).disabled = true;
            }
            const button = submitButton(form);
            button.textContent = button.dataset.labelLoading || button.textContent;
            if (indicator(form)) {
                indicator(form).hidden = false;
            }
        });
    }

    // Al volver atrás, el navegador puede mostrar la página tal como se dejó (caché de ida y
    // vuelta), con los botones bloqueados y el aviso a la vista: se restablecen
    window.addEventListener("pageshow", (event) => {
        if (!event.persisted) {
            return;
        }
        for (const form of forms) {
            const button = submitButton(form);
            button.disabled = false;
            button.textContent = button.dataset.labelDefault || button.textContent;
            if (indicator(form)) {
                indicator(form).hidden = true;
            }
        }
    });
})();
