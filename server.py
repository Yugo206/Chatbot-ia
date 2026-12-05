"""Chatbot IA : serveur Flask.

Voir SECURITE.md pour le détail des protections et README.md pour l'installation.
"""
import hmac
import ipaddress
import json
import logging
import os
import secrets
import threading
import time
from datetime import timedelta
from urllib.parse import urlparse

from dotenv import load_dotenv
from flask import Flask, Response, jsonify, render_template, request, session, stream_with_context
from openai import OpenAI
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

import db
from limits import ConversationStore, FairQueue, FixedWindowLimiter, QueueFull

load_dotenv()

logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("chatbot")


# ======================================================================= CONFIG

def _env_int(name, default, minimum, maximum):
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} doit être un nombre entier (reçu : {raw!r})") from exc
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} doit être entre {minimum} et {maximum} (reçu : {value})")
    return value


def _env_bool(name, default):
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "oui", "on")


OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY")
if not OPENAI_API_KEY:
    raise ValueError("OPENAI_API_KEY manquant. Ajoute ta clé API dans les variables d'environnement.")

SECRET_KEY = os.environ.get("SECRET_KEY", "")
if len(SECRET_KEY) < 32 or SECRET_KEY == "dev-secret-key":
    raise ValueError(
        "SECRET_KEY manquante ou trop courte (32 caractères minimum). Génère-la avec :\n"
        "  python -c \"import secrets; print(secrets.token_hex(32))\""
    )

if not os.environ.get("DATABASE_URL"):
    raise ValueError("DATABASE_URL manquant. Configure la base PostgreSQL.")

MODEL_NAME = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
SYSTEM_PROMPT = (
    "Tu es un assistant utile, clair et fiable. Tu réponds simplement et de façon pédagogique. "
    "Donne des explications faciles à comprendre avec des exemples si utile. Si tu n’es pas sûr "
    "d’une information, dis-le honnêtement. Évite les réponses inutilement longues. À la fin, tu "
    "peux proposer brièvement une aide complémentaire pertinente."
)

MAX_INPUT_CHARS = _env_int("MAX_INPUT_CHARS", 450, 1, 4000)
MAX_OUTPUT_TOKENS = _env_int("MAX_OUTPUT_TOKENS", 1000, 16, 4000)
MAX_CONTEXT_MESSAGES = _env_int("MAX_CONTEXT_MESSAGES", 10, 0, 50)
OPENAI_TIMEOUT_SECONDS = _env_int("OPENAI_TIMEOUT_SECONDS", 60, 5, 300)

# File d'attente
MAX_CONCURRENT_STREAMS = _env_int("MAX_CONCURRENT_STREAMS", 1, 1, 50)
MAX_QUEUE_LENGTH = _env_int("MAX_QUEUE_LENGTH", 20, 1, 500)
QUEUE_TIMEOUT_SECONDS = _env_int("QUEUE_TIMEOUT_SECONDS", 120, 5, 600)

# Limites anti-abus (vérifiées en base, valables même avec plusieurs processus)
USER_MESSAGES_PER_MINUTE = _env_int("USER_MESSAGES_PER_MINUTE", 5, 1, 1000)
USER_MESSAGES_PER_HOUR = _env_int("USER_MESSAGES_PER_HOUR", 40, 1, 10000)
GLOBAL_DAILY_MESSAGE_LIMIT = _env_int("GLOBAL_DAILY_MESSAGE_LIMIT", 500, 1, 1_000_000)
# Au-delà, une réservation "en cours" est considérée comme abandonnée (processus planté)
STALE_RESERVATION_SECONDS = QUEUE_TIMEOUT_SECONDS + OPENAI_TIMEOUT_SECONDS * 2 + 60

LOGIN_WINDOW_MINUTES = 15
LOGIN_MAX_FAILURES_PER_IP = _env_int("LOGIN_MAX_FAILURES_PER_IP", 20, 1, 10000)
LOGIN_MAX_FAILURES_PER_USER = _env_int("LOGIN_MAX_FAILURES_PER_USER", 10, 1, 10000)
MAX_USERNAME_CHARS = 64
MAX_PASSWORD_CHARS = 256

# Derrière un reverse proxy (hébergeur), nombre de proxys de confiance devant l'app.
# Sans ça, toutes les requêtes semblent venir de la même IP (celle du proxy).
TRUST_PROXY_HOPS = _env_int("TRUST_PROXY_HOPS", 0, 0, 5)
SESSION_COOKIE_SECURE = _env_bool("SESSION_COOKIE_SECURE", True)
SESSION_LIFETIME_HOURS = _env_int("SESSION_LIFETIME_HOURS", 24, 1, 24 * 30)
ALLOWED_ORIGINS = {o.strip().rstrip("/") for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()}

client = OpenAI(api_key=OPENAI_API_KEY, timeout=OPENAI_TIMEOUT_SECONDS, max_retries=1)


# ======================================================================= APP

app = Flask(__name__)
app.config.update(
    SECRET_KEY=SECRET_KEY,
    # Préfixe __Host- : cookie uniquement en HTTPS, sur ce domaine exact, impossible à poser depuis un sous-domaine
    SESSION_COOKIE_NAME="__Host-chatbot" if SESSION_COOKIE_SECURE else "chatbot_session",
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SECURE=SESSION_COOKIE_SECURE,
    SESSION_COOKIE_SAMESITE="Strict",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=SESSION_LIFETIME_HOURS),
    MAX_CONTENT_LENGTH=32 * 1024,  # aucune requête légitime ne dépasse quelques Ko
)
if TRUST_PROXY_HOPS:
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=TRUST_PROXY_HOPS, x_proto=TRUST_PROXY_HOPS, x_host=TRUST_PROXY_HOPS)

stream_queue = FairQueue(slots=MAX_CONCURRENT_STREAMS, max_waiting=MAX_QUEUE_LENGTH)
conversations = ConversationStore(max_messages=MAX_CONTEXT_MESSAGES)

# Premier rempart anti-flood, en mémoire, avant de toucher la base ou de calculer un hachage
flood_limiter = FixedWindowLimiter(limit=_env_int("FLOOD_REQUESTS_PER_MINUTE", 600, 10, 100000), window=60)
login_limiter = FixedWindowLimiter(limit=_env_int("FLOOD_LOGINS_PER_MINUTE", 30, 1, 10000), window=60)
stream_limiter = FixedWindowLimiter(limit=_env_int("FLOOD_STREAMS_PER_MINUTE", 60, 1, 10000), window=60)

_proxy_warning_logged = False


def client_ip():
    global _proxy_warning_logged
    if not TRUST_PROXY_HOPS and not _proxy_warning_logged and request.headers.get("X-Forwarded-For"):
        _proxy_warning_logged = True
        log.warning(
            "Requête reçue avec X-Forwarded-For mais TRUST_PROXY_HOPS=0 : si l'app est derrière un proxy, "
            "règle TRUST_PROXY_HOPS=1, sinon toutes les limites par IP s'appliquent à tout le monde à la fois."
        )
    return request.remote_addr or "inconnue"


def ip_identifies_a_client(ip):
    """L'IP vue désigne-t-elle vraiment un visiteur (et pas le proxy de l'hébergeur) ?

    Sans TRUST_PROXY_HOPS, une IP privée est très probablement celle du proxy :
    bloquer cette IP bloquerait tout le monde, donc on ne le fait pas.
    """
    if TRUST_PROXY_HOPS:
        return True
    try:
        return ipaddress.ip_address(ip).is_global
    except ValueError:
        return False


def api_error(status, message):
    response = jsonify({"error": message})
    response.status_code = status
    return response


def new_csrf_token():
    session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


def csrf_token():
    return session.get("csrf") or new_csrf_token()


def _origin_allowed(origin):
    origin = origin.rstrip("/")
    if origin in ALLOWED_ORIGINS:
        return True
    return urlparse(origin).netloc.lower() == request.host.lower()


# ======================================================================= GARDES GLOBALES

@app.before_request
def guard():
    if not flood_limiter.hit(client_ip()):
        return api_error(429, "Trop de requêtes. Ralentis un peu.")

    if request.method in ("GET", "HEAD", "OPTIONS"):
        return None

    # 1) La requête doit venir de notre propre site (anti-CSRF, en plus du jeton)
    origin = request.headers.get("Origin")
    referer = request.headers.get("Referer")
    if origin:
        if not _origin_allowed(origin):
            log.warning("Origine refusée %s sur %s depuis %s", origin, request.path, client_ip())
            return api_error(403, "Origine non autorisée.")
    elif referer:
        parsed = urlparse(referer)
        if not _origin_allowed(f"{parsed.scheme}://{parsed.netloc}"):
            return api_error(403, "Origine non autorisée.")

    # 2) Jeton CSRF obligatoire sur TOUTES les requêtes qui modifient quelque chose (login compris)
    expected = session.get("csrf")
    provided = request.headers.get("X-CSRF-Token", "")
    if not expected or not hmac.compare_digest(expected, provided):
        return api_error(403, "Jeton de sécurité invalide. Recharge la page.")
    return None


CSP = "; ".join([
    "default-src 'none'",
    "script-src 'self'",
    "style-src 'self'",
    "img-src 'self' data:",
    "connect-src 'self'",
    "font-src 'self'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
    "object-src 'none'",
])


@app.after_request
def security_headers(response):
    h = response.headers
    h["Content-Security-Policy"] = CSP
    h["X-Content-Type-Options"] = "nosniff"
    h["X-Frame-Options"] = "DENY"
    h["Referrer-Policy"] = "no-referrer"
    h["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
    h["Cross-Origin-Opener-Policy"] = "same-origin"
    h["Cross-Origin-Resource-Policy"] = "same-origin"
    if request.is_secure or SESSION_COOKIE_SECURE:
        h["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if request.endpoint != "static":
        h["Cache-Control"] = "no-store"
    return response


@app.errorhandler(HTTPException)
def http_error(exc):
    messages = {
        400: "Requête invalide.",
        404: "Page introuvable.",
        405: "Méthode non autorisée.",
        413: "Requête trop volumineuse.",
        415: "Format de requête non supporté.",
    }
    return api_error(exc.code or 500, messages.get(exc.code, "Erreur."))


@app.errorhandler(db.DatabaseUnavailable)
def database_unavailable(exc):
    log.warning("Base de données indisponible : %s", exc)
    return api_error(503, "Le serveur se réveille encore. Réessaie dans quelques secondes.")


@app.errorhandler(Exception)
def unexpected_error(exc):
    log.exception("Erreur inattendue sur %s", request.path)
    return api_error(500, "Erreur interne du serveur.")


def json_body():
    if not request.is_json:
        return None
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else None


# ======================================================================= SESSION

def current_user():
    """Renvoie la ligne de l'utilisateur connecté, ou None.

    La session contient une empreinte du mot de passe : si le mot de passe
    change (ou si le compte est supprimé), la session devient invalide.
    """
    username = session.get("user")
    fingerprint = session.get("pwv")
    if not isinstance(username, str) or not isinstance(fingerprint, str):
        return None
    user = db.fetch_user(username)
    if user is None or not hmac.compare_digest(db.password_fingerprint(user.stored_password, SECRET_KEY), fingerprint):
        session.clear()
        return None
    return user


# ======================================================================= ROUTES

@app.get("/")
def home():
    return render_template("index.html")


_health = {"at": 0.0, "ready": False}
_health_lock = threading.Lock()


@app.get("/health")
def health():
    # Résultat gardé 5 s : un bot qui martèle /health ne martèle pas la base
    with _health_lock:
        if time.monotonic() - _health["at"] > 5:
            try:
                db.ping()
                _health["ready"] = True
            except Exception as exc:  # noqa: BLE001 - on veut juste savoir si la base répond
                log.info("Health check : base pas prête (%s)", exc.__class__.__name__)
                _health["ready"] = False
            _health["at"] = time.monotonic()
        ready = _health["ready"]
    if ready:
        return jsonify({"ready": True})
    return jsonify({"ready": False, "message": "Réveil de la base de données..."}), 503


@app.get("/me")
def me():
    base = {"csrf_token": csrf_token(), "max_input_chars": MAX_INPUT_CHARS}
    if "user" not in session:
        return jsonify({"logged": False, **base})
    user = current_user()
    if user is None:
        return jsonify({"logged": False, "csrf_token": new_csrf_token(), "max_input_chars": MAX_INPUT_CHARS})
    return jsonify({"logged": True, "username": user.username, "messages_restants": user.remaining, **base})


@app.post("/login")
def login():
    ip = client_ip()
    if not login_limiter.hit(ip):
        return api_error(429, "Trop de tentatives. Réessaie dans une minute.")

    data = json_body()
    if data is None:
        return api_error(400, "Requête invalide.")
    username = data.get("username")
    password = data.get("password")
    if not isinstance(username, str) or not isinstance(password, str):
        return api_error(400, "Champs manquants.")
    username = username.strip()
    password = password.strip()
    if not username or not password:
        return api_error(400, "Champs manquants.")
    if len(username) > MAX_USERNAME_CHARS or len(password) > MAX_PASSWORD_CHARS:
        return api_error(401, "Identifiants invalides.")

    with db.transaction() as cur:
        by_ip, by_user = db.recent_login_failures(cur, ip, username, LOGIN_WINDOW_MINUTES)
        if not ip_identifies_a_client(ip):
            by_ip = 0  # IP du proxy : seule la limite par compte s'applique
        blocked = by_ip >= LOGIN_MAX_FAILURES_PER_IP or by_user >= LOGIN_MAX_FAILURES_PER_USER
        user = None if blocked else db.get_user(cur, username)
    if blocked:
        log.warning("Connexion bloquée (trop d'échecs) : ip=%s utilisateur=%r", ip, username)
        return api_error(429, f"Trop de tentatives. Réessaie dans {LOGIN_WINDOW_MINUTES} minutes.")

    if not db.verify_password(user.stored_password if user else None, password):
        db.record_login_failure(ip, username)
        log.info("Échec de connexion : ip=%s utilisateur=%r", ip, username)
        return api_error(401, "Identifiants invalides.")

    stored = user.stored_password
    if not db.is_hashed(stored):
        # Migration automatique : l'ancien mot de passe en clair est remplacé par un hachage
        stored = db.hash_password(password)
        db.set_password_hash(user.username, stored)
        log.info("Mot de passe de %r migré vers un hachage", user.username)
    db.clear_login_failures(ip, user.username)

    # Nouvelle session propre (empêche la fixation de session)
    session.clear()
    session["user"] = user.username
    session["pwv"] = db.password_fingerprint(stored, SECRET_KEY)
    session.permanent = True
    token = new_csrf_token()
    log.info("Connexion réussie : %r depuis %s", user.username, ip)
    return jsonify({
        "success": True,
        "username": user.username,
        "csrf_token": token,
        "messages_restants": user.remaining,
    })


@app.post("/logout")
def logout():
    username = session.get("user")
    if isinstance(username, str):
        conversations.forget(username)
    session.clear()
    return jsonify({"success": True, "csrf_token": new_csrf_token()})


# ----------------------------------------------------------------------- STREAM

def sse(payload):
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


class StreamJob:
    """Suit une réponse en cours pour libérer la file et clore le quota quoi qu'il arrive."""

    def __init__(self, reservation, ticket):
        self.reservation = reservation
        self.ticket = ticket
        self.api_called = False
        self.tokens = 0
        self.failed = False
        self.completed = False
        self._closed = False
        self._lock = threading.Lock()

    @property
    def refundable(self):
        # OpenAI n'a rien facturé : jamais appelé, ou erreur avant le premier mot
        return not self.api_called or (self.failed and self.tokens == 0)

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
        stream_queue.done(self.ticket)
        if self.refundable:
            status = db.STATUS_REFUNDED
        elif self.completed:
            status = db.STATUS_DONE
        elif self.failed:
            status = db.STATUS_FAILED
        else:
            status = db.STATUS_ABORTED
        try:
            db.finish_reservation(self.reservation.usage_id, status, refund=self.refundable)
        except Exception:  # noqa: BLE001 - la réservation expirera toute seule
            log.exception("Impossible de clore la réservation %s", self.reservation.usage_id)


def generate(job, username, message):
    try:
        yield sse({"type": "start"})

        # -------- file d'attente --------
        deadline = time.monotonic() + QUEUE_TIMEOUT_SECONDS
        while True:
            acquired, position = stream_queue.try_acquire(job.ticket)
            if acquired:
                break
            if time.monotonic() >= deadline:
                yield sse({"type": "error", "content": "La file d'attente est trop longue. Ton message n'a pas été décompté, réessaie plus tard."})
                return
            yield sse({"type": "queue", "position": position})
            stream_queue.wait(1.0)

        yield sse({"type": "generating"})

        # -------- appel OpenAI --------
        messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        if MAX_CONTEXT_MESSAGES:
            messages += conversations.get(username)
        messages.append({"role": "user", "content": message})

        job.api_called = True
        completion = client.chat.completions.create(
            model=MODEL_NAME,
            messages=messages,
            temperature=0.2,
            max_tokens=MAX_OUTPUT_TOKENS,
            stream=True,
        )
        parts = []
        try:
            for chunk in completion:
                if not chunk.choices:
                    continue
                token = chunk.choices[0].delta.content
                if token:
                    parts.append(token)
                    job.tokens += 1
                    yield sse({"type": "token", "content": token})
        finally:
            # Client parti ou erreur : on coupe OpenAI tout de suite (on arrête de payer)
            completion.close()

        if MAX_CONTEXT_MESSAGES:
            conversations.append(username, message, "".join(parts))
        job.completed = True
        job.close()
        yield sse({"type": "done", "messages_restants": job.reservation.remaining})

    except GeneratorExit:
        raise
    except Exception:  # noqa: BLE001 - on ne renvoie jamais le détail technique au navigateur
        job.failed = True
        log.exception("Erreur pendant la génération pour %r", username)
        if job.tokens == 0:
            text = "Le service d'IA ne répond pas. Ton message n'a pas été décompté, réessaie dans un instant."
        else:
            text = "La réponse a été interrompue par une erreur du service d'IA."
        yield sse({"type": "error", "content": text})
    finally:
        job.close()


@app.post("/stream")
def stream():
    ip = client_ip()
    if not stream_limiter.hit(ip):
        return api_error(429, "Trop de messages. Ralentis un peu.")

    user = current_user()
    if user is None:
        return api_error(401, "Session expirée, reconnecte-toi.")

    data = json_body()
    if data is None or not isinstance(data.get("message"), str):
        return api_error(400, "Message invalide.")
    message = data["message"].strip()
    if not message:
        return api_error(400, "Message vide.")
    if len(message) > MAX_INPUT_CHARS:
        return api_error(413, f"Message trop long ({len(message)} caractères, maximum {MAX_INPUT_CHARS}).")

    if stream_queue.is_full():
        return api_error(503, "Le chatbot est saturé. Réessaie dans un instant.")

    try:
        reservation = db.reserve_message(
            user.username,
            ip,
            per_minute=USER_MESSAGES_PER_MINUTE,
            per_hour=USER_MESSAGES_PER_HOUR,
            daily_limit=GLOBAL_DAILY_MESSAGE_LIMIT,
            stale_seconds=STALE_RESERVATION_SECONDS,
        )
    except db.ReservationError as exc:
        if exc.status == 429:
            log.warning("Limite de messages atteinte pour %r (ip=%s)", user.username, ip)
        return api_error(exc.status, exc.message)

    try:
        ticket = stream_queue.join()
    except QueueFull:
        db.finish_reservation(reservation.usage_id, db.STATUS_REFUNDED, refund=True)
        return api_error(503, "Le chatbot est saturé. Réessaie dans un instant.")

    job = StreamJob(reservation, ticket)
    response = Response(
        stream_with_context(generate(job, user.username, message)),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
    # Filet de sécurité : si le navigateur part avant même le début, on libère tout quand même
    response.call_on_close(job.close)
    return response


if __name__ == "__main__":
    # Serveur de développement uniquement. En production : gunicorn -c gunicorn.conf.py server:app
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "6767")), threaded=True)
