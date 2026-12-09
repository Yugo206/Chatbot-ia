// Service worker du chatbot (généré par /sw.js).
// Un seul rôle : quand l'hébergeur réveille le serveur endormi (ou en cas de coupure),
// afficher NOTRE page d'attente au lieu de la page de chargement de l'hébergeur.
// Il ne touche à rien d'autre : ni aux messages, ni aux connexions, ni aux données.
"use strict";

const VERSION = "{{ version }}";
const CACHE = `chatbot-attente-${VERSION}`;
const WAIT_PAGE = "/attente";
const ASSETS = [WAIT_PAGE, "/static/theme.js", "/static/style.css", "/static/wait.css", "/static/wait.js", "/static/wake.js",
    "/static/icons/favicon.svg", "/static/icons/icon-192.png"];

self.addEventListener("install", (event) => {
    event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(ASSETS)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
    event.waitUntil((async () => {
        for (const key of await caches.keys()) {
            if (key.startsWith("chatbot-attente-") && key !== CACHE) await caches.delete(key);
        }
        await self.clients.claim();
    })());
});

// Pages ouvertes directement par les visiteurs : accueil, administration, liens publics
const APP_PAGES = /^\/(admin\/?|p\/[A-Za-z0-9_-]{1,64})?$/;

// La réponse vient-elle bien de notre application ? (le serveur ajoute cet en-tête partout)
const fromOurApp = (res) => res && res.headers.get("X-Chatbot-App") === "1";
const timeout = (ms) => new Promise((_, reject) => setTimeout(() => reject(new Error("délai dépassé")), ms));

self.addEventListener("fetch", (event) => {
    const req = event.request;
    if (req.method !== "GET") return;
    const url = new URL(req.url);
    if (url.origin !== self.location.origin) return;
    if (req.mode === "navigate" && APP_PAGES.test(url.pathname) && !url.searchParams.has("direct")) {
        event.respondWith(openApp(req));
    } else if (ASSETS.includes(url.pathname) && url.pathname !== WAIT_PAGE && !url.search) {
        event.respondWith(asset(req, url.pathname));
    }
    // Tout le reste (API, messages, fichiers...) va directement au serveur, sans intermédiaire.
});

async function openApp(req) {
    try {
        const res = await Promise.race([fetch(req), timeout(6000)]);
        if (fromOurApp(res)) return res;
    } catch (_) { /* serveur endormi, injoignable ou hors ligne */ }
    return (await caches.match(WAIT_PAGE)) || fetch(req);
}

async function asset(req, path) {
    try {
        const res = await Promise.race([fetch(req), timeout(4000)]);
        if (fromOurApp(res) && res.ok) return res;
    } catch (_) { /* on se rabat sur la copie gardée */ }
    return (await caches.match(path)) || fetch(req);
}
