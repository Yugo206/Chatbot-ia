"use strict";

// Page publique d'un lien partagé : le texte arrive déjà dans la page (échappé par le serveur),
// on remplace seulement les réponses de l'IA par leur version Markdown mise en forme.
(() => {
    const { render, enhance } = window.ChatMarkdown;

    document.querySelectorAll("[data-markdown]").forEach((node) => {
        const text = node.textContent;
        node.innerHTML = render(text);   // nettoyé par DOMPurify
        node.classList.remove("plain");
        enhance(node);
    });

    function toast(text, ok = true) {
        const box = document.getElementById("toasts");
        const t = document.createElement("div");
        t.className = "toast " + (ok ? "is-ok" : "is-error");
        t.textContent = text;
        box.replaceChildren(t);
        setTimeout(() => t.remove(), 3000);
    }

    async function copy(text) {
        try {
            await navigator.clipboard.writeText(text);
            return true;
        } catch (_) {
            return false;
        }
    }

    document.addEventListener("click", async (e) => {
        const codeBtn = e.target.closest(".copy-code");
        if (codeBtn) {
            const ok = await copy(codeBtn.closest(".codeblock").querySelector("code").textContent);
            codeBtn.lastChild.textContent = ok ? "Copié !" : "Échec";
            setTimeout(() => { codeBtn.lastChild.textContent = "Copier"; }, 1500);
            return;
        }
        if (e.target.closest("#copyLinkBtn")) {
            const ok = await copy(location.href);
            toast(ok ? "Lien copié !" : "Copie impossible : copie l'adresse depuis la barre du navigateur.", ok);
        }
    });
})();
