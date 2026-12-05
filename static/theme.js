"use strict";

// Thème de l'interface : chargé tout de suite (avant l'affichage) pour éviter un flash de couleurs.
// Choix gardé dans ce navigateur : auto (suit le système), sombre, clair ou contraste élevé.
window.ChatTheme = (() => {
    const KEY = "chatbot-theme";
    const CHOICES = ["auto", "dark", "light", "contrast"];
    const COLORS = { dark: "#0b1120", light: "#f6f7fb", contrast: "#000000" };
    const prefersLight = window.matchMedia ? window.matchMedia("(prefers-color-scheme: light)") : null;
    const prefersContrast = window.matchMedia ? window.matchMedia("(prefers-contrast: more)") : null;

    function get() {
        let value = "auto";
        try { value = localStorage.getItem(KEY) || "auto"; } catch (_) { /* stockage bloqué */ }
        return CHOICES.includes(value) ? value : "auto";
    }

    function resolve(choice) {
        if (choice !== "auto") return choice;
        if (prefersContrast && prefersContrast.matches) return "contrast";
        return prefersLight && prefersLight.matches ? "light" : "dark";
    }

    function apply(choice = get()) {
        const theme = resolve(choice);
        document.documentElement.dataset.theme = theme;
        document.documentElement.dataset.themeChoice = choice;
        const meta = document.querySelector('meta[name="theme-color"]');
        if (meta) meta.setAttribute("content", COLORS[theme]);
        document.dispatchEvent(new CustomEvent("chat-theme", { detail: { choice, theme } }));
        return theme;
    }

    function set(choice) {
        if (!CHOICES.includes(choice)) return get();
        try { localStorage.setItem(KEY, choice); } catch (_) { /* stockage bloqué : valable pour cette page */ }
        apply(choice);
        return choice;
    }

    const follow = () => { if (get() === "auto") apply("auto"); };
    if (prefersLight && prefersLight.addEventListener) prefersLight.addEventListener("change", follow);
    if (prefersContrast && prefersContrast.addEventListener) prefersContrast.addEventListener("change", follow);
    // Changé dans un autre onglet : on suit
    window.addEventListener("storage", (e) => { if (e.key === KEY) apply(); });

    apply();
    return { CHOICES, get, set, apply, resolve };
})();
