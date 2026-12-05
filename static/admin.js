"use strict";

// Espace d'administration : connexion séparée (identifiant unique + mot de passe long),
// tableau de bord, comptes, codes prépayés et liens publics.
(() => {
    const $ = (id) => document.getElementById(id);
    const state = { csrf: "", packs: [], users: [], codes: [], tab: "overview", days: [] };
    const fr = (n) => Number(n || 0).toLocaleString("fr-FR");
    const euros = (cents) => (cents % 100
        ? `${(cents / 100).toFixed(2).replace(".", ",")} €`
        : `${fr(cents / 100)} €`);
    const plural = (n, word) => `${fr(n)} ${word}${n > 1 ? "s" : ""}`;
    const dateTime = new Intl.DateTimeFormat("fr-FR", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
    const shortDate = new Intl.DateTimeFormat("fr-FR", { day: "numeric", month: "short" });
    const longDate = new Intl.DateTimeFormat("fr-FR", { weekday: "long", day: "numeric", month: "long" });
    const when = (iso) => (iso ? dateTime.format(new Date(iso)) : "—");

    // ------------------------------------------------------------------ outils DOM

    function el(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined && text !== null) node.textContent = text;
        return node;
    }

    function icon(name) {
        const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
        svg.setAttribute("class", "icon");
        svg.setAttribute("aria-hidden", "true");
        const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
        use.setAttribute("href", "#i-" + name);
        svg.appendChild(use);
        return svg;
    }

    function btn(label, className = "btn ghost small", iconName = null) {
        const b = el("button", className);
        b.type = "button";
        if (iconName) b.appendChild(icon(iconName));
        b.appendChild(document.createTextNode(label));
        return b;
    }

    function toast(text, kind = "info", ms = 3500) {
        const t = el("div", "toast" + (kind === "error" ? " is-error" : kind === "ok" ? " is-ok" : ""), text);
        $("toasts").appendChild(t);
        while ($("toasts").children.length > 2) $("toasts").firstElementChild.remove();
        setTimeout(() => t.remove(), ms);
    }

    async function copyText(text) {
        try {
            await navigator.clipboard.writeText(text);
            return true;
        } catch (_) {
            return false;
        }
    }

    // Tableau simple : colonnes [{ title, cell(row) -> texte ou nœud, num }]
    function table(columns, rows, empty) {
        if (!rows.length) return el("p", "muted small empty", empty);
        const t = el("table", "admin-table");
        const head = el("tr");
        for (const c of columns) {
            const th = el("th", c.num ? "num" : c.wrap ? "wrap" : "", c.title);
            th.scope = "col";
            head.appendChild(th);
        }
        t.appendChild(el("thead")).appendChild(head);
        const body = el("tbody");
        for (const row of rows) {
            const tr = el("tr");
            for (const c of columns) {
                const td = el("td", c.num ? "num" : c.wrap ? "wrap" : "");
                const value = c.cell(row);
                if (value instanceof Node) td.appendChild(value);
                else td.textContent = value ?? "";
                tr.appendChild(td);
            }
            body.appendChild(tr);
        }
        t.appendChild(body);
        return t;
    }

    // ------------------------------------------------------------------ serveur

    class ApiError extends Error {
        constructor(code, message) {
            super(message);
            this.code = code;
        }
    }

    async function api(path, { method = "GET", body, retry = true } = {}) {
        const headers = { Accept: "application/json" };
        if (method !== "GET") headers["X-CSRF-Token"] = state.csrf;
        if (body !== undefined) headers["Content-Type"] = "application/json";
        let res;
        try {
            res = await fetch(path, { method, headers, credentials: "same-origin", cache: "no-store",
                body: body === undefined ? undefined : JSON.stringify(body) });
        } catch (_) {
            throw new ApiError("network", "Impossible de joindre le serveur. Il redémarre peut-être : réessaie dans quelques secondes.");
        }
        let data = null;
        try { data = await res.json(); } catch (_) { data = null; }
        if (data && typeof data.csrf_token === "string") state.csrf = data.csrf_token;
        if (!res.ok) {
            if (res.status === 403 && data && data.code === "csrf" && retry) {
                await api("/admin/api/me");
                return api(path, { method, body, retry: false });
            }
            const err = new ApiError((data && data.code) || "server_error",
                (data && data.error) || "Le serveur a rencontré un problème. Réessaie dans un instant.");
            if (err.code === "admin_session_expired") showLogin(err.message);
            throw err;
        }
        return data;
    }

    // ------------------------------------------------------------------ connexion

    function showLogin(notice = "") {
        $("adminApp").hidden = true;
        $("adminLogin").hidden = false;
        $("adminNotice").hidden = !notice;
        $("adminNotice").textContent = notice;
        $("adminPassword").value = "";
        setTimeout(() => ($("adminUsername").value ? $("adminPassword") : $("adminUsername")).focus(), 30);
    }

    function enter(data) {
        state.packs = data.packs || [];
        $("adminLogin").hidden = true;
        $("adminApp").hidden = false;
        $("adminWho").textContent = `Connecté : ${data.username} · session de ${data.session_minutes} min`;
        $("adminDemo").hidden = !data.demo;
        fillPackSelect();
        selectTab(state.tab, false);
    }

    $("adminLoginForm").addEventListener("submit", async (e) => {
        e.preventDefault();
        const username = $("adminUsername").value.trim();
        const password = $("adminPassword").value;
        $("adminError").hidden = true;
        if (!username || !password) {
            $("adminError").textContent = "Indique ton identifiant administrateur et ton mot de passe.";
            $("adminError").hidden = false;
            return;
        }
        $("adminLoginBtn").disabled = true;
        $("adminLoginBtn").textContent = "Connexion…";
        try {
            const data = await api("/admin/api/login", { method: "POST", body: { username, password } });
            $("adminPassword").value = "";
            enter(data);
        } catch (err) {
            $("adminError").textContent = err.message;
            $("adminError").hidden = false;
            $("adminPassword").select();
        } finally {
            $("adminLoginBtn").disabled = false;
            $("adminLoginBtn").textContent = "Se connecter";
        }
    });

    $("adminTogglePassword").addEventListener("click", () => {
        const show = $("adminPassword").type === "password";
        $("adminPassword").type = show ? "text" : "password";
        $("adminTogglePassword").setAttribute("aria-pressed", String(show));
        $("adminTogglePassword").setAttribute("aria-label", show ? "Masquer le mot de passe" : "Afficher le mot de passe");
    });

    $("adminLogoutBtn").addEventListener("click", async () => {
        try { await api("/admin/api/logout", { method: "POST" }); } catch (_) { /* déconnexion locale quoi qu'il arrive */ }
        showLogin("Tu es déconnecté de l'administration.");
    });

    // ------------------------------------------------------------------ onglets

    const TABS = ["overview", "users", "codes", "shares"];
    const loaders = { overview: loadOverview, users: loadUsers, codes: loadCodes, shares: loadShares };

    function selectTab(name, focus = true) {
        state.tab = name;
        for (const t of TABS) {
            const tab = $(`tab-${t}`);
            const on = t === name;
            tab.setAttribute("aria-selected", String(on));
            tab.tabIndex = on ? 0 : -1;
            $(`panel-${t}`).hidden = !on;
            if (on && focus) tab.focus();
        }
        if (location.hash !== `#${name}`) history.replaceState(null, "", `#${name}`);
        loaders[name]().catch((err) => {
            if (err.code !== "admin_session_expired") toast(err.message, "error", 6000);
        });
    }

    document.querySelector(".admin-tabs").addEventListener("click", (e) => {
        const tab = e.target.closest("[data-tab]");
        if (tab) selectTab(tab.dataset.tab);
    });
    document.querySelector(".admin-tabs").addEventListener("keydown", (e) => {
        if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) return;
        e.preventDefault();
        const i = TABS.indexOf(state.tab);
        const next = e.key === "Home" ? 0 : e.key === "End" ? TABS.length - 1
            : (i + (e.key === "ArrowRight" ? 1 : -1) + TABS.length) % TABS.length;
        selectTab(TABS[next]);
    });

    // ------------------------------------------------------------------ vue d'ensemble

    function tile(label, value, note) {
        const t = el("div", "kpi");
        t.append(el("span", "kpi-label", label), el("strong", "kpi-value", value));
        if (note) t.appendChild(el("span", "kpi-note", note));
        return t;
    }

    async function loadOverview() {
        const data = await api("/admin/api/overview");
        const s = data.stats;
        const cost = s.cost_usd_30d < 0.01 && s.cost_usd_30d > 0 ? "< 0,01 $" : `${s.cost_usd_30d.toFixed(2).replace(".", ",")} $`;
        $("kpis").replaceChildren(
            tile("Crédits utilisés aujourd'hui", fr(s.credits_today)),
            tile("Crédits utilisés sur 7 jours", fr(s.credits_7d)),
            tile("Crédits utilisés sur 30 jours", fr(s.credits_30d), plural(s.messages_30d, "message")),
            tile("Coût de l'IA sur 30 jours", cost, `estimation : ${fr(s.tokens_in_30d + s.tokens_out_30d)} jetons`
                + (s.web_searches_30d ? `, ${plural(s.web_searches_30d, "recherche")} internet` : "")
                + (s.images_30d ? `, ${plural(s.images_30d, "image")}` : "")),
            tile("Comptes", fr(s.users), `${fr(s.credits_outstanding)} crédits sur les comptes`),
            tile("Codes à remettre", fr(s.codes_active), `valeur ${euros(s.codes_active_cents)}`),
            tile("Codes utilisés", fr(s.codes_used), `encaissé ${euros(s.codes_used_cents)}`),
            tile("Liens publics actifs", fr(s.shares_active)),
        );
        state.days = data.days;
        renderChart();
        renderChartTable();
        $("creditLog").replaceChildren(table([
            { title: "Quand", cell: (r) => when(r.created_at) },
            { title: "Compte", cell: (r) => r.username },
            { title: "Crédits", num: true, cell: (r) => (r.delta > 0 ? `+${fr(r.delta)}` : `−${fr(-r.delta)}`) },
            { title: "Motif", wrap: true, cell: (r) => ({ code: "Code prépayé", admin: "Administration", manage: "manage.py",
                creation: "Création du compte" }[r.reason] || r.reason) + (r.detail ? ` · ${r.detail}` : "") },
            { title: "Par", cell: (r) => r.actor || "—" },
        ], data.log, "Aucun mouvement pour l'instant."));
    }

    $("refreshBtn").addEventListener("click", () => loadOverview().then(() => toast("Données actualisées.", "ok"))
        .catch((err) => toast(err.message, "error")));

    // Graphique en colonnes (une seule série : pas de légende, le titre la nomme)
    const SVG = "http://www.w3.org/2000/svg";
    const svgEl = (tag, attrs = {}) => {
        const node = document.createElementNS(SVG, tag);
        for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
        return node;
    };

    function niceStep(max) {
        const rough = max / 4;
        const pow = 10 ** Math.floor(Math.log10(rough || 1));
        const unit = rough / pow;
        return (unit <= 1 ? 1 : unit <= 2 ? 2 : unit <= 5 ? 5 : 10) * pow;
    }

    function barPath(x, y, w, h, r) {
        // Coins arrondis en haut (4px), base carrée sur l'axe
        r = Math.min(r, w / 2, h);
        return `M${x},${y + h} V${y + r} Q${x},${y} ${x + r},${y} H${x + w - r} Q${x + w},${y} ${x + w},${y + r} V${y + h} Z`;
    }

    function renderChart() {
        const box = $("chart");
        const days = state.days;
        box.replaceChildren();
        if (!days.length) return;
        const width = Math.max(300, box.clientWidth);
        const height = 220;
        const m = { top: 22, right: 8, bottom: 26, left: 40 };
        const plotW = width - m.left - m.right;
        const plotH = height - m.top - m.bottom;
        const max = Math.max(...days.map((d) => d.credits));
        const step = niceStep(Math.max(max, 4));
        const top = Math.max(step * Math.ceil(max / step), step);
        const y = (v) => m.top + plotH - (v / top) * plotH;
        const slot = plotW / days.length;
        const barW = Math.max(2, Math.min(24, slot - 2));    // fine, jamais toute la place : 2px d'air minimum

        const svg = svgEl("svg", { width, height, viewBox: `0 0 ${width} ${height}`, class: "chart-svg" });
        for (let v = 0; v <= top; v += step) {
            svg.appendChild(svgEl("line", { x1: m.left, x2: width - m.right, y1: y(v), y2: y(v), class: v ? "grid" : "baseline" }));
            const label = svgEl("text", { x: m.left - 8, y: y(v) + 4, class: "tick", "text-anchor": "end" });
            label.textContent = fr(v);
            svg.appendChild(label);
        }
        const maxIndex = days.findIndex((d) => d.credits === max);
        days.forEach((d, i) => {
            const x = m.left + i * slot + (slot - barW) / 2;
            const group = svgEl("g", { class: "bar", tabindex: "0", role: "img",
                "aria-label": `${longDate.format(new Date(d.day))} : ${plural(d.credits, "crédit")}, ${plural(d.messages, "message")}` });
            // Zone de survol : toute la colonne (plus grande que la barre)
            group.appendChild(svgEl("rect", { x: m.left + i * slot, y: m.top, width: slot, height: plotH, class: "hit" }));
            if (d.credits > 0) {
                const h = Math.max(1, (d.credits / top) * plotH);
                group.appendChild(svgEl("path", { d: barPath(x, y(d.credits), barW, h, 4), class: "mark" }));
            }
            const show = () => showTip(d, x + barW / 2, y(d.credits));
            group.addEventListener("pointerenter", show);
            group.addEventListener("focus", show);
            group.addEventListener("pointerleave", hideTip);
            group.addEventListener("blur", hideTip);
            svg.appendChild(group);
            // Étiquettes de l'axe : un jour sur cinq, et le dernier
            if (i % 5 === 0 || i === days.length - 1) {
                const t = svgEl("text", { x: m.left + i * slot + slot / 2, y: height - 8, class: "tick", "text-anchor": "middle" });
                t.textContent = i === days.length - 1 ? "auj." : shortDate.format(new Date(d.day));
                svg.appendChild(t);
            }
        });
        // Une seule valeur écrite sur le graphique : le maximum
        if (max > 0) {
            const t = svgEl("text", { x: m.left + maxIndex * slot + slot / 2, y: y(max) - 6, class: "value-label", "text-anchor": "middle" });
            t.textContent = fr(max);
            svg.appendChild(t);
        } else {
            const t = svgEl("text", { x: m.left + plotW / 2, y: m.top + plotH / 2, class: "tick", "text-anchor": "middle" });
            t.textContent = "Aucune consommation sur 30 jours";
            svg.appendChild(t);
        }
        box.appendChild(svg);
    }

    function showTip(d, x, top) {
        const tip = $("chartTooltip");
        tip.replaceChildren(el("strong", "", plural(d.credits, "crédit")),
            el("span", "", `${plural(d.messages, "message")} · ${longDate.format(new Date(d.day))}`));
        tip.hidden = false;
        const box = $("chart");
        const left = Math.min(Math.max(x - tip.offsetWidth / 2, 0), box.clientWidth - tip.offsetWidth);
        tip.style.left = `${box.offsetLeft + left}px`;
        tip.style.top = `${box.offsetTop + Math.max(0, top - tip.offsetHeight - 10)}px`;
    }

    function hideTip() {
        $("chartTooltip").hidden = true;
    }

    function renderChartTable() {
        $("chartTable").replaceChildren(table([
            { title: "Jour", cell: (d) => longDate.format(new Date(d.day)) },
            { title: "Crédits", num: true, cell: (d) => fr(d.credits) },
            { title: "Messages", num: true, cell: (d) => fr(d.messages) },
        ], [...state.days].reverse(), "Aucune donnée."));
    }

    $("chartTableBtn").addEventListener("click", () => {
        const show = $("chartTable").hidden;
        $("chartTable").hidden = !show;
        $("chartTableBtn").setAttribute("aria-pressed", String(show));
        $("chartTableBtn").textContent = show ? "Masquer le tableau" : "Voir le tableau";
    });

    if ("ResizeObserver" in window) {
        let last = 0;
        new ResizeObserver(() => {
            const w = $("chart").clientWidth;
            if (w && w !== last && state.days.length) {
                last = w;
                renderChart();
            }
        }).observe($("chart"));
    }
    // Le graphique lit les couleurs du thème : on le redessine quand le thème change
    document.addEventListener("chat-theme", () => { if (state.days.length) renderChart(); });

    // ------------------------------------------------------------------ comptes

    function showSecret(box, title, lines) {
        box.replaceChildren(el("strong", "", title));
        for (const [label, value] of lines) {
            const row = el("div", "secret-row");
            row.append(el("span", "muted", label), el("code", "", value));
            const copy = btn("Copier", "btn secondary small", "copy");
            copy.addEventListener("click", async () => {
                toast(await copyText(value) ? "Copié !" : "Copie impossible : sélectionne le texte.", "ok");
            });
            row.appendChild(copy);
            box.appendChild(row);
        }
        box.appendChild(el("p", "muted small", "Il ne sera plus affiché : transmets-le maintenant, de préférence de vive voix."));
        box.hidden = false;
    }

    async function loadUsers() {
        const data = await api("/admin/api/users");
        state.users = data.users;
        renderUsers();
    }

    function renderUsers() {
        const query = $("userFilter").value.trim().toLowerCase();
        const rows = state.users.filter((u) => !query || u.username.toLowerCase().includes(query));
        $("usersTable").replaceChildren(table([
            { title: "Compte", cell: (u) => u.username },
            { title: "Crédits", num: true, cell: (u) => fr(u.credits) },
            { title: "Utilisés (30 j)", num: true, cell: (u) => fr(u.credits_30d) },
            { title: "Dernier message", cell: (u) => when(u.last_use) },
            { title: "Ajouter / retirer", cell: creditControls },
            { title: "Mot de passe", cell: passwordControl },
        ], rows, query ? "Aucun compte ne correspond." : "Aucun compte pour l'instant."));
    }

    function creditControls(user) {
        const form = el("form", "credit-controls");
        const input = el("input");
        input.type = "number";
        input.min = "1";
        input.max = "1000000";
        input.value = "100";
        input.setAttribute("aria-label", `Nombre de crédits pour ${user.username}`);
        const add = btn("Ajouter", "btn secondary small");
        const remove = btn("Retirer", "btn ghost small");
        const apply = async (sign) => {
            const amount = Number.parseInt(input.value, 10);
            if (!Number.isInteger(amount) || amount < 1) {
                toast("Indique un nombre de crédits (1 ou plus).", "error");
                input.focus();
                return;
            }
            if (sign < 0 && !window.confirm(`Retirer ${plural(amount, "crédit")} à ${user.username} ?`)) return;
            add.disabled = remove.disabled = true;
            try {
                const data = await api(`/admin/api/users/${encodeURIComponent(user.username)}/credits`,
                    { method: "POST", body: { delta: sign * amount } });
                user.credits = data.credits;
                toast(`${user.username} a maintenant ${plural(data.credits, "crédit")}.`, "ok");
                renderUsers();
            } catch (err) {
                if (err.code !== "admin_session_expired") toast(err.message, "error", 6000);
            } finally {
                add.disabled = remove.disabled = false;
            }
        };
        add.addEventListener("click", () => apply(1));
        remove.addEventListener("click", () => apply(-1));
        form.addEventListener("submit", (e) => { e.preventDefault(); apply(1); });
        form.append(input, add, remove);
        return form;
    }

    function passwordControl(user) {
        const b = btn("Nouveau", "btn ghost small");
        b.title = `Générer un nouveau mot de passe pour ${user.username} (ses sessions ouvertes seront fermées)`;
        b.addEventListener("click", async () => {
            if (!window.confirm(`Générer un nouveau mot de passe pour ${user.username} ?\nSes sessions ouvertes seront déconnectées.`)) return;
            try {
                const data = await api(`/admin/api/users/${encodeURIComponent(user.username)}/password`, { method: "POST", body: {} });
                showSecret($("passwordResult"), `Nouveau mot de passe de ${data.username}`, [["Mot de passe", data.password]]);
                $("passwordResult").scrollIntoView({ block: "nearest" });
            } catch (err) {
                if (err.code !== "admin_session_expired") toast(err.message, "error", 6000);
            }
        });
        return b;
    }

    $("userFilter").addEventListener("input", renderUsers);

    $("createUserForm").addEventListener("submit", async (e) => {
        e.preventDefault();
        const username = $("newUsername").value.trim();
        const credits = Number.parseInt($("newCredits").value, 10);
        const password = $("newPassword").value.trim();
        if (!username) {
            toast("Indique un identifiant.", "error");
            $("newUsername").focus();
            return;
        }
        if (!Number.isInteger(credits) || credits < 0) {
            toast("Nombre de crédits invalide.", "error");
            return;
        }
        try {
            const data = await api("/admin/api/users", { method: "POST", body: { username, credits, password } });
            showSecret($("createUserResult"), `Compte « ${data.username} » créé avec ${plural(credits, "crédit")}`,
                [["Identifiant", data.username], ["Mot de passe", data.password]]);
            $("newUsername").value = "";
            $("newPassword").value = "";
            await loadUsers();
        } catch (err) {
            if (err.code !== "admin_session_expired") toast(err.message, "error", 7000);
        }
    });

    // ------------------------------------------------------------------ codes

    function fillPackSelect() {
        const select = $("codePack");
        select.replaceChildren();
        for (const p of state.packs) {
            const o = el("option", "", `${p.emoji ? p.emoji + " " : ""}${p.name} — ${plural(p.credits, "crédit")} pour ${euros(p.price_cents)}`);
            o.value = p.id;
            select.appendChild(o);
        }
        const custom = el("option", "", "Sur mesure…");
        custom.value = "";
        select.appendChild(custom);
        updateCustomFields();
    }

    function updateCustomFields() {
        const custom = $("codePack").value === "";
        $("customCreditsField").hidden = !custom;
        $("customPriceField").hidden = !custom;
    }

    $("codePack").addEventListener("change", updateCustomFields);

    let lastCodes = null;

    $("codesForm").addEventListener("submit", async (e) => {
        e.preventDefault();
        const count = Number.parseInt($("codeCount").value, 10);
        const body = { pack: $("codePack").value, count };
        if (!body.pack) {
            body.credits = Number.parseInt($("codeCredits").value, 10);
            body.price_cents = Math.round(Number.parseFloat($("codePrice").value || "0") * 100);
        }
        try {
            const data = await api("/admin/api/codes", { method: "POST", body });
            lastCodes = data;
            const list = $("newCodesList");
            list.replaceChildren();
            for (const code of data.codes) {
                const li = el("li");
                li.append(el("code", "", code), el("span", "muted small", `${data.pack} · ${plural(data.credits, "crédit")} · ${euros(data.price_cents)}`));
                list.appendChild(li);
            }
            $("newCodes").hidden = false;
            $("newCodes").scrollIntoView({ block: "nearest" });
            toast(`${plural(data.codes.length, "code")} généré${data.codes.length > 1 ? "s" : ""}.`, "ok");
            await loadCodes();
        } catch (err) {
            if (err.code !== "admin_session_expired") toast(err.message, "error", 6000);
        }
    });

    $("copyCodesBtn").addEventListener("click", async () => {
        if (!lastCodes) return;
        const text = lastCodes.codes.map((c) => `${c}  (${lastCodes.pack}, ${lastCodes.credits} crédits, ${euros(lastCodes.price_cents)})`).join("\n");
        toast(await copyText(text) ? "Codes copiés." : "Copie impossible : sélectionne les codes à la main.", "ok");
    });

    // Cartes à imprimer et découper : une par code
    $("printCodesBtn").addEventListener("click", () => {
        if (!lastCodes) return;
        const area = $("printCards");
        area.replaceChildren();
        for (const code of lastCodes.codes) {
            const card = el("div", "print-card");
            card.append(el("p", "print-card-brand", "Chatbot Pro · carte de crédits"),
                el("p", "print-card-credits", `${plural(lastCodes.credits, "crédit")}`),
                el("p", "print-card-code", code),
                el("p", "print-card-help", "Dans le chat : touche ton compteur de crédits en haut, puis « J'ai un code ». Utilisable une seule fois."));
            area.appendChild(card);
        }
        document.body.classList.add("printing-cards");
        window.print();
    });
    window.addEventListener("afterprint", () => document.body.classList.remove("printing-cards"));

    const STATUS = { active: "À remettre", used: "Utilisé", cancelled: "Annulé" };

    async function loadCodes() {
        const data = await api("/admin/api/codes");
        state.codes = data.codes;
        renderCodes();
    }

    function renderCodes() {
        const filter = $("codeFilter").value;
        const rows = state.codes.filter((c) => !filter || c.status === filter);
        $("codesTable").replaceChildren(table([
            { title: "N°", num: true, cell: (c) => c.id },
            { title: "Code", cell: (c) => el("code", "", `••••-••••-${c.hint}`) },
            { title: "Pack", cell: (c) => c.pack },
            { title: "Crédits", num: true, cell: (c) => fr(c.credits) },
            { title: "Prix", num: true, cell: (c) => euros(c.price_cents) },
            { title: "État", cell: (c) => el("span", `code-status is-${c.status}`, STATUS[c.status] || c.status) },
            { title: "Créé", cell: (c) => `${when(c.created_at)} · ${c.created_by}` },
            { title: "Utilisé par", cell: (c) => (c.used_by ? `${c.used_by} · ${when(c.used_at)}` : "—") },
            { title: "", cell: (c) => {
                if (c.status !== "active") return "";
                const b = btn("Annuler", "btn ghost small");
                b.addEventListener("click", async () => {
                    if (!window.confirm(`Annuler le code n°${c.id} (…${c.hint}) ?\nIl ne pourra plus être utilisé.`)) return;
                    try {
                        await api(`/admin/api/codes/${c.id}/cancel`, { method: "POST" });
                        toast("Code annulé.", "ok");
                        await loadCodes();
                    } catch (err) {
                        if (err.code !== "admin_session_expired") toast(err.message, "error", 6000);
                    }
                });
                return b;
            } },
        ], rows, "Aucun code dans cette catégorie."));
    }

    $("codeFilter").addEventListener("change", renderCodes);

    // ------------------------------------------------------------------ liens publics

    async function loadShares() {
        const data = await api("/admin/api/shares");
        $("sharesTable").replaceChildren(table([
            { title: "Lien", cell: (s) => {
                const a = el("a", "", `/p/${s.id}`);
                a.href = `/p/${s.id}`;
                a.target = "_blank";
                a.rel = "noopener noreferrer";
                return a;
            } },
            { title: "Compte", cell: (s) => s.owner },
            { title: "Début", wrap: true, cell: (s) => s.preview || "(pièces jointes)" },
            { title: "Messages", num: true, cell: (s) => fr(s.count) },
            { title: "Vues", num: true, cell: (s) => fr(s.views) },
            { title: "Créé", cell: (s) => when(s.created_at) },
            { title: "Expire", cell: (s) => when(s.expires_at) },
            { title: "", cell: (s) => {
                const b = btn("Supprimer", "btn ghost small danger", "trash");
                b.addEventListener("click", async () => {
                    if (!window.confirm(`Supprimer le lien /p/${s.id} de ${s.owner} ?\nIl cessera aussitôt de fonctionner.`)) return;
                    try {
                        await api(`/admin/api/shares/${encodeURIComponent(s.id)}`, { method: "DELETE" });
                        toast("Lien supprimé.", "ok");
                        await loadShares();
                    } catch (err) {
                        if (err.code !== "admin_session_expired") toast(err.message, "error", 6000);
                    }
                });
                return b;
            } },
        ], data.shares, "Aucun lien public actif."));
    }

    // ------------------------------------------------------------------ lancement

    (async () => {
        const hash = location.hash.slice(1);
        if (TABS.includes(hash)) state.tab = hash;
        try {
            const data = await api("/admin/api/me");
            if (data.logged) enter(data);
            else showLogin();
        } catch (err) {
            showLogin(err.message);
        }
    })();
})();
