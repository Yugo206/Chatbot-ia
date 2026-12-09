"use strict";

// Écran d'attente partagé : réveil de la base de données (dans l'application)
// et réveil du serveur chez l'hébergeur (page /attente, servie par le service worker).
// Expose window.ChatbotWait = { untilReady(options) }.
(() => {
    const $ = (id) => document.getElementById(id);

    const TIPS = [
        "Tu peux joindre des photos et des fichiers (PDF, texte) à tes messages avec le trombone 📎.",
        "Tu peux coller une capture d'écran directement dans la zone de message (Ctrl+V).",
        "Appuie sur Échap pour arrêter une réponse trop longue.",
        "Maj + Entrée permet d'aller à la ligne sans envoyer le message.",
        "Tu peux sélectionner plusieurs messages pour les copier, les imprimer ou les partager.",
        "L'impression crée un vrai document A4 : pratique pour garder une trace en PDF.",
        "Si une réponse a été coupée, demande simplement « continue ».",
        "Un message texte coûte 1 crédit ; chaque photo ou document en ajoute un peu.",
        "Si une erreur survient avant le début de la réponse, tes crédits te sont rendus.",
        "Plus ta question est précise, meilleure est la réponse : donne le contexte !",
        "Pour un résumé, joins le fichier et demande « Résume en 5 points ».",
        "Tu peux demander à l'IA d'expliquer « comme à un enfant de 10 ans ».",
    ];

    const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

    function plural(n, word) {
        return `${n} ${word}${n > 1 ? "s" : ""}`;
    }

    // ------------------------------------------------------------------ interface

    function createScreen() {
        const els = {
            root: $("startup"), mascot: $("mascot"), title: $("waitTitle"), message: $("startupMessage"),
            progress: $("waitProgress"), bar: $("waitBar"), timer: $("startupTimer"), tip: $("waitTip"),
            stepServer: $("stepServer"), stepDb: $("stepDb"), stepReady: $("stepReady"),
            retry: $("startupRetry"), admin: $("startupAdmin"), play: $("playBtn"), notify: $("notifyBtn"),
            game: $("game"), ready: $("readyBanner"), readyBtn: $("readyBtn"),
        };
        let progress = 0;
        let tipIndex = Math.floor(Math.random() * TIPS.length);
        let tipTimer = null;
        let originalTitle = document.title;

        function setStep(step, status) {
            step.classList.remove("is-active", "is-done", "is-error");
            if (status) step.classList.add("is-" + status);
        }

        function setProgress(value) {
            progress = Math.max(progress, Math.min(100, value));   // ne recule jamais
            els.bar.style.width = `${progress.toFixed(1)}%`;
            els.progress.setAttribute("aria-valuenow", String(Math.round(progress)));
        }

        function nextTip() {
            els.tip.textContent = TIPS[tipIndex % TIPS.length];
            tipIndex += 1;
        }

        els.mascot.addEventListener("click", () => {
            els.mascot.classList.remove("is-poked");
            void els.mascot.offsetWidth;   // relance l'animation
            els.mascot.classList.add("is-poked");
        });

        return {
            els,
            show() {
                els.root.hidden = false;
                nextTip();
                tipTimer = setInterval(nextTip, 7000);
                originalTitle = document.title;
            },
            hide() {
                els.root.hidden = true;
                clearInterval(tipTimer);
                Game.stop();
            },
            phase(name) {
                els.mascot.className = "mascot is-" + ({ server: "sleeping", db: "waking", ready: "ready", error: "error" }[name] || "sleeping");
                els.root.dataset.phase = name;
                if (name === "server") {
                    setStep(els.stepServer, "active");
                    els.title.textContent = "Le chatbot se réveille…";
                } else if (name === "db") {
                    setStep(els.stepServer, "done");
                    setStep(els.stepDb, "active");
                    els.title.textContent = "Il ouvre les yeux…";
                } else if (name === "ready") {
                    setStep(els.stepServer, "done");
                    setStep(els.stepDb, "done");
                    setStep(els.stepReady, "done");
                    els.title.textContent = "C'est prêt !";
                    setProgress(100);
                    if (document.hidden) document.title = "✅ Chatbot prêt !";
                } else if (name === "error") {
                    setStep(els.stepServer, "done");
                    setStep(els.stepDb, "error");
                    els.title.textContent = "Un problème empêche le démarrage";
                }
            },
            message(text) {
                if (els.message.textContent !== text) els.message.textContent = text;
            },
            progress: setProgress,
            elapsed(seconds) {
                els.timer.textContent = seconds < 3 ? "" : `Temps écoulé : ${seconds} s`;
            },
            restoreTitle() {
                document.title = originalTitle;
            },
        };
    }

    // ------------------------------------------------------------------ vérification du serveur

    // Interroge /health : JSON de NOTRE application = serveur réveillé (sinon : page de l'hébergeur, erreur réseau...)
    // server : adresse du chatbot quand cette page est servie ailleurs (porte d'entrée, voir front/)
    async function check(server) {
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), 10000);
        try {
            // Autre adresse : la page de l'hébergeur n'autorise pas la lecture (CORS) -> erreur = endormi
            const res = await fetch(`${server || ""}/health`, {
                cache: "no-store", signal: controller.signal, mode: server ? "cors" : "same-origin", credentials: "omit",
            });
            const ours = res.headers.get("X-Chatbot-App") === "1"
                && (res.headers.get("Content-Type") || "").includes("application/json");
            if (!ours) return { server: false };
            const data = await res.json();
            return { server: true, ready: Boolean(data.ready), state: data.state, message: data.message };
        } catch (_) {
            return { server: false, offline: navigator.onLine === false };
        } finally {
            clearTimeout(timer);
        }
    }

    /**
     * Attend que le serveur ET la base soient prêts.
     * options.showAfter : délai avant d'afficher l'écran (évite un flash quand tout est déjà prêt)
     * options.waitingForServer : true sur la page de réveil (on sait déjà que le serveur dort)
     * options.server : adresse du chatbot si cette page est servie depuis une autre adresse
     */
    async function untilReady({ showAfter = 500, waitingForServer = false, server = "" } = {}) {
        const ui = createScreen();
        const started = Date.now();
        let dbStarted = null;
        let visible = false;
        let retryNow = null;
        const showTimer = setTimeout(() => { ui.show(); visible = true; }, showAfter);

        ui.phase(waitingForServer ? "server" : "db");
        if (waitingForServer) ui.message("Le serveur dormait : il redémarre, ce qui prend en général moins d'une minute.");

        const tick = setInterval(() => {
            const s = Math.round((Date.now() - started) / 1000);
            ui.elapsed(s);
            // Progression estimée : ~60 % pour le serveur (≈ 1 min), le reste pour la base (quelques secondes)
            if (!dbStarted) ui.progress(60 * (1 - Math.exp(-s / 25)));
            else ui.progress(60 + 35 * (1 - Math.exp(-(Date.now() - dbStarted) / 8000)));
            if (s >= 90) {
                ui.els.retry.hidden = false;
                ui.els.admin.hidden = false;
            }
        }, 500);
        ui.els.retry.onclick = () => { if (retryNow) retryNow(); };
        setupNotify(ui);
        ui.els.play.onclick = () => {
            ui.els.game.hidden = false;
            ui.els.play.hidden = true;
            Game.start();
        };

        try {
            for (;;) {
                let delay = 2500;
                const result = await check(server);
                if (!result.server) {
                    ui.phase("server");
                    ui.message(result.offline
                        ? "Tu sembles hors ligne. Vérifie ta connexion internet : on réessaie tout seuls."
                        : "Le serveur démarre (il dormait faute de visites). Cela prend en général moins d'une minute.");
                } else {
                    if (!dbStarted) dbStarted = Date.now();
                    if (result.ready) break;
                    if (result.state === "misconfigured") {
                        ui.phase("error");
                        ui.message(result.message);
                        ui.els.retry.hidden = false;
                        ui.els.admin.hidden = false;
                        delay = 10000;
                    } else {
                        ui.phase("db");
                        const s = (Date.now() - started) / 1000;
                        ui.message(s < 45 || result.state === "resuming"
                            ? (result.message || "La base de données se réveille, encore quelques secondes…")
                            : "C'est un peu plus long que d'habitude : la base de données redémarre après une longue période sans visite. Merci de patienter.");
                    }
                }
                await new Promise((resolve) => {
                    retryNow = resolve;
                    setTimeout(resolve, delay);
                });
            }

            clearTimeout(showTimer);
            if (!visible) return;   // tout était déjà prêt : rien n'a été affiché
            ui.phase("ready");
            ui.message("Tout est réveillé. Bonne discussion !");
            notifyReady();
            if (Game.running()) {
                // On ne coupe pas la partie en cours : on propose de continuer (automatique après 15 s)
                ui.els.ready.hidden = false;
                ui.els.readyBtn.focus();
                await Promise.race([new Promise((r) => { ui.els.readyBtn.onclick = r; }), sleep(15000)]);
            } else {
                await sleep(900);   // le temps de voir la mascotte contente
            }
        } finally {
            clearTimeout(showTimer);
            clearInterval(tick);
            ui.hide();
            ui.restoreTitle();
        }
    }

    // ------------------------------------------------------------------ notification « c'est prêt »

    let notifyWanted = false;

    function setupNotify(ui) {
        const btn = ui.els.notify;
        if (!("Notification" in window) || Notification.permission === "denied") return;
        btn.hidden = false;
        btn.onclick = async () => {
            const permission = Notification.permission === "granted" ? "granted" : await Notification.requestPermission();
            if (permission === "granted") {
                notifyWanted = true;
                btn.textContent = "🔔 Tu seras prévenu";
                btn.disabled = true;
            } else {
                btn.hidden = true;
            }
        };
    }

    function notifyReady() {
        if (!notifyWanted || !document.hidden) return;
        try {
            new Notification("Chatbot Pro est prêt ✅", { body: "Tu peux revenir discuter.", icon: "/static/icons/icon-192.png" });
        } catch (_) { /* certains navigateurs mobiles refusent les notifications hors service worker */ }
    }

    // ------------------------------------------------------------------ mini-jeu : attrape les étoiles

    const Game = (() => {
        let canvas, ctx, raf = null, last = 0, stars = [], sparks = [], score = 0, spawn = 0, active = false;
        const BEST_KEY = "chatbot-meilleur-score-etoiles";

        function best() {
            try { return Number(localStorage.getItem(BEST_KEY)) || 0; } catch (_) { return 0; }
        }

        function saveBest() {
            try { if (score > best()) localStorage.setItem(BEST_KEY, String(score)); } catch (_) { /* navigation privée */ }
        }

        function resize() {
            const ratio = window.devicePixelRatio || 1;
            const width = canvas.clientWidth || 320;
            const height = Math.round(width * 0.55);
            canvas.style.height = `${height}px`;
            canvas.width = Math.round(width * ratio);
            canvas.height = Math.round(height * ratio);
            ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
        }

        function hud() {
            $("gameScore").textContent = plural(score, "étoile");
            const b = Math.max(best(), score);
            $("gameBest").textContent = b ? `Record : ${b}` : "";
        }

        function drawStar(x, y, r, rotation, color) {
            ctx.save();
            ctx.translate(x, y);
            ctx.rotate(rotation);
            ctx.beginPath();
            for (let i = 0; i < 10; i++) {
                const radius = i % 2 ? r * 0.45 : r;
                const a = (Math.PI / 5) * i - Math.PI / 2;
                ctx.lineTo(Math.cos(a) * radius, Math.sin(a) * radius);
            }
            ctx.closePath();
            ctx.fillStyle = color;
            ctx.shadowColor = color;
            ctx.shadowBlur = 12;
            ctx.fill();
            ctx.restore();
        }

        function frame(time) {
            const dt = Math.min(0.05, (time - last) / 1000 || 0);
            last = time;
            const w = canvas.clientWidth, h = canvas.clientHeight;
            spawn -= dt;
            if (spawn <= 0) {
                const golden = Math.random() < 0.12;
                stars.push({
                    x: 20 + Math.random() * (w - 40), y: -20, r: golden ? 15 : 11 + Math.random() * 5,
                    speed: (golden ? 120 : 60) + Math.random() * 60 + score * 1.5, spin: (Math.random() - 0.5) * 3,
                    rotation: 0, golden,
                });
                spawn = Math.max(0.35, 0.9 - score * 0.01);
            }
            ctx.clearRect(0, 0, w, h);
            stars = stars.filter((s) => s.y < h + 30);
            for (const s of stars) {
                s.y += s.speed * dt;
                s.rotation += s.spin * dt;
                drawStar(s.x, s.y, s.r, s.rotation, s.golden ? "#fde047" : "#fb923c");
            }
            sparks = sparks.filter((p) => (p.life -= dt) > 0);
            for (const p of sparks) {
                p.x += p.vx * dt;
                p.y += p.vy * dt;
                ctx.globalAlpha = Math.max(0, p.life / 0.6);
                ctx.fillStyle = p.color;
                ctx.font = "bold 16px system-ui, sans-serif";
                ctx.fillText(p.text, p.x, p.y);
            }
            ctx.globalAlpha = 1;
            raf = requestAnimationFrame(frame);
        }

        function hit(event) {
            const rect = canvas.getBoundingClientRect();
            const x = event.clientX - rect.left, y = event.clientY - rect.top;
            for (let i = stars.length - 1; i >= 0; i--) {
                const s = stars[i];
                if (Math.hypot(s.x - x, s.y - y) <= s.r + 14) {   // marge généreuse pour les doigts
                    const points = s.golden ? 3 : 1;
                    score += points;
                    stars.splice(i, 1);
                    sparks.push({ x: s.x - 8, y: s.y, vx: 0, vy: -40, life: 0.6, text: `+${points}`, color: s.golden ? "#fde047" : "#fdba74" });
                    saveBest();
                    hud();
                    return;
                }
            }
        }

        return {
            start() {
                if (active) return;
                canvas = $("gameCanvas");
                ctx = canvas.getContext("2d");
                active = true;
                score = 0;
                stars = [];
                resize();
                hud();
                canvas.addEventListener("pointerdown", hit);
                window.addEventListener("resize", resize);
                last = performance.now();
                raf = requestAnimationFrame(frame);
            },
            stop() {
                if (!active) return;
                active = false;
                cancelAnimationFrame(raf);
                canvas.removeEventListener("pointerdown", hit);
                window.removeEventListener("resize", resize);
            },
            running: () => active,
        };
    })();

    window.ChatbotWait = { untilReady };
})();
