// Pantalla del chat: barra lateral, preguntas con la respuesta en streaming y borrado de
// mensajes
(() => {
    // Barra lateral: en escritorio se pliega a un lado; en pantallas pequeñas es un panel
    const shell = document.querySelector(".chat-shell");
    const smallScreen = window.matchMedia("(max-width: 62rem)");
    const toggleSidebar = (open) => {
        if (smallScreen.matches) {
            shell.classList.toggle("sidebar-open", open);
        } else {
            shell.classList.toggle("sidebar-collapsed", !open);
        }
    };
    document.querySelectorAll("[data-sidebar]").forEach((element) => {
        element.addEventListener("click", () => toggleSidebar(element.dataset.sidebar === "open"));
    });

    const form = document.getElementById("chat-form");
    const messages = document.getElementById("chat-messages");
    const announcer = document.getElementById("chat-announcer");
    if (!form || !messages) {
        return;
    }

    // Textos traducidos que la plantilla pasa en atributos data- del formulario
    const texts = form.dataset;
    const inputField = form.querySelector("input[name='question']");
    const submitButton = form.querySelector("button[type='submit']");

    /** Añade al chat un mensaje del usuario o del asistente y baja hasta él. */
    const appendMessage = (role, text) => {
        const wrapper = document.createElement("div");
        wrapper.className = `chat-message ${role}`;

        const bubble = document.createElement("div");
        bubble.className = "chat-bubble";
        bubble.textContent = text;

        wrapper.appendChild(bubble);
        messages.appendChild(wrapper);
        messages.scrollTop = messages.scrollHeight;
        return wrapper;
    };

    /** Burbuja de espera con un contador de segundos */
    const createLoadingBubble = () => {
        const wrapper = document.createElement("div");
        wrapper.className = "chat-message bot";
        wrapper.id = "chat-loading-bubble";

        const bubble = document.createElement("div");
        bubble.className = "chat-bubble chat-loading-bubble";

        const spinner = document.createElement("span");
        spinner.className = "chat-loading-spinner";

        const label = document.createElement("span");
        label.className = "chat-loading-label";
        label.textContent = texts.generating;

        const timer = document.createElement("span");
        timer.className = "chat-loading-timer";
        timer.textContent = "0s";

        bubble.appendChild(spinner);
        bubble.appendChild(label);
        bubble.appendChild(timer);
        wrapper.appendChild(bubble);
        messages.appendChild(wrapper);
        messages.scrollTop = messages.scrollHeight;

        let seconds = 0;
        const interval = setInterval(() => {
            seconds++;
            timer.textContent = `${seconds}s`;
        }, 1000);

        return { wrapper, interval };
    };

    // Envía la pregunta y muestra la respuesta a medida que llega
    form.addEventListener("submit", async (event) => {
        event.preventDefault();

        const formData = new FormData(form);
        const question = (formData.get("question") || "").trim();
        if (!question) {
            return;
        }

        inputField.value = "";
        submitButton.disabled = true;

        const groupWrapper = document.createElement("div");
        groupWrapper.className = "chat-message-group";
        messages.appendChild(groupWrapper);

        const userMsgWrapper = appendMessage("user", question);
        groupWrapper.appendChild(userMsgWrapper);

        const { wrapper: loadingWrapper, interval: timerInterval } = createLoadingBubble();
        if (announcer) {
            announcer.textContent = texts.generating;
        }

        // La burbuja de respuesta se añade al DOM cuando llega el primer fragmento,
        // a la vez que se quita la de carga
        const botWrapper = document.createElement("div");
        botWrapper.className = "chat-message bot";
        const botBubble = document.createElement("div");
        botBubble.className = "chat-bubble";
        botWrapper.appendChild(botBubble);

        const modelLabel = document.createElement("div");
        modelLabel.className = "chat-message-generated";
        const modelSelect = document.getElementById("model-select");
        modelLabel.textContent = `${texts.generatedBy} ${modelSelect ? modelSelect.value : texts.currentModel}`;
        botWrapper.appendChild(modelLabel);

        let fullText = "";
        let savedMsgId = null;

        try {
            const response = await fetch("/chat/stream", {
                method: "POST",
                body: formData
            });
            // Sin streaming no hay respuesta que mostrar: se pasa al aviso de error
            const isStream = response.headers.get("content-type")?.startsWith("text/event-stream");
            if (!response.ok || !isStream) {
                throw new Error(`Respuesta inesperada del servidor (${response.status})`);
            }

            const reader = response.body.getReader();
            const decoder = new TextDecoder();

            let firstChunk = true;
            let buffer = "";

            while (true) {
                const { value, done } = await reader.read();
                if (done) {
                    break;
                }

                buffer += decoder.decode(value, { stream: true });
                const parts = buffer.split('\n\n');
                buffer = parts.pop();

                for (const part of parts) {
                    if (part.startsWith("event: sources")) {
                        // Respuesta completa en HTML con las citas ya enlazadas
                        const dataLine = part.split('\n').find(l => l.startsWith('data: '));
                        if (dataLine) {
                            botBubble.innerHTML = JSON.parse(dataLine.substring(6));
                        }
                    } else if (part.startsWith("event: complete")) {
                        const dataLine = part.split('\n').find(l => l.startsWith('data: '));
                        if (dataLine) {
                            savedMsgId = dataLine.substring(6).trim();
                        }
                    } else if (part.startsWith("data: ")) {
                        if (firstChunk) {
                            clearInterval(timerInterval);
                            loadingWrapper.remove();
                            groupWrapper.appendChild(botWrapper);
                            firstChunk = false;
                        }
                        try {
                            const chunk = JSON.parse(part.substring(6).trim());
                            fullText += chunk;
                            botBubble.textContent = fullText;
                            messages.scrollTop = messages.scrollHeight;
                        } catch (e) {
                            console.error("Error leyendo un fragmento SSE:", e);
                        }
                    }
                }
            }
        } catch {
            botBubble.textContent = texts.errorMessage;
        } finally {
            clearInterval(timerInterval);
            loadingWrapper.remove();
            if (!botWrapper.parentElement) {
                groupWrapper.appendChild(botWrapper);
            }

            // Con el ID del mensaje guardado ya se puede mostrar el botón de borrar
            if (savedMsgId) {
                groupWrapper.id = `msg-${savedMsgId}`;
                const actionsDiv = document.createElement("div");
                actionsDiv.className = "chat-message-actions";
                const deleteBtn = document.createElement("button");
                deleteBtn.type = "button";
                deleteBtn.className = "delete-msg-btn";
                deleteBtn.title = texts.deleteLabel;
                deleteBtn.textContent = texts.deleteLabel;
                deleteBtn.dataset.messageId = savedMsgId;
                actionsDiv.appendChild(deleteBtn);
                userMsgWrapper.appendChild(actionsDiv);
            }

            if (announcer) {
                announcer.textContent = botBubble.textContent;
            }
            submitButton.disabled = false;
            inputField.focus();
            messages.scrollTop = messages.scrollHeight;
        }
    });

    /** Borra una pregunta con su respuesta y la quita del chat; si falla, avisa del error. */
    const deleteMessage = async (messageId) => {
        try {
            const response = await fetch(`/messages/${messageId}/delete`, { method: "POST" });
            if (response.ok) {
                document.getElementById(`msg-${messageId}`)?.remove();
            } else {
                window.SiteDialog.alert(texts.deleteError);
            }
        } catch {
            window.SiteDialog.alert(texts.deleteNetworkError);
        }
    };

    // Un solo listener para todos los botones de borrar
    messages.addEventListener("click", (event) => {
        const button = event.target.closest(".delete-msg-btn");
        if (button) {
            window.SiteDialog.confirm(texts.deleteConfirm).then((accepted) => {
                if (accepted) {
                    deleteMessage(button.dataset.messageId);
                }
            });
        }
    });
})();
