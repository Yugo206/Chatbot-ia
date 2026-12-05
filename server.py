"""Chatbot IA : serveur Flask.

Voir SECURITE.md pour les protections, README.md pour l'installation et
DEPLOIEMENT.md pour la mise en ligne.
"""
import hashlib
import hmac
import ipaddress
import json
import logging
import mimetypes
import os
import secrets
import threading
import time
from datetime import timedelta
from urllib.parse import urlparse

from dotenv import load_dotenv

load_dotenv()  # avant les imports locaux : ai.py lit sa configuration au chargement

from flask import Flask, Response, jsonify, render_template, request, session, stream_with_context  # noqa: E402
from werkzeug.exceptions import HTTPException, RequestEntityTooLarge  # noqa: E402
from werkzeug.middleware.proxy_fix import ProxyFix  # noqa: E402

import ai  # noqa: E402
import attachments  # noqa: E402
import db  # noqa: E402
from limits import ConversationStore, FairQueue, FixedWindowLimiter, QueueFull  # noqa: E402

logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("chatbot")
mimetypes.add_type("application/manifest+json", ".webmanifest")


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


SECRET_KEY = os.environ.get("SECRET_KEY", "")
if len(SECRET_KEY) < 32 or SECRET_KEY == "dev-secret-key":
    raise ValueError(
        "SECRET_KEY manquante ou trop courte (32 caractères minimum). Génère-la avec :\n"
        "  python -c \"import secrets; print(secrets.token_hex(32))\""
    )

if not os.environ.get("DATABASE_URL"):
    raise ValueError("DATABASE_URL manquant. Configure la base PostgreSQL (Supabase).")

SYSTEM_PROMPT = os.environ.get("SYSTEM_PROMPT") or (
    "Tu es un assistant utile, clair et fiable. Tu réponds simplement et de façon pédagogique. "
    "Donne des explications faciles à comprendre avec des exemples si utile. Si tu n’es pas sûr "
    "d’une information, dis-le honnêtement. Évite les réponses inutilement longues. À la fin, tu "
    "peux proposer brièvement une aide complémentaire pertinente. Réponds en Markdown."
)

MAX_INPUT_CHARS = _env_int("MAX_INPUT_CHARS", 1000, 1, 8000)
MAX_OUTPUT_TOKENS = _env_int("MAX_OUTPUT_TOKENS", 1000, 16, 8000)
MAX_CONTEXT_MESSAGES = _env_int("MAX_CONTEXT_MESSAGES", 10, 0, 50)
# Messages gardés pour réafficher la conversation (l'IA, elle, ne relit que les MAX_CONTEXT_MESSAGES derniers)
HISTORY_MAX_MESSAGES = max(MAX_CONTEXT_MESSAGES, _env_int("HISTORY_MAX_MESSAGES", 100, 2, 1000))
OPENAI_TIMEOUT_SECONDS = _env_int("OPENAI_TIMEOUT_SECONDS", 60, 5, 300)

# File d'attente
MAX_CONCURRENT_STREAMS = _env_int("MAX_CONCURRENT_STREAMS", 1, 1, 50)
MAX_QUEUE_LENGTH = _env_int("MAX_QUEUE_LENGTH", 20, 1, 500)
QUEUE_TIMEOUT_SECONDS = _env_int("QUEUE_TIMEOUT_SECONDS", 120, 5, 600)

# Limites anti-abus (vérifiées en base, valables même avec plusieurs processus)
USER_MESSAGES_PER_MINUTE = _env_int("USER_MESSAGES_PER_MINUTE", 5, 1, 1000)
USER_MESSAGES_PER_HOUR = _env_int("USER_MESSAGES_PER_HOUR", 40, 1, 10000)
# Plafond global de crédits par jour (1 message texte = 1 crédit). Ancien nom accepté : GLOBAL_DAILY_MESSAGE_LIMIT
GLOBAL_DAILY_CREDIT_LIMIT = _env_int("GLOBAL_DAILY_CREDIT_LIMIT", _env_int("GLOBAL_DAILY_MESSAGE_LIMIT", 500, 1, 1_000_000),
                                     1, 1_000_000)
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
# Page d'attente affichée à la place de celle de l'hébergeur pendant que le serveur se réveille
SERVICE_WORKER_ENABLED = _env_bool("SERVICE_WORKER", True)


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
conversations = ConversationStore(max_messages=HISTORY_MAX_MESSAGES)
attachment_store = attachments.AttachmentStore()

# Premier rempart anti-flood, en mémoire, avant de toucher la base ou de calculer un hachage
flood_limiter = FixedWindowLimiter(limit=_env_int("FLOOD_REQUESTS_PER_MINUTE", 600, 10, 100000), window=60)
login_limiter = FixedWindowLimiter(limit=_env_int("FLOOD_LOGINS_PER_MINUTE", 30, 1, 10000), window=60)
stream_limiter = FixedWindowLimiter(limit=_env_int("FLOOD_STREAMS_PER_MINUTE", 60, 1, 10000), window=60)
upload_limiter = FixedWindowLimiter(limit=_env_int("FLOOD_UPLOADS_PER_MINUTE", 20, 1, 10000), window=60)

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


def api_error(status, code, message, retry_after=None):
    """Réponse d'erreur : toujours un message compréhensible + un code pour l'interface."""
    payload = {"error": message, "code": code}
    if retry_after:
        payload["retry_after"] = int(retry_after)
    response = jsonify(payload)
    response.status_code = status
    if retry_after:
        response.headers["Retry-After"] = str(int(retry_after))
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


def error_reference():
    """Petit code à communiquer à l'administrateur pour retrouver l'erreur dans les journaux."""
    return secrets.token_hex(3).upper()


# ======================================================================= GARDES GLOBALES

@app.before_request
def guard():
    if request.endpoint in ("healthz", "static", "favicon", "service_worker"):
        return None
    if not flood_limiter.hit(client_ip()):
        return api_error(429, "too_many_requests", "Trop de requêtes d'un coup. Patiente une minute.", retry_after=60)

    if request.method in ("GET", "HEAD", "OPTIONS"):
        return None

    # 1) La requête doit venir de notre propre site (anti-CSRF, en plus du jeton)
    origin = request.headers.get("Origin")
    referer = request.headers.get("Referer")
    if origin:
        if not _origin_allowed(origin):
            log.warning("Origine refusée %s sur %s depuis %s", origin, request.path, client_ip())
            return api_error(403, "forbidden_origin", "Cette action doit être faite depuis le site du chatbot.")
    elif referer:
        parsed = urlparse(referer)
        if not _origin_allowed(f"{parsed.scheme}://{parsed.netloc}"):
            return api_error(403, "forbidden_origin", "Cette action doit être faite depuis le site du chatbot.")

    # 2) Jeton CSRF obligatoire sur TOUTES les requêtes qui modifient quelque chose (login compris)
    expected = session.get("csrf")
    provided = request.headers.get("X-CSRF-Token", "")
    if not expected or not hmac.compare_digest(expected, provided):
        return api_error(403, "csrf", "Ta page n'est plus à jour. Recharge-la puis réessaie.")
    return None


CSP = "; ".join([
    "default-src 'none'",
    "script-src 'self'",
    "style-src 'self'",
    "img-src 'self' data: blob:",   # blob: aperçu des photos choisies, avant envoi
    "connect-src 'self'",
    "worker-src 'self'",
    "font-src 'self'",
    "manifest-src 'self'",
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
    # Signature de l'application : la page d'attente sait ainsi si c'est bien nous qui répondons
    # (et pas la page de chargement de l'hébergeur pendant le réveil du serveur)
    h["X-Chatbot-App"] = "1"
    if request.is_secure or SESSION_COOKIE_SECURE:
        h["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if request.endpoint != "static":
        h["Cache-Control"] = "no-store"
    return response


_HTTP_ERRORS = {
    400: ("bad_request", "La requête envoyée est invalide. Recharge la page et réessaie."),
    404: ("not_found", "Cette page n'existe pas."),
    405: ("method_not_allowed", "Cette action n'est pas autorisée."),
    413: ("payload_too_large", "Le contenu envoyé est trop volumineux."),
    415: ("unsupported_media_type", "Format de requête non pris en charge. Recharge la page."),
}


@app.errorhandler(HTTPException)
def http_error(exc):
    code, message = _HTTP_ERRORS.get(exc.code, ("http_error", "La requête n'a pas pu aboutir."))
    return api_error(exc.code or 500, code, message)


@app.errorhandler(db.DatabaseUnavailable)
def database_unavailable(exc):
    log.warning("Base de données indisponible : %s", exc)
    return api_error(503, "db_unavailable", "La base de données se réveille (elle se met en veille quand "
                     "le chatbot n'est pas utilisé). Réessaie dans quelques secondes.", retry_after=5)


@app.errorhandler(Exception)
def unexpected_error(exc):
    ref = error_reference()
    log.exception("Erreur inattendue [réf. %s] sur %s", ref, request.path)
    return api_error(500, "server_error", f"Une erreur inattendue s'est produite. Réessaie ; si ça continue, "
                     f"préviens l'administrateur (référence {ref}).")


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


def session_expired():
    return api_error(401, "session_expired", "Ta session a expiré. Reconnecte-toi pour continuer.")


def public_settings():
    return {
        "csrf_token": csrf_token(),
        "max_input_chars": MAX_INPUT_CHARS,
        "demo": ai.DEMO_MODE,
        "model": ai.MODEL,
        "service_worker": SERVICE_WORKER_ENABLED,
        "credits": {
            "message": attachments.CREDITS_PER_MESSAGE,
            "image": attachments.CREDITS_PER_IMAGE,
            "chars_per_credit": attachments.CHARS_PER_CREDIT,
        },
        "attachments": {
            "enabled": attachments.ENABLED,
            "max_per_message": attachments.MAX_PER_MESSAGE,
            "max_image_mb": attachments.MAX_IMAGE_MB,
            "max_document_mb": attachments.MAX_DOCUMENT_MB,
            "accept": attachments.ACCEPT,
            "formats": attachments.FORMATS_HELP,
        },
    }


# ======================================================================= ROUTES

@app.get("/")
def home():
    return render_template("index.html")


@app.get("/favicon.ico")
def favicon():
    return app.send_static_file("icons/favicon-32.png")


@app.get("/attente")
def wait_page():
    """Page d'attente (aussi gardée par le service worker pour les réveils du serveur)."""
    return render_template("wait.html")


def _wait_assets_version():
    """Change dès qu'un fichier de la page d'attente change : le navigateur met alors sa copie à jour."""
    digest = hashlib.sha256()
    for path in ("templates/wait.html", "templates/_wait.html", "templates/sw.js", "static/style.css",
                 "static/wait.css", "static/wait.js", "static/wake.js", "static/icons/favicon.svg",
                 "static/icons/icon-192.png"):
        with open(os.path.join(app.root_path, path), "rb") as f:
            digest.update(f.read())
    return digest.hexdigest()[:12]


WAIT_ASSETS_VERSION = _wait_assets_version()


@app.get("/sw.js")
def service_worker():
    if SERVICE_WORKER_ENABLED:
        body = render_template("sw.js", version=WAIT_ASSETS_VERSION)
    else:
        # Interrupteur : désinstalle le service worker chez tous les visiteurs
        body = ("self.addEventListener('install', () => self.skipWaiting());\n"
                "self.addEventListener('activate', (e) => e.waitUntil(self.registration.unregister()));\n")
    return Response(body, mimetype="text/javascript")


@app.get("/healthz")
def healthz():
    """Pour l'hébergeur : le processus répond (ne touche pas à la base)."""
    return jsonify({"ok": True})


_health = {"at": 0.0, "ready": False, "state": "starting"}
_health_lock = threading.Lock()
_MISCONFIGURED_HINTS = ("password authentication failed", "tenant or user not found", "could not translate host name",
                        "does not exist", "no pg_hba.conf entry", "invalid dsn", "invalid connection option")


@app.get("/health")
def health():
    """Pour l'interface : la base de données est-elle prête ? (résultat gardé 5 s)"""
    with _health_lock:
        if time.monotonic() - _health["at"] > 5:
            try:
                db.ping()
                _health.update(ready=True, state="ok")
            except Exception as exc:  # noqa: BLE001 - on veut juste savoir si la base répond
                text = str(exc).lower()
                state = "misconfigured" if any(h in text for h in _MISCONFIGURED_HINTS) else "starting"
                log.warning("Health check : base pas prête (%s) : %s", state, exc)
                _health.update(ready=False, state=state)
            _health["at"] = time.monotonic()
        ready, state = _health["ready"], _health["state"]
    if ready:
        return jsonify({"ready": True, "state": "ok"})
    if state == "misconfigured":
        message = ("Le chatbot n'arrive pas à se connecter à sa base de données. "
                   "L'administrateur doit vérifier la configuration (DATABASE_URL).")
    else:
        message = "La base de données se réveille, encore quelques secondes..."
    return jsonify({"ready": False, "state": state, "message": message}), 503


@app.get("/me")
def me():
    if "user" not in session:
        return jsonify({"logged": False, **public_settings()})
    user = current_user()
    if user is None:
        new_csrf_token()
        return jsonify({"logged": False, "expired": True, **public_settings()})
    return jsonify({"logged": True, "username": user.username, "messages_restants": user.remaining, **public_settings()})


@app.post("/login")
def login():
    ip = client_ip()
    if not login_limiter.hit(ip):
        return api_error(429, "too_many_requests", "Trop de tentatives de connexion. Patiente une minute.", retry_after=60)

    data = json_body()
    if data is None:
        return api_error(400, "bad_request", "La requête envoyée est invalide. Recharge la page et réessaie.")
    username = data.get("username")
    password = data.get("password")
    if not isinstance(username, str) or not isinstance(password, str) or not username.strip() or not password.strip():
        return api_error(400, "missing_fields", "Indique ton nom d'utilisateur et ton mot de passe.")
    username = username.strip()
    password = password.strip()
    if len(username) > MAX_USERNAME_CHARS or len(password) > MAX_PASSWORD_CHARS:
        return api_error(401, "invalid_credentials", "Nom d'utilisateur ou mot de passe incorrect.")

    with db.transaction() as cur:
        by_ip, by_user = db.recent_login_failures(cur, ip, username, LOGIN_WINDOW_MINUTES)
        if not ip_identifies_a_client(ip):
            by_ip = 0  # IP du proxy : seule la limite par compte s'applique
        blocked = by_ip >= LOGIN_MAX_FAILURES_PER_IP or by_user >= LOGIN_MAX_FAILURES_PER_USER
        user = None if blocked else db.get_user(cur, username)
    if blocked:
        log.warning("Connexion bloquée (trop d'échecs) : ip=%s utilisateur=%r", ip, username)
        return api_error(429, "login_locked", f"Trop de tentatives ratées. Par sécurité, la connexion est "
                         f"bloquée pendant {LOGIN_WINDOW_MINUTES} minutes.", retry_after=LOGIN_WINDOW_MINUTES * 60)

    if not db.verify_password(user.stored_password if user else None, password):
        db.record_login_failure(ip, username)
        log.info("Échec de connexion : ip=%s utilisateur=%r", ip, username)
        return api_error(401, "invalid_credentials", "Nom d'utilisateur ou mot de passe incorrect.")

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
    new_csrf_token()
    log.info("Connexion réussie : %r depuis %s", user.username, ip)
    return jsonify({"success": True, "username": user.username, "messages_restants": user.remaining, **public_settings()})


@app.post("/logout")
def logout():
    username = session.get("user")
    if isinstance(username, str):
        conversations.forget(username)
        attachment_store.forget(username)
    session.clear()
    return jsonify({"success": True, "csrf_token": new_csrf_token()})


@app.get("/conversation")
def get_conversation():
    """Permet à l'interface de réafficher la conversation après un rechargement de page."""
    user = current_user()
    if user is None:
        return session_expired()
    return jsonify({"messages": conversations.get(user.username)})


@app.post("/conversation/reset")
def reset_conversation():
    user = current_user()
    if user is None:
        return session_expired()
    conversations.forget(user.username)
    return jsonify({"success": True})


# ----------------------------------------------------------------------- PIÈCES JOINTES

@app.post("/attachments")
def upload_attachment():
    if not attachments.ENABLED:
        return api_error(403, "attachments_disabled", "L'envoi de fichiers est désactivé sur ce chatbot.")
    ip = client_ip()
    if not upload_limiter.hit(ip):
        return api_error(429, "too_many_requests", "Trop de fichiers envoyés d'un coup. Patiente une minute.", retry_after=60)
    user = current_user()
    if user is None:
        return session_expired()

    request.max_content_length = attachments.MAX_UPLOAD_BYTES + 64 * 1024  # uniquement pour cette route
    try:
        upload = request.files.get("file")
    except RequestEntityTooLarge:
        return api_error(413, "file_too_large", f"Fichier trop lourd. Maximum : {attachments.MAX_IMAGE_MB} Mo pour "
                         f"une photo, {attachments.MAX_DOCUMENT_MB} Mo pour un document.")
    if upload is None or not upload.filename:
        return api_error(400, "no_file", "Aucun fichier reçu. Choisis un fichier puis réessaie.")
    data = upload.read(attachments.MAX_UPLOAD_BYTES + 1)
    try:
        attachment = attachments.process(upload.filename, data)
        attachment_store.add(user.username, attachment)
    except attachments.AttachmentError as exc:
        log.info("Pièce jointe refusée pour %r : %s", user.username, exc.code)
        return api_error(exc.status, exc.code, exc.message)
    log.info("Pièce jointe acceptée pour %r : %s, %s octets, %s crédit(s)",
             user.username, attachment.kind, attachment.size, attachment.credits)
    return jsonify({"attachment": attachment.public()})


@app.delete("/attachments/<attachment_id>")
def delete_attachment(attachment_id):
    user = current_user()
    if user is None:
        return session_expired()
    attachment_store.remove(user.username, [attachment_id[:64]])
    return jsonify({"success": True})


# ----------------------------------------------------------------------- STREAM

def sse(payload):
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


class StreamJob:
    """Suit une réponse en cours pour libérer la file et clore le quota quoi qu'il arrive."""

    def __init__(self, reservation, ticket, cost=1):
        self.reservation = reservation
        self.ticket = ticket
        self.cost = cost
        self.api_called = False
        self.tokens = 0
        self.failed = False
        self.completed = False
        self.input_tokens = None
        self.output_tokens = None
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
            db.finish_reservation(self.reservation.usage_id, status, refund=self.refundable,
                                  input_tokens=self.input_tokens, output_tokens=self.output_tokens)
        except Exception:  # noqa: BLE001 - la réservation expirera toute seule
            log.exception("Impossible de clore la réservation %s", self.reservation.usage_id)


_FINISH_NOTICES = {
    "length": "La réponse a été coupée car elle était trop longue. Tu peux demander « continue ».",
    "content_filter": "La réponse a été interrompue par le filtre de sécurité de l'IA.",
}


def _history_for_ai(username):
    """Derniers messages, en texte seul : les pièces jointes passées sont seulement mentionnées."""
    if not MAX_CONTEXT_MESSAGES:
        return []
    result = []
    for m in conversations.get(username)[-MAX_CONTEXT_MESSAGES:]:
        content = m["content"]
        if m.get("attachments"):
            names = ", ".join(a["name"] for a in m["attachments"])
            content = f"{content}\n[Pièces jointes envoyées avec ce message : {names}]".strip()
        result.append({"role": m["role"], "content": content})
    return result


def generate(job, username, message, files=()):
    try:
        yield sse({"type": "start", "cost": job.cost})

        # -------- file d'attente --------
        deadline = time.monotonic() + QUEUE_TIMEOUT_SECONDS
        while True:
            acquired, position = stream_queue.try_acquire(job.ticket)
            if acquired:
                break
            if time.monotonic() >= deadline:
                yield sse({"type": "error", "code": "queue_timeout", "retryable": True, "refunded": True,
                           "content": "Il y a trop de monde en ce moment et l'attente a été trop longue. "
                                      "Ton message n'a pas été décompté, réessaie dans quelques minutes."})
                return
            yield sse({"type": "queue", "position": position})
            stream_queue.wait(1.0)

        yield sse({"type": "generating"})

        # -------- appel à l'IA --------
        messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        messages += _history_for_ai(username)
        messages.append({"role": "user", "content": attachments.to_ai_content(message, files)})

        job.api_called = True
        parts = []
        finish = {}
        reply = ai.stream_chat(messages, MAX_OUTPUT_TOKENS)
        try:
            for kind, value in reply:
                if kind == "token":
                    parts.append(value)
                    job.tokens += 1
                    yield sse({"type": "token", "content": value})
                else:
                    finish = value
        finally:
            reply.close()  # client parti : on coupe immédiatement l'appel à l'IA

        job.input_tokens = finish.get("input_tokens")
        job.output_tokens = finish.get("output_tokens")
        notice = _FINISH_NOTICES.get(finish.get("finish_reason"))
        if notice:
            yield sse({"type": "notice", "content": notice})
        if parts:
            conversations.append(username, message, "".join(parts), [f.public() for f in files])
        job.completed = True
        job.close()
        if files:
            attachment_store.remove(username, [f.id for f in files])  # utilisées : on libère la mémoire
        yield sse({"type": "done", "messages_restants": job.reservation.remaining})

    except GeneratorExit:
        raise
    except Exception as exc:  # noqa: BLE001 - jamais de détail technique dans le navigateur
        job.failed = True
        if isinstance(exc, ai.AIError):
            err = exc
            log.warning("Erreur IA [%s] pour %r : %r", err.code, username, exc.__cause__ or exc)
        else:
            ref = error_reference()
            log.exception("Erreur inattendue [réf. %s] pendant la génération pour %r", ref, username)
            err = ai.AIError("server_error", f"Une erreur inattendue s'est produite (référence {ref}).")
        text = err.message
        refunded = job.tokens == 0
        if refunded:
            text += " Ton message n'a pas été décompté."
        else:
            text = "La réponse a été interrompue. " + text
        yield sse({"type": "error", "code": err.code, "content": text, "retryable": err.retryable, "refunded": refunded})
    finally:
        job.close()


@app.post("/stream")
def stream():
    ip = client_ip()
    if not stream_limiter.hit(ip):
        return api_error(429, "too_many_requests", "Trop de messages envoyés d'un coup. Patiente une minute.", retry_after=60)

    user = current_user()
    if user is None:
        return session_expired()

    data = json_body()
    if data is None or not isinstance(data.get("message"), str):
        return api_error(400, "bad_request", "La requête envoyée est invalide. Recharge la page et réessaie.")
    ids = data.get("attachments") or []
    if not isinstance(ids, list) or not all(isinstance(i, str) and 0 < len(i) <= 64 for i in ids):
        return api_error(400, "bad_request", "La requête envoyée est invalide. Recharge la page et réessaie.")
    ids = list(dict.fromkeys(ids))  # sans doublons
    message = data["message"].strip()
    if not message and not ids:
        return api_error(400, "message_empty", "Ton message est vide.")
    if len(message) > MAX_INPUT_CHARS:
        return api_error(413, "message_too_long", f"Ton message est trop long ({len(message)} caractères). "
                         f"Raccourcis-le à {MAX_INPUT_CHARS} caractères maximum.")
    if ids and not attachments.ENABLED:
        return api_error(403, "attachments_disabled", "L'envoi de fichiers est désactivé sur ce chatbot.")
    if len(ids) > attachments.MAX_PER_MESSAGE:
        return api_error(400, "too_many_attachments", f"{attachments.MAX_PER_MESSAGE} pièces jointes maximum par message.")
    try:
        files = attachment_store.get_many(user.username, ids)
    except attachments.AttachmentError as exc:
        return api_error(exc.status, exc.code, exc.message)
    cost = attachments.CREDITS_PER_MESSAGE + sum(f.credits for f in files)

    if stream_queue.is_full():
        return api_error(503, "queue_full", "Il y a trop de monde en ce moment. Réessaie dans une minute.", retry_after=60)

    try:
        reservation = db.reserve_message(
            user.username,
            ip,
            per_minute=USER_MESSAGES_PER_MINUTE,
            per_hour=USER_MESSAGES_PER_HOUR,
            daily_limit=GLOBAL_DAILY_CREDIT_LIMIT,
            stale_seconds=STALE_RESERVATION_SECONDS,
            cost=cost,
        )
    except db.ReservationError as exc:
        if exc.status == 429:
            log.warning("Limite de messages atteinte pour %r (ip=%s)", user.username, ip)
        return api_error(exc.status, exc.code, exc.message, retry_after=exc.retry_after)

    try:
        ticket = stream_queue.join()
    except QueueFull:
        db.finish_reservation(reservation.usage_id, db.STATUS_REFUNDED, refund=True)
        return api_error(503, "queue_full", "Il y a trop de monde en ce moment. Réessaie dans une minute.", retry_after=60)

    job = StreamJob(reservation, ticket, cost)
    response = Response(
        stream_with_context(generate(job, user.username, message, files)),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
    # Filet de sécurité : si le navigateur part avant même le début, on libère tout quand même
    response.call_on_close(job.close)
    return response


if __name__ == "__main__":
    # Serveur de développement uniquement. En production : gunicorn -c gunicorn.conf.py server:app
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "6767")), threaded=True)
