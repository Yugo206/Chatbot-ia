// Test de bout en bout de l'interface, dans un vrai navigateur (Playwright + Chromium).
//
// Prérequis : l'application tourne en mode démo (AI_PROVIDER=fake) avec un compte de test.
//   BASE_URL=http://localhost:8765 E2E_USER=marie E2E_PASSWORD=... node tests/e2e/ui.mjs
// Options : SCREENSHOTS=dossier (captures d'écran), PYTHON=chemin vers python (pour manage.py).
//           E2E_ADMIN + E2E_ADMIN_PASSWORD (compte d'administration) pour tester aussi la page /admin.
import { createRequire } from "node:module";
import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync } from "node:fs";
import http from "node:http";
import { fileURLToPath } from "node:url";

// require() trouve Playwright installé localement (npm) comme globalement (NODE_PATH)
const { chromium, devices } = createRequire(import.meta.url)("playwright");
const ROOT = fileURLToPath(new URL("../..", import.meta.url));

const BASE = process.env.BASE_URL || "http://localhost:8765";
const USER = process.env.E2E_USER || "marie";
const PASSWORD = process.env.E2E_PASSWORD;
const SHOTS = process.env.SCREENSHOTS;
const PYTHON = process.env.PYTHON || "python";
const ADMIN = process.env.E2E_ADMIN;
const ADMIN_PASSWORD = process.env.E2E_ADMIN_PASSWORD;
if (!PASSWORD) throw new Error("E2E_PASSWORD manquant");
if (SHOTS) mkdirSync(SHOTS, { recursive: true });

const results = [];
function check(name, ok, detail = "") {
    results.push({ name, ok });
    console.log(`${ok ? "OK  " : "FAIL"} ${name}${!ok && detail ? " -> " + detail : ""}`);
}
const credits = async (page) => Number((await page.textContent("#quota .quota-short")).trim());
const noOverflow = (page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);
const manage = (...args) => execFileSync(PYTHON, ["manage.py", ...args], { stdio: "pipe", cwd: ROOT }).toString();

async function shot(page, name) {
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png` });
}

async function login(page, { fresh = false } = {}) {
    await page.fill("#loginUsername", USER);
    await page.fill("#loginPassword", PASSWORD);
    const restored = page.waitForResponse((r) => r.url().endsWith("/conversation"));
    await page.click("#loginBtn");
    await page.waitForSelector("#app:not([hidden])");
    await restored;
    if (fresh && await page.locator(".msg").count()) {
        // Conversation d'un lancement précédent : on repart de zéro
        await page.click("#newChatBtn");
        await page.waitForSelector("#welcome:not([hidden])");
    }
}

// Le chat est libre quand le bouton Envoyer est revenu à la place de Stop. La carte d'erreur apparaît
// un peu AVANT (le flux se termine juste après) : sur une machine lente, une question envoyée entre
// les deux serait ignorée.
const idle = (page) => page.waitForSelector("#sendBtn:not([hidden])", { timeout: 20000 });

async function ask(page, text) {
    await idle(page);
    const before = await page.locator(".msg.bot").count();
    await page.fill("#msg", text);
    await page.press("#msg", "Enter");
    await page.waitForFunction((n) => {
        const bots = document.querySelectorAll(".msg.bot");
        if (bots.length <= n) return false;
        const last = bots[bots.length - 1];
        return last.querySelector(".actions, .error-card, .offer-card") !== null;
    }, before, { timeout: 20000 });
    await idle(page);
    return page.locator(".msg.bot").last();
}

// Faux hébergeur devant l'application : « asleep » = le serveur dort, l'hébergeur répond avec SA page
// (sans l'en-tête X-Chatbot-App), comme Render pendant le réveil d'un service gratuit.
function startHost(target) {
    const t = new URL(target);
    const host = { asleep: false };
    const server = http.createServer((req, res) => {
        if (host.asleep) {
            res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
            res.end("<!DOCTYPE html><html><body><h1>SERVICE WAKING UP</h1><p>Page de l'hébergeur</p></body></html>");
            return;
        }
        const up = http.request({ hostname: t.hostname, port: t.port, path: req.url, method: req.method, headers: { ...req.headers, host: t.host } }, (r) => {
            res.writeHead(r.statusCode, r.headers);
            r.pipe(res);
        });
        up.on("error", () => { res.writeHead(502); res.end("Bad Gateway"); });
        req.pipe(up);
    });
    return new Promise((resolve) => server.listen(0, "127.0.0.1", () => {
        host.url = `http://127.0.0.1:${server.address().port}`;
        host.close = () => new Promise((r) => { server.closeAllConnections(); server.close(r); });
        resolve(host);
    }));
}

// Porte d'entrée (front/) servie comme le ferait Render : fichiers de front/dist,
// /admin et /p/... réécrits vers index.html
function startFront(chatbotUrl) {
    execFileSync("node", [`${ROOT}front/build.mjs`], { env: { ...process.env, CHATBOT_URL: chatbotUrl }, stdio: "pipe" });
    const dist = `${ROOT}front/dist`;
    const types = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png", ".txt": "text/plain" };
    const server = http.createServer((req, res) => {
        let path = new URL(req.url, "http://x").pathname;
        if (path === "/" || path === "/admin" || path.startsWith("/p/")) path = "/index.html";
        if (path.includes("..")) { res.writeHead(400); res.end(); return; }
        try {
            const body = readFileSync(dist + path);
            res.writeHead(200, { "Content-Type": types[path.slice(path.lastIndexOf("."))] || "application/octet-stream" });
            res.end(body);
        } catch (_) {
            res.writeHead(404); res.end("Not found");
        }
    });
    return new Promise((resolve) => server.listen(0, "127.0.0.1", () => {
        resolve({ url: `http://127.0.0.1:${server.address().port}`, close: () => new Promise((r) => { server.closeAllConnections(); server.close(r); }) });
    }));
}

// Une vraie photo (dessinée par le navigateur) pour tester l'envoi
async function makePng(page) {
    const dataUrl = await page.evaluate(() => {
        const c = document.createElement("canvas");
        c.width = 320;
        c.height = 200;
        const g = c.getContext("2d");
        const grad = g.createLinearGradient(0, 0, 320, 200);
        grad.addColorStop(0, "#f97316");
        grad.addColorStop(1, "#2563eb");
        g.fillStyle = grad;
        g.fillRect(0, 0, 320, 200);
        g.fillStyle = "#fff";
        g.font = "bold 32px sans-serif";
        g.fillText("Photo test", 70, 110);
        return c.toDataURL("image/png");
    });
    return Buffer.from(dataUrl.split(",")[1], "base64");
}

// Attend que toutes les pièces jointes aient fini d'être vérifiées par le serveur
const attachmentsSettled = (page) => page.waitForFunction(() => !document.querySelector(".attach-chip.is-uploading"), null, { timeout: 15000 });

const browser = await chromium.launch();
const consoleErrors = [];

try {
    // ------------------------------------------------------------ écran de démarrage (base qui se réveille)
    {
        const ctx = await browser.newContext();
        const page = await ctx.newPage();
        let calls = 0;
        await page.route("**/health", (route) => {
            calls += 1;
            if (calls <= 2) {
                return route.fulfill({ status: 503, contentType: "application/json", headers: { "X-Chatbot-App": "1" }, body: JSON.stringify({ ready: false, state: "starting", message: "La base de données se réveille, encore quelques secondes..." }) });
            }
            return route.continue();
        });
        await page.goto(BASE);
        await page.waitForSelector("#startup:not([hidden])");
        const dbActive = await page.locator("#stepDb.is-active").count();
        const serverDone = await page.locator("#stepServer.is-done").count();
        check("démarrage : écran de réveil avec étapes", dbActive === 1 && serverDone === 1);
        check("démarrage : mascotte, barre de progression et astuce", await page.locator("#mascot.is-waking").count() === 1
            && await page.isVisible("#waitProgress") && (await page.textContent("#waitTip")).length > 10);
        await page.click("#playBtn");
        await page.waitForSelector("#game:not([hidden])");
        check("démarrage : mini-jeu pour patienter", await page.isVisible("#gameCanvas"));
        await shot(page, "01-demarrage");
        await page.waitForSelector("#login:not([hidden])", { timeout: 20000 });
        check("démarrage : la connexion s'affiche une fois la base prête", true);
        await ctx.close();
    }
    {
        const ctx = await browser.newContext();
        const page = await ctx.newPage();
        await page.route("**/health", (route) => route.fulfill({ status: 503, contentType: "application/json", headers: { "X-Chatbot-App": "1" }, body: JSON.stringify({ ready: false, state: "misconfigured", message: "Le chatbot n'arrive pas à se connecter à sa base de données. L'administrateur doit vérifier la configuration (DATABASE_URL)." }) }));
        await page.goto(BASE);
        await page.waitForSelector("#stepDb.is-error");
        const msg = await page.textContent("#startupMessage");
        check("démarrage : mauvaise configuration expliquée", msg.includes("vérifier la configuration") && await page.isVisible("#startupRetry"));
        await ctx.close();
    }

    // ------------------------------------------------------------ connexion
    // Service worker bloqué ici (il est testé à part plus bas) : page.route doit voir toutes les requêtes
    const context = await browser.newContext({ viewport: { width: 1280, height: 860 }, deviceScaleFactor: 2, serviceWorkers: "block", acceptDownloads: true });
    await context.grantPermissions(["clipboard-read", "clipboard-write"], { origin: BASE });
    const page = await context.newPage();
    page.on("console", (m) => { if (m.type() === "error") consoleErrors.push(m.text()); });
    page.on("pageerror", (e) => consoleErrors.push("pageerror: " + e));
    page.on("dialog", (d) => d.accept());

    await page.goto(BASE);
    await page.waitForSelector("#login:not([hidden])");
    check("icône du site déclarée", await page.locator('link[rel="icon"][type="image/svg+xml"]').count() === 1
        && await page.locator('link[rel="manifest"]').count() === 1);
    await shot(page, "02-connexion");

    await page.click("#loginBtn");
    check("connexion : champ vide expliqué", (await page.textContent("#loginError")).includes("nom d'utilisateur"));

    await page.fill("#loginUsername", USER);
    await page.fill("#loginPassword", "mauvais-mot-de-passe");
    await page.click("#loginBtn");
    await page.waitForFunction(() => !document.getElementById("loginError").hidden && document.getElementById("loginError").textContent.includes("incorrect"));
    check("connexion : mauvais mot de passe en français clair", (await page.textContent("#loginError")) === "Nom d'utilisateur ou mot de passe incorrect.");

    await page.click("#togglePassword");
    check("connexion : afficher le mot de passe", await page.getAttribute("#loginPassword", "type") === "text");
    await page.click("#togglePassword");

    await login(page, { fresh: true });
    check("accueil : salutation personnalisée", (await page.textContent("#welcomeTitle")).includes(USER));
    check("accueil : 4 suggestions", await page.locator(".suggestion").count() === 4);
    check("accueil : badge mode démo", await page.isVisible("#demoBadge"));
    const quota0 = await page.textContent("#quota");
    check("crédits affichés", /\d+ crédits?/.test(quota0), quota0);
    await shot(page, "03-accueil");

    // ------------------------------------------------------------ conversation normale
    await page.click(".suggestion >> nth=0");
    await page.waitForSelector(".msg.bot .actions", { timeout: 20000 });
    check("suggestion : envoyée en un clic", await page.locator(".msg.user").count() === 1 && await page.isHidden("#welcome"));
    const quota1 = await page.textContent("#quota");
    check("quota décrémenté après la réponse", quota1 !== quota0, `${quota0} -> ${quota1}`);

    const codeMsg = await ask(page, "Montre-moi du code #code");
    const codeText = await codeMsg.locator(".content").innerText();
    check("code : '<', '>' et '&&' affichés correctement", codeText.includes("age >= 18 and age < 130") && codeText.includes("if (a && b)"));
    check("code : en-tête avec langage + bouton Copier", await codeMsg.locator(".codeblock-head").count() === 3 && (await codeMsg.locator(".codeblock-head span").first().textContent()) === "python");
    check("code : tableau affiché", await codeMsg.locator(".table-wrap table").count() === 1);
    await codeMsg.locator(".copy-code").first().click();
    const clip = await page.evaluate(() => navigator.clipboard.readText());
    check("code : copie dans le presse-papiers", clip.includes("def est_majeur(age):"), clip);
    check("lien externe sécurisé", (await codeMsg.locator("a").first().getAttribute("rel")) === "noopener noreferrer nofollow");
    await shot(page, "04-code");

    // ------------------------------------------------------------ impression d'une réponse
    await page.evaluate(() => { window.__prints = 0; window.print = () => { window.__prints += 1; }; });
    await codeMsg.locator(".actions button:has-text('Imprimer')").click();
    await page.waitForSelector("#selectionBar:not([hidden])");
    check("imprimer : choix des messages, question + réponse cochées",
        (await page.textContent("#selectionCount")) === "2 messages sélectionnés" && await page.locator(".msg.is-selected").count() === 2
        && await page.isHidden("#composer"));
    await shot(page, "04b-selection-impression");
    await page.click("#selPrintBtn");
    const printed = await page.evaluate(() => {
        const area = document.getElementById("printArea");
        return {
            prints: window.__prints,
            printing: document.body.classList.contains("printing"),
            title: document.title,
            header: area.querySelector(".print-header")?.innerText || "",
            sections: area.querySelectorAll(".print-exchange").length,
            question: area.querySelector(".print-question")?.innerText || "",
            codeLabels: [...area.querySelectorAll(".codeblock-head span")].map((s) => s.textContent),
            copyButtonsVisible: [...area.querySelectorAll(".copy-code")].length,
            tables: area.querySelectorAll("table").length,
            urlLinks: area.querySelectorAll("a.print-url").length,
        };
    });
    check("impression : lancée depuis la réponse", printed.prints === 1 && printed.printing
        && await page.isHidden("#selectionBar") && await page.isVisible("#composer"));
    check("impression : en-tête avec date et compte", printed.header.includes("Chatbot Pro") && printed.header.includes("Imprimé le") && printed.header.includes(USER), printed.header);
    check("impression : la question accompagne la réponse", printed.sections === 1 && printed.question.includes("#code"), printed.question);
    check("impression : code et tableaux mis en page", printed.codeLabels[0] === "python" && printed.tables === 1, JSON.stringify(printed));
    check("impression : adresse des liens écrite sur papier", printed.urlLinks >= 1);
    check("impression : nom du PDF proposé", printed.title.startsWith("Chatbot Pro - Question et réponse du "), printed.title);
    await page.emulateMedia({ media: "print" });
    const layout = await page.evaluate(() => ({
        appHidden: getComputedStyle(document.getElementById("app")).display === "none",
        areaShown: getComputedStyle(document.getElementById("printArea")).display === "block",
        bg: getComputedStyle(document.body).backgroundColor,
        copyHidden: [...document.querySelectorAll("#printArea .copy-code")].every((b) => getComputedStyle(b).display === "none"),
        preWraps: getComputedStyle(document.querySelector("#printArea pre")).whiteSpace,
    }));
    check("impression : seule la mise en page imprimable apparaît, sur fond blanc",
        layout.appHidden && layout.areaShown && layout.bg === "rgb(255, 255, 255)" && layout.copyHidden && layout.preWraps === "pre-wrap", JSON.stringify(layout));
    if (SHOTS) await page.pdf({ path: `${SHOTS}/impression-reponse.pdf`, preferCSSPageSize: true });
    await page.emulateMedia({ media: null });
    await page.evaluate(() => window.dispatchEvent(new Event("afterprint")));
    check("impression : tout est remis en place après", await page.evaluate(() =>
        !document.body.classList.contains("printing") && document.title === "Chatbot Pro" && document.getElementById("printArea").childElementCount === 0));

    // ------------------------------------------------------------ erreurs de l'IA
    const credit = await ask(page, "test #erreur-credit");
    check("erreur crédit : titre clair", (await credit.locator(".error-card strong").textContent()) === "Crédit épuisé");
    const creditText = await credit.locator(".error-card p").textContent();
    check("erreur crédit : explication + non décompté", creditText.includes("n'a plus de crédit") && creditText.includes("pas été décompté"));
    check("erreur crédit : pas de bouton Réessayer inutile", await credit.locator("text=Réessayer").count() === 0);

    const busy = await ask(page, "test #erreur-surcharge");
    check("erreur surcharge : bouton Réessayer", await busy.locator(".error-card button:has-text('Réessayer')").count() === 1);
    const botsBefore = await page.locator(".msg.bot").count();
    await busy.locator(".error-card button:has-text('Réessayer')").click();
    await page.waitForFunction(() => document.querySelectorAll(".msg.bot .error-card").length >= 2);
    check("réessayer : remplace la réponse sans dupliquer la question",
        await page.locator(".msg.bot").count() === botsBefore && await page.locator(".msg.user").count() === 4);

    const cut = await ask(page, "test #erreur-coupure");
    check("coupure en plein milieu : début gardé + explication",
        (await cut.locator(".content").innerText()).length > 0 && (await cut.locator(".error-card p").textContent()).startsWith("La réponse a été interrompue"));

    const longMsg = await ask(page, "test #long");
    check("réponse trop longue signalée", (await longMsg.locator(".notice-line").textContent()).includes("trop longue"));
    await shot(page, "05-erreurs");

    // ------------------------------------------------------------ bouton Stop
    await page.fill("#msg", "réponds lentement #lent");
    await page.press("#msg", "Enter");
    await page.waitForFunction(() => {
        const last = [...document.querySelectorAll(".msg.bot")].pop();
        return last && last.querySelector(".content").textContent.length > 20;
    });
    check("Stop : bouton visible pendant la réponse", await page.isVisible("#stopBtn"));
    await page.click("#stopBtn");
    await page.waitForSelector("#sendBtn:not([hidden])");
    const stopped = page.locator(".msg.bot").last();
    check("Stop : réponse arrêtée, texte conservé", (await stopped.locator(".notice-line").textContent()).includes("arrêté"));

    // ------------------------------------------------------------ impression de toute la conversation
    await page.click("#userBtn");
    await page.click("#menuPrintBtn");
    await page.waitForSelector("#selectionBar:not([hidden])");
    // 2 réponses ne sont que des erreurs (crédit, surcharge) : ni elles ni leurs questions ne sont cochées
    check("menu Imprimer : tous les messages cochés, sauf les erreurs sans réponse",
        await page.locator(".msg.is-selected").count() === await page.locator(".msg").count() - 4
        && await page.locator(".msg.is-unselectable").count() === 2);
    await page.click("#selPrintBtn");
    const conv = await page.evaluate(() => ({
        prints: window.__prints,
        sections: document.querySelectorAll("#printArea .print-exchange").length,
        labels: [...document.querySelectorAll("#printArea .print-question .print-label")].map((l) => l.textContent),
        notes: [...document.querySelectorAll("#printArea .print-note")].map((n) => n.textContent),
        errorCards: document.querySelectorAll("#printArea .error-card").length,
        bots: document.querySelectorAll(".msg.bot").length,
    }));
    // 7 réponses affichées dont 2 simples erreurs (crédit, surcharge) : elles ne sont pas imprimées
    check("impression conversation : toutes les vraies réponses, numérotées", conv.prints === 2 && conv.sections === conv.bots - 2 && conv.labels[0] === "Question 1", JSON.stringify(conv));
    check("impression conversation : réponses coupées/arrêtées signalées", conv.notes.some((n) => n.includes("interrompue")) && conv.notes.some((n) => n.includes("arrêté")) && conv.errorCards === 0, conv.notes.join(" | "));
    if (SHOTS) await page.pdf({ path: `${SHOTS}/impression-conversation.pdf`, preferCSSPageSize: true });
    await page.evaluate(() => window.dispatchEvent(new Event("afterprint")));
    await page.evaluate(() => window.dispatchEvent(new Event("beforeprint")));
    check("Ctrl+P : la conversation est mise en page automatiquement",
        await page.evaluate(() => document.body.classList.contains("printing") && document.querySelectorAll("#printArea .print-exchange").length > 1));
    await page.evaluate(() => window.dispatchEvent(new Event("afterprint")));
    await page.click("#userBtn");
    await page.click("#menuPrintBtn");
    await page.locator(".msg.user", { hasText: "#erreur-credit" }).locator(".msg-check").check();
    await page.click("#selPrintBtn");
    check("impression : une question cochée sans réponse est signalée", await page.evaluate(() =>
        [...document.querySelectorAll("#printArea .print-note")].some((n) => n.textContent.startsWith("Pas de réponse"))));
    await page.evaluate(() => window.dispatchEvent(new Event("afterprint")));

    // ------------------------------------------------------------ copier une sélection de messages
    await page.click("#userBtn");
    await page.click("#menuCopyBtn");
    await page.waitForSelector("#selectionBar:not([hidden])");
    await page.click("#selectAllBtn");   // les questions sans réponse n'étaient pas cochées : on coche tout
    check("sélection : tout sélectionner", await page.locator(".msg.is-selected").count() === await page.locator(".msg").count() - 2
        && (await page.textContent("#selectAllBtn")) === "Tout désélectionner");
    await page.click("#selectAllBtn");
    check("sélection : tout désélectionner", (await page.textContent("#selectionCount")) === "Aucun message sélectionné" && await page.isDisabled("#selCopyBtn"));
    await page.locator(".msg.user").first().click();                // un clic sur le message le coche
    await page.locator(".msg.bot").first().locator(".msg-check").check();
    check("sélection : un clic coche le message", (await page.textContent("#selectionCount")) === "2 messages sélectionnés");
    await page.click("#selCopyBtn");
    const copied = await page.evaluate(() => navigator.clipboard.readText());
    check("copier la sélection : question et réponse, dans l'ordre", copied.startsWith("Toi :\n") && copied.includes("\n\nChatbot Pro :\n") && copied.includes("internet"), copied.slice(0, 120));
    check("copier la sélection : retour à la saisie", await page.isHidden("#selectionBar") && await page.locator(".msg-check").count() === 0);

    await page.locator(".msg.user").first().hover();
    await page.locator(".msg.user").first().locator(".mini-action[aria-label='Copier ce message']").click();
    check("copier un message envoyé", (await page.evaluate(() => navigator.clipboard.readText())).includes("internet"));

    // Échap annule la sélection
    await page.click("#userBtn");
    await page.click("#menuShareBtn");
    await page.waitForSelector("#selectionBar:not([hidden])");
    await page.keyboard.press("Escape");
    check("Échap : quitte la sélection", await page.isHidden("#selectionBar") && !await page.evaluate(() => document.body.classList.contains("is-selecting")));

    // ------------------------------------------------------------ partager
    const codeBot = page.locator(".msg.bot").nth(1);   // (codeMsg = « la dernière réponse », qui a changé depuis)
    await codeBot.locator(".actions button:has-text('Partager')").click();
    await page.click("#selShareBtn");
    await page.waitForSelector("#shareDialog[open]");
    check("partage : fenêtre avec le nombre de messages", (await page.textContent("#shareSummary")).startsWith("2 messages"));
    await shot(page, "04c-partage");
    const downloadPromise = page.waitForEvent("download");
    await page.click("#shareDownloadBtn");
    const download = await downloadPromise;
    const md = readFileSync(await download.path(), "utf-8");
    check("partage : téléchargement en .md avec la question et la réponse",
        /^chatbot-conversation-\d{4}-\d{2}-\d{2}\.md$/.test(download.suggestedFilename()) && md.includes("**Toi :**") && md.includes("#code") && md.includes("def est_majeur"),
        download.suggestedFilename());
    check("partage : fenêtre fermée et sélection terminée", !await page.evaluate(() => document.getElementById("shareDialog").open) && await page.isHidden("#selectionBar"));
    await codeBot.locator(".actions button:has-text('Partager')").click();
    await page.click("#selShareBtn");
    await page.click("#shareCopyBtn");
    check("partage : copier le texte", (await page.evaluate(() => navigator.clipboard.readText())).includes("Chatbot Pro :"));

    // ------------------------------------------------------------ lien public (URL courte, 30 jours)
    await codeBot.locator(".actions button:has-text('Partager')").click();
    await page.click("#selShareBtn");
    await page.waitForSelector("#shareDialog[open]");
    await page.click("#shareLinkBtn");
    await page.waitForSelector("#shareLinkResult:not([hidden])");
    const shareUrl = await page.inputValue("#shareLinkUrl");
    check("lien public : URL courte", new RegExp(`^${BASE}/p/[A-Za-z0-9]{8}$`).test(shareUrl), shareUrl);
    check("lien public : nombre de messages et date de fin indiqués", /^2 messages · valable jusqu'au/.test(await page.textContent("#shareLinkNote")),
        await page.textContent("#shareLinkNote"));
    await page.click("#shareLinkCopyBtn");
    check("lien public : copié en un clic", (await page.evaluate(() => navigator.clipboard.readText())) === shareUrl);
    await shot(page, "04d-lien-public");
    await page.click("#shareCloseBtn");
    {
        // Ouvert par quelqu'un qui n'a pas de compte
        const visitor = await browser.newContext({ serviceWorkers: "block" });
        const pub = await visitor.newPage();
        pub.on("pageerror", (e) => consoleErrors.push("pageerror lien public: " + e));
        pub.on("console", (m) => { if (m.type() === "error") consoleErrors.push("lien public: " + m.text()); });
        const resp = await pub.goto(shareUrl);
        check("page publique : ouverte sans compte, non indexée", resp.status() === 200 && (resp.headers()["x-robots-tag"] || "").includes("noindex"));
        const shared = await pub.locator("#shareMessages").innerText();
        check("page publique : question et réponse mises en forme", shared.includes("#code") && shared.includes("def est_majeur")
            && await pub.locator("#shareMessages .msg").count() === 2 && await pub.locator("#shareMessages pre").count() >= 1);
        check("page publique : rien d'autre de la conversation", !shared.includes("#erreur") && !shared.includes("#long") && !shared.includes("#lent"));
        await shot(pub, "11-page-publique");
        await visitor.close();
    }
    await page.click("#userBtn");
    await page.click("#menuLinksBtn");
    await page.waitForSelector("#linksDialog[open] .link-item");
    const myLink = page.locator("#linksList .link-item").filter({ has: page.locator(`a[href="${shareUrl}"]`) });
    check("mes liens publics : le lien est listé avec sa date de fin", await myLink.count() === 1 && (await myLink.innerText()).includes("expire le"));
    await shot(page, "04e-mes-liens");
    await myLink.locator("button.danger").click();   // confirmation acceptée
    await page.waitForFunction((url) => !document.querySelector(`#linksList a[href="${url}"]`), shareUrl);
    await page.click("#linksCloseBtn");
    const gone = await page.request.get(shareUrl);
    check("mes liens publics : supprimé, le lien ne marche plus", gone.status() === 404);

    // ------------------------------------------------------------ pièces jointes (contre des crédits)
    check("pièces jointes : bouton trombone + aide", await page.isVisible("#attachBtn"));
    const png = await makePng(page);
    const creditsBefore = Number((await page.textContent("#quota .quota-short")).trim());
    await page.setInputFiles("#fileInput", [
        { name: "photo.png", mimeType: "image/png", buffer: png },
        { name: "notes.txt", mimeType: "text/plain", buffer: Buffer.from("Mes notes de cours : 1/2 + 1/4 = 3/4.\nÀ réviser pour jeudi.", "utf-8") },
        { name: "programme.exe", mimeType: "application/octet-stream", buffer: Buffer.from([0x4d, 0x5a, 0x90, 0x00, 0x03, 0x00, 0x00, 0x00]) },
    ]);
    await attachmentsSettled(page);
    const chips = await page.$$eval(".attach-chip", (els) => els.map((e) => ({ cls: e.className, name: e.querySelector(".attach-name").textContent, meta: e.querySelector(".attach-meta").textContent })));
    check("pièces jointes : photo et texte acceptés", chips.filter((c) => c.cls.includes("is-ready")).length === 2 && chips[0].meta === "1 crédit", JSON.stringify(chips));
    const exe = chips.find((c) => c.name === "programme.exe");
    check("pièces jointes : fichier refusé avec une explication claire", exe && exe.cls.includes("is-error") && /format|pris en charge/i.test(exe.meta), exe && exe.meta);
    check("pièces jointes : coût affiché avant l'envoi", (await page.textContent("#costHint")) === "Coût de ce message : 3 crédits", await page.textContent("#costHint"));
    await shot(page, "08-pieces-jointes");
    await page.locator(".attach-chip.is-error .attach-remove").click();
    check("pièces jointes : retirer un fichier", await page.locator(".attach-chip").count() === 2);

    const withFiles = await ask(page, "Que vois-tu ?");
    check("pièces jointes : l'IA les reçoit", (await withFiles.locator(".content").innerText()).includes("J'ai bien reçu 1 photo et 1 fichier"));
    const sent = page.locator(".msg.user").last();
    check("pièces jointes : vignette et nom affichés dans la conversation",
        await sent.locator(".msg-thumb img").count() === 1 && (await sent.locator(".msg-file").textContent()).includes("notes.txt"));
    check("pièces jointes : plateau vidé après l'envoi", await page.isHidden("#attachTray") && await page.isHidden("#costHint"));
    const creditsAfter = Number((await page.textContent("#quota .quota-short")).trim());
    check("pièces jointes : 3 crédits décomptés", creditsBefore - creditsAfter === 3, `${creditsBefore} -> ${creditsAfter}`);
    await shot(page, "09-reponse-pieces-jointes");

    // Une photo seule, sans texte : c'est permis
    await page.setInputFiles("#fileInput", [{ name: "seule.png", mimeType: "image/png", buffer: png }]);
    await attachmentsSettled(page);
    check("photo seule : on peut envoyer sans texte", await page.isEnabled("#sendBtn"));
    const before = await page.locator(".msg.bot").count();
    await page.click("#sendBtn");
    await page.waitForFunction((n) => {
        const bots = document.querySelectorAll(".msg.bot");
        return bots.length > n && bots[bots.length - 1].querySelector(".actions, .error-card") !== null;
    }, before, { timeout: 20000 });
    check("photo seule : réponse reçue", (await page.locator(".msg.bot").last().locator(".content").innerText()).includes("J'ai bien reçu 1 photo"));

    // Coller une capture d'écran dans la zone de saisie
    await page.evaluate(async (b64) => {
        const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
        const data = new DataTransfer();
        data.items.add(new File([bytes], "image.png", { type: "image/png" }));
        document.getElementById("msg").dispatchEvent(new ClipboardEvent("paste", { clipboardData: data, bubbles: true, cancelable: true }));
    }, png.toString("base64"));
    await attachmentsSettled(page);
    check("coller une capture d'écran : ajoutée en pièce jointe", /^capture-[\d-]+\.png$/.test(await page.textContent(".attach-chip .attach-name")));
    await page.locator(".attach-chip .attach-remove").click();

    // ------------------------------------------------------------ erreurs réseau et hébergeur (simulées)
    await page.route("**/stream", (route) => route.fulfill({ status: 429, contentType: "application/json", headers: { "Retry-After": "3" }, body: JSON.stringify({ error: "Tu envoies des messages trop vite. Réessaie dans 3 secondes.", code: "user_rate_limited", retry_after: 3 }) }));
    const rate = await ask(page, "trop vite");
    check("trop de messages : délai affiché sur le bouton", (await rate.locator(".error-card button").textContent()).includes("Réessayer dans"));
    await page.unroute("**/stream");

    await page.route("**/stream", (route) => route.fulfill({ status: 502, contentType: "text/html", body: "<html><body>Bad Gateway</body></html>" }));
    const gateway = await ask(page, "hébergeur en panne");
    check("page 502 de l'hébergeur traduite", (await gateway.locator(".error-card p").textContent()).includes("en train de démarrer"));
    await page.unroute("**/stream");

    await page.route("**/stream", (route) => route.abort("connectionreset"));
    const net = await ask(page, "réseau coupé");
    check("serveur injoignable expliqué", (await net.locator(".error-card p").textContent()).includes("Impossible de joindre le serveur"));
    await page.unroute("**/stream");

    await context.setOffline(true);
    await page.waitForSelector("#offlineBanner:not([hidden])");
    const off = await ask(page, "hors ligne");
    check("hors ligne : bandeau + message clair", (await off.locator(".error-card strong").textContent()) === "Pas de connexion internet");
    await context.setOffline(false);
    await page.waitForSelector("#offlineBanner", { state: "hidden" });

    // ------------------------------------------------------------ saisie
    await page.fill("#msg", "ligne 1");
    await page.press("#msg", "Shift+Enter");
    await page.type("#msg", "ligne 2");
    check("Maj+Entrée : retour à la ligne sans envoyer", (await page.inputValue("#msg")) === "ligne 1\nligne 2");
    const max = await page.$eval("#msg", (e) => e.maxLength);
    await page.fill("#msg", "x".repeat(Math.floor(max * 0.9)));
    check("compteur de caractères proche de la limite", (await page.textContent("#counter")).includes(`/ ${max}`));
    await page.fill("#msg", "");

    // ------------------------------------------------------------ résumé automatique des longues conversations
    // Au-delà de MAX_CONTEXT_MESSAGES (10 par défaut) messages gardés, le début est résumé.
    // (Les réponses en erreur, coupées ou arrêtées ne sont pas gardées : on complète avec quelques questions.)
    let extra = 0;
    while (extra < 4 && await page.locator("#messages .summary-divider").count() === 0) {
        extra += 1;
        await ask(page, `Question supplémentaire ${extra}`);
    }
    const divider = page.locator("#messages .summary-divider");
    check("résumé automatique : repère affiché dans la conversation", await divider.count() === 1, `${extra} question(s) en plus`);
    await divider.locator("summary").click();
    check("résumé automatique : le résumé se lit en touchant le repère", (await divider.locator("p").innerText()).startsWith("Résumé (démo)"));
    await shot(page, "05c-resume");

    // ------------------------------------------------------------ rechargement : conversation conservée
    const countBefore = await page.locator(".msg.user").count();
    await page.reload();
    await page.waitForSelector("#app:not([hidden])");
    await page.waitForFunction(() => document.querySelectorAll(".msg.user").length > 0);
    const restored = await page.locator(".msg.user").count();
    check("rechargement : la conversation réapparaît", restored >= 2 && restored <= countBefore, `${restored}/${countBefore}`);
    check("rechargement : le repère du résumé est remis à sa place", await page.locator("#messages .summary-divider").count() === 1
        && await page.evaluate(() => document.querySelector(".summary-divider").previousElementSibling?.classList.contains("msg")));

    // ------------------------------------------------------------ nouvelle conversation
    await page.click("#newChatBtn");
    await page.waitForSelector("#welcome:not([hidden])");
    check("nouvelle conversation : tout est remis à zéro", await page.locator(".msg").count() === 0);

    // ------------------------------------------------------------ modifier une question et la renvoyer
    await ask(page, "Première question");
    await ask(page, "Deuxième question");
    const creditsBeforeEdit = await credits(page);
    const firstQuestion = page.locator(".msg.user").first();
    await firstQuestion.hover();
    await firstQuestion.locator(".edit-action").click();
    check("modifier : la question revient dans la saisie", (await page.inputValue("#msg")) === "Première question"
        && await page.isVisible("#editBanner") && await firstQuestion.evaluate((n) => n.classList.contains("is-editing")));
    await page.keyboard.press("Escape");
    check("modifier : Échap annule", await page.isHidden("#editBanner") && (await page.inputValue("#msg")) === "");
    await firstQuestion.hover();
    await firstQuestion.locator(".edit-action").click();
    await page.fill("#msg", "Question modifiée");
    await shot(page, "05b-modifier");
    await page.press("#msg", "Enter");   // confirmation acceptée
    await page.waitForFunction(() => document.querySelectorAll(".msg.bot").length === 1 && !document.querySelector(".is-replaced")
        && document.querySelector(".msg.bot .actions"), null, { timeout: 20000 });
    const questions = await page.locator(".msg.user .bubble").allTextContents();
    check("modifier : la suite est remplacée par la nouvelle réponse", questions.length === 1 && questions[0] === "Question modifiée", JSON.stringify(questions));
    check("modifier : coûte 1 crédit, comme une question", creditsBeforeEdit - await credits(page) === 1);
    await page.reload();
    await page.waitForSelector("#app:not([hidden])");
    await page.waitForSelector(".msg.user");
    check("modifier : gardé après rechargement", JSON.stringify(await page.locator(".msg.user .bubble").allTextContents()) === '["Question modifiée"]'
        && await page.locator(".msg.bot").count() === 1);

    // ------------------------------------------------------------ quota épuisé
    manage("set-credits", USER, "0");
    await page.reload();
    await page.waitForSelector("#app:not([hidden])");
    check("plus de crédits : saisie bloquée avec explication", await page.isDisabled("#msg")
        && (await page.getAttribute("#msg", "placeholder")).includes("plus de crédits"));

    // ------------------------------------------------------------ recharger : packs et code prépayé
    await page.click("#quota");
    await page.waitForSelector("#creditsDialog[open]");
    const packs = await page.locator("#packList .pack").allInnerTexts();
    check("recharger : les 3 packs avec leur prix", packs.length === 3 && packs[0].includes("100 crédits") && packs[0].includes("1 €")
        && packs[1].includes("550 crédits") && packs[1].includes("5 €") && /1\s200 crédits/.test(packs[2]) && packs[2].includes("10 €"), JSON.stringify(packs));
    await page.click(".pack[data-pack='classique']");
    check("recharger : comment payer (en main propre, avec son identifiant)", (await page.textContent("#packHowto")).includes(`« ${USER} »`));
    await shot(page, "12-recharger");
    const generated = manage("generate-codes", "decouverte", "--count", "1").match(/[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}/)[0];
    await page.fill("#codeInput", "ABCD-EFGH-JKMN");
    await page.click("#codeBtn");
    await page.waitForSelector("#codeMessage.warn:not([hidden])");
    check("code inconnu : refusé avec une explication", (await credits(page)) === 0 && (await page.textContent("#codeMessage")).length > 10);
    await page.fill("#codeInput", generated.toLowerCase().replaceAll("-", " "));   // tapé en minuscules, avec des espaces
    await page.click("#codeBtn");
    await page.waitForFunction(() => document.getElementById("codeMessage").textContent.startsWith("Code accepté"));
    check("code prépayé : crédits ajoutés tout de suite", await credits(page) === 100 && (await page.textContent("#creditsBalance")).includes("100 crédits"));
    await page.fill("#codeInput", generated);
    await page.click("#codeBtn");
    await page.waitForSelector("#codeMessage.warn:not([hidden])");
    check("code prépayé : utilisable une seule fois", await credits(page) === 100 && (await page.textContent("#codeMessage")).includes("déjà"),
        await page.textContent("#codeMessage"));
    await page.click("#creditsCloseBtn");
    check("code prépayé : on peut de nouveau écrire", await page.isEnabled("#msg"));

    // Pas assez de crédits pour les pièces jointes : on le dit AVANT d'envoyer
    manage("set-credits", USER, "2");
    await page.reload();
    await page.waitForSelector("#app:not([hidden])");
    await page.setInputFiles("#fileInput", [
        { name: "a.png", mimeType: "image/png", buffer: png },
        { name: "b.png", mimeType: "image/png", buffer: png },
    ]);
    await attachmentsSettled(page);
    await page.fill("#msg", "deux photos");
    check("pas assez de crédits : coût en rouge et envoi bloqué", await page.isDisabled("#sendBtn")
        && await page.locator("#costHint.is-over").count() === 1 && (await page.textContent("#costHint")).includes("il t'en reste 2"));
    await page.locator(".attach-chip .attach-remove").first().click();
    check("pas assez de crédits : en retirant une photo, on peut envoyer", await page.isEnabled("#sendBtn"));
    await page.locator(".attach-chip .attach-remove").first().click();
    await page.fill("#msg", "");
    manage("set-credits", USER, "50");

    // ------------------------------------------------------------ recherche sur internet (+1 crédit, avec accord)
    await page.reload();
    await page.waitForSelector("#app:not([hidden])");
    const lastBotDone = () => page.waitForFunction(() => {
        const bots = document.querySelectorAll(".msg.bot");
        return bots.length && bots[bots.length - 1].querySelector(".actions, .error-card");
    }, null, { timeout: 20000 }).then(() => idle(page));
    let balance = await credits(page);
    const offered = await ask(page, "Le prix du pain aujourd'hui #internet");
    check("recherche : l'IA demande d'abord la permission, sans rien décompter", await offered.locator(".offer-card").count() === 1
        && await credits(page) === balance && (await offered.locator(".offer-card").innerText()).includes("+1 crédit"));
    await shot(page, "14-proposition-recherche");
    await offered.locator(".offer-card button:has-text('Oui')").click();
    await lastBotDone();
    const searched = page.locator(".msg.bot").last();
    check("recherche acceptée : réponse avec ses sources, 2 crédits", await searched.locator(".sources li").count() === 2
        && balance - await credits(page) === 2 && await page.locator(".offer-card").count() === 0);
    const sourceLink = searched.locator(".sources a").first();
    check("recherche : les sources s'ouvrent dans un nouvel onglet, sans fuite d'adresse",
        await sourceLink.getAttribute("target") === "_blank" && await sourceLink.getAttribute("rel") === "noopener noreferrer nofollow");
    await shot(page, "14b-sources");
    balance = await credits(page);
    const offered2 = await ask(page, "La météo de demain #internet");
    await offered2.locator(".offer-card button:has-text('Non')").click();
    await lastBotDone();
    check("recherche refusée : réponse sans internet, 1 crédit", balance - await credits(page) === 1
        && await page.locator(".msg.bot").last().locator(".sources").count() === 0);
    await page.click("#searchToggle");
    check("bouton Internet : activé, le coût s'affiche avant l'envoi", await page.getAttribute("#searchToggle", "aria-pressed") === "true"
        && (await page.textContent("#costHint")).includes("2 crédits"));
    balance = await credits(page);
    const direct = await ask(page, "Les actualités du jour");
    check("bouton Internet : recherche directe, sans question, 2 crédits", await direct.locator(".sources li").count() === 2
        && balance - await credits(page) === 2);
    await page.click("#searchToggle");
    check("bouton Internet : se désactive", await page.getAttribute("#searchToggle", "aria-pressed") === "false" && await page.isHidden("#costHint"));

    // ------------------------------------------------------------ images créées par l'IA (5 crédits)
    await page.click("#imageToggle");
    check("bouton Image : coût affiché, pièces jointes désactivées", await page.getAttribute("#imageToggle", "aria-pressed") === "true"
        && (await page.textContent("#costHint")).includes("5 crédits") && await page.isDisabled("#attachBtn"));
    balance = await credits(page);
    const drawn = await ask(page, "Un phare au coucher du soleil, style aquarelle");
    const drawnWidth = await drawn.locator(".gen-image img").evaluate((img) => (img.complete ? img.naturalWidth
        : new Promise((resolve) => { img.onload = () => resolve(img.naturalWidth); img.onerror = () => resolve(0); })));
    check("image : créée et affichée, 5 crédits", drawnWidth > 0 && balance - await credits(page) === 5, `largeur ${drawnWidth}`);
    check("image : bouton Télécharger + question marquée « Demande d'image »",
        (await drawn.locator("a:has-text('Télécharger')").getAttribute("href")).endsWith("?download=1")
        && await page.locator(".msg.user").last().locator(".msg-tag").count() === 1);
    await shot(page, "15-image");
    balance = await credits(page);
    const refusedImage = await ask(page, "Un dragon #erreur-image");
    check("image refusée par le filtre : explication claire, rien décompté",
        (await refusedImage.locator(".error-card strong").textContent()) === "Image refusée" && await credits(page) === balance);
    await page.click("#imageToggle");
    await page.reload();
    await page.waitForSelector("#app:not([hidden])");
    await page.waitForSelector(".gen-image img");
    check("image : toujours là après rechargement", await page.locator(".gen-image img").evaluate((img) => (img.complete ? img.naturalWidth > 0
        : new Promise((resolve) => { img.onload = () => resolve(true); img.onerror = () => resolve(false); }))));

    // ------------------------------------------------------------ historique de ses crédits
    await page.click("#userBtn");
    await page.click("#menuHistoryBtn");
    await page.waitForSelector("#historyDays table");
    const today = await page.locator("#historyDays tbody tr").first().innerText();
    check("historique : consommation du jour, avec recherches et images", today.includes("avec internet") && today.includes("image"), today);
    check("historique : le code prépayé apparaît", (await page.locator("#historyLog").innerText()).includes("Code prépayé"));
    await shot(page, "16-historique");
    await page.click("#historyCloseBtn");

    // ------------------------------------------------------------ mon compte : style des réponses
    await page.click("#userBtn");
    await page.click("#menuAccountBtn");
    await page.waitForSelector("#accountDialog[open]");
    // Choisit un réglage et attend qu'il soit enregistré (rien à attendre s'il était déjà choisi)
    const pickStyle = async (selector) => {
        if (await page.getAttribute(selector, "aria-checked") === "true") return;
        const saved = page.waitForResponse((r) => r.url().endsWith("/account/style") && r.ok());
        await page.click(selector);
        await saved;
    };
    await pickStyle("#lengthOptions [data-length='court']");
    await pickStyle("#toneOptions [data-tone='vous']");
    await shot(page, "17-mon-compte");
    await page.reload();
    await page.waitForSelector("#app:not([hidden])");
    await page.click("#userBtn");
    await page.click("#menuAccountBtn");
    check("style : gardé dans le compte (après rechargement)",
        await page.getAttribute("#lengthOptions [data-length='court']", "aria-checked") === "true"
        && await page.getAttribute("#toneOptions [data-tone='vous']", "aria-checked") === "true");
    await pickStyle("#lengthOptions [data-length='normal']");
    await pickStyle("#toneOptions [data-tone='tu']");

    // ------------------------------------------------------------ mon compte : changer son mot de passe
    // Sans le nom d'utilisateur dedans (le serveur le refuserait, à juste titre)
    const NEW_PASSWORD = ["Phrase-secrete-du-test-42", "Autre-phrase-secrete-99"].find((p) => !p.toLowerCase().includes(USER.toLowerCase()));
    await page.fill("#currentPassword", "pas-le-bon-mot-de-passe");
    await page.fill("#newPassword", NEW_PASSWORD);
    await page.fill("#confirmPassword", NEW_PASSWORD + "x");
    await page.click("#passwordBtn");
    check("mot de passe : les deux saisies doivent être identiques", (await page.textContent("#passwordMessage")).includes("identiques"));
    await page.fill("#confirmPassword", NEW_PASSWORD);
    await page.click("#passwordBtn");
    await page.waitForFunction(() => document.getElementById("passwordMessage").textContent.includes("actuel"));
    check("mot de passe : l'actuel est vérifié", true);
    await page.fill("#currentPassword", PASSWORD);
    await page.fill("#newPassword", NEW_PASSWORD);
    await page.fill("#confirmPassword", NEW_PASSWORD);
    await page.click("#passwordBtn");
    await page.waitForFunction(() => document.getElementById("passwordMessage").textContent.startsWith("Mot de passe changé"));
    const other = await browser.newContext({ serviceWorkers: "block" });
    const otherPage = await other.newPage();
    await otherPage.goto(BASE + "/");
    await otherPage.fill("#loginUsername", USER);
    await otherPage.fill("#loginPassword", NEW_PASSWORD);
    await otherPage.click("#loginBtn");
    const otherOk = await otherPage.waitForSelector("#app:not([hidden])", { timeout: 10000 }).then(() => true, () => false);
    await other.close();
    await page.click("#accountCloseBtn");
    check("mot de passe changé : on reste connecté ici, le nouveau fonctionne ailleurs",
        otherOk && (await page.evaluate(() => fetch("/me").then((r) => r.json()))).logged === true);
    // On remet le mot de passe du test pour la suite
    execFileSync(PYTHON, ["manage.py", "set-password", USER, "--password-env", "E2E_PASSWORD"],
        { stdio: "pipe", cwd: ROOT, env: { ...process.env, E2E_PASSWORD: PASSWORD } });
    await page.reload();
    await page.waitForSelector("#login:not([hidden])");
    await login(page);

    // ------------------------------------------------------------ thèmes
    const theme = () => page.evaluate(() => document.documentElement.dataset.theme);
    await page.click("#userBtn");
    await page.click("#themeOptions [data-theme-choice='dark']");
    check("thème sombre", await theme() === "dark" && await page.getAttribute("#themeOptions [data-theme-choice='dark']", "aria-checked") === "true");
    await page.click("#themeOptions [data-theme-choice='light']");
    check("thème clair", await theme() === "light" && await page.getAttribute("#themeOptions [data-theme-choice='light']", "aria-checked") === "true");
    await page.click("#themeOptions [data-theme-choice='contrast']");
    const contrastBg = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
    check("thème contraste élevé : fond noir", await theme() === "contrast" && contrastBg === "rgb(0, 0, 0)", contrastBg);
    await page.click("#userBtn");
    await page.reload();
    await page.waitForSelector("#app:not([hidden])");
    check("thème : gardé après rechargement", await theme() === "contrast");
    await shot(page, "13-theme-contraste");
    await page.click("#userBtn");
    await page.click("#themeOptions [data-theme-choice='auto']");
    await page.click("#userBtn");
    const themeIs = (name) => page.waitForFunction((n) => document.documentElement.dataset.theme === n, name, { timeout: 3000 }).then(() => true, () => false);
    await page.emulateMedia({ colorScheme: "dark" });
    const autoDark = await themeIs("dark");
    await page.emulateMedia({ colorScheme: "light" });
    check("thème auto : suit le réglage du téléphone/ordinateur", autoDark && await themeIs("light"));

    // ------------------------------------------------------------ session expirée
    await page.reload();
    await page.waitForSelector("#app:not([hidden])");
    await context.clearCookies();
    const expired = await ask(page, "session perdue");
    check("session expirée : message clair + bouton Se reconnecter", (await expired.locator(".error-card strong").textContent()) === "Session expirée"
        && await expired.locator("button:has-text('Se reconnecter')").count() === 1);
    await expired.locator("button:has-text('Se reconnecter')").click();
    await page.waitForSelector("#login:not([hidden])");
    check("se reconnecter : retour à la connexion avec explication", (await page.textContent("#loginNotice")).includes("Reconnecte-toi"));
    await login(page);

    // ------------------------------------------------------------ déconnexion
    await page.click("#userBtn");
    await page.click("#logoutBtn");
    await page.waitForSelector("#login:not([hidden])");
    check("déconnexion : message de confirmation", (await page.textContent("#loginNotice")).includes("déconnecté"));

    // ------------------------------------------------------------ voix : dictée et lecture à voix haute
    // Le micro et la synthèse vocale sont simulés : un navigateur de test n'a ni micro ni haut-parleur
    {
        const vctx = await browser.newContext({ serviceWorkers: "block" });
        await vctx.addInitScript(() => {
            window.__voice = { started: 0, spoken: [], cancelled: 0 };
            class FakeRecognition {
                start() {
                    window.__voice.started += 1;
                    window.__voice.lang = this.lang;
                    setTimeout(() => {
                        const result = Object.assign([{ transcript: "bonjour depuis le micro" }], { isFinal: true });
                        this.onresult?.({ resultIndex: 0, results: [result] });
                    }, 50);
                }
                stop() { setTimeout(() => this.onend?.(), 10); }
                abort() { this.stop(); }
            }
            window.SpeechRecognition = FakeRecognition;
            Object.defineProperty(window, "speechSynthesis", {
                configurable: true,
                value: {
                    speak(u) { window.__voice.spoken.push({ text: u.text, lang: u.lang }); },
                    cancel() { window.__voice.cancelled += 1; },
                    getVoices() { return []; },
                },
            });
        });
        const vpage = await vctx.newPage();
        vpage.on("pageerror", (e) => consoleErrors.push("pageerror voix: " + e));
        await vpage.goto(BASE);
        await vpage.waitForSelector("#login:not([hidden])");
        await login(vpage);
        check("dictée : bouton micro visible", await vpage.isVisible("#micBtn"));
        await vpage.fill("#msg", "Question :");
        await vpage.click("#micBtn");
        await vpage.waitForFunction(() => document.getElementById("msg").value.includes("micro"));
        check("dictée : le texte dicté (en français) s'ajoute à la saisie", (await vpage.inputValue("#msg")) === "Question : bonjour depuis le micro"
            && await vpage.getAttribute("#micBtn", "aria-pressed") === "true" && await vpage.evaluate(() => window.__voice.lang) === "fr-FR");
        await shot(vpage, "14-dictee");
        await vpage.click("#micBtn");
        await vpage.waitForSelector("#micBtn[aria-pressed='false']");
        check("dictée : arrêtée d'un clic", await vpage.evaluate(() => window.__voice.started) === 1);
        const spokenBot = await ask(vpage, "Lis-moi une réponse #code");
        await spokenBot.locator(".actions button:has-text('Écouter')").click();
        const spoken = await vpage.evaluate(() => window.__voice.spoken);
        const listen = spokenBot.locator(".actions button[aria-pressed]");
        check("lecture à voix haute : la réponse est lue, en français, sans le code", spoken.length >= 1 && spoken.every((u) => u.lang === "fr-FR")
            && spoken.map((u) => u.text).join(" ").includes("(bloc de code)") && !spoken.map((u) => u.text).join(" ").includes("def est_majeur"),
            JSON.stringify(spoken).slice(0, 200));
        check("lecture à voix haute : bouton Arrêter pendant la lecture", (await listen.getAttribute("aria-pressed")) === "true" && (await listen.innerText()).includes("Arrêter"));
        await listen.click();
        check("lecture à voix haute : arrêtée d'un clic", (await listen.getAttribute("aria-pressed")) === "false"
            && await vpage.evaluate(() => window.__voice.cancelled) >= 1);
        await vctx.close();
    }

    // ------------------------------------------------------------ hébergeur endormi : notre page d'attente
    {
        const host = await startHost(BASE);
        const ctx = await browser.newContext({ viewport: { width: 1100, height: 800 } });
        const wpage = await ctx.newPage();
        wpage.on("pageerror", (e) => consoleErrors.push("pageerror attente: " + e));
        await wpage.goto(host.url);
        await wpage.waitForSelector("#login:not([hidden])");
        const sw = await wpage.evaluate(async () => {
            const reg = await navigator.serviceWorker.ready;
            return Boolean(reg.active);
        });
        check("page d'attente : service worker installé à la 1re visite", sw);

        host.asleep = true;   // le serveur s'endort : l'hébergeur répond à sa place
        await wpage.goto(host.url);
        await wpage.waitForSelector(".wake-page #startup .wait-card");
        const body = await wpage.textContent("body");
        check("page d'attente : la nôtre au lieu de celle de l'hébergeur", !body.includes("SERVICE WAKING UP")
            && await wpage.locator("#mascot.is-sleeping").count() === 1 && await wpage.locator("#stepServer.is-active").count() === 1);
        check("page d'attente : style et icône disponibles hors ligne", await wpage.evaluate(() =>
            getComputedStyle(document.querySelector(".wait-card")).borderRadius !== "0px"));
        await shot(wpage, "10-attente-hebergeur");

        host.asleep = false;  // le serveur est réveillé : on arrive tout seul sur le chatbot
        await wpage.waitForSelector("#login:not([hidden])", { timeout: 20000 });
        check("page d'attente : bascule automatique vers le chatbot réveillé", new URL(wpage.url()).pathname === "/" && !wpage.url().includes("direct"));

        // Aussi pour l'administration (et les liens publics)
        host.asleep = true;
        await wpage.goto(`${host.url}/admin`);
        await wpage.waitForSelector(".wake-page #startup .wait-card");
        check("page d'attente : aussi sur /admin quand le serveur dort", !(await wpage.textContent("body")).includes("SERVICE WAKING UP"));
        host.asleep = false;
        await wpage.waitForSelector("#adminLogin", { timeout: 20000 });
        check("page d'attente : puis ouvre /admin", new URL(wpage.url()).pathname === "/admin");
        await ctx.close();
        await host.close();
    }

    // ------------------------------------------------------------ porte d'entrée (site statique qui ne dort jamais)
    {
        const host = await startHost(BASE);
        const front = await startFront(host.url);
        host.asleep = true;   // toute première visite, serveur endormi : aucun service worker installé
        const ctx = await browser.newContext({ viewport: { width: 1100, height: 800 } });
        const fpage = await ctx.newPage();
        fpage.on("pageerror", (e) => consoleErrors.push("pageerror porte d'entrée: " + e));
        await fpage.goto(front.url);
        await fpage.waitForSelector("#startup:not([hidden]) .wait-card");
        await fpage.waitForSelector("#stepServer.is-active");
        check("porte d'entrée : 1re visite, serveur endormi -> notre écran de réveil", !(await fpage.textContent("body")).includes("SERVICE WAKING UP")
            && await fpage.locator("#mascot.is-sleeping").count() === 1);
        await shot(fpage, "10b-porte-entree");
        host.asleep = false;
        await fpage.waitForSelector("#login:not([hidden])", { timeout: 20000 });
        check("porte d'entrée : ouvre le chatbot dès qu'il est réveillé", new URL(fpage.url()).origin === host.url
            && new URL(fpage.url()).pathname === "/" && !fpage.url().includes("direct"));

        // Serveur déjà réveillé : on passe directement, en gardant le chemin (lien public, admin)
        await fpage.goto(`${front.url}/admin`);
        await fpage.waitForSelector("#adminLogin", { timeout: 20000 });
        check("porte d'entrée : /admin mène à l'administration", new URL(fpage.url()).origin === host.url && new URL(fpage.url()).pathname === "/admin");
        await ctx.close();
        await front.close();
        await host.close();
    }
    {
        const ctx = await browser.newContext();
        const wpage = await ctx.newPage();
        await wpage.goto(`${BASE}/attente`);
        await wpage.waitForSelector("#login:not([hidden])", { timeout: 20000 });
        check("/attente ouverte alors que tout est prêt : redirige vers le chatbot", new URL(wpage.url()).pathname === "/");
        await ctx.close();
    }

    // ------------------------------------------------------------ mobile
    // bypassCSP : uniquement pour pouvoir injecter une police de test (la CSP est vérifiée sur ordinateur)
    const mobile = await browser.newContext({ ...devices["iPhone 13"], bypassCSP: true });
    const mpage = await mobile.newPage();
    mpage.on("pageerror", (e) => consoleErrors.push("pageerror mobile: " + e));
    await mpage.goto(BASE);
    await mpage.waitForSelector("#login:not([hidden])");
    await shot(mpage, "06-mobile-connexion");
    await login(mpage);
    await ask(mpage, "Bonjour #code");
    await mpage.setInputFiles("#fileInput", [{ name: "un-nom-de-fichier-vraiment-tres-long-pour-voir.txt", mimeType: "text/plain", buffer: Buffer.from("texte") }]);
    await mpage.waitForSelector(".attach-chip.is-ready");
    const overflow = await mpage.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
    check("mobile : pas de débordement horizontal", !overflow);
    check("mobile : bouton d'envoi accessible", await mpage.isVisible("#sendBtn") && await mpage.isVisible("#attachBtn"));
    await mpage.locator(".msg.bot").last().locator(".actions button:has-text('Partager')").click();
    const bar = await mpage.evaluate(() => {
        const r = document.getElementById("selectionBar").getBoundingClientRect();
        return r.right <= window.innerWidth + 1 && r.left >= -1;
    });
    check("mobile : barre de sélection dans l'écran", bar);
    await shot(mpage, "07b-mobile-selection");
    await mpage.click("#selCancelBtn");
    const topbarOverlap = () => mpage.evaluate(() => {
        const items = ["#demoBadge", "#quota", "#newChatBtn", "#userBtn"]
            .map((sel) => document.querySelector(sel))
            .filter((e) => e && e.offsetParent !== null)
            .map((e) => e.getBoundingClientRect());
        return items.some((a, i) => items.slice(i + 1).some((b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom));
    });
    check("mobile : rien ne se chevauche dans la barre du haut", !await topbarOverlap());
    // Autres téléphones : polices plus larges (la police Inter n'est pas partout) et écrans plus étroits
    await mpage.addStyleTag({ content: "* { font-family: 'DejaVu Sans', Verdana, sans-serif !important; letter-spacing: 0.05em !important; }" });
    for (const width of [390, 360, 320]) {
        await mpage.setViewportSize({ width, height: 700 });
        check(`police large, écran de ${width} px : barre du haut lisible`, !await topbarOverlap()
            && !await mpage.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1));
    }
    await shot(mpage, "07-mobile-conversation");
    await mobile.close();

    // ------------------------------------------------------------ espace d'administration
    if (!ADMIN || !ADMIN_PASSWORD) {
        console.log("SKIP espace d'administration (E2E_ADMIN / E2E_ADMIN_PASSWORD non fournis)");
    } else {
        const actx = await browser.newContext({ viewport: { width: 1280, height: 900 }, serviceWorkers: "block" });
        await actx.grantPermissions(["clipboard-read", "clipboard-write"], { origin: BASE });
        const apage = await actx.newPage();
        apage.on("pageerror", (e) => consoleErrors.push("pageerror admin: " + e));
        apage.on("console", (m) => { if (m.type() === "error") consoleErrors.push("admin: " + m.text()); });
        apage.on("dialog", (d) => d.accept());
        const resp = await apage.goto(`${BASE}/admin`);
        check("admin : page non indexée", (resp.headers()["x-robots-tag"] || "").includes("noindex"));
        await apage.waitForSelector("#adminLogin:not([hidden])");
        await shot(apage, "20-admin-connexion");
        await apage.fill("#adminUsername", USER);    // un compte utilisateur n'ouvre pas l'administration
        await apage.fill("#adminPassword", PASSWORD);
        await apage.click("#adminLoginBtn");
        await apage.waitForSelector("#adminError:not([hidden])");
        check("admin : un compte utilisateur est refusé", await apage.isHidden("#adminApp"));
        await apage.fill("#adminUsername", ADMIN);
        await apage.fill("#adminPassword", ADMIN_PASSWORD);
        await apage.click("#adminLoginBtn");
        await apage.waitForSelector(".kpi");
        check("admin : connexion, chiffres clés", await apage.locator(".kpi").count() >= 6 && (await apage.textContent("#adminWho")).includes(ADMIN));
        check("admin : graphique des 30 derniers jours", await apage.locator(".chart-svg .bar").count() === 30);
        await apage.locator(".chart-svg .bar").last().hover();
        check("admin : détail d'un jour au survol", await apage.isVisible("#chartTooltip") && (await apage.textContent("#chartTooltip")).includes("crédit"));
        await apage.click("#chartTableBtn");
        check("admin : graphique aussi en tableau", await apage.locator("#chartTable tbody tr").count() === 30);
        await shot(apage, "21-admin-vue-ensemble");

        // Comptes : ajouter des crédits, créer un compte
        await apage.click("#tab-users");
        await apage.fill("#userFilter", USER);
        const userRow = apage.locator("#usersTable tbody tr").filter({ has: apage.locator("td:first-child", { hasText: new RegExp(`^${USER}$`) }) });
        await userRow.waitFor();
        const creditsCell = () => userRow.locator("td:nth-child(2)").innerText().then((t) => Number(t.replace(/\D/g, "")));
        const before = await creditsCell();
        await userRow.locator("button:has-text('Ajouter')").click();
        await apage.waitForFunction((b) => {
            const cell = [...document.querySelectorAll("#usersTable tbody tr")].map((r) => r.children[1]?.textContent.replace(/\D/g, ""));
            return cell.some((c) => Number(c) === b + 100);
        }, before);
        check("admin : ajouter 100 crédits à un compte", await creditsCell() === before + 100);
        await userRow.locator("button:has-text('Retirer')").click();   // confirmation acceptée
        await apage.waitForFunction((b) => [...document.querySelectorAll("#usersTable tbody tr")]
            .some((r) => Number(r.children[1]?.textContent.replace(/\D/g, "")) === b), before);
        check("admin : retirer des crédits", await creditsCell() === before);
        const newUser = `e2e-${Date.now().toString(36)}`;
        await apage.fill("#newUsername", newUser);
        await apage.fill("#newCredits", "7");
        await apage.click("#createUserForm button[type=submit]");
        await apage.waitForSelector("#createUserResult:not([hidden])");
        const created = await apage.textContent("#createUserResult");
        check("admin : créer un compte (mot de passe généré)", created.includes(newUser));
        await apage.fill("#newUsername", ADMIN);
        await apage.click("#createUserForm button[type=submit]");
        await apage.waitForSelector(".toast.is-error");
        check("admin : identifiant de l'administrateur refusé pour un compte", (await apage.textContent(".toast.is-error")).includes("déjà pris"));
        await shot(apage, "22-admin-comptes");

        // Codes : générer, puis annuler
        await apage.click("#tab-codes");
        await apage.selectOption("#codePack", "classique");
        await apage.fill("#codeCount", "2");
        await apage.click("#codesForm button[type=submit]");
        await apage.waitForSelector("#newCodes:not([hidden])");
        const newCodes = await apage.locator("#newCodesList code").allTextContents();
        check("admin : 2 codes générés et affichés une fois", newCodes.length === 2 && newCodes.every((c) => /^[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}$/.test(c)), newCodes.join(","));
        await apage.click("#copyCodesBtn");
        check("admin : copier les codes", (await apage.evaluate(() => navigator.clipboard.readText())).includes(newCodes[1]));
        const codeRow = apage.locator("#codesTable tbody tr", { hasText: newCodes[0].slice(-4) });
        check("admin : la liste ne montre que la fin du code", await codeRow.count() === 1 && !(await apage.textContent("#codesTable")).includes(newCodes[0]));
        await codeRow.locator("button:has-text('Annuler')").click();   // confirmation acceptée
        await apage.waitForFunction((hint) => ![...document.querySelectorAll("#codesTable tbody tr")].some((r) => r.textContent.includes(hint)), newCodes[0].slice(-4));
        check("admin : code annulé (retiré des codes à remettre)", true);
        await shot(apage, "23-admin-codes");
        await apage.click("#tab-shares");
        await apage.waitForSelector("#sharesTable table, #sharesTable .empty");
        check("admin : liste des liens publics", true);

        await apage.click("#adminLogoutBtn");
        await apage.waitForSelector("#adminLogin:not([hidden])");
        check("admin : déconnexion", (await apage.request.get(`${BASE}/admin/api/users`)).status() === 401);
        await actx.close();

        // Sur téléphone : rien ne déborde de l'écran
        const amobile = await browser.newContext({ ...devices["iPhone 13"], serviceWorkers: "block" });
        const am = await amobile.newPage();
        am.on("pageerror", (e) => consoleErrors.push("pageerror admin mobile: " + e));
        await am.goto(`${BASE}/admin`);
        await am.fill("#adminUsername", ADMIN);
        await am.fill("#adminPassword", ADMIN_PASSWORD);
        await am.click("#adminLoginBtn");
        await am.waitForSelector(".kpi");
        let fits = await noOverflow(am);
        for (const tab of ["users", "codes", "shares"]) {
            await am.click(`#tab-${tab}`);
            await am.waitForSelector(`#panel-${tab}:not([hidden]) .admin-card`);
            await am.waitForTimeout(200);
            fits = fits && await noOverflow(am);
        }
        check("admin mobile : pas de débordement horizontal", fits);
        await shot(am, "24-admin-mobile");
        await amobile.close();
    }

    // Erreurs console attendues : celles provoquées exprès (401, 429, 502, réseau coupé, hors ligne)
    const unexpected = consoleErrors.filter((e) => !/Failed to load resource|net::ERR_/.test(e));
    check("aucune erreur JavaScript ni violation CSP", unexpected.length === 0, unexpected.join(" | "));
} catch (e) {
    check("le scénario s'est déroulé sans plantage", false, e.stack || String(e));
} finally {
    await browser.close();
}

const failed = results.filter((r) => !r.ok).length;
console.log(`\n${results.length - failed}/${results.length} vérifications OK`);
process.exit(failed ? 1 : 0);
