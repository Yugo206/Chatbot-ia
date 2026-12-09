// Construit la « porte d'entrée » : un site statique (gratuit, qui ne dort jamais chez Render)
// qui affiche la page de réveil du chatbot, réveille le serveur, puis ouvre le chatbot.
//
//   CHATBOT_URL=https://mon-chatbot.onrender.com node front/build.mjs   ->  front/dist/
//
// Aucune dépendance : seulement Node.js (présent chez Render pour les sites statiques).
import { copyFileSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const OUT = join(ROOT, "front", "dist");

const raw = (process.env.CHATBOT_URL || "").trim().replace(/\/+$/, "");
let app;
try {
    app = new URL(raw);
} catch (_) {
    console.error("CHATBOT_URL manquante ou invalide : mets l'adresse du chatbot, par exemple https://mon-chatbot.onrender.com");
    process.exit(1);
}
const local = ["localhost", "127.0.0.1"].includes(app.hostname);
if (!(app.protocol === "https:" || (app.protocol === "http:" && local)) || app.pathname !== "/" || app.search || app.hash) {
    console.error(`CHATBOT_URL doit être une adresse https sans chemin (reçu : ${raw})`);
    process.exit(1);
}

rmSync(OUT, { recursive: true, force: true });
mkdirSync(join(OUT, "static", "icons"), { recursive: true });

// Même page que /attente du chatbot, avec le script de la porte d'entrée à la place de wake.js
const card = readFileSync(join(ROOT, "templates", "_wait.html"), "utf8");
let page = readFileSync(join(ROOT, "templates", "wait.html"), "utf8")
    .replace('{% include "_wait.html" %}', card)
    // Caché au départ : si le chatbot est déjà réveillé, on y va sans rien afficher
    .replace('<main id="startup" class="startup">', '<main id="startup" class="startup" hidden>')
    .replace('<script src="/static/wake.js" defer></script>',
        '<script src="/config.js"></script>\n<script src="/static/front.js" defer></script>');
page = page.replace(/<!--[\s\S]*?-->\n?/g, "");
if (page.includes("{%") || page.includes("{{") || !page.includes("/static/front.js") || !page.includes('class="startup" hidden')) {
    console.error("templates/wait.html a changé : mets à jour front/build.mjs");
    process.exit(1);
}
writeFileSync(join(OUT, "index.html"), page);
writeFileSync(join(OUT, "config.js"), `window.CHATBOT_URL = ${JSON.stringify(app.origin)};\n`);

for (const f of ["theme.js", "style.css", "wait.css", "wait.js"]) copyFileSync(join(ROOT, "static", f), join(OUT, "static", f));
for (const f of ["favicon.svg", "icon-192.png"]) copyFileSync(join(ROOT, "static", "icons", f), join(OUT, "static", "icons", f));
copyFileSync(join(ROOT, "front", "front.js"), join(OUT, "static", "front.js"));
writeFileSync(join(OUT, "robots.txt"), "User-agent: *\nDisallow: /\n");

console.log(`Porte d'entrée construite dans front/dist pour ${app.origin}`);
