"use strict";

(() => {
    const $ = (id) => document.getElementById(id);

    const els = {
        startup: $("startup"), stepServer: $("stepServer"), stepDb: $("stepDb"),
        startupMessage: $("startupMessage"), startupTimer: $("startupTimer"),
        startupRetry: $("startupRetry"), startupAdmin: $("startupAdmin"),
        login: $("login"), loginForm: $("loginForm"), loginUsername: $("loginUsername"),
        loginPassword: $("loginPassword"), togglePassword: $("togglePassword"), capsWarning: $("capsWarning"),
        loginError: $("loginError"), loginNotice: $("loginNotice"), loginBtn: $("loginBtn"),
        app: $("app"), demoBadge: $("demoBadge"), quota: $("quota"), newChatBtn: $("newChatBtn"),
        userBtn: $("userBtn"), userMenu: $("userMenu"), userInitial: $("userInitial"), userName: $("userName"),
        menuInfo: $("menuInfo"), logoutBtn: $("logoutBtn"), printConvBtn: $("printConvBtn"), offlineBanner: $("offlineBanner"),
        chat: $("chat"), welcome: $("welcome"), welcomeTitle: $("welcomeTitle"), demoHelp: $("demoHelp"),
        messages: $("messages"), scrollDown: $("scrollDown"),
        composer: $("composer"), input: $("msg"), sendBtn: $("sendBtn"), stopBtn: $("stopBtn"),
        counter: $("counter"), composerHint: $("composerHint"),
        toasts: $("toasts"), srStatus: $("srStatus"), printArea: $("printArea"),
    };

    const state = {
        csrf: "",
        maxChars: 1000,
        username: "",
        remaining: null,
        demo: false,
        model: "",
        busy: false,
        controller: null,
    };

    // =================================================================== utilitaires DOM

    function icon(name) {
        const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
        svg.setAttribute("class", "icon");
        svg.setAttribute("aria-hidden", "true");
        const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
        use.setAttribute("href", "#i-" + name);
        svg.appendChild(use);
        return svg;
    }

    function el(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    }

    function button(label, iconName, className = "action") {
        const b = el("button", className);
        b.type = "button";
        if (iconName) b.appendChild(icon(iconName));
        b.appendChild(document.createTextNode(label));
        return b;
    }

    function toast(text, kind = "info", ms = 3500) {
        const t = el("div", "toast" + (kind === "error" ? " is-error" : kind === "ok" ? " is-ok" : ""), text);
        els.toasts.appendChild(t);
        setTimeout(() => t.remove(), ms);
    }

    function announce(text) {
        els.srStatus.textContent = "";
        setTimeout(() => { els.srStatus.textContent = text; }, 50);
    }

    const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

    async function copyText(text) {
        try {
            await navigator.clipboard.writeText(text);
            return true;
        } catch (_) {
            const area = el("textarea");
            area.value = text;
            area.setAttribute("readonly", "");
            area.className = "sr-only";
            document.body.appendChild(area);
            area.select();
            let ok = false;
            try { ok = document.execCommand("copy"); } catch (_) { ok = false; }
            area.remove();
            return ok;
        }
    }

    // =================================================================== rendu Markdown sécurisé

    const escapeHtml = (s) => String(s)
        .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;").replace(/'/g, "&#39;");

    // Le HTML brut écrit par l'IA est affiché comme du texte (jamais interprété),
    // et les images Markdown sont remplacées par leur description (pas de pixel espion).
    marked.use({
        gfm: true,
        breaks: true,
        renderer: {
            html(token) { return escapeHtml(token.text ?? token.raw ?? ""); },
            image(token) { return escapeHtml(token.text || ""); },
        },
    });

    // Les liens écrits par l'IA s'ouvrent dans un nouvel onglet, sans accès à cette page
    DOMPurify.addHook("afterSanitizeAttributes", (node) => {
        if (node.tagName === "A") {
            node.setAttribute("target", "_blank");
            node.setAttribute("rel", "noopener noreferrer nofollow");
        }
    });

    // 1) Markdown -> HTML, 2) PUIS nettoyage par DOMPurify
    function renderMarkdown(text) {
        return DOMPurify.sanitize(marked.parse(text, { async: false }), {
            FORBID_TAGS: ["style", "form", "input", "button", "textarea", "select", "img", "video", "audio", "iframe"],
            FORBID_ATTR: ["style"],
        });
    }

    // Ajoute un en-tête (langage + bouton Copier) aux blocs de code, et un défilement aux tableaux
    function enhance(container) {
        container.querySelectorAll("pre > code").forEach((code) => {
            const pre = code.parentElement;
            if (pre.parentElement.classList.contains("codeblock")) return;
            const wrap = el("div", "codeblock");
            const head = el("div", "codeblock-head");
            const lang = (code.className.match(/language-([\w+#-]+)/) || [])[1] || "code";
            head.appendChild(el("span", "", lang));
            const copy = button("Copier", "copy", "copy-code");
            copy.setAttribute("aria-label", "Copier le code");
            head.appendChild(copy);
            pre.replaceWith(wrap);
            wrap.append(head, pre);
        });
        container.querySelectorAll("table").forEach((table) => {
            if (table.parentElement.classList.contains("table-wrap")) return;
            const wrap = el("div", "table-wrap");
            table.replaceWith(wrap);
            wrap.appendChild(table);
        });
    }

    // =================================================================== erreurs compréhensibles

    class AppError extends Error {
        constructor(code, message, { retryAfter = null, retryable = null } = {}) {
            super(message);
            this.code = code;
            this.retryAfter = retryAfter;
            this.retryable = retryable;
        }
    }

    const ERROR_TITLES = {
        network: "Connexion au serveur impossible",
        offline: "Pas de connexion internet",
        server_starting: "Le serveur démarre",
        server_error: "Erreur inattendue",
        db_unavailable: "Démarrage en cours",
        session_expired: "Session expirée",
        csrf: "Page à recharger",
        quota_exhausted: "Plus de messages disponibles",
        user_rate_limited: "Doucement !",
        too_many_requests: "Doucement !",
        daily_limit: "Limite du jour atteinte",
        queue_full: "Beaucoup de monde en ce moment",
        queue_timeout: "Attente trop longue",
        busy_reply: "Une réponse est déjà en cours",
        message_too_long: "Message trop long",
        message_empty: "Message vide",
        ai_busy: "L'IA est très demandée",
        ai_timeout: "L'IA ne répond pas",
        ai_unreachable: "IA injoignable",
        ai_down: "Le service d'IA a un souci",
        ai_no_credit: "Crédit épuisé",
        ai_config: "Problème de configuration",
        ai_refused: "Demande non traitée",
        ai_error: "Problème avec l'IA",
        conversation_too_long: "Conversation trop longue",
        interrupted: "Réponse interrompue",
    };
    const INFO_CODES = new Set(["user_rate_limited", "too_many_requests", "daily_limit", "queue_full", "queue_timeout",
        "busy_reply", "quota_exhausted", "message_too_long", "conversation_too_long", "server_starting", "db_unavailable"]);
    const RETRYABLE_CODES = new Set(["network", "offline", "server_starting", "server_error", "db_unavailable",
        "user_rate_limited", "too_many_requests", "queue_full", "queue_timeout", "busy_reply", "ai_busy",
        "ai_timeout", "ai_unreachable", "ai_down", "ai_error", "interrupted"]);

    function networkError() {
        return navigator.onLine === false
            ? new AppError("offline", "Tu sembles hors ligne. Vérifie ta connexion internet, puis réessaie.")
            : new AppError("network", "Impossible de joindre le serveur. Il est peut-être en train de redémarrer : réessaie dans quelques secondes.", { retryAfter: 5 });
    }

    function errorFromResponse(res, data) {
        const retryAfter = (data && data.retry_after) || Number(res.headers.get("Retry-After")) || null;
        if (data && typeof data.error === "string") {
            return new AppError(data.code || "server_error", data.error, { retryAfter });
        }
        // Réponse qui ne vient pas de l'application (page d'erreur de l'hébergeur, proxy...)
        if ([502, 503, 504].includes(res.status)) {
            return new AppError("server_starting", "Le serveur est en train de démarrer ou de redémarrer. Réessaie dans quelques secondes.", { retryAfter: retryAfter || 5 });
        }
        if (res.status === 413) {
            return new AppError("message_too_long", "Ton message est trop volumineux. Raccourcis-le puis réessaie.");
        }
        if (res.status === 429) {
            return new AppError("too_many_requests", "Trop de requêtes d'un coup. Patiente un peu puis réessaie.", { retryAfter: retryAfter || 30 });
        }
        return new AppError("server_error", "Le serveur a rencontré un problème inattendu. Réessaie dans un instant.");
    }

    // =================================================================== accès au serveur

    async function api(path, { method = "GET", body, signal, csrfRetry = true } = {}) {
        const headers = { "Accept": "application/json" };
        if (method !== "GET") headers["X-CSRF-Token"] = state.csrf;
        if (body !== undefined) headers["Content-Type"] = "application/json";
        let res;
        try {
            res = await fetch(path, {
                method, headers, signal, credentials: "same-origin", cache: "no-store",
                body: body === undefined ? undefined : JSON.stringify(body),
            });
        } catch (e) {
            if (e.name === "AbortError") throw e;
            throw networkError();
        }
        const isJson = (res.headers.get("Content-Type") || "").includes("application/json");
        if (res.ok && !isJson) return { res, data: null };   // flux de réponse (SSE)
        let data = null;
        if (isJson) {
            try { data = await res.json(); } catch (_) { data = null; }
        }
        if (data && typeof data.csrf_token === "string") state.csrf = data.csrf_token;
        if (!res.ok) {
            // Jeton de sécurité périmé (onglet resté ouvert longtemps) : on en reprend un et on réessaie une fois
            if (res.status === 403 && data && data.code === "csrf" && csrfRetry) {
                await api("/me");
                return api(path, { method, body, signal, csrfRetry: false });
            }
            throw errorFromResponse(res, data);
        }
        return { res, data };
    }

    // =================================================================== démarrage (serveur + base Supabase)

    function setStep(step, status) {
        step.classList.remove("is-active", "is-done", "is-error");
        if (status) step.classList.add("is-" + status);
    }

    async function waitForBackend() {
        const started = Date.now();
        let retryNow = null;
        let visible = false;
        const showTimer = setTimeout(() => { els.startup.hidden = false; visible = true; }, 500);
        const tick = setInterval(() => {
            const s = Math.round((Date.now() - started) / 1000);
            els.startupTimer.textContent = `Temps écoulé : ${s} s`;
            if (s >= 45 && s < 90) {
                els.startupMessage.textContent = "C'est un peu plus long que d'habitude : la base de données redémarre après une longue période d'inactivité. Merci de patienter.";
            }
            if (s >= 90) {
                els.startupRetry.hidden = false;
                els.startupAdmin.hidden = false;
            }
        }, 1000);
        els.startupRetry.onclick = () => { if (retryNow) retryNow(); };

        try {
            for (;;) {
                let delay = 3000;
                try {
                    const res = await fetch("/health", { cache: "no-store" });
                    const isJson = (res.headers.get("Content-Type") || "").includes("application/json");
                    if (!isJson) {
                        setStep(els.stepServer, "active");
                        els.startupMessage.textContent = "Le serveur démarre (cela peut prendre jusqu'à une minute après une période d'inactivité)...";
                    } else {
                        const data = await res.json();
                        setStep(els.stepServer, "done");
                        if (data.ready) {
                            setStep(els.stepDb, "done");
                            return;
                        }
                        if (data.state === "misconfigured") {
                            setStep(els.stepDb, "error");
                            els.startupMessage.textContent = data.message;
                            els.startupRetry.hidden = false;
                            delay = 10000;
                        } else {
                            setStep(els.stepDb, "active");
                            if (Date.now() - started < 45000) els.startupMessage.textContent = data.message || "La base de données se réveille...";
                        }
                    }
                } catch (_) {
                    setStep(els.stepServer, "active");
                    els.startupMessage.textContent = navigator.onLine === false
                        ? "Tu sembles hors ligne. Vérifie ta connexion internet."
                        : "Connexion au serveur... Il est peut-être en train de démarrer.";
                }
                await new Promise((resolve) => {
                    retryNow = resolve;
                    setTimeout(resolve, delay);
                });
            }
        } finally {
            clearTimeout(showTimer);
            clearInterval(tick);
            if (visible) await sleep(250);
            els.startup.hidden = true;
        }
    }

    // =================================================================== session

    function applySettings(data) {
        if (typeof data.max_input_chars === "number") {
            state.maxChars = data.max_input_chars;
            els.input.maxLength = state.maxChars;
        }
        state.demo = Boolean(data.demo);
        state.model = data.model || "";
        els.demoBadge.hidden = !state.demo;
        els.demoHelp.hidden = !state.demo;
        updateCounter();
    }

    function showLogin(notice = "", kind = "info") {
        abortCurrent();
        els.app.hidden = true;
        els.login.hidden = false;
        els.loginError.hidden = true;
        els.loginNotice.hidden = !notice;
        els.loginNotice.textContent = notice;
        els.loginNotice.className = kind === "error" ? "form-error" : "notice";
        els.loginPassword.value = "";
        setTimeout(() => (els.loginUsername.value ? els.loginPassword : els.loginUsername).focus(), 30);
    }

    async function enterApp(data) {
        state.username = data.username;
        els.userName.textContent = data.username;
        els.userInitial.textContent = (data.username || "?").charAt(0);
        els.menuInfo.textContent = state.demo
            ? `Connecté : ${data.username} · Mode démo (IA simulée)`
            : `Connecté : ${data.username} · Modèle : ${state.model}`;
        setQuota(data.messages_restants);
        els.login.hidden = true;
        els.app.hidden = false;
        clearMessages();
        try {
            const { data: conv } = await api("/conversation");
            restoreConversation(conv.messages || []);
        } catch (err) {
            if (err.code === "session_expired") return showLogin(err.message);
            toast("Ta conversation précédente n'a pas pu être rechargée.", "error");
        }
        updateWelcome();
        scrollToBottom(true);
        els.input.focus();
    }

    async function login(event) {
        event.preventDefault();
        const username = els.loginUsername.value.trim();
        const password = els.loginPassword.value.trim();
        els.loginNotice.hidden = true;
        if (!username || !password) {
            showLoginError(!username ? "Indique ton nom d'utilisateur." : "Indique ton mot de passe.");
            (!username ? els.loginUsername : els.loginPassword).focus();
            return;
        }
        els.loginBtn.disabled = true;
        els.loginBtn.textContent = "Connexion...";
        els.loginError.hidden = true;
        try {
            const { data } = await api("/login", { method: "POST", body: { username, password } });
            applySettings(data);
            els.loginPassword.value = "";
            await enterApp(data);
            announce(`Connecté en tant que ${data.username}`);
        } catch (err) {
            showLoginError(err.message || "La connexion a échoué. Réessaie.");
            if (err.code === "invalid_credentials") {
                els.loginPassword.select();
            }
        } finally {
            els.loginBtn.disabled = false;
            els.loginBtn.textContent = "Se connecter";
        }
    }

    function showLoginError(message) {
        els.loginError.textContent = message;
        els.loginError.hidden = false;
    }

    async function logout() {
        closeMenu();
        try {
            await api("/logout", { method: "POST" });
        } catch (_) { /* on déconnecte l'interface quoi qu'il arrive */ }
        clearMessages();
        state.username = "";
        showLogin("Tu es bien déconnecté. À bientôt !");
    }

    function setQuota(n) {
        if (typeof n !== "number") return;
        state.remaining = n;
        const long = n === 0 ? "Plus de messages" : `${n} message${n > 1 ? "s" : ""} restant${n > 1 ? "s" : ""}`;
        // Version courte affichée sur petit écran ; la longue reste lue par les lecteurs d'écran
        const short = el("span", "quota-short", `${n} msg`);
        short.setAttribute("aria-hidden", "true");
        els.quota.replaceChildren(el("span", "quota-long", long), short);
        els.quota.classList.toggle("is-low", n > 0 && n <= 3);
        els.quota.classList.toggle("is-empty", n === 0);
        const empty = n === 0;
        els.input.disabled = empty;
        els.input.placeholder = empty
            ? "Tu as utilisé tous tes messages. Demande à l'administrateur de t'en ajouter."
            : "Pose ta question…";
        updateCounter();
    }

    async function refreshQuota() {
        try {
            const { data } = await api("/me");
            if (data.logged) setQuota(data.messages_restants);
        } catch (_) { /* pas grave : le compteur sera mis à jour au prochain message */ }
    }

    // =================================================================== menu utilisateur

    function closeMenu() {
        els.userMenu.hidden = true;
        els.userBtn.setAttribute("aria-expanded", "false");
    }

    els.userBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        const open = els.userMenu.hidden;
        els.userMenu.hidden = !open;
        els.userBtn.setAttribute("aria-expanded", String(open));
        if (open) els.printConvBtn.focus();
    });
    document.addEventListener("click", (e) => {
        if (!els.userMenu.hidden && !els.userMenu.contains(e.target)) closeMenu();
    });

    // =================================================================== conversation

    function hasMessages() {
        return els.messages.children.length > 0;
    }

    function updateWelcome() {
        els.welcome.hidden = hasMessages();
        els.welcomeTitle.textContent = `Bonjour ${state.username} 👋`;
    }

    function clearMessages() {
        els.messages.replaceChildren();
        updateWelcome();
    }

    function isNearBottom() {
        const c = els.chat;
        return c.scrollHeight - c.scrollTop - c.clientHeight < 120;
    }

    function scrollToBottom(force = false) {
        if (force || isNearBottom()) {
            els.chat.scrollTop = els.chat.scrollHeight;
        }
    }

    els.chat.addEventListener("scroll", () => {
        els.scrollDown.hidden = isNearBottom() || !hasMessages();
    });
    els.scrollDown.addEventListener("click", () => {
        els.chat.scrollTo({ top: els.chat.scrollHeight });
    });

    function addUserMessage(text) {
        const row = el("div", "msg user");
        row.appendChild(el("div", "bubble", text));
        els.messages.appendChild(row);
        updateWelcome();
        scrollToBottom(true);
        return row;
    }

    const botRows = new WeakMap();   // ligne affichée -> BotMessage (pour imprimer la conversation)

    class BotMessage {
        constructor(question) {
            this.question = question;
            this.text = "";
            this.notices = [];
            this.failed = false;
            this.root = el("div", "msg bot");
            botRows.set(this.root, this);
            this.root.appendChild(el("div", "avatar"));
            this.body = el("div", "body");
            this.content = el("div", "content");
            this.status = el("div", "status");
            this.body.append(this.content, this.status);
            this.root.appendChild(this.body);
            els.messages.appendChild(this.root);
            this._scheduled = false;
            updateWelcome();
        }

        setStatus(text) {
            this.status.replaceChildren();
            const dots = el("span", "typing");
            dots.append(el("span"), el("span"), el("span"));
            this.status.append(dots, el("span", "", text));
            this.status.hidden = false;
            scrollToBottom();
        }

        clearStatus() {
            this.status.hidden = true;
        }

        append(token) {
            this.text += token;
            if (!this._scheduled) {
                this._scheduled = true;
                requestAnimationFrame(() => this.render());
            }
        }

        render() {
            this._scheduled = false;
            const stick = isNearBottom();
            this.content.innerHTML = renderMarkdown(this.text);
            enhance(this.content);
            if (stick) scrollToBottom(true);
        }

        notice(text) {
            this.notices.push(text);
            this.body.insertBefore(el("p", "notice-line", text), this.status);
        }

        finish() {
            this.clearStatus();
            this.render();
            const actions = el("div", "actions");
            const copy = button("Copier", "copy");
            copy.addEventListener("click", async () => {
                const ok = await copyText(this.text);
                toast(ok ? "Réponse copiée !" : "Impossible de copier automatiquement. Sélectionne le texte à la main.", ok ? "ok" : "error");
            });
            const print = button("Imprimer", "print");
            print.title = "Imprimer cette réponse ou l'enregistrer en PDF";
            print.addEventListener("click", () => printExchanges([this], "Question et réponse"));
            actions.append(copy, print);
            this.body.appendChild(actions);
        }

        fail(err, onRetry) {
            this.failed = true;
            this.clearStatus();
            if (this.text) {
                this.render();
            } else {
                this.content.replaceChildren();
            }
            this.body.insertBefore(errorCard(err, onRetry), this.status);
            scrollToBottom();
            announce(`${ERROR_TITLES[err.code] || "Erreur"} : ${err.message}`);
        }
    }

    function errorCard(err, onRetry) {
        const card = el("div", "error-card" + (INFO_CODES.has(err.code) ? " is-info" : ""));
        card.setAttribute("role", "alert");
        card.appendChild(icon(err.code === "offline" ? "wifi-off" : "alert"));
        card.appendChild(el("strong", "", ERROR_TITLES[err.code] || "Oups, un problème"));
        card.appendChild(el("p", "", err.message));
        const actions = el("div", "error-actions");

        const retryable = err.retryable ?? RETRYABLE_CODES.has(err.code);
        if (retryable && onRetry) {
            const retry = button("Réessayer", "retry", "btn secondary small");
            let wait = Math.min(Number(err.retryAfter) || 0, 900);
            const label = retry.lastChild;
            if (wait > 0) {
                retry.disabled = true;
                const update = () => {
                    label.textContent = wait > 0 ? `Réessayer dans ${wait} s` : "Réessayer";
                    retry.disabled = wait > 0;
                };
                update();
                const timer = setInterval(() => {
                    wait -= 1;
                    update();
                    if (wait <= 0) clearInterval(timer);
                }, 1000);
            }
            retry.addEventListener("click", onRetry);
            actions.appendChild(retry);
        }
        if (err.code === "session_expired") {
            const b = button("Se reconnecter", "logout", "btn secondary small");
            b.addEventListener("click", () => showLogin("Reconnecte-toi pour continuer la conversation."));
            actions.appendChild(b);
        }
        if (err.code === "conversation_too_long") {
            const b = button("Nouvelle conversation", "plus", "btn secondary small");
            b.addEventListener("click", () => newConversation(false));
            actions.appendChild(b);
        }
        if (err.code === "csrf") {
            const b = button("Recharger la page", "retry", "btn secondary small");
            b.addEventListener("click", () => location.reload());
            actions.appendChild(b);
        }
        if (actions.children.length) card.appendChild(actions);
        return card;
    }

    function restoreConversation(messages) {
        let lastQuestion = "";
        for (const m of messages) {
            if (m.role === "user") {
                lastQuestion = m.content;
                addUserMessage(m.content);
            } else if (m.role === "assistant") {
                const bot = new BotMessage(lastQuestion);
                bot.text = m.content;
                bot.finish();
            }
        }
    }

    async function newConversation(confirmFirst = true) {
        if (state.busy) return;
        if (confirmFirst && hasMessages() && !window.confirm("Commencer une nouvelle conversation ?\nL'IA oubliera la conversation actuelle.")) {
            return;
        }
        try {
            await api("/conversation/reset", { method: "POST" });
            clearMessages();
            toast("Nouvelle conversation commencée.", "ok");
            els.input.focus();
        } catch (err) {
            if (err.code === "session_expired") return showLogin(err.message);
            toast(err.message, "error", 5000);
        }
    }

    // =================================================================== envoi et réception

    function setBusy(busy) {
        state.busy = busy;
        els.sendBtn.hidden = busy;
        els.stopBtn.hidden = !busy;
        els.newChatBtn.disabled = busy;
        updateCounter();
    }

    function abortCurrent() {
        if (state.controller) state.controller.abort();
    }

    function updateCounter() {
        const len = els.input.value.trim().length;
        const max = state.maxChars;
        const near = len >= max * 0.8;
        els.counter.textContent = near ? `${len} / ${max}` : "";
        els.counter.classList.toggle("is-near", near && len <= max);
        els.counter.classList.toggle("is-over", len > max);
        els.sendBtn.disabled = state.busy || len === 0 || len > max || state.remaining === 0;
    }

    function autoResize() {
        els.input.style.height = "auto";
        els.input.style.height = Math.min(els.input.scrollHeight, 200) + "px";
    }

    async function send(text, existingUserRow = null) {
        if (state.busy) return;
        text = text.trim();
        if (!text) return;
        if (text.length > state.maxChars) {
            toast(`Ton message fait ${text.length} caractères : la limite est de ${state.maxChars}.`, "error", 5000);
            return;
        }
        if (state.remaining === 0) {
            toast("Tu as utilisé tous tes messages. Demande à l'administrateur de t'en ajouter.", "error", 5000);
            return;
        }

        if (!existingUserRow) {
            addUserMessage(text);
            els.input.value = "";
            autoResize();
        }
        const bot = new BotMessage(text);
        bot.setStatus("Envoi du message...");
        const controller = new AbortController();
        state.controller = controller;
        setBusy(true);

        let phase = "sending";
        let finished = false;
        const retry = () => {
            bot.root.remove();
            send(text, true);
        };

        const handle = (data) => {
            switch (data.type) {
            case "start":
                bot.setStatus("Connexion à l'IA...");
                break;
            case "queue":
                phase = "queue";
                bot.setStatus(data.position <= 1
                    ? "Tu es le prochain dans la file d'attente..."
                    : `File d'attente : ${data.position} personnes devant toi...`);
                break;
            case "generating":
                phase = "generating";
                bot.setStatus("L'IA réfléchit...");
                break;
            case "token":
                phase = "generating";
                bot.clearStatus();
                bot.append(data.content);
                break;
            case "notice":
                bot.notice(data.content);
                break;
            case "done":
                finished = true;
                bot.finish();
                setQuota(data.messages_restants);
                announce("Réponse terminée.");
                break;
            case "error":
                finished = true;
                bot.fail(new AppError(data.code || "ai_error", data.content, { retryable: data.retryable }), retry);
                if (data.code === "ai_no_credit" || data.code === "ai_config") {
                    toast("Le problème vient de la configuration du chatbot, pas de ton message.", "info", 6000);
                }
                break;
            default:
                break;
            }
        };

        try {
            const { res } = await api("/stream", { method: "POST", body: { message: text }, signal: controller.signal });
            // Lecture du flux avec un tampon : un événement coupé en deux par le réseau est recollé, pas perdu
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
                        let data;
                        try { data = JSON.parse(line.slice(5).trim()); } catch (_) { continue; }
                        handle(data);
                    }
                }
            }
            if (!finished) {
                if (bot.text) {
                    bot.finish();
                    bot.notice("La connexion a été coupée avant la fin de la réponse.");
                } else {
                    bot.fail(new AppError("interrupted", "La connexion avec le serveur a été coupée avant la réponse. Réessaie."), retry);
                }
                refreshQuota();
            }
        } catch (err) {
            if (err.name === "AbortError") {
                if (bot.text) {
                    bot.finish();
                    bot.notice("Tu as arrêté la réponse.");
                } else if (phase === "generating") {
                    bot.root.remove();
                    toast("Réponse arrêtée.");
                } else {
                    bot.root.remove();
                    toast("Envoi annulé : ton message n'a pas été décompté.");
                }
                refreshQuota();
            } else {
                const appErr = err instanceof AppError ? err : networkError();
                if (bot.text) {
                    bot.finish();
                    bot.notice("La connexion a été coupée avant la fin de la réponse.");
                } else {
                    bot.fail(appErr, retry);
                }
                if (appErr.code === "quota_exhausted") setQuota(0);
            }
        } finally {
            state.controller = null;
            setBusy(false);
            if (!els.app.hidden) els.input.focus();
        }
    }

    // =================================================================== impression

    // Une mise en page dédiée est construite dans #printArea (voir @media print dans style.css) :
    // en-tête, questions encadrées, code et tableaux lisibles sur papier, numéros de page.
    const printState = { active: false, title: "" };
    const longDate = new Intl.DateTimeFormat("fr-FR", { dateStyle: "long", timeStyle: "short" });

    function conversationBots() {
        return [...els.messages.children]
            .map((row) => botRows.get(row))
            .filter((bot) => bot && (bot.text || !bot.failed));   // on n'imprime pas les simples erreurs
    }

    function printableAnswer(bot) {
        const box = el("div", "print-answer");
        if (bot.text) {
            box.innerHTML = renderMarkdown(bot.text);   // nettoyé par DOMPurify
            enhance(box);
            box.querySelectorAll("a[href^='http']").forEach((a) => {
                // Sur papier on ne peut pas cliquer : on écrit l'adresse à côté du texte du lien
                if (a.textContent.trim().replace(/\/$/, "") !== a.href.replace(/\/$/, "")) a.classList.add("print-url");
            });
        }
        for (const text of bot.notices) box.appendChild(el("p", "print-note", text));
        if (bot.failed) box.appendChild(el("p", "print-note", "Réponse incomplète : elle a été interrompue par une erreur."));
        else if (!bot.text) box.appendChild(el("p", "print-note", "Réponse en cours d'écriture au moment de l'impression."));
        return box;
    }

    function buildPrintout(bots, subtitle) {
        const now = new Date();
        const header = el("header", "print-header");
        const logo = document.createElement("img");
        logo.src = document.querySelector("link[rel='icon'][type='image/svg+xml']").href;
        logo.alt = "";
        const brand = el("div", "print-brand");
        brand.append(el("strong", "", "Chatbot Pro"), el("span", "", subtitle));
        const meta = el("div", "print-meta");
        meta.append(el("span", "", `Imprimé le ${longDate.format(now)}`));
        if (state.username) meta.append(el("span", "", `Compte : ${state.username}`));
        header.append(logo, brand, meta);

        const sections = bots.map((bot, i) => {
            const section = el("section", "print-exchange");
            const question = el("div", "print-question");
            const label = bots.length > 1 ? `Question ${i + 1}` : "Question";
            question.append(el("p", "print-label", label), el("p", "", bot.question));
            section.append(question, el("p", "print-label", "Réponse de l'IA"), printableAnswer(bot));
            return section;
        });
        const footer = el("footer", "print-footer",
            "Réponses générées par une IA : elles peuvent contenir des erreurs. Vérifie les informations importantes.");
        els.printArea.replaceChildren(header, ...sections, footer);
        return now;
    }

    function startPrint(bots, subtitle) {
        const now = buildPrintout(bots, subtitle);
        printState.active = true;
        printState.title = document.title;
        // Le titre de la page devient le nom de fichier proposé pour « Enregistrer en PDF »
        const day = now.toLocaleDateString("fr-FR").replaceAll("/", "-");
        document.title = `Chatbot Pro - ${subtitle} du ${day}`;
        document.body.classList.add("printing");
    }

    function endPrint() {
        if (!printState.active) return;
        printState.active = false;
        document.title = printState.title;
        document.body.classList.remove("printing");
        els.printArea.replaceChildren();
    }

    function printExchanges(bots, subtitle) {
        closeMenu();
        if (!bots.length) {
            toast("Rien à imprimer pour l'instant : pose d'abord une question.");
            return;
        }
        endPrint();
        startPrint(bots, subtitle);
        window.print();
    }

    // Ctrl+P ou menu du navigateur : on imprime toute la conversation avec la même mise en page
    window.addEventListener("beforeprint", () => {
        if (printState.active || els.app.hidden) return;
        const bots = conversationBots();
        if (bots.length) startPrint(bots, "Conversation");
    });
    window.addEventListener("afterprint", endPrint);

    // =================================================================== événements

    els.loginForm.addEventListener("submit", login);
    els.togglePassword.addEventListener("click", () => {
        const show = els.loginPassword.type === "password";
        els.loginPassword.type = show ? "text" : "password";
        els.togglePassword.setAttribute("aria-pressed", String(show));
        els.togglePassword.setAttribute("aria-label", show ? "Masquer le mot de passe" : "Afficher le mot de passe");
        els.loginPassword.focus();
    });
    const caps = (e) => {
        if (typeof e.getModifierState === "function") els.capsWarning.hidden = !e.getModifierState("CapsLock");
    };
    els.loginPassword.addEventListener("keydown", caps);
    els.loginPassword.addEventListener("keyup", caps);

    els.logoutBtn.addEventListener("click", logout);
    els.printConvBtn.addEventListener("click", () => printExchanges(conversationBots(), "Conversation"));
    els.newChatBtn.addEventListener("click", () => newConversation(true));

    els.composer.addEventListener("submit", (e) => {
        e.preventDefault();
        send(els.input.value);
    });
    els.input.addEventListener("keydown", (e) => {
        if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
            e.preventDefault();
            send(els.input.value);
        }
    });
    els.input.addEventListener("input", () => {
        autoResize();
        updateCounter();
    });
    els.stopBtn.addEventListener("click", abortCurrent);
    document.addEventListener("keydown", (e) => {
        if (e.key === "Escape") {
            if (state.busy) abortCurrent();
            closeMenu();
        }
    });

    els.welcome.addEventListener("click", (e) => {
        const suggestion = e.target.closest(".suggestion");
        if (suggestion) send(suggestion.dataset.prompt);
    });

    els.messages.addEventListener("click", async (e) => {
        const copyBtn = e.target.closest(".copy-code");
        if (!copyBtn) return;
        const code = copyBtn.closest(".codeblock").querySelector("code");
        const ok = await copyText(code.textContent);
        copyBtn.lastChild.textContent = ok ? "Copié !" : "Échec";
        setTimeout(() => { copyBtn.lastChild.textContent = "Copier"; }, 1500);
    });

    const updateOnline = () => { els.offlineBanner.hidden = navigator.onLine !== false; };
    window.addEventListener("offline", updateOnline);
    window.addEventListener("online", () => {
        updateOnline();
        toast("Connexion internet rétablie.", "ok");
    });

    // =================================================================== lancement

    (async () => {
        updateOnline();
        await waitForBackend();
        try {
            const { data } = await api("/me");
            applySettings(data);
            if (data.logged) {
                await enterApp(data);
            } else {
                showLogin(data.expired ? "Ta session a expiré. Reconnecte-toi pour continuer." : "");
            }
        } catch (err) {
            showLogin(err.message || "Impossible de joindre le serveur. Recharge la page dans quelques secondes.", "error");
        }
    })();
})();
