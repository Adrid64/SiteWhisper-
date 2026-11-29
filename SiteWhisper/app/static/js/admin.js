// Panel de bases de datos del administrador: filtros y árbol del rastreo
(() => {
    // Aplica los filtros automáticamente al cambiar una opción
    document.querySelectorAll(".auto-submit").forEach((select) => {
        select.addEventListener("change", () => select.form.submit());
    });

    // Pliega o despliega las subpáginas de una URL en el árbol del rastreo
    document.querySelectorAll(".url-toggle").forEach((toggle) => {
        toggle.addEventListener("click", () => {
            const group = document.getElementById(toggle.getAttribute("aria-controls"));
            if (group) {
                const hidden = group.classList.toggle("hidden");
                toggle.setAttribute("aria-expanded", String(!hidden));
                toggle.textContent = hidden ? "▶" : "▼";
            }
        });
    });
})();
