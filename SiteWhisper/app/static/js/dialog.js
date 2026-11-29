// Ventanas de diálogo de la aplicación: confirmaciones y avisos
(() => {
    // Ventana de diálogo propia en lugar de los alert/confirm del navegador
    const element = document.getElementById("app-dialog");
    if (!element) {
        return;
    }
    const modal = bootstrap.Modal.getOrCreateInstance(element);
    const titleElement = element.querySelector(".modal-title");
    const body = element.querySelector(".modal-body");
    const confirmButton = element.querySelector("[data-dialog-confirm]");
    const cancelButton = element.querySelector("[data-dialog-cancel]");
    const labels = element.dataset;
    let resolveOpen = null;

    /** Resuelve la promesa de la ventana abierta: true si se aceptó. */
    const settle = (accepted) => {
        if (resolveOpen) {
            resolveOpen(accepted);
            resolveOpen = null;
        }
    };

    let isOpen = false;
    element.addEventListener("show.bs.modal", () => { isOpen = true; });
    element.addEventListener("hidden.bs.modal", () => { isOpen = false; });
    /** Promesa que se resuelve cuando la ventana ha terminado de cerrarse. */
    const whenClosed = () => new Promise((resolve) => {
        if (!isOpen) {
            resolve();
        } else {
            element.addEventListener("hidden.bs.modal", resolve, { once: true });
        }
    });

    /** Muestra la ventana con ese título, mensaje y botones; resuelve true si se acepta. */
    const open = ({ title, message, confirmLabel, kind, withCancel }) => whenClosed().then(() => new Promise((resolve) => {
        resolveOpen = resolve;
        element.dataset.kind = kind;
        titleElement.textContent = title;
        body.textContent = message;
        confirmButton.textContent = confirmLabel;
        confirmButton.className = `btn ${kind === "danger" ? "btn-danger" : "btn-primary"}`;
        cancelButton.hidden = !withCancel;
        modal.show();
    }));

    confirmButton.addEventListener("click", () => {
        settle(true);
        modal.hide();
    });
    // Cerrar con Cancelar, Escape o pulsando fuera cuenta como cancelar.
    element.addEventListener("hide.bs.modal", () => settle(false));
    element.addEventListener("shown.bs.modal", () => confirmButton.focus());

    // Con Tab el foco da la vuelta dentro de la ventana en lugar de salir a la barra del navegador
    element.addEventListener("keydown", (event) => {
        if (event.key !== "Tab") {
            return;
        }
        const buttons = [cancelButton, confirmButton].filter((button) => !button.hidden);
        const first = buttons[0];
        const last = buttons[buttons.length - 1];
        if (event.shiftKey && document.activeElement === first) {
            event.preventDefault();
            last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
            event.preventDefault();
            first.focus();
        }
    });

    // Al cerrar, el foco vuelve al botón que abrió la ventana, si sigue en la página
    let opener = null;
    element.addEventListener("show.bs.modal", () => { opener = document.activeElement; });
    element.addEventListener("hidden.bs.modal", () => {
        if (opener && opener.isConnected && !isOpen) {
            opener.focus();
        }
        opener = null;
    });

    window.SiteDialog = {
        /** Pide confirmación para una acción que borra algo. Resuelve true si se acepta. */
        confirm: (message, title = labels.confirmTitle) => open({
            title, message, confirmLabel: labels.deleteLabel, kind: "danger", withCancel: true,
        }),
        /** Avisa de un error. Resuelve cuando se cierra. */
        alert: (message, title = labels.errorTitle) => open({
            title, message, confirmLabel: labels.acceptLabel, kind: "error", withCancel: false,
        }),
    };

    // Los formularios con data-confirm piden confirmación antes de enviarse
    document.addEventListener("submit", async (event) => {
        const form = event.target;
        if (!form.dataset.confirm) {
            return;
        }
        event.preventDefault();
        if (await window.SiteDialog.confirm(form.dataset.confirm, form.dataset.confirmTitle)) {
            form.submit();
        }
    });
})();
