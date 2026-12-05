"use strict";

// Page affichée pendant que l'hébergeur réveille le serveur (servie par le service worker,
// ou directement sur /attente). Dès que l'application répond, on y va.
(async () => {
    await window.ChatbotWait.untilReady({ showAfter: 0, waitingForServer: true });
    const target = new URL(location.href);
    if (target.pathname === "/attente") target.pathname = "/";
    target.searchParams.set("direct", "1");   // le service worker laisse passer cette navigation
    location.replace(target.toString());
})();
