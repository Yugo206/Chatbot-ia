// Test de bout en bout de l'interface, dans un vrai navigateur (Playwright + Chromium).
//
// Prérequis : l'application tourne en mode démo (AI_PROVIDER=fake) avec un compte de test.
//   BASE_URL=http://localhost:8765 E2E_USER=marie E2E_PASSWORD=... node tests/e2e/ui.mjs
// Options : SCREENSHOTS=dossier (captures d'écran), PYTHON=chemin vers python (pour manage.py).
import { createRequire } from "node:module";
import { execFileSync } from "node:child_process";
import { mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";

// require() trouve Playwright installé localement (npm) comme globalement (NODE_PATH)
const { chromium, devices } = createRequire(import.meta.url)("playwright");
const ROOT = fileURLToPath(new URL("../..", import.meta.url));

const BASE = process.env.BASE_URL || "http://localhost:8765";
const USER = process.env.E2E_USER || "marie";
const PASSWORD = process.env.E2E_PASSWORD;
const SHOTS = process.env.SCREENSHOTS;
const PYTHON = process.env.PYTHON || "python";
if (!PASSWORD) throw new Error("E2E_PASSWORD manquant");
if (SHOTS) mkdirSync(SHOTS, { recursive: true });

const results = [];
function check(name, ok, detail = "") {
    results.push({ name, ok });
    console.log(`${ok ? "OK  " : "FAIL"} ${name}${!ok && detail ? " -> " + detail : ""}`);
}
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

async function ask(page, text) {
    const before = await page.locator(".msg.bot").count();
    await page.fill("#msg", text);
    await page.press("#msg", "Enter");
    await page.waitForFunction((n) => {
        const bots = document.querySelectorAll(".msg.bot");
        if (bots.length <= n) return false;
        const last = bots[bots.length - 1];
        return last.querySelector(".actions, .error-card") !== null;
    }, before, { timeout: 20000 });
    return page.locator(".msg.bot").last();
}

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
                return route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ ready: false, state: "starting", message: "La base de données se réveille, encore quelques secondes..." }) });
            }
            return route.continue();
        });
        await page.goto(BASE);
        await page.waitForSelector("#startup:not([hidden])");
        const dbActive = await page.locator("#stepDb.is-active").count();
        const serverDone = await page.locator("#stepServer.is-done").count();
        check("démarrage : écran de réveil avec étapes", dbActive === 1 && serverDone === 1);
        await shot(page, "01-demarrage");
        await page.waitForSelector("#login:not([hidden])", { timeout: 20000 });
        check("démarrage : la connexion s'affiche une fois la base prête", true);
        await ctx.close();
    }
    {
        const ctx = await browser.newContext();
        const page = await ctx.newPage();
        await page.route("**/health", (route) => route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ ready: false, state: "misconfigured", message: "Le chatbot n'arrive pas à se connecter à sa base de données. L'administrateur doit vérifier la configuration (DATABASE_URL)." }) }));
        await page.goto(BASE);
        await page.waitForSelector("#stepDb.is-error");
        const msg = await page.textContent("#startupMessage");
        check("démarrage : mauvaise configuration expliquée", msg.includes("vérifier la configuration") && await page.isVisible("#startupRetry"));
        await ctx.close();
    }

    // ------------------------------------------------------------ connexion
    const context = await browser.newContext({ viewport: { width: 1280, height: 860 }, deviceScaleFactor: 2 });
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
    check("quota affiché", /\d+ messages restants/.test(quota0), quota0);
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
    check("impression : lancée depuis la réponse", printed.prints === 1 && printed.printing);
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
    await page.click("#printConvBtn");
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

    // ------------------------------------------------------------ rechargement : conversation conservée
    const countBefore = await page.locator(".msg.user").count();
    await page.reload();
    await page.waitForSelector("#app:not([hidden])");
    await page.waitForFunction(() => document.querySelectorAll(".msg.user").length > 0);
    const restored = await page.locator(".msg.user").count();
    check("rechargement : la conversation réapparaît", restored >= 2 && restored <= countBefore, `${restored}/${countBefore}`);

    // ------------------------------------------------------------ nouvelle conversation
    await page.click("#newChatBtn");
    await page.waitForSelector("#welcome:not([hidden])");
    check("nouvelle conversation : tout est remis à zéro", await page.locator(".msg").count() === 0);

    // ------------------------------------------------------------ quota épuisé
    manage("set-messages", USER, "0");
    await page.reload();
    await page.waitForSelector("#app:not([hidden])");
    check("quota épuisé : saisie bloquée avec explication", await page.isDisabled("#msg")
        && (await page.getAttribute("#msg", "placeholder")).includes("tous tes messages"));
    manage("set-messages", USER, "50");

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
    const overflow = await mpage.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
    check("mobile : pas de débordement horizontal", !overflow);
    check("mobile : bouton d'envoi accessible", await mpage.isVisible("#sendBtn"));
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
