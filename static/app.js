"use strict";

(() => {
    const $ = (id) => document.getElementById(id);

    const els = {
        overlay: $("startupOverlay"),
        timer: $("startupTimer"),
        loginPage: $("loginPage"),
        loginForm: $("loginForm"),
        loginUsername: $("loginUsername"),
        loginPassword: $("loginPassword"),
        loginBtn: $("loginBtn"),
        loginError: $("loginError"),
        app: $("app"),
        chat: $("chat"),
        status: $("status"),
        quota: $("quota"),
        chatForm: $("chatForm"),
        input: $("msg"),
        counter: $("counter"),
        sendBtn: $("sendBtn"),
        logoutBtn: $("logoutBtn"),
        printArea: $("printArea"),
    };

    let csrfToken = "";
    let maxInputChars = 450;
    let busy = false;

    // ------------------------------------------------------------ rendu sécurisé
    // Les liens produits par l'IA s'ouvrent dans un nouvel onglet, sans accès à cette page
    DOMPurify.addHook("afterSanitizeAttributes", (node) => {
        if (node.tagName === "A") {
            node.setAttribute("target", "_blank");
            node.setAttribute("rel", "noopener noreferrer nofollow");
        }
    });

    const escapeHtml = (s) => String(s)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");

    // Le HTML brut écrit par l'IA est affiché comme du texte (jamais interprété),
    // et les images Markdown sont remplacées par leur description (pas de pixel espion).
    marked.use({
        renderer: {
            html(token) { return escapeHtml(token.text ?? token.raw ?? ""); },
            image(token) { return escapeHtml(token.text || ""); },
        },
    });

    // 1) Markdown -> HTML, 2) PUIS nettoyage. (L'inverse cassait le code et laissait passer les liens javascript:)
    function renderMarkdown(text) {
        const html = marked.parse(text, { gfm: true, breaks: true, async: false });
        return DOMPurify.sanitize(html, {
            FORBID_TAGS: ["style", "form", "input", "button", "textarea", "select", "img", "video", "audio", "iframe"],
            FORBID_ATTR: ["style"],
        });
    }

    // ------------------------------------------------------------ utilitaires
    function setStatus(text) { els.status.textContent = text; }

    function setQuota(n) {
        if (typeof n === "number") {
            els.quota.textContent = `Messages restants : ${n}`;
        }
    }

    function addMessage(type, text = "") {
        const div = document.createElement("div");
        div.className = "message " + type;
        div.textContent = text;   // texte brut : jamais interprété comme du HTML
        els.chat.appendChild(div);
        els.chat.scrollTop = els.chat.scrollHeight;
        return div;
    }

    function setBusy(value) {
        busy = value;
        els.sendBtn.disabled = value;
    }

    function updateCounter() {
        const len = els.input.value.trim().length;
        els.counter.textContent = `${len}/${maxInputChars}`;
        els.counter.classList.toggle("over", len > maxInputChars);
    }

    async function api(path, { method = "GET", body } = {}) {
        const headers = { "Accept": "application/json" };
        if (method !== "GET") headers["X-CSRF-Token"] = csrfToken;
        if (body !== undefined) headers["Content-Type"] = "application/json";
        const res = await fetch(path, {
            method,
            headers,
            body: body === undefined ? undefined : JSON.stringify(body),
            credentials: "same-origin",
            cache: "no-store",
        });
        let data = {};
        try { data = await res.json(); } catch (_) { /* réponse vide ou non JSON */ }
        if (data && typeof data.csrf_token === "string") csrfToken = data.csrf_token;
        return { res, data };
    }

    // ------------------------------------------------------------ réveil du serveur
    async function waitForBackendReady() {
        let seconds = 0;
        let shown = false;
        const showTimer = setTimeout(() => { els.overlay.hidden = false; shown = true; }, 400);
        const tick = setInterval(() => {
            seconds++;
            els.timer.textContent = `Temps d'attente : ${seconds}s`;
        }, 1000);

        try {
            for (;;) {
                try {
                    const res = await fetch("/health", { cache: "no-store" });
                    const data = await res.json();
                    if (data.ready) return;
                    if (shown) els.timer.textContent = data.message || "Réveil du serveur...";
                } catch (_) {
                    if (shown) els.timer.textContent = "Connexion au serveur...";
                }
                await new Promise((resolve) => setTimeout(resolve, 5000));
            }
        } finally {
            clearTimeout(showTimer);
            clearInterval(tick);
            els.overlay.hidden = true;
        }
    }

    // ------------------------------------------------------------ session
    function showLogin(message = "") {
        els.app.hidden = true;
        els.loginPage.hidden = false;
        els.loginError.textContent = message;
        els.loginUsername.focus();
    }

    function showApp(username, remaining) {
        els.loginPage.hidden = true;
        els.app.hidden = false;
        setQuota(remaining);
        addMessage("system", `Bienvenue ${username} 👋`);
        els.input.focus();
    }

    async function refreshSession() {
        const { data } = await api("/me");
        if (typeof data.max_input_chars === "number") {
            maxInputChars = data.max_input_chars;
            els.input.maxLength = maxInputChars;
            updateCounter();
        }
        if (data.logged) {
            showApp(data.username, data.messages_restants);
        } else {
            showLogin();
        }
    }

    async function login(event) {
        event.preventDefault();
        const username = els.loginUsername.value.trim();
        const password = els.loginPassword.value.trim();
        if (!username || !password) {
            els.loginError.textContent = "Veuillez remplir tous les champs";
            return;
        }

        els.loginBtn.disabled = true;
        els.loginError.textContent = "Connexion...";
        try {
            let { res, data } = await api("/login", { method: "POST", body: { username, password } });
            if (res.status === 403) {
                // Jeton expiré (onglet resté ouvert longtemps) : on en reprend un et on réessaie une fois
                await api("/me");
                ({ res, data } = await api("/login", { method: "POST", body: { username, password } }));
            }
            if (!res.ok || !data.success) {
                els.loginError.textContent = data.error || "Identifiants incorrects";
                return;
            }
            els.loginPassword.value = "";
            els.loginError.textContent = "";
            showApp(data.username, data.messages_restants);
        } catch (_) {
            els.loginError.textContent = "Erreur réseau";
        } finally {
            els.loginBtn.disabled = false;
        }
    }

    async function logout() {
        try {
            await api("/logout", { method: "POST" });
        } finally {
            location.reload();
        }
    }

    // ------------------------------------------------------------ impression
    function printExchange(question, answerHtml) {
        const area = els.printArea;
        area.replaceChildren();

        const q = document.createElement("div");
        q.className = "block";
        const qTitle = document.createElement("h2");
        qTitle.textContent = "Message utilisateur";
        const qText = document.createElement("p");
        qText.className = "question";
        qText.textContent = question;
        q.append(qTitle, qText);

        const a = document.createElement("div");
        a.className = "block";
        const aTitle = document.createElement("h2");
        aTitle.textContent = "Réponse IA";
        const aBody = document.createElement("div");
        aBody.innerHTML = answerHtml;   // déjà nettoyé par DOMPurify
        a.append(aTitle, aBody);

        area.append(q, a);
        document.body.classList.add("printing");
        window.addEventListener("afterprint", () => document.body.classList.remove("printing"), { once: true });
        window.print();
    }

    // ------------------------------------------------------------ envoi + lecture du flux
    async function send(event) {
        if (event) event.preventDefault();
        if (busy) return;   // empêche le double envoi (bouton OU touche Entrée)

        const message = els.input.value.trim();
        if (!message) return;
        if (message.length > maxInputChars) {
            setStatus(`Message trop long (${message.length}/${maxInputChars} caractères).`);
            return;
        }

        setBusy(true);
        els.input.value = "";
        updateCounter();
        addMessage("user", message);

        const botDiv = addMessage("bot");
        const content = document.createElement("div");
        content.className = "content";
        botDiv.appendChild(content);
        setStatus("Connexion...");

        let fullResponse = "";
        let renderScheduled = false;
        let finished = false;

        const render = () => {
            renderScheduled = false;
            content.innerHTML = renderMarkdown(fullResponse);
            els.chat.scrollTop = els.chat.scrollHeight;
        };

        const fail = (text) => {
            finished = true;
            botDiv.classList.add("error");
            content.textContent = text;
            setStatus("");
        };

        const handleEvent = (data) => {
            switch (data.type) {
            case "queue":
                setStatus(data.position <= 1
                    ? "Tu es dans la file d'attente, 1 personne devant toi"
                    : `Tu es dans la file d'attente, ${data.position} personnes devant toi`);
                break;
            case "generating":
                setStatus("Génération en cours...");
                break;
            case "token":
                setStatus("Génération en cours...");
                fullResponse += data.content;
                if (!renderScheduled) {
                    renderScheduled = true;
                    requestAnimationFrame(render);
                }
                break;
            case "done": {
                finished = true;
                render();
                setStatus("Terminé");
                setQuota(data.messages_restants);
                const printBtn = document.createElement("button");
                printBtn.type = "button";
                printBtn.textContent = "Imprimer";
                printBtn.className = "print-btn";
                printBtn.addEventListener("click", () => printExchange(message, content.innerHTML));
                botDiv.appendChild(printBtn);
                break;
            }
            case "error":
                fail("Erreur : " + data.content);
                break;
            default:
                break;
            }
        };

        try {
            const res = await fetch("/stream", {
                method: "POST",
                headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
                body: JSON.stringify({ message }),
                credentials: "same-origin",
                cache: "no-store",
            });

            if (!res.ok) {
                let errText = "Erreur serveur";
                try { errText = (await res.json()).error || errText; } catch (_) { /* pas de JSON */ }
                fail("Erreur : " + errText);
                if (res.status === 401) showLogin(errText);
                return;
            }

            // Lecture du flux SSE avec un tampon : un événement coupé en deux
            // par le réseau est recollé au lieu d'être perdu.
            const reader = res.body.getReader();
            const decoder = new TextDecoder();
            let buffer = "";
            for (;;) {
                const { done, value } = await reader.read();
                if (done) break;
                buffer += decoder.decode(value, { stream: true });
                let sep;
                while ((sep = buffer.indexOf("\n\n")) !== -1) {
                    const raw = buffer.slice(0, sep);
                    buffer = buffer.slice(sep + 2);
                    for (const line of raw.split("\n")) {
                        if (!line.startsWith("data:")) continue;
                        try {
                            handleEvent(JSON.parse(line.slice(5).trim()));
                        } catch (e) {
                            console.warn("Événement illisible ignoré", e);
                        }
                    }
                }
            }
            if (!finished) {
                if (fullResponse) {
                    render();
                    setStatus("Réponse interrompue");
                } else {
                    fail("Erreur : la connexion a été interrompue.");
                }
            }
        } catch (_) {
            if (fullResponse) {
                render();
                setStatus("Connexion interrompue");
            } else {
                fail("Erreur : connexion au serveur impossible.");
            }
        } finally {
            setBusy(false);
            els.input.focus();
        }
    }

    // ------------------------------------------------------------ démarrage
    els.loginForm.addEventListener("submit", login);
    els.chatForm.addEventListener("submit", send);
    els.logoutBtn.addEventListener("click", logout);
    els.input.addEventListener("input", updateCounter);

    (async () => {
        await waitForBackendReady();
        try {
            await refreshSession();
        } catch (_) {
            showLogin("Impossible de joindre le serveur. Recharge la page.");
        }
    })();
})();
