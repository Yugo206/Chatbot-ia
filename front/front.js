"use strict";

// Porte d'entrée (site statique qui ne dort jamais) : affiche la page de réveil du chatbot
// pendant que le serveur se réveille, puis ouvre la même page sur le chatbot.
// Si le chatbot est déjà réveillé, on y va tout de suite, sans rien afficher.
(async () => {
    const app = String(window.CHATBOT_URL || "").replace(/\/+$/, "");
    if (!app) {
        document.getElementById("startupMessage").textContent = "Adresse du chatbot non configurée (CHATBOT_URL).";
        document.getElementById("startup").hidden = false;
        return;
    }
    await window.ChatbotWait.untilReady({ showAfter: 400, server: app });
    // Même chemin sur le chatbot : /, /admin ou un lien public /p/...
    const target = new URL(location.pathname + location.search + location.hash, app);
    target.searchParams.set("direct", "1");   // le service worker du chatbot laisse passer
    location.replace(target.toString());
})();
