"use strict";

// Rendu Markdown sécurisé, partagé par le chat et les pages de liens publics.
// Le HTML brut écrit par l'IA est affiché comme du texte (jamais interprété),
// les images Markdown sont remplacées par leur description (pas de pixel espion),
// et tout passe par DOMPurify après la conversion.
window.ChatMarkdown = (() => {
    const escapeHtml = (s) => String(s)
        .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;").replace(/'/g, "&#39;");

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

    function render(text) {
        return DOMPurify.sanitize(marked.parse(text, { async: false }), {
            FORBID_TAGS: ["style", "form", "input", "button", "textarea", "select", "img", "video", "audio", "iframe"],
            FORBID_ATTR: ["style"],
        });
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

    // Ajoute un en-tête (langage + bouton Copier) aux blocs de code, et un défilement aux tableaux
    function enhance(container) {
        container.querySelectorAll("pre > code").forEach((code) => {
            const pre = code.parentElement;
            if (pre.parentElement.classList.contains("codeblock")) return;
            const wrap = document.createElement("div");
            wrap.className = "codeblock";
            const head = document.createElement("div");
            head.className = "codeblock-head";
            const lang = document.createElement("span");
            lang.textContent = (code.className.match(/language-([\w+#-]+)/) || [])[1] || "code";
            const copy = document.createElement("button");
            copy.type = "button";
            copy.className = "copy-code";
            copy.setAttribute("aria-label", "Copier le code");
            copy.append(icon("copy"), document.createTextNode("Copier"));
            head.append(lang, copy);
            pre.replaceWith(wrap);
            wrap.append(head, pre);
        });
        container.querySelectorAll("table").forEach((table) => {
            if (table.parentElement.classList.contains("table-wrap")) return;
            const wrap = document.createElement("div");
            wrap.className = "table-wrap";
            table.replaceWith(wrap);
            wrap.appendChild(table);
        });
    }

    return { escapeHtml, render, enhance };
})();
