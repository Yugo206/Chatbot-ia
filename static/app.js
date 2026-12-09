"use strict";

(() => {
    const $ = (id) => document.getElementById(id);

    const els = {
        startup: $("startup"),
        login: $("login"), loginForm: $("loginForm"), loginUsername: $("loginUsername"),
        loginPassword: $("loginPassword"), togglePassword: $("togglePassword"), capsWarning: $("capsWarning"),
        loginError: $("loginError"), loginNotice: $("loginNotice"), loginBtn: $("loginBtn"),
        app: $("app"), demoBadge: $("demoBadge"), quota: $("quota"), newChatBtn: $("newChatBtn"),
        userBtn: $("userBtn"), userMenu: $("userMenu"), userInitial: $("userInitial"), userName: $("userName"),
        menuInfo: $("menuInfo"), logoutBtn: $("logoutBtn"),
        menuCopyBtn: $("menuCopyBtn"), menuPrintBtn: $("menuPrintBtn"), menuShareBtn: $("menuShareBtn"),
        menuCreditsBtn: $("menuCreditsBtn"), menuLinksBtn: $("menuLinksBtn"), themeOptions: $("themeOptions"),
        menuHistoryBtn: $("menuHistoryBtn"), menuAccountBtn: $("menuAccountBtn"),
        offlineBanner: $("offlineBanner"),
        chat: $("chat"), welcome: $("welcome"), welcomeTitle: $("welcomeTitle"), demoHelp: $("demoHelp"),
        attachHelp: $("attachHelp"), toolsHelp: $("toolsHelp"), messages: $("messages"), scrollDown: $("scrollDown"), dropOverlay: $("dropOverlay"),
        composer: $("composer"), input: $("msg"), sendBtn: $("sendBtn"), stopBtn: $("stopBtn"),
        attachBtn: $("attachBtn"), fileInput: $("fileInput"), attachTray: $("attachTray"), micBtn: $("micBtn"),
        editBanner: $("editBanner"), editBannerText: $("editBannerText"), editCancelBtn: $("editCancelBtn"),
        composerTools: $("composerTools"), searchToggle: $("searchToggle"), imageToggle: $("imageToggle"),
        counter: $("counter"), composerHint: $("composerHint"), costHint: $("costHint"),
        composerMeta: document.querySelector(".composer-meta"),
        selectionBar: $("selectionBar"), selectionCount: $("selectionCount"), selectAllBtn: $("selectAllBtn"),
        selCopyBtn: $("selCopyBtn"), selPrintBtn: $("selPrintBtn"), selShareBtn: $("selShareBtn"), selCancelBtn: $("selCancelBtn"),
        shareDialog: $("shareDialog"), shareSummary: $("shareSummary"), shareNativeBtn: $("shareNativeBtn"),
        shareCopyBtn: $("shareCopyBtn"), shareDownloadBtn: $("shareDownloadBtn"), shareMailBtn: $("shareMailBtn"),
        shareCloseBtn: $("shareCloseBtn"), shareOptions: $("shareOptions"), shareLinkBtn: $("shareLinkBtn"),
        shareLinkHint: $("shareLinkHint"), shareLinkResult: $("shareLinkResult"), shareLinkUrl: $("shareLinkUrl"),
        shareLinkCopyBtn: $("shareLinkCopyBtn"), shareLinkNote: $("shareLinkNote"), shareLinkOpen: $("shareLinkOpen"),
        shareLinkSendBtn: $("shareLinkSendBtn"),
        creditsDialog: $("creditsDialog"), creditsBalance: $("creditsBalance"), packList: $("packList"),
        packHowto: $("packHowto"), paymentInfo: $("paymentInfo"), codeForm: $("codeForm"), codeInput: $("codeInput"),
        codeBtn: $("codeBtn"), codeMessage: $("codeMessage"), creditsCloseBtn: $("creditsCloseBtn"),
        creditsRules: $("creditsRules"), creditsHistoryBtn: $("creditsHistoryBtn"),
        historyDialog: $("historyDialog"), historySummary: $("historySummary"), historyDays: $("historyDays"),
        historyLog: $("historyLog"), historyCreditsBtn: $("historyCreditsBtn"), historyCloseBtn: $("historyCloseBtn"),
        accountDialog: $("accountDialog"), lengthOptions: $("lengthOptions"), toneOptions: $("toneOptions"),
        passwordForm: $("passwordForm"), accountUsername: $("accountUsername"), currentPassword: $("currentPassword"),
        newPassword: $("newPassword"), newPasswordHint: $("newPasswordHint"), confirmPassword: $("confirmPassword"),
        showPasswords: $("showPasswords"), passwordMessage: $("passwordMessage"), passwordBtn: $("passwordBtn"),
        accountCloseBtn: $("accountCloseBtn"),
        linksDialog: $("linksDialog"), linksList: $("linksList"), linksCloseBtn: $("linksCloseBtn"),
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
        credits: { message: 1, image: 1, chars_per_credit: 20000 },
        attach: { enabled: false, max_per_message: 4, max_image_mb: 10, max_document_mb: 5, accept: "", formats: "" },
        packs: [],
        payment: "",
        share: { ttl_days: 30, max_links: 50 },
        search: { enabled: false, offer: false, credits: 1 },
        images: { enabled: false, credits: 5, ttl_days: 30 },
        passwordMin: 10,
        prefs: { length: "normal", tone: "tu" },
        searchOn: false,     // bouton « Internet » activé
        mode: "chat",        // "chat" ou "image" (bouton « Image »)
        edit: null,          // question en cours de modification : { row, id }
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

    function iconButton(iconName, label, className) {
        const b = el("button", className);
        b.type = "button";
        b.setAttribute("aria-label", label);
        b.title = label;
        b.appendChild(icon(iconName));
        return b;
    }

    const plural = (n, word) => `${n.toLocaleString("fr-FR")} ${word}${n > 1 ? "s" : ""}`;
    const euros = (cents) => (cents % 100
        ? `${(cents / 100).toFixed(2).replace(".", ",")} €`
        : `${(cents / 100).toLocaleString("fr-FR")} €`);
    const shortDate = new Intl.DateTimeFormat("fr-FR", { day: "numeric", month: "short", year: "numeric" });

    // Fenêtres (<dialog>) : ouverture, fermeture, clic à côté pour fermer
    function showDialog(dialog) {
        if (dialog.open) return;
        if (typeof dialog.showModal === "function") dialog.showModal();
        else dialog.setAttribute("open", "");
    }

    function hideDialog(dialog) {
        if (!dialog.open) return;
        if (typeof dialog.close === "function") dialog.close();
        else dialog.removeAttribute("open");
    }
    const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

    function toast(text, kind = "info", ms = 3500) {
        const t = el("div", "toast" + (kind === "error" ? " is-error" : kind === "ok" ? " is-ok" : ""), text);
        els.toasts.appendChild(t);
        while (els.toasts.children.length > 2) els.toasts.firstElementChild.remove();   // pas de pile qui cache la page
        setTimeout(() => t.remove(), ms);
    }

    function announce(text) {
        els.srStatus.textContent = "";
        setTimeout(() => { els.srStatus.textContent = text; }, 50);
    }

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

    function formatSize(bytes) {
        return bytes >= 1024 * 1024
            ? `${(bytes / (1024 * 1024)).toFixed(1).replace(".", ",")} Mo`
            : `${Math.max(1, Math.round(bytes / 1024))} Ko`;
    }

    // =================================================================== rendu Markdown sécurisé (markdown.js)

    const { render: renderMarkdown, enhance } = window.ChatMarkdown;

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
        quota_exhausted: "Plus de crédits",
        not_enough_credits: "Pas assez de crédits",
        user_rate_limited: "Doucement !",
        too_many_requests: "Doucement !",
        daily_limit: "Limite du jour atteinte",
        queue_full: "Beaucoup de monde en ce moment",
        queue_timeout: "Attente trop longue",
        busy_reply: "Une réponse est déjà en cours",
        message_too_long: "Message trop long",
        message_empty: "Message vide",
        attachment_expired: "Pièce jointe expirée",
        too_many_attachments: "Trop de pièces jointes",
        attachments_disabled: "Fichiers désactivés",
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
        edit_unavailable: "Modification impossible",
        share_unavailable: "Lien impossible",
        share_limit: "Trop de liens",
        search_disabled: "Recherche désactivée",
        images_disabled: "Images désactivées",
        image_refused: "Image refusée",
        image_no_attachments: "Pas de pièce jointe pour une image",
    };
    const INFO_CODES = new Set(["user_rate_limited", "too_many_requests", "daily_limit", "queue_full", "queue_timeout",
        "busy_reply", "quota_exhausted", "not_enough_credits", "message_too_long", "conversation_too_long",
        "server_starting", "db_unavailable", "attachment_expired", "too_many_attachments", "image_refused",
        "image_no_attachments"]);
    const RETRYABLE_CODES = new Set(["network", "offline", "server_starting", "server_error", "db_unavailable",
        "user_rate_limited", "too_many_requests", "queue_full", "queue_timeout", "busy_reply", "ai_busy",
        "ai_timeout", "ai_unreachable", "ai_down", "ai_error", "interrupted"]);

    function networkError() {
        return navigator.onLine === false
            ? new AppError("offline", "Tu sembles hors ligne. Vérifie ta connexion internet, puis réessaie.")
            : new AppError("network", "Impossible de joindre le serveur. Il est peut-être en train de redémarrer : réessaie dans quelques secondes.", { retryAfter: 5 });
    }

    function errorFromResponse(res, data, path) {
        const retryAfter = (data && data.retry_after) || Number(res.headers.get("Retry-After")) || null;
        if (data && typeof data.error === "string") {
            return new AppError(data.code || "server_error", data.error, { retryAfter });
        }
        // Réponse qui ne vient pas de l'application (page d'erreur de l'hébergeur, proxy...)
        if ([502, 503, 504].includes(res.status)) {
            return new AppError("server_starting", "Le serveur est en train de démarrer ou de redémarrer. Réessaie dans quelques secondes.", { retryAfter: retryAfter || 5 });
        }
        if (res.status === 413) {
            return path.startsWith("/attachments")
                ? new AppError("file_too_large", "Ce fichier est trop lourd pour être envoyé.")
                : new AppError("message_too_long", "Ton message est trop volumineux. Raccourcis-le puis réessaie.");
        }
        if (res.status === 429) {
            return new AppError("too_many_requests", "Trop de requêtes d'un coup. Patiente un peu puis réessaie.", { retryAfter: retryAfter || 30 });
        }
        return new AppError("server_error", "Le serveur a rencontré un problème inattendu. Réessaie dans un instant.");
    }

    // =================================================================== accès au serveur

    async function api(path, { method = "GET", body, form, signal, csrfRetry = true } = {}) {
        const headers = { "Accept": "application/json" };
        if (method !== "GET") headers["X-CSRF-Token"] = state.csrf;
        if (body !== undefined) headers["Content-Type"] = "application/json";
        let res;
        try {
            res = await fetch(path, {
                method, headers, signal, credentials: "same-origin", cache: "no-store",
                body: form !== undefined ? form : body === undefined ? undefined : JSON.stringify(body),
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
                return api(path, { method, body, form, signal, csrfRetry: false });
            }
            throw errorFromResponse(res, data, path);
        }
        return { res, data };
    }

    // =================================================================== session

    function applySettings(data) {
        if (typeof data.max_input_chars === "number") {
            state.maxChars = data.max_input_chars;
            els.input.maxLength = state.maxChars;
        }
        state.demo = Boolean(data.demo);
        state.model = data.model || "";
        if (data.credits) state.credits = data.credits;
        if (data.attachments) state.attach = data.attachments;
        if (Array.isArray(data.packs)) state.packs = data.packs;
        if (typeof data.payment === "string") state.payment = data.payment;
        if (data.share) state.share = data.share;
        if (typeof data.front_url === "string") state.frontUrl = data.front_url;
        if (data.search) state.search = data.search;
        if (data.images) state.images = data.images;
        if (typeof data.password_min === "number") state.passwordMin = data.password_min;
        if (data.prefs) state.prefs = data.prefs;
        els.searchToggle.hidden = !state.search.enabled;
        els.searchToggle.title = `Chercher sur internet pour une réponse à jour (+${plural(state.search.credits, "crédit")})`;
        els.imageToggle.hidden = !state.images.enabled;
        els.imageToggle.title = `Créer une image à partir de ta description (${plural(state.images.credits, "crédit")})`;
        els.composerTools.hidden = !state.search.enabled && !state.images.enabled;
        const tools = [];
        if (state.search.enabled) tools.push(`🌐 « Internet » pour une réponse à jour (+${plural(state.search.credits, "crédit")})`);
        if (state.images.enabled) tools.push(`🎨 « Image » pour que l'IA dessine ce que tu décris (${plural(state.images.credits, "crédit")})`);
        els.toolsHelp.textContent = tools.length ? `Sous la zone de saisie : ${tools.join(" · ")}.` : "";
        els.toolsHelp.hidden = !tools.length;
        const rules = ["1 question = 1 crédit. Une photo ou un document en ajoutent un peu (le coût s'affiche avant l'envoi)."];
        if (state.search.enabled) rules.push(`La recherche sur internet ajoute ${plural(state.search.credits, "crédit")}.`);
        if (state.images.enabled) rules.push(`Une image créée par l'IA coûte ${plural(state.images.credits, "crédit")}.`);
        els.creditsRules.textContent = rules.join(" ");
        els.newPasswordHint.textContent = `${state.passwordMin} caractères minimum. Astuce : une petite phrase facile à retenir.`;
        if (!state.search.enabled) state.searchOn = false;
        if (!state.images.enabled) state.mode = "chat";
        updateMode();
        els.demoBadge.hidden = !state.demo;
        els.demoHelp.hidden = !state.demo;
        els.attachBtn.hidden = !state.attach.enabled;
        els.attachHelp.hidden = !state.attach.enabled;
        els.fileInput.accept = state.attach.accept || "";
        els.micBtn.hidden = !Recognition;
        updateCounter();
    }

    function showLogin(notice = "", kind = "info") {
        abortCurrent();
        endSelection();
        cancelEdit({ clear: true, focus: false });
        stopSpeech();
        stopDictation();
        for (const d of document.querySelectorAll("dialog[open]")) hideDialog(d);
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
        if (data.prefs) state.prefs = data.prefs;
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
            restoreConversation(conv);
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
        clearTray({ forgetOnServer: false });   // le serveur les a déjà effacées à la déconnexion
        state.username = "";
        showLogin("Tu es bien déconnecté. À bientôt !");
    }

    function setQuota(n) {
        if (typeof n !== "number") return;
        state.remaining = n;
        const long = n === 0 ? "Plus de crédits" : plural(n, "crédit");
        // Version courte sur petit écran (le nombre, avec la pièce) ; la longue reste lue par les lecteurs d'écran
        const short = el("span", "quota-short", String(n));
        short.setAttribute("aria-hidden", "true");
        els.quota.replaceChildren(icon("coin"), el("span", "quota-long", long), short);
        els.quota.classList.toggle("is-low", n > 0 && n <= 3);
        els.quota.classList.toggle("is-empty", n === 0);
        const empty = n === 0;
        els.input.disabled = empty;
        els.micBtn.disabled = empty;
        updatePlaceholder();
        if (els.creditsDialog.open) updateBalance();
        updateCost();
    }

    function updatePlaceholder() {
        els.input.placeholder = state.remaining === 0
            ? "Tu n'as plus de crédits : touche le compteur en haut pour recharger."
            : state.mode === "image" ? "Décris l'image à créer… (ex. : un phare au coucher du soleil, style aquarelle)"
                : state.searchOn ? "Pose ta question : l'IA cherchera sur internet…" : "Pose ta question…";
    }

    // Boutons « Internet » et « Image » sous la zone de saisie (un seul à la fois)
    function updateMode() {
        const image = state.mode === "image";
        els.searchToggle.setAttribute("aria-pressed", String(state.searchOn));
        els.imageToggle.setAttribute("aria-pressed", String(image));
        els.composer.classList.toggle("is-image-mode", image);
        els.attachBtn.disabled = image;
        els.attachBtn.title = image ? "Pas de pièce jointe pour créer une image"
            : "Joindre des photos ou des fichiers (PDF, texte…)";
        updatePlaceholder();
        updateCost();
    }

    function setSearch(on) {
        state.searchOn = Boolean(on) && state.search.enabled;
        if (state.searchOn && state.mode === "image") state.mode = "chat";
        updateMode();
    }

    function setImageMode(on) {
        if (on && tray.length) {
            toast("Retire d'abord tes pièces jointes : elles ne servent pas à créer une image.", "error", 5000);
            return false;
        }
        state.mode = on && state.images.enabled ? "image" : "chat";
        if (state.mode === "image") state.searchOn = false;
        updateMode();
        return true;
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
        if (open) els.menuCopyBtn.focus();
    });
    document.addEventListener("click", (e) => {
        if (!els.userMenu.hidden && !els.userMenu.contains(e.target)) closeMenu();
    });

    // =================================================================== conversation

    // Ligne affichée -> ce qu'elle contient (pour copier, imprimer, partager)
    const rowInfo = new WeakMap();

    function hasMessages() {
        return els.messages.children.length > 0;
    }

    function updateWelcome() {
        els.welcome.hidden = hasMessages();
        els.welcomeTitle.textContent = `Bonjour ${state.username} 👋`;
    }

    function clearMessages() {
        endSelection();
        cancelEdit({ clear: true, focus: false });
        stopSpeech();
        els.messages.replaceChildren();
        updateWelcome();
    }

    // Messages affichés (sans les séparateurs de résumé)
    const messageRows = () => [...els.messages.children].filter((row) => rowInfo.has(row));

    function rowById(id) {
        return messageRows().find((row) => rowInfo.get(row).id === id) || null;
    }

    function setRowId(row, id) {
        const info = rowInfo.get(row);
        if (!info || !id) return;
        info.id = id;
        if (info.bot) info.bot.id = id;
        const edit = row.querySelector(".edit-action");
        if (edit) edit.hidden = false;
    }

    function nextMessage(row) {
        let next = row.nextElementSibling;
        while (next && !rowInfo.has(next)) next = next.nextElementSibling;
        return next;
    }

    // Séparateur : « l'IA a résumé ce qui précède » (un seul, à l'endroit le plus récent)
    function addSummaryDivider(afterId, text) {
        els.messages.querySelectorAll(".summary-divider").forEach((d) => d.remove());
        const box = el("details", "summary-divider");
        box.appendChild(el("summary", "", "📝 L'IA a résumé ce qui précède pour garder le fil de la conversation"));
        if (text) box.appendChild(el("p", "", text));
        const row = afterId ? rowById(afterId) : null;
        if (row) row.after(box);
        else els.messages.prepend(box);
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

    function attachmentList(attachments) {
        const list = el("div", "msg-attachments");
        for (const a of attachments) {
            if (a.kind === "image" && a.preview) {
                const link = el("a", "msg-thumb");
                link.href = a.preview;
                link.target = "_blank";
                link.title = `${a.name} (ouvrir en grand)`;
                const img = document.createElement("img");
                img.src = a.preview;
                img.alt = a.name;
                link.appendChild(img);
                list.appendChild(link);
            } else {
                const chip = el("span", "msg-file");
                chip.append(icon(a.kind === "image" ? "image" : "file"), el("span", "", a.name));
                list.appendChild(chip);
            }
        }
        return list;
    }

    function addUserMessage(text, attachments = [], id = null, kind = null) {
        const row = el("div", "msg user");
        const wrap = el("div", "user-wrap");
        if (kind === "image") wrap.appendChild(el("span", "msg-tag", "🎨 Demande d'image"));
        if (attachments.length) wrap.appendChild(attachmentList(attachments));
        if (text) wrap.appendChild(el("div", "bubble", text));
        const actions = el("div", "user-actions");
        const copy = iconButton("copy", "Copier ce message", "mini-action");
        copy.addEventListener("click", async () => {
            const ok = await copyText(text || attachments.map((a) => a.name).join(", "));
            toast(ok ? "Message copié !" : "Impossible de copier automatiquement. Sélectionne le texte à la main.", ok ? "ok" : "error");
        });
        const edit = iconButton("edit", "Modifier cette question", "mini-action edit-action");
        edit.hidden = true;     // possible une fois la question enregistrée par le serveur
        edit.addEventListener("click", () => startEdit(row));
        actions.append(edit, copy);
        wrap.appendChild(actions);
        row.appendChild(wrap);
        rowInfo.set(row, { role: "user", text, kind, attachments: attachments.map((a) => ({ name: a.name, kind: a.kind })), id: null });
        if (id) setRowId(row, id);
        els.messages.appendChild(row);
        updateWelcome();
        scrollToBottom(true);
        return row;
    }

    class BotMessage {
        constructor() {
            this.text = "";
            this.notices = [];
            this.failed = false;
            this.id = null;
            this.root = el("div", "msg bot");
            rowInfo.set(this.root, { role: "assistant", bot: this });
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

        // Sources d'une réponse tirée d'internet (liens externes, ouverts dans un nouvel onglet)
        setSources(sources) {
            this.sources = (sources || []).filter((s) => s && typeof s.url === "string" && /^https?:\/\//i.test(s.url));
            if (!this.sources.length) return;
            const box = el("div", "sources");
            box.appendChild(el("span", "sources-title", "Sources"));
            const list = el("ol");
            for (const src of this.sources) {
                const li = el("li");
                const a = el("a", "", src.title || hostOf(src.url));
                a.href = src.url;
                a.target = "_blank";
                a.rel = "noopener noreferrer nofollow";
                li.append(a, el("span", "source-host", hostOf(src.url)));
                list.appendChild(li);
            }
            box.appendChild(list);
            this.body.insertBefore(box, this.status);
        }

        // Image créée par l'IA (visible seulement par son auteur)
        setImage(url, prompt) {
            this.image = { url, prompt };
            const figure = el("figure", "gen-image");
            const link = el("a");
            link.href = url;
            link.target = "_blank";
            link.rel = "noopener";
            link.title = "Ouvrir l'image en grand";
            const img = document.createElement("img");
            img.src = url;
            img.alt = prompt ? `Image créée par l'IA : ${prompt}` : "Image créée par l'IA";
            img.width = 1024;
            img.height = 1024;
            img.decoding = "async";
            img.addEventListener("error", () => {
                this.image.missing = true;
                figure.replaceChildren(el("p", "notice-line",
                    `Cette image n'est plus disponible : les images créées sont gardées ${plural(state.images.ttl_days, "jour")}.`));
                if (this.imageActions) this.imageActions.hidden = true;
            });
            img.addEventListener("load", () => scrollToBottom());
            link.appendChild(img);
            figure.appendChild(link);
            this.body.insertBefore(figure, this.status);
        }

        // L'IA demande la permission de chercher sur internet : l'utilisateur choisit
        offer(data, onAccept, onDecline) {
            this.offered = true;
            this.clearStatus();
            if (this.text) this.render();
            const card = el("div", "offer-card");
            card.setAttribute("role", "group");
            card.setAttribute("aria-label", "Proposition de recherche sur internet");
            card.append(icon("globe"), el("strong", "", "Je peux chercher sur internet pour te répondre"));
            card.appendChild(el("p", "", data.reason || "Ta question demande des informations récentes."));
            if (data.query) card.appendChild(el("p", "offer-query", `Recherche prévue : « ${data.query} »`));
            card.appendChild(el("p", "offer-note", "Ta question n'a pas été décomptée. Tu choisis :"));
            const actions = el("div", "offer-actions");
            const yes = button(`Oui, chercher (+${plural(data.credits, "crédit")})`, "globe", "btn primary small");
            const no = button("Non, réponds sans internet", null, "btn secondary small");
            yes.addEventListener("click", onAccept);
            no.addEventListener("click", onDecline);
            actions.append(yes, no);
            card.appendChild(actions);
            this.body.insertBefore(card, this.status);
            scrollToBottom();
            announce("L'IA propose une recherche sur internet. Choisis oui ou non.");
        }

        // Cette réponse et la question juste avant (préselectionnées pour imprimer / partager)
        exchangeRows() {
            const prev = this.root.previousElementSibling;
            return prev && prev.classList.contains("user") ? [prev, this.root] : [this.root];
        }

        finish() {
            this.clearStatus();
            this.render();
            const actions = el("div", "actions");
            if (this.image) {
                const download = linkAction("Télécharger", "download", `${this.image.url}?download=1`);
                download.setAttribute("download", "");
                download.title = "Enregistrer l'image sur ton appareil";
                const open = linkAction("Ouvrir en grand", "external", this.image.url);
                open.target = "_blank";
                open.rel = "noopener";
                actions.append(download, open);
                actions.hidden = Boolean(this.image.missing);
                this.imageActions = actions;
                this.body.appendChild(actions);
                return;
            }
            const copy = button("Copier", "copy");
            copy.title = "Copier cette réponse";
            copy.addEventListener("click", async () => {
                const ok = await copyText(this.text + sourcesText(this.sources));
                toast(ok ? "Réponse copiée !" : "Impossible de copier automatiquement. Sélectionne le texte à la main.", ok ? "ok" : "error");
            });
            const print = button("Imprimer", "print");
            print.title = "Imprimer ou enregistrer en PDF (tu peux ajouter d'autres messages)";
            print.addEventListener("click", () => startSelection("print", this.exchangeRows()));
            const share = button("Partager", "share");
            share.title = "Partager ou créer un lien (tu peux ajouter d'autres messages)";
            share.addEventListener("click", () => startSelection("share", this.exchangeRows()));
            actions.append(copy, print, share);
            if (synth) {
                this.listenBtn = button("Écouter", "speaker");
                this.listenBtn.title = "Lire cette réponse à voix haute";
                this.listenBtn.setAttribute("aria-pressed", "false");
                this.listenBtn.addEventListener("click", () => toggleSpeech(this));
                actions.appendChild(this.listenBtn);
            }
            this.body.appendChild(actions);
        }

        setSpeaking(on) {
            if (!this.listenBtn) return;
            this.listenBtn.replaceChildren(icon(on ? "stop" : "speaker"), document.createTextNode(on ? "Arrêter" : "Écouter"));
            this.listenBtn.setAttribute("aria-pressed", String(on));
            this.listenBtn.classList.toggle("is-active", on);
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

    function hostOf(url) {
        try { return new URL(url).hostname.replace(/^www\./, ""); } catch (_) { return url; }
    }

    function sourcesText(sources) {
        if (!sources || !sources.length) return "";
        return "\n\nSources :\n" + sources.map((s) => `- ${s.title || hostOf(s.url)} : ${s.url}`).join("\n");
    }

    function linkAction(label, iconName, href) {
        const a = el("a", "action");
        a.href = href;
        a.appendChild(icon(iconName));
        a.appendChild(document.createTextNode(label));
        return a;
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
        if (err.code === "quota_exhausted" || err.code === "not_enough_credits") {
            const b = button("Recharger mes crédits", "coin", "btn primary small");
            b.addEventListener("click", openCredits);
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

    function restoreConversation(conv) {
        let prompt = "";
        for (const m of conv.messages || []) {
            if (m.role === "user") {
                addUserMessage(m.content, m.attachments || [], m.id, m.kind || null);
                prompt = m.content;
            } else if (m.role === "assistant") {
                const bot = new BotMessage();
                bot.text = m.content;
                if (m.image) bot.setImage(`/images/${encodeURIComponent(m.image)}`, prompt);
                if (m.sources) bot.setSources(m.sources);
                bot.finish();
                setRowId(bot.root, m.id);
            }
        }
        if (conv.summary) addSummaryDivider(conv.summary.upto, conv.summary.text);
    }

    // =================================================================== modifier une question

    function rowsFrom(row) {
        const rows = [];
        for (let n = row; n; n = n.nextElementSibling) rows.push(n);
        return rows;
    }

    function startEdit(row) {
        if (state.busy) {
            toast("Attends la fin de la réponse en cours.");
            return;
        }
        const info = rowInfo.get(row);
        if (!info || !info.id) return;
        if (selection.active) endSelection();
        cancelEdit({ clear: false, focus: false });
        state.edit = { row, id: info.id, prevMode: state.mode };
        row.classList.add("is-editing");
        // Une demande d'image se modifie en demande d'image (le serveur le garantit aussi)
        if (info.kind === "image") setImageMode(true);
        else if (state.mode === "image") setImageMode(false);
        const after = rowsFrom(row).filter((r) => r !== row && rowInfo.has(r)).length;
        els.editBannerText.textContent = `Tu modifies ta question : ${after > 1
            ? `sa réponse et les ${after - 1} message${after > 2 ? "s" : ""} suivant${after > 2 ? "s" : ""} seront remplacés`
            : "sa réponse sera remplacée"}.${info.attachments.length ? " Les pièces jointes d'origine ne sont pas renvoyées." : ""}`;
        els.editBanner.hidden = false;
        els.input.value = info.text;
        autoResize();
        updateCounter();
        els.input.focus();
        els.input.setSelectionRange(els.input.value.length, els.input.value.length);
        row.scrollIntoView({ block: "nearest" });
    }

    function cancelEdit({ clear = true, focus = true } = {}) {
        if (!state.edit) return;
        state.edit.row.classList.remove("is-editing");
        const { prevMode } = state.edit;
        state.edit = null;
        if (prevMode !== state.mode) setImageMode(prevMode === "image");   // retour au mode d'avant la modification
        els.editBanner.hidden = true;
        if (clear) {
            els.input.value = "";
            autoResize();
            updateCounter();
        }
        if (focus) els.input.focus();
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

    // =================================================================== pièces jointes

    const tray = [];   // { file, name, kind, status: uploading|ready|error, id, credits, preview, error, controller, chip }

    function addFiles(fileList) {
        if (!state.attach.enabled) return;
        if (state.mode === "image") {
            toast("Pas de pièce jointe pour créer une image. Désactive « Image » pour joindre des fichiers.", "error", 5000);
            return;
        }
        if (state.remaining === 0) {
            toast("Tu n'as plus de crédits : impossible d'ajouter des pièces jointes.", "error", 5000);
            return;
        }
        for (const file of fileList) {
            if (tray.length >= state.attach.max_per_message) {
                toast(`${state.attach.max_per_message} pièces jointes maximum par message.`, "error", 5000);
                break;
            }
            const kind = (file.type || "").startsWith("image/") ? "image" : "document";
            const maxMb = kind === "image" ? state.attach.max_image_mb : state.attach.max_document_mb;
            if (file.size > maxMb * 1024 * 1024) {
                toast(`« ${file.name} » est trop lourd (${formatSize(file.size)}). Maximum : ${maxMb} Mo.`, "error", 6000);
                continue;
            }
            if (file.size === 0) {
                toast(`« ${file.name} » est vide.`, "error");
                continue;
            }
            const item = { file, name: file.name, kind, status: "uploading", credits: null, controller: new AbortController() };
            if (kind === "image") item.preview = URL.createObjectURL(file);
            tray.push(item);
            renderChip(item);
            upload(item);
        }
        updateCost();
    }

    async function upload(item) {
        const form = new FormData();
        form.append("file", item.file, item.name);
        try {
            const { data } = await api("/attachments", { method: "POST", form, signal: item.controller.signal });
            Object.assign(item, data.attachment, { status: "ready" });
        } catch (err) {
            if (err.name === "AbortError") return;
            item.status = "error";
            item.error = err.message;
            if (err.code === "session_expired") showLogin(err.message);
        }
        if (tray.includes(item)) {
            renderChip(item);
            updateCost();
        }
    }

    function renderChip(item) {
        const li = item.chip || el("li");
        li.className = `attach-chip is-${item.status}`;
        li.replaceChildren();
        if (item.preview) {
            const img = document.createElement("img");
            img.src = item.preview;
            img.alt = "";
            li.appendChild(img);
        } else {
            li.appendChild(icon(item.kind === "image" ? "image" : "file"));
        }
        const info = el("span", "attach-info");
        info.appendChild(el("span", "attach-name", item.name));
        let meta;
        if (item.status === "uploading") {
            meta = "Envoi et vérification…";
        } else if (item.status === "error") {
            meta = item.error;
        } else {
            meta = plural(item.credits, "crédit");
            if (item.pages) meta += ` · ${plural(item.pages, "page")}`;
            if (item.truncated) meta += " · document long : seul le début sera lu";
        }
        info.appendChild(el("span", "attach-meta", meta));
        li.appendChild(info);
        const remove = iconButton("x", `Retirer ${item.name}`, "attach-remove");
        remove.addEventListener("click", () => removeFromTray(item));
        li.appendChild(remove);
        item.chip = li;
        if (!li.isConnected) els.attachTray.appendChild(li);
        els.attachTray.hidden = tray.length === 0;
    }

    function removeFromTray(item, { keepPreview = false, forgetOnServer = true } = {}) {
        const index = tray.indexOf(item);
        if (index === -1) return;
        tray.splice(index, 1);
        item.controller.abort();
        if (item.status === "ready" && forgetOnServer) {
            api(`/attachments/${encodeURIComponent(item.id)}`, { method: "DELETE" }).catch(() => {});
        }
        if (item.preview && !keepPreview) URL.revokeObjectURL(item.preview);
        if (item.chip) item.chip.remove();
        els.attachTray.hidden = tray.length === 0;
        updateCost();
    }

    function clearTray({ forgetOnServer = true } = {}) {
        for (const item of [...tray]) removeFromTray(item, { forgetOnServer });
    }

    function messageCost() {
        if (state.mode === "image") return { cost: state.images.credits, pending: false };
        let cost = state.credits.message + (state.searchOn ? state.search.credits : 0);
        let pending = false;
        for (const item of tray) {
            if (item.status === "ready") cost += item.credits;
            else if (item.status === "uploading") {
                pending = true;
                cost += item.kind === "image" ? state.credits.image : 1;
            }
        }
        return { cost, pending };
    }

    function updateCost() {
        const active = tray.filter((i) => i.status !== "error");
        if (!active.length && !state.searchOn && state.mode !== "image") {
            els.costHint.hidden = true;
            els.composerHint.hidden = false;
        } else {
            const { cost, pending } = messageCost();
            const tooExpensive = state.remaining !== null && cost > state.remaining;
            const what = state.mode === "image" ? "🎨 Création d'image" : state.searchOn ? "🌐 Avec recherche internet" : "Coût de ce message";
            const fix = state.mode === "image" ? "Recharge tes crédits." : active.length ? "Retire une pièce jointe."
                : "Désactive « Internet » ou recharge tes crédits.";
            els.costHint.textContent = tooExpensive
                ? `${what} : ${plural(cost, "crédit")}, il t'en reste ${state.remaining}. ${fix}`
                : `${what} : ${plural(cost, "crédit")}${pending ? " (estimation)" : ""}`;
            els.costHint.classList.toggle("is-over", tooExpensive);
            els.costHint.hidden = false;
            els.composerHint.hidden = true;
        }
        updateCounter();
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
        const ready = tray.filter((i) => i.status === "ready").length;
        const uploading = tray.some((i) => i.status === "uploading");
        const { cost } = messageCost();
        els.sendBtn.disabled = state.busy || (len === 0 && ready === 0) || len > max || uploading
            || state.remaining === 0 || (state.remaining !== null && cost > state.remaining);
    }

    function autoResize() {
        els.input.style.height = "auto";
        els.input.style.height = Math.min(els.input.scrollHeight, 200) + "px";
    }

    async function send(text, retry = null) {
        if (state.busy) return;
        stopDictation();
        text = text.trim();
        let files, userRow;
        let editing = null;      // { row, id, replaced: [lignes remplacées] }
        let mode = state.mode;
        let search = state.searchOn ? "on" : "auto";
        if (retry) {
            ({ files, row: userRow } = retry);
            mode = retry.mode || mode;
            search = retry.search || search;
        } else {
            if (tray.some((i) => i.status === "uploading")) {
                toast("Patiente une seconde : une pièce jointe est encore en cours d'envoi.");
                return;
            }
            files = tray.filter((i) => i.status === "ready")
                .map(({ id, name, kind, preview, credits }) => ({ id, name, kind, preview, credits }));
            if (!text && !files.length) return;
            if (mode === "image" && !text) {
                toast("Décris l'image que tu veux créer.", "error");
                return;
            }
            if (text.length > state.maxChars) {
                toast(`Ton message fait ${text.length} caractères : la limite est de ${state.maxChars}.`, "error", 5000);
                return;
            }
            const cost = mode === "image" ? state.images.credits
                : state.credits.message + files.reduce((sum, f) => sum + f.credits, 0) + (search === "on" ? state.search.credits : 0);
            if (state.remaining === 0) {
                toast("Tu n'as plus de crédits : touche le compteur en haut pour recharger.", "error", 5000);
                return;
            }
            if (state.remaining !== null && cost > state.remaining) {
                toast(`Ce message coûte ${plural(cost, "crédit")} mais il ne t'en reste que ${state.remaining}. `
                    + (mode === "image" ? "Recharge tes crédits pour créer une image."
                        : files.length ? "Retire une pièce jointe." : "Désactive « Internet » ou recharge tes crédits."), "error", 6000);
                return;
            }
            if (state.edit) {
                if (!text) {
                    toast("Écris ta nouvelle question, ou annule la modification.");
                    return;
                }
                const count = rowsFrom(state.edit.row).filter((r) => rowInfo.has(r)).length - 1;
                if (!window.confirm(`Remplacer cette question ?\n\n${count > 1 ? `Sa réponse et les ${count - 1} message(s) suivant(s) seront remplacés`
                    : "Sa réponse sera remplacée"} par la nouvelle réponse. Cela coûte des crédits comme une nouvelle question.`)) {
                    return;
                }
                editing = { ...state.edit, replaced: rowsFrom(state.edit.row) };
                cancelEdit({ clear: false, focus: false });
                for (const r of editing.replaced) r.classList.add("is-replaced");
            }
            userRow = addUserMessage(text, files, null, mode === "image" ? "image" : null);
            els.input.value = "";
            autoResize();
            // Les pièces jointes partent avec ce message : on vide le plateau (les aperçus restent affichés)
            for (const item of [...tray]) removeFromTray(item, { keepPreview: true, forgetOnServer: item.status !== "ready" });
        }

        const bot = new BotMessage();
        bot.setStatus("Envoi du message...");
        const controller = new AbortController();
        state.controller = controller;
        setBusy(true);

        let phase = "sending";
        let finished = false;
        const again = () => {
            bot.root.remove();
            send(text, { files, row: userRow, mode, search });
        };
        // Réponse à une proposition de recherche : la même question repart, avec ou sans internet
        const answerOffer = (choice) => () => {
            if (state.busy) return;
            bot.root.remove();
            send(text, { files, row: userRow, mode: "chat", search: choice });
        };
        // Modification ratée ou arrêtée : rien n'a changé sur le serveur, on remet tout comme avant
        const rollbackEdit = (message) => {
            bot.root.remove();
            userRow.remove();
            for (const r of editing.replaced) r.classList.remove("is-replaced");
            startEdit(editing.row);
            els.input.value = text;
            autoResize();
            updateCounter();
            toast(`Ta question n'a pas été modifiée. ${message}`, "error", 7000);
            refreshQuota();
        };

        const handle = (data) => {
            switch (data.type) {
            case "start":
                bot.setStatus(mode === "image" ? "Préparation de ton image..."
                    : files.length ? "Lecture des pièces jointes..." : "Connexion à l'IA...");
                break;
            case "queue":
                phase = "queue";
                bot.setStatus(data.position <= 1
                    ? "Tu es le prochain dans la file d'attente..."
                    : `File d'attente : ${data.position} personnes devant toi...`);
                break;
            case "summarizing":
                bot.setStatus("Je résume le début de la conversation pour garder le fil...");
                break;
            case "summary":
                addSummaryDivider(data.upto, data.text);
                bot.setStatus(files.length ? "L'IA regarde tes pièces jointes..." : "L'IA réfléchit...");
                break;
            case "generating":
                phase = "generating";
                bot.setStatus(search === "on" ? "L'IA prépare sa recherche sur internet..."
                    : files.length ? "L'IA regarde tes pièces jointes..." : "L'IA réfléchit...");
                break;
            case "searching":
                bot.setStatus("Recherche sur internet...");
                break;
            case "drawing":
                phase = "drawing";
                bot.setStatus("L'IA dessine ton image... (cela peut prendre jusqu'à une minute)");
                break;
            case "image":
                bot.clearStatus();
                bot.setImage(data.url, text);
                break;
            case "search_offer":
                finished = true;
                bot.offer(data, answerOffer("on"), answerOffer("off"));
                setQuota(data.messages_restants);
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
                if (editing) {
                    if (data.ids) for (const r of editing.replaced) r.remove();
                    else for (const r of editing.replaced) r.classList.remove("is-replaced");
                    editing = null;
                }
                if (data.sources) bot.setSources(data.sources);
                bot.finish();
                if (data.ids) {
                    setRowId(userRow, data.ids.user);
                    setRowId(bot.root, data.ids.assistant);
                }
                setQuota(data.messages_restants);
                announce(bot.image ? "Image créée." : "Réponse terminée.");
                break;
            case "error":
                finished = true;
                if (editing) {
                    rollbackEdit(data.content);
                    break;
                }
                bot.fail(new AppError(data.code || "ai_error", data.content, { retryable: data.retryable }), again);
                if (data.code === "ai_no_credit" || data.code === "ai_config") {
                    toast("Le problème vient de la configuration du chatbot, pas de ton message.", "info", 6000);
                }
                break;
            default:
                break;
            }
        };

        try {
            const body = { message: text, attachments: files.map((f) => f.id), mode };
            if (mode !== "image") body.search = search;
            if (editing) body.edit = editing.id;
            const { res } = await api("/stream", { method: "POST", body, signal: controller.signal });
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
            if (!finished && editing) {
                rollbackEdit("La connexion a été coupée avant la fin de la réponse.");
            } else if (!finished) {
                if (bot.text) {
                    bot.finish();
                    bot.notice("La connexion a été coupée avant la fin de la réponse.");
                } else {
                    bot.fail(new AppError("interrupted", "La connexion avec le serveur a été coupée avant la réponse. Réessaie."), again);
                }
                refreshQuota();
            }
        } catch (err) {
            if (err.name === "AbortError" && editing) {
                rollbackEdit("Tu as arrêté la réponse.");
            } else if (err.name === "AbortError") {
                if (bot.text) {
                    bot.finish();
                    bot.notice("Tu as arrêté la réponse.");
                } else if (phase === "drawing") {
                    bot.root.remove();
                    toast("L'IA avait déjà commencé l'image : ses crédits sont décomptés et elle apparaîtra dans ta "
                        + "conversation dès qu'elle sera prête (recharge la page dans une minute).", "info", 9000);
                } else if (phase === "generating") {
                    bot.root.remove();
                    toast("Réponse arrêtée.");
                } else {
                    bot.root.remove();
                    toast("Envoi annulé : tes crédits n'ont pas été décomptés.");
                }
                refreshQuota();
            } else {
                const appErr = err instanceof AppError ? err : networkError();
                if (editing) {
                    rollbackEdit(appErr.message);
                    if (appErr.code === "edit_unavailable") cancelEdit({ clear: false });
                } else if (bot.text) {
                    bot.finish();
                    bot.notice("La connexion a été coupée avant la fin de la réponse.");
                } else {
                    bot.fail(appErr, again);
                }
                if (appErr.code === "quota_exhausted") setQuota(0);
                if (appErr.code === "not_enough_credits") refreshQuota();
            }
        } finally {
            state.controller = null;
            setBusy(false);
            if (!els.app.hidden) els.input.focus();
        }
    }

    // =================================================================== sélection de messages

    const selection = { active: false, action: null, rows: new Set() };

    function isSelectable(row) {
        const info = rowInfo.get(row);
        return Boolean(info && (info.role === "user" || info.bot.text));   // pas les simples erreurs
    }

    function selectableRows() {
        return messageRows().filter(isSelectable);
    }

    // Sélection proposée par défaut : tout, sauf les questions restées sans réponse (erreur)
    function defaultRows() {
        return selectableRows().filter((row) => {
            const next = nextMessage(row);
            return !(rowInfo.get(row).role === "user" && next && !isSelectable(next));
        });
    }

    function itemOf(row) {
        const info = rowInfo.get(row);
        if (info.role === "user") return { role: "user", text: info.text, attachments: info.attachments, notices: [], id: info.id };
        const bot = info.bot;
        return { role: "assistant", text: bot.text, notices: bot.notices, failed: bot.failed, attachments: [], id: bot.id,
            sources: bot.sources || [] };
    }

    function selectedItems() {
        return selectableRows().filter((row) => selection.rows.has(row)).map(itemOf);
    }

    const ACTION_BUTTONS = () => ({ copy: els.selCopyBtn, print: els.selPrintBtn, share: els.selShareBtn });

    function startSelection(action, preselect = null) {
        closeMenu();
        if (state.busy) {
            toast("Attends la fin de la réponse en cours.");
            return;
        }
        const rows = selectableRows();
        if (!rows.length) {
            toast("Rien à sélectionner pour l'instant : pose d'abord une question.");
            return;
        }
        if (selection.active) endSelection();
        cancelEdit({ clear: true, focus: false });
        selection.active = true;
        selection.action = action;
        selection.rows = new Set(preselect || defaultRows());
        document.body.classList.add("is-selecting");
        for (const row of messageRows()) {
            if (!isSelectable(row)) {
                row.classList.add("is-unselectable");
                continue;
            }
            const box = document.createElement("input");
            box.type = "checkbox";
            box.className = "msg-check";
            box.setAttribute("aria-label", rowInfo.get(row).role === "user" ? "Sélectionner ce message" : "Sélectionner cette réponse");
            box.addEventListener("change", () => toggleRow(row, box.checked));
            row.prepend(box);
        }
        for (const [name, btn] of Object.entries(ACTION_BUTTONS())) {
            btn.classList.toggle("primary", name === action);
            btn.classList.toggle("secondary", name !== action);
        }
        els.composer.hidden = true;
        els.composerMeta.hidden = true;
        els.editBanner.hidden = true;
        els.selectionBar.hidden = false;
        updateSelection();
        const first = [...selection.rows][0];
        if (first) first.scrollIntoView({ block: "nearest" });
        ACTION_BUTTONS()[action].focus();
    }

    function toggleRow(row, on) {
        if (on) selection.rows.add(row);
        else selection.rows.delete(row);
        updateSelection();
    }

    function updateSelection() {
        const rows = selectableRows();
        let count = 0;
        for (const row of rows) {
            const on = selection.rows.has(row);
            if (on) count += 1;
            row.classList.toggle("is-selected", on);
            const box = row.querySelector(":scope > .msg-check");
            if (box) box.checked = on;
        }
        els.selectionCount.textContent = count
            ? `${plural(count, "message")} sélectionné${count > 1 ? "s" : ""}`
            : "Aucun message sélectionné";
        els.selectAllBtn.textContent = count === rows.length ? "Tout désélectionner" : "Tout sélectionner";
        for (const btn of Object.values(ACTION_BUTTONS())) btn.disabled = count === 0;
    }

    function endSelection() {
        if (!selection.active) return;
        selection.active = false;
        selection.rows.clear();
        document.body.classList.remove("is-selecting");
        els.messages.querySelectorAll(".msg-check").forEach((box) => box.remove());
        els.messages.querySelectorAll(".is-selected, .is-unselectable").forEach((row) => row.classList.remove("is-selected", "is-unselectable"));
        els.selectionBar.hidden = true;
        els.composer.hidden = false;
        els.composerMeta.hidden = false;
    }

    els.selectAllBtn.addEventListener("click", () => {
        const rows = selectableRows();
        selection.rows = selection.rows.size === rows.length ? new Set() : new Set(rows);
        updateSelection();
    });
    els.selCancelBtn.addEventListener("click", () => {
        endSelection();
        els.input.focus();
    });
    els.selCopyBtn.addEventListener("click", async () => {
        const items = selectedItems();
        const ok = await copyText(conversationText(items));
        toast(ok ? `${plural(items.length, "message")} copié${items.length > 1 ? "s" : ""} !` : "Impossible de copier automatiquement.", ok ? "ok" : "error");
        if (ok) endSelection();
    });
    els.selPrintBtn.addEventListener("click", () => {
        const items = selectedItems();
        printItems(items, printSubtitle(items));
        endSelection();
    });
    els.selShareBtn.addEventListener("click", () => openShare(selectedItems()));

    // En mode sélection, un clic n'importe où sur un message le coche ou le décoche
    els.messages.addEventListener("click", (e) => {
        if (!selection.active) return;
        const row = e.target.closest(".msg");
        if (!row || !isSelectable(row) || e.target.closest("a, button, input")) return;
        e.preventDefault();
        toggleRow(row, !selection.rows.has(row));
    });

    // =================================================================== texte (copie, partage)

    const longDate = new Intl.DateTimeFormat("fr-FR", { dateStyle: "long", timeStyle: "short" });

    function conversationText(items, { markdown = false } = {}) {
        const blocks = [];
        for (const it of items) {
            const who = it.role === "user" ? "Toi" : "Chatbot Pro";
            const lines = [markdown ? `**${who} :**` : `${who} :`];
            if (it.attachments.length) lines.push(`(Pièces jointes : ${it.attachments.map((a) => a.name).join(", ")})`);
            if (it.text) lines.push(it.text + sourcesText(it.sources));
            for (const n of it.notices) lines.push(`(${n})`);
            blocks.push(lines.join("\n"));
        }
        return blocks.join(markdown ? "\n\n---\n\n" : "\n\n");
    }

    // =================================================================== partage

    let shareItems = [];

    function openShare(items) {
        shareItems = items;
        const attachments = items.some((it) => it.attachments.length);
        els.shareSummary.textContent = `${plural(items.length, "message")} · le texte seulement`
            + (attachments ? " (les pièces jointes ne sont pas incluses)." : ".");
        els.shareNativeBtn.hidden = typeof navigator.share !== "function";
        const linkable = items.filter((it) => it.id).length;
        els.shareLinkBtn.disabled = linkable === 0;
        els.shareLinkHint.textContent = linkable === 0
            ? "Pas possible pour ces messages : ils n'ont pas été enregistrés (réponse interrompue ou conversation expirée)"
            : `Une adresse courte : toute personne qui l'a pourra lire ces messages, pendant ${state.share.ttl_days} jours ou jusqu'à ce que tu le supprimes`
              + (linkable < items.length ? ` (${linkable} message${linkable > 1 ? "s" : ""} sur ${items.length})` : "");
        els.shareOptions.hidden = false;
        els.shareLinkResult.hidden = true;
        showDialog(els.shareDialog);
        (els.shareNativeBtn.hidden ? els.shareLinkBtn.disabled ? els.shareCopyBtn : els.shareLinkBtn : els.shareNativeBtn).focus();
    }

    function closeShare(done = false) {
        hideDialog(els.shareDialog);
        if (done) endSelection();
    }

    els.shareLinkBtn.addEventListener("click", async () => {
        const ids = shareItems.filter((it) => it.id).map((it) => it.id);
        if (!ids.length) return;
        els.shareLinkBtn.disabled = true;
        try {
            const { data } = await api("/shares", { method: "POST", body: { ids } });
            const url = new URL(data.path, state.frontUrl || location.origin).href;
            els.shareLinkUrl.value = url;
            els.shareLinkOpen.href = url;
            const expires = shortDate.format(new Date(data.expires_at));
            els.shareLinkNote.textContent = `${plural(data.count, "message")} · valable jusqu'au ${expires}`
                + (data.missing ? ` · ${data.missing} message(s) non inclus (pas enregistrés)` : "")
                + " · tu peux le supprimer quand tu veux : menu (ton nom, en haut) → « Mes liens publics ».";
            els.shareLinkSendBtn.hidden = typeof navigator.share !== "function";
            els.shareOptions.hidden = true;
            els.shareLinkResult.hidden = false;
            endSelection();
            els.shareLinkCopyBtn.focus();
            els.shareLinkUrl.select();
            announce("Lien public créé.");
        } catch (err) {
            if (err.code === "session_expired") {
                closeShare();
                return showLogin(err.message);
            }
            toast(err.message, "error", 7000);
        } finally {
            els.shareLinkBtn.disabled = false;
        }
    });
    els.shareLinkCopyBtn.addEventListener("click", async () => {
        const ok = await copyText(els.shareLinkUrl.value);
        toast(ok ? "Lien copié : colle-le où tu veux !" : "Copie impossible : sélectionne le lien à la main.", ok ? "ok" : "error");
    });
    els.shareLinkSendBtn.addEventListener("click", async () => {
        try {
            await navigator.share({ title: shareTitle, url: els.shareLinkUrl.value });
        } catch (err) {
            if (err.name !== "AbortError") toast("Le partage n'a pas fonctionné. Copie le lien à la place.", "error");
        }
    });

    const shareTitle = "Conversation avec Chatbot Pro";

    els.shareNativeBtn.addEventListener("click", async () => {
        try {
            await navigator.share({ title: shareTitle, text: conversationText(shareItems) });
            closeShare(true);
        } catch (err) {
            if (err.name !== "AbortError") toast("Le partage n'a pas fonctionné. Essaie « Copier le texte ».", "error");
        }
    });
    els.shareCopyBtn.addEventListener("click", async () => {
        const ok = await copyText(conversationText(shareItems));
        toast(ok ? "Texte copié : colle-le où tu veux !" : "Impossible de copier automatiquement.", ok ? "ok" : "error");
        if (ok) closeShare(true);
    });
    els.shareDownloadBtn.addEventListener("click", () => {
        const now = new Date();
        const content = `# ${shareTitle}\n\n_${longDate.format(now)}_\n\n${conversationText(shareItems, { markdown: true })}\n`;
        const url = URL.createObjectURL(new Blob([content], { type: "text/markdown;charset=utf-8" }));
        const link = el("a");
        link.href = url;
        link.download = `chatbot-conversation-${now.toISOString().slice(0, 10)}.md`;
        document.body.appendChild(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 10000);
        toast("Fichier téléchargé.", "ok");
        closeShare(true);
    });
    els.shareMailBtn.addEventListener("click", () => {
        let body = conversationText(shareItems);
        if (body.length > 1800) {   // les liens « mailto » trop longs sont coupés par certaines messageries
            body = body.slice(0, 1800) + "\n\n[…] Texte raccourci : utilise « Télécharger » pour tout avoir.";
        }
        window.location.href = `mailto:?subject=${encodeURIComponent(shareTitle)}&body=${encodeURIComponent(body)}`;
        closeShare(true);
    });
    els.shareCloseBtn.addEventListener("click", () => closeShare());

    // =================================================================== crédits : packs et code prépayé

    function updateBalance() {
        els.creditsBalance.textContent = state.remaining === null ? ""
            : state.remaining === 0 ? "Tu n'as plus de crédits."
                : `Il te reste ${plural(state.remaining, "crédit")}.`;
    }

    function renderPacks() {
        els.packList.replaceChildren();
        for (const pack of state.packs) {
            const card = el("button", "pack" + (pack.badge ? " is-featured" : ""));
            card.type = "button";
            card.dataset.pack = pack.id;
            card.setAttribute("aria-pressed", "false");
            if (pack.badge) card.appendChild(el("span", "pack-badge", pack.badge));
            const emoji = el("span", "pack-emoji", pack.emoji || "🪙");
            emoji.setAttribute("aria-hidden", "true");
            card.append(emoji, el("strong", "pack-name", pack.name), el("span", "pack-credits", plural(pack.credits, "crédit")),
                el("span", "pack-price", euros(pack.price_cents)));
            card.appendChild(el("span", "pack-bonus", pack.bonus ? `+${pack.bonus} % offerts` : "Pour essayer"));
            card.addEventListener("click", () => choosePack(pack, card));
            els.packList.appendChild(card);
        }
    }

    function choosePack(pack, card) {
        for (const c of els.packList.children) c.setAttribute("aria-pressed", String(c === card));
        els.packHowto.textContent = `Pack ${pack.name}\u00a0: donne ${euros(pack.price_cents)} à l'administrateur en lui `
            + `indiquant ton identifiant « ${state.username} ». Il te remet un code de ${plural(pack.credits, "crédit")} `
            + "à entrer juste en dessous.";
        els.packHowto.hidden = false;
    }

    function showCodeMessage(text, kind) {
        els.codeMessage.textContent = text;
        els.codeMessage.className = "field-hint " + (kind === "ok" ? "ok" : "warn");
        els.codeMessage.hidden = false;
    }

    function openCredits() {
        closeMenu();
        renderPacks();
        updateBalance();
        els.paymentInfo.textContent = state.payment;
        els.packHowto.hidden = true;
        els.codeMessage.hidden = true;
        showDialog(els.creditsDialog);
        els.codeInput.focus();
    }

    els.codeForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const code = els.codeInput.value.trim();
        if (!code) {
            showCodeMessage("Entre le code que tu as reçu (12 caractères, par exemple K7QF-M2XP-9WHT).", "error");
            els.codeInput.focus();
            return;
        }
        els.codeBtn.disabled = true;
        els.codeBtn.textContent = "Vérification…";
        try {
            const { data } = await api("/codes/redeem", { method: "POST", body: { code } });
            setQuota(data.messages_restants);
            updateBalance();
            els.codeInput.value = "";
            showCodeMessage(`Code accepté : +${plural(data.credits, "crédit")} (pack ${data.pack}). Bonne discussion !`, "ok");
            toast(`+${plural(data.credits, "crédit")} ajoutés !`, "ok");
            announce(`Code accepté. Il te reste ${plural(data.messages_restants, "crédit")}.`);
        } catch (err) {
            if (err.code === "session_expired") {
                hideDialog(els.creditsDialog);
                return showLogin(err.message);
            }
            showCodeMessage(err.message, "error");
            els.codeInput.select();
        } finally {
            els.codeBtn.disabled = false;
            els.codeBtn.textContent = "Valider";
        }
    });
    els.creditsCloseBtn.addEventListener("click", () => hideDialog(els.creditsDialog));
    els.quota.addEventListener("click", openCredits);
    els.menuCreditsBtn.addEventListener("click", openCredits);

    // =================================================================== historique des crédits

    const dayFormat = new Intl.DateTimeFormat("fr-FR", { weekday: "short", day: "numeric", month: "short" });
    const CREDIT_REASONS = { code: "Code prépayé", creation: "Crédits de départ" };

    function localDay(iso) {
        const [y, m, d] = iso.split("-").map(Number);
        return new Date(y, m - 1, d);
    }

    function usageDetail(day) {
        const parts = [plural(day.messages, "demande")];
        if (day.searches) parts.push(`dont ${day.searches} avec internet`);
        if (day.images) parts.push(`${plural(day.images, "image")}`);
        return parts.join(" · ");
    }

    function renderHistory(data) {
        els.historySummary.textContent = `Il te reste ${plural(data.messages_restants, "crédit")}. `
            + (data.total_30d ? `Tu en as utilisé ${data.total_30d.toLocaleString("fr-FR")} ces 30 derniers jours.`
                : "Aucun crédit utilisé ces 30 derniers jours.");
        if (data.days.length) {
            const table = el("table", "history-table");
            const head = el("tr");
            head.append(el("th", "", "Jour"), el("th", "num", "Crédits"), el("th", "", "Détail"));
            const thead = el("thead");
            thead.appendChild(head);
            const tbody = el("tbody");
            for (const day of data.days) {
                const tr = el("tr");
                tr.append(el("td", "", dayFormat.format(localDay(day.day))), el("td", "num", String(day.credits)),
                    el("td", "muted", usageDetail(day)));
                tbody.appendChild(tr);
            }
            table.append(thead, tbody);
            els.historyDays.replaceChildren(table);
        } else {
            els.historyDays.replaceChildren(el("p", "muted small", "Rien pour l'instant."));
        }
        els.historyLog.replaceChildren();
        if (!data.log.length) {
            els.historyLog.appendChild(el("li", "links-empty muted", "Aucun ajout de crédits pour l'instant."));
        }
        for (const entry of data.log) {
            const li = el("li", "history-item");
            let label = CREDIT_REASONS[entry.reason]
                || (entry.reason === "admin" ? (entry.delta > 0 ? "Ajout par l'administrateur" : "Retrait par l'administrateur") : entry.reason);
            const pack = entry.reason === "code" && entry.detail ? /\(([^)]+)\)\s*$/.exec(entry.detail) : null;
            if (pack) label += ` · pack ${pack[1]}`;
            const info = el("div", "link-info");
            info.append(el("strong", "", label), el("small", "muted", shortDate.format(new Date(entry.created_at))));
            const delta = el("span", "history-delta " + (entry.delta > 0 ? "is-plus" : "is-minus"),
                `${entry.delta > 0 ? "+" : "−"}${plural(Math.abs(entry.delta), "crédit")}`);
            li.append(info, delta);
            els.historyLog.appendChild(li);
        }
    }

    async function openHistory() {
        closeMenu();
        hideDialog(els.creditsDialog);
        els.historySummary.textContent = "Chargement…";
        els.historyDays.replaceChildren();
        els.historyLog.replaceChildren();
        showDialog(els.historyDialog);
        try {
            const { data } = await api("/credits/history");
            setQuota(data.messages_restants);
            renderHistory(data);
        } catch (err) {
            if (err.code === "session_expired") {
                hideDialog(els.historyDialog);
                return showLogin(err.message);
            }
            els.historySummary.textContent = err.message;
        }
    }

    els.menuHistoryBtn.addEventListener("click", openHistory);
    els.creditsHistoryBtn.addEventListener("click", openHistory);
    els.historyCloseBtn.addEventListener("click", () => hideDialog(els.historyDialog));
    els.historyCreditsBtn.addEventListener("click", () => {
        hideDialog(els.historyDialog);
        openCredits();
    });

    // =================================================================== mon compte : style et mot de passe

    function renderPrefs() {
        for (const b of els.lengthOptions.querySelectorAll("[data-length]")) {
            b.setAttribute("aria-checked", String(b.dataset.length === state.prefs.length));
        }
        for (const b of els.toneOptions.querySelectorAll("[data-tone]")) {
            b.setAttribute("aria-checked", String(b.dataset.tone === state.prefs.tone));
        }
    }

    async function savePref(key, value) {
        if (state.prefs[key] === value) return;
        const before = { ...state.prefs };
        state.prefs = { ...state.prefs, [key]: value };
        renderPrefs();
        try {
            const { data } = await api("/account/style", { method: "POST", body: { [key]: value } });
            state.prefs = data.prefs;
            renderPrefs();
            toast("Style enregistré : il s'applique dès ta prochaine question.", "ok");
        } catch (err) {
            state.prefs = before;
            renderPrefs();
            if (err.code === "session_expired") {
                hideDialog(els.accountDialog);
                return showLogin(err.message);
            }
            toast(err.message, "error", 6000);
        }
    }

    function showPasswordMessage(text, kind) {
        els.passwordMessage.textContent = text;
        els.passwordMessage.className = "field-hint " + (kind === "ok" ? "ok" : "warn");
        els.passwordMessage.hidden = false;
    }

    function openAccount() {
        closeMenu();
        renderPrefs();
        els.accountUsername.value = state.username;
        els.passwordForm.reset();
        els.accountUsername.value = state.username;
        els.passwordMessage.hidden = true;
        setPasswordsVisible(false);
        showDialog(els.accountDialog);
        const checked = els.lengthOptions.querySelector("[aria-checked='true']");
        if (checked) checked.focus();
    }

    function setPasswordsVisible(on) {
        els.showPasswords.checked = on;
        for (const input of [els.currentPassword, els.newPassword, els.confirmPassword]) input.type = on ? "text" : "password";
    }

    els.lengthOptions.addEventListener("click", (e) => {
        const b = e.target.closest("[data-length]");
        if (b) savePref("length", b.dataset.length);
    });
    els.toneOptions.addEventListener("click", (e) => {
        const b = e.target.closest("[data-tone]");
        if (b) savePref("tone", b.dataset.tone);
    });
    els.showPasswords.addEventListener("change", () => setPasswordsVisible(els.showPasswords.checked));

    els.passwordForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const current = els.currentPassword.value;
        const next = els.newPassword.value;
        if (!current.trim() || !next.trim()) {
            showPasswordMessage("Remplis ton mot de passe actuel et le nouveau.", "error");
            (current.trim() ? els.newPassword : els.currentPassword).focus();
            return;
        }
        if (next.trim().length < state.passwordMin) {
            showPasswordMessage(`Le nouveau mot de passe est trop court : ${state.passwordMin} caractères minimum.`, "error");
            els.newPassword.focus();
            return;
        }
        if (next !== els.confirmPassword.value) {
            showPasswordMessage("Les deux nouveaux mots de passe ne sont pas identiques. Retape-les.", "error");
            els.confirmPassword.focus();
            return;
        }
        els.passwordBtn.disabled = true;
        els.passwordBtn.textContent = "Enregistrement…";
        try {
            await api("/account/password", { method: "POST", body: { current, new: next } });
            els.passwordForm.reset();
            els.accountUsername.value = state.username;
            setPasswordsVisible(false);
            showPasswordMessage("Mot de passe changé ! Tes autres appareils devront se reconnecter.", "ok");
            toast("Mot de passe changé.", "ok");
        } catch (err) {
            if (err.code === "session_expired") {
                hideDialog(els.accountDialog);
                return showLogin(err.message);
            }
            showPasswordMessage(err.message, "error");
            if (err.code === "wrong_password") els.currentPassword.select();
            else if (err.code === "weak_password") els.newPassword.focus();
        } finally {
            els.passwordBtn.disabled = false;
            els.passwordBtn.textContent = "Changer mon mot de passe";
        }
    });
    els.menuAccountBtn.addEventListener("click", openAccount);
    els.accountCloseBtn.addEventListener("click", () => hideDialog(els.accountDialog));

    // =================================================================== mes liens publics

    function renderLinks(shares) {
        els.linksList.replaceChildren();
        if (!shares.length) {
            els.linksList.appendChild(el("li", "links-empty muted",
                "Aucun lien public pour l'instant. Pour en créer un : Partager → « Créer un lien public »."));
            return;
        }
        for (const s of shares) {
            const url = new URL(`/p/${s.id}`, state.frontUrl || location.origin).href;
            const li = el("li", "link-item");
            const info = el("div", "link-info");
            info.append(el("strong", "", s.preview || "(pièces jointes seulement)"),
                el("small", "muted", `${plural(s.count, "message")} · créé le ${shortDate.format(new Date(s.created_at))}`
                    + ` · expire le ${shortDate.format(new Date(s.expires_at))} · ${plural(s.views, "vue")}`));
            const actions = el("div", "link-item-actions");
            const copy = iconButton("copy", "Copier le lien", "icon-btn");
            copy.addEventListener("click", async () => {
                const ok = await copyText(url);
                toast(ok ? "Lien copié !" : "Copie impossible.", ok ? "ok" : "error");
            });
            const open = el("a", "icon-btn");
            open.href = url;
            open.target = "_blank";
            open.rel = "noopener noreferrer";
            open.title = "Ouvrir le lien";
            open.setAttribute("aria-label", "Ouvrir le lien");
            open.appendChild(icon("external"));
            const remove = iconButton("trash", "Supprimer ce lien", "icon-btn danger");
            remove.addEventListener("click", async () => {
                if (!window.confirm("Supprimer ce lien ?\nPlus personne ne pourra l'ouvrir.")) return;
                try {
                    await api(`/shares/${encodeURIComponent(s.id)}`, { method: "DELETE" });
                    li.remove();
                    toast("Lien supprimé.", "ok");
                    if (!els.linksList.children.length) renderLinks([]);
                } catch (err) {
                    toast(err.message, "error", 6000);
                }
            });
            actions.append(copy, open, remove);
            li.append(info, actions);
            els.linksList.appendChild(li);
        }
    }

    async function openLinks() {
        closeMenu();
        els.linksList.replaceChildren(el("li", "links-empty muted", "Chargement…"));
        showDialog(els.linksDialog);
        try {
            const { data } = await api("/shares");
            renderLinks(data.shares);
        } catch (err) {
            if (err.code === "session_expired") {
                hideDialog(els.linksDialog);
                return showLogin(err.message);
            }
            els.linksList.replaceChildren(el("li", "links-empty", err.message));
        }
    }

    els.menuLinksBtn.addEventListener("click", openLinks);
    els.linksCloseBtn.addEventListener("click", () => hideDialog(els.linksDialog));

    // Clic à côté d'une fenêtre : on la ferme
    for (const dialog of [els.shareDialog, els.creditsDialog, els.linksDialog, els.historyDialog, els.accountDialog]) {
        dialog.addEventListener("click", (e) => { if (e.target === dialog) hideDialog(dialog); });
    }

    // =================================================================== voix : dictée et lecture

    const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition || null;
    const synth = "speechSynthesis" in window && typeof window.SpeechSynthesisUtterance === "function" ? window.speechSynthesis : null;
    const dictation = { rec: null };

    const DICTATION_ERRORS = {
        "not-allowed": "Autorise l'accès au micro (icône dans la barre d'adresse) pour dicter ton message.",
        "service-not-allowed": "La dictée vocale n'est pas disponible dans ce navigateur.",
        "audio-capture": "Aucun micro détecté. Branche ou active un micro, puis réessaie.",
        "network": "La dictée vocale a besoin d'internet. Vérifie ta connexion.",
        "no-speech": "Je n'ai rien entendu. Touche le micro et parle tout de suite.",
        "language-not-supported": "La dictée en français n'est pas disponible dans ce navigateur.",
    };

    function setRecording(on) {
        els.micBtn.classList.toggle("is-recording", on);
        els.micBtn.setAttribute("aria-pressed", String(on));
        els.micBtn.setAttribute("aria-label", on ? "Arrêter la dictée" : "Dicter ton message");
        els.micBtn.title = on ? "Arrêter la dictée" : "Dicter ton message (la reconnaissance vocale est faite par ton navigateur)";
    }

    function stopDictation() {
        if (dictation.rec) dictation.rec.stop();
    }

    function toggleDictation() {
        if (!Recognition) return;
        if (dictation.rec) {
            stopDictation();
            return;
        }
        const rec = new Recognition();
        rec.lang = "fr-FR";
        rec.interimResults = true;
        rec.continuous = true;
        const base = els.input.value.trim() ? els.input.value.replace(/\s*$/, " ") : "";
        let finalText = "";
        rec.onresult = (e) => {
            let interim = "";
            for (let i = e.resultIndex; i < e.results.length; i += 1) {
                const result = e.results[i];
                if (result.isFinal) finalText += result[0].transcript;
                else interim += result[0].transcript;
            }
            els.input.value = (base + finalText + interim).replace(/^\s+/, "").slice(0, state.maxChars);
            autoResize();
            updateCounter();
        };
        rec.onerror = (e) => {
            if (e.error !== "aborted") toast(DICTATION_ERRORS[e.error] || "La dictée vocale s'est arrêtée. Réessaie.", "error", 6000);
        };
        rec.onend = () => {
            if (dictation.rec !== rec) return;
            dictation.rec = null;
            setRecording(false);
            els.input.focus();
        };
        try {
            rec.start();
        } catch (_) {
            toast("La dictée vocale n'a pas pu démarrer. Réessaie.", "error");
            return;
        }
        dictation.rec = rec;
        setRecording(true);
        announce("Dictée en cours : parle, puis touche le micro pour arrêter.");
    }

    els.micBtn.addEventListener("click", toggleDictation);

    const speech = { bot: null };

    function speakableText(bot) {
        const box = document.createElement("div");
        box.innerHTML = renderMarkdown(bot.text);   // nettoyé par DOMPurify, jamais affiché
        box.querySelectorAll("pre").forEach((n) => n.replaceWith(" (bloc de code) "));
        box.querySelectorAll("table").forEach((n) => n.replaceWith(" (tableau) "));
        box.querySelectorAll("li, p, h1, h2, h3, h4, br").forEach((n) => n.append(" "));
        return box.textContent.replace(/\s+/g, " ").trim();
    }

    // Les longs textes sont lus phrase par phrase (certains navigateurs coupent les lectures trop longues)
    function speechChunks(text) {
        const parts = [];
        let current = "";
        for (const sentence of text.split(/(?<=[.!?…:;])\s+/)) {
            if (current && (current + " " + sentence).length > 220) {
                parts.push(current);
                current = sentence;
            } else {
                current = current ? `${current} ${sentence}` : sentence;
            }
        }
        if (current) parts.push(current);
        return parts;
    }

    function frenchVoice() {
        const voices = synth.getVoices();
        return voices.find((v) => v.lang === "fr-FR" && v.localService)
            || voices.find((v) => (v.lang || "").toLowerCase().startsWith("fr")) || null;
    }

    function stopSpeech() {
        if (!speech.bot) return;
        const bot = speech.bot;
        speech.bot = null;
        if (synth) synth.cancel();
        bot.setSpeaking(false);
    }

    function toggleSpeech(bot) {
        if (!synth) return;
        if (speech.bot === bot) {
            stopSpeech();
            return;
        }
        stopSpeech();
        const parts = speechChunks(speakableText(bot));
        if (!parts.length) return;
        speech.bot = bot;
        bot.setSpeaking(true);
        const voice = frenchVoice();
        parts.forEach((part, i) => {
            const utterance = new SpeechSynthesisUtterance(part);
            utterance.lang = "fr-FR";
            if (voice) utterance.voice = voice;
            utterance.onerror = (e) => {
                if (speech.bot !== bot) return;
                if (e.error !== "interrupted" && e.error !== "canceled") toast("La lecture à voix haute ne marche pas sur cet appareil.", "error");
                stopSpeech();
            };
            if (i === parts.length - 1) utterance.onend = () => { if (speech.bot === bot) stopSpeech(); };
            synth.speak(utterance);
        });
    }

    // =================================================================== thème

    function updateThemeButtons() {
        const choice = window.ChatTheme.get();
        for (const b of els.themeOptions.querySelectorAll("[data-theme-choice]")) {
            b.setAttribute("aria-checked", String(b.dataset.themeChoice === choice));
        }
    }

    els.themeOptions.addEventListener("click", (e) => {
        const b = e.target.closest("[data-theme-choice]");
        if (!b) return;
        window.ChatTheme.set(b.dataset.themeChoice);
        updateThemeButtons();
    });
    document.addEventListener("chat-theme", updateThemeButtons);
    updateThemeButtons();

    // =================================================================== impression

    // Une mise en page dédiée est construite dans #printArea (voir @media print dans style.css) :
    // en-tête, questions encadrées, code et tableaux lisibles sur papier, numéros de page.
    const printState = { active: false, title: "" };

    function printSubtitle(items) {
        if (items.length >= defaultRows().length) return "Conversation";
        return items.length <= 2 ? "Question et réponse" : "Extrait de conversation";
    }

    function printableAnswer(item) {
        const box = el("div", "print-answer");
        if (item.text) {
            box.innerHTML = renderMarkdown(item.text);   // nettoyé par DOMPurify
            enhance(box);
            box.querySelectorAll("a[href^='http']").forEach((a) => {
                // Sur papier on ne peut pas cliquer : on écrit l'adresse à côté du texte du lien
                if (a.textContent.trim().replace(/\/$/, "") !== a.href.replace(/\/$/, "")) a.classList.add("print-url");
            });
        }
        if (item.sources && item.sources.length) {
            const list = el("ol", "print-sources");
            for (const src of item.sources) list.appendChild(el("li", "", `${src.title || hostOf(src.url)} — ${src.url}`));
            box.append(el("p", "print-label", "Sources"), list);
        }
        for (const text of item.notices) box.appendChild(el("p", "print-note", text));
        if (item.failed) box.appendChild(el("p", "print-note", "Réponse incomplète : elle a été interrompue par une erreur."));
        else if (!item.text) box.appendChild(el("p", "print-note", "Réponse en cours d'écriture au moment de l'impression."));
        return box;
    }

    function buildPrintout(items, subtitle) {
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

        // Chaque question ouvre une section ; la réponse qui suit s'y range
        const questions = items.filter((it) => it.role === "user").length;
        const sections = [];
        let current = null;
        let number = 0;
        const unanswered = () => {
            if (current && !current.answered && current.querySelector(".print-question")) {
                current.append(el("p", "print-note", "Pas de réponse à cette question (erreur ou réponse non sélectionnée)."));
            }
        };
        for (const it of items) {
            if (it.role === "user") {
                unanswered();
                number += 1;
                current = el("section", "print-exchange");
                const question = el("div", "print-question");
                question.append(el("p", "print-label", questions > 1 ? `Question ${number}` : "Question"));
                if (it.attachments.length) {
                    question.append(el("p", "print-attachments", `📎 ${it.attachments.map((a) => a.name).join(", ")}`));
                }
                if (it.text) question.append(el("p", "", it.text));
                current.append(question);
                current.answered = false;
                sections.push(current);
            } else {
                if (!current || current.answered) {
                    current = el("section", "print-exchange");
                    sections.push(current);
                }
                current.append(el("p", "print-label", "Réponse de l'IA"), printableAnswer(it));
                current.answered = true;
            }
        }
        unanswered();
        const footer = el("footer", "print-footer",
            "Réponses générées par une IA : elles peuvent contenir des erreurs. Vérifie les informations importantes.");
        els.printArea.replaceChildren(header, ...sections, footer);
        return now;
    }

    function startPrint(items, subtitle) {
        const now = buildPrintout(items, subtitle);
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

    function printItems(items, subtitle) {
        if (!items.length) return;
        endPrint();
        startPrint(items, subtitle);
        window.print();
    }

    // Ctrl+P ou menu du navigateur : la sélection en cours, sinon toute la conversation
    window.addEventListener("beforeprint", () => {
        if (printState.active || els.app.hidden) return;
        const items = selection.active && selection.rows.size ? selectedItems() : defaultRows().map(itemOf);
        if (items.length) startPrint(items, printSubtitle(items));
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
    els.menuCopyBtn.addEventListener("click", () => startSelection("copy"));
    els.menuPrintBtn.addEventListener("click", () => startSelection("print"));
    els.menuShareBtn.addEventListener("click", () => startSelection("share"));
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
    els.searchToggle.addEventListener("click", () => {
        setSearch(!state.searchOn);
        toast(state.searchOn ? `🌐 Recherche internet activée : +${plural(state.search.credits, "crédit")} par question.`
            : "Recherche internet désactivée." + (state.search.offer ? " L'IA te la proposera si elle en a besoin." : ""));
        els.input.focus();
    });
    els.imageToggle.addEventListener("click", () => {
        if (state.edit && rowInfo.get(state.edit.row).kind === "image") {
            toast("Tu modifies une demande d'image : elle reste une demande d'image.");
            return;
        }
        if (setImageMode(state.mode !== "image") && state.mode === "image") {
            toast(`🎨 Mode image : décris ce que tu veux voir (${plural(state.images.credits, "crédit")} par image).`);
        }
        els.input.focus();
    });
    els.editCancelBtn.addEventListener("click", () => cancelEdit());
    document.addEventListener("keydown", (e) => {
        if (e.key === "Escape") {
            if (document.querySelector("dialog[open]")) return;   // les fenêtres gèrent Échap elles-mêmes
            if (selection.active) endSelection();
            if (state.edit && !state.busy) cancelEdit();
            if (state.busy) abortCurrent();
            stopDictation();
            stopSpeech();
            closeMenu();
        }
    });

    // Pièces jointes : bouton trombone, glisser-déposer, coller une capture d'écran
    els.attachBtn.addEventListener("click", () => els.fileInput.click());
    els.fileInput.addEventListener("change", () => {
        addFiles([...els.fileInput.files]);
        els.fileInput.value = "";
    });
    els.input.addEventListener("paste", (e) => {
        const files = [...((e.clipboardData && e.clipboardData.files) || [])];
        if (!files.length || !state.attach.enabled) return;
        e.preventDefault();
        const stamp = new Date().toTimeString().slice(0, 8).replaceAll(":", "-");
        addFiles(files.map((f, i) => (f.name && f.name !== "image.png")
            ? f
            : new File([f], `capture-${stamp}${i ? "-" + i : ""}.png`, { type: f.type || "image/png" })));
    });
    const hasFiles = (e) => [...((e.dataTransfer && e.dataTransfer.types) || [])].includes("Files");
    let dragDepth = 0;
    els.app.addEventListener("dragenter", (e) => {
        if (!hasFiles(e) || !state.attach.enabled) return;
        e.preventDefault();
        dragDepth += 1;
        els.dropOverlay.hidden = false;
    });
    els.app.addEventListener("dragleave", (e) => {
        if (!hasFiles(e)) return;
        dragDepth = Math.max(0, dragDepth - 1);
        if (!dragDepth) els.dropOverlay.hidden = true;
    });
    els.app.addEventListener("drop", (e) => {
        if (!hasFiles(e)) return;
        e.preventDefault();
        dragDepth = 0;
        els.dropOverlay.hidden = true;
        addFiles([...e.dataTransfer.files]);
    });
    // Un fichier lâché à côté ne doit pas remplacer la page par le fichier
    window.addEventListener("dragover", (e) => { if (hasFiles(e)) e.preventDefault(); });
    window.addEventListener("drop", (e) => { if (hasFiles(e)) e.preventDefault(); });

    els.welcome.addEventListener("click", (e) => {
        const suggestion = e.target.closest(".suggestion");
        if (suggestion) send(suggestion.dataset.prompt);
    });

    els.messages.addEventListener("click", async (e) => {
        const copyBtn = e.target.closest(".copy-code");
        if (!copyBtn || selection.active) return;
        const code = copyBtn.closest(".codeblock").querySelector("code");
        const ok = await copyText(code.textContent);
        copyBtn.lastChild.textContent = ok ? "Copié !" : "Échec";
        setTimeout(() => { copyBtn.lastChild.textContent = "Copier"; }, 1500);
    });

    // Le bouton « aller en bas » suit la hauteur de la zone de saisie (pièces jointes, sélection...)
    if ("ResizeObserver" in window) {
        const area = document.querySelector(".composer-area");
        new ResizeObserver(() => {
            document.documentElement.style.setProperty("--composer-h", `${area.offsetHeight}px`);
        }).observe(area);
    }

    const updateOnline = () => { els.offlineBanner.hidden = navigator.onLine !== false; };
    window.addEventListener("offline", updateOnline);
    window.addEventListener("online", () => {
        updateOnline();
        toast("Connexion internet rétablie.", "ok");
    });

    // =================================================================== lancement

    (async () => {
        // Arrivée depuis la page d'attente : on nettoie l'adresse
        if (new URL(location.href).searchParams.has("direct")) history.replaceState(null, "", "/");
        updateOnline();
        await window.ChatbotWait.untilReady({ showAfter: 500 });
        // Page d'attente pour les prochains réveils du serveur (voir templates/sw.js)
        if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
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
