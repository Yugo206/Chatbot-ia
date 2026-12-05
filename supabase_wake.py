"""Remise en route automatique d'un projet Supabase mis en pause.

Supabase met en pause les projets gratuits restés sans activité. Le pooler répond
alors « tenant/user postgres.xxxx not found » et la base ne se réveille PAS toute
seule : il faut la « restaurer ». Si SUPABASE_ACCESS_TOKEN est réglé, ce module
le fait via l'API de gestion de Supabase :

    GET  https://api.supabase.com/v1/projects/{ref}          -> état du projet
    POST https://api.supabase.com/v1/projects/{ref}/restore  -> relance un projet en pause

Tout se passe dans un thread : /health ne reste jamais bloqué. Les demandes à
Supabase sont espacées (au plus une vérification toutes les 30 s et une demande
de relance toutes les 10 min), quel que soit le nombre de visiteurs.
"""
import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import unquote, urlparse

log = logging.getLogger("chatbot")

API_URL = os.environ.get("SUPABASE_API_URL", "https://api.supabase.com").rstrip("/")
CHECK_EVERY = 30          # secondes entre deux vérifications de l'état du projet
RESTORE_EVERY = 600       # secondes entre deux demandes de relance
_REF = re.compile(r"^[a-z0-9]{20}$")

# États renvoyés par Supabase (champ « status » du projet, d'après https://api.supabase.com/api/v1-json)
PAUSED = {"INACTIVE", "PAUSED"}
STARTING = {"COMING_UP", "RESTORING", "RESTARTING", "UNKNOWN", "PAUSING", "GOING_DOWN", "UPGRADING",
            "RESIZING", "PAUSE_FAILED", "PROMOTING", "RIGHTSIZING", "ACTIVE_UNHEALTHY"}
BROKEN = {"RESTORE_FAILED", "REMOVED", "INIT_FAILED"}

_lock = threading.Lock()
_state = {"phase": None, "detail": None, "checked_at": 0.0, "restore_at": 0.0, "busy": False}


def token():
    return os.environ.get("SUPABASE_ACCESS_TOKEN", "").strip()


def project_ref(dsn=None):
    """Identifiant du projet : SUPABASE_PROJECT_REF, sinon lu dans DATABASE_URL.

    Pooler : utilisateur « postgres.<ref> » ; connexion directe : hôte « db.<ref>.supabase.co ».
    """
    ref = os.environ.get("SUPABASE_PROJECT_REF", "").strip().lower()
    if _REF.match(ref):
        return ref
    try:
        url = urlparse(dsn if dsn is not None else os.environ.get("DATABASE_URL", ""))
        user = unquote(url.username or "")
        host = (url.hostname or "").lower()
    except ValueError:
        return None
    if "." in user:
        candidate = user.rsplit(".", 1)[1].lower()
        if _REF.match(candidate):
            return candidate
    match = re.match(r"^db\.([a-z0-9]{20})\.supabase\.co$", host)
    return match.group(1) if match else None


def _call(method, path):
    req = urllib.request.Request(API_URL + path, method=method, data=b"" if method == "POST" else None, headers={
        "Authorization": f"Bearer {token()}",
        "Accept": "application/json",
        "User-Agent": "chatbot-ia",
    })
    try:
        with urllib.request.urlopen(req, timeout=15) as res:  # noqa: S310 - URL fixe (API Supabase)
            body = res.read(65536)
            return res.status, (json.loads(body) if body else {})
    except urllib.error.HTTPError as exc:
        return exc.code, {}


def _set(phase, detail=None):
    with _lock:
        _state.update(phase=phase, detail=detail)


def _work(ref):
    try:
        code, project = _call("GET", f"/v1/projects/{ref}")
        if code in (401, 403):
            _set("token_refused")
            log.error("Supabase refuse SUPABASE_ACCESS_TOKEN (HTTP %s) : jeton expiré ou sans accès au projet %s", code, ref)
            return
        if code == 404:
            _set("project_missing")
            log.error("Supabase : projet %s introuvable avec ce jeton (supprimé, ou d'un autre compte)", ref)
            return
        if code != 200:
            _set("starting", f"HTTP {code}")
            log.warning("Supabase : état du projet illisible (HTTP %s), nouvel essai bientôt", code)
            return
        status = str(project.get("status", "")).upper()
        if status in PAUSED:
            with _lock:
                due = time.monotonic() - _state["restore_at"] > RESTORE_EVERY or not _state["restore_at"]
                if due:
                    _state["restore_at"] = time.monotonic()
            if due:
                code, _ = _call("POST", f"/v1/projects/{ref}/restore")
                if code in (200, 201, 202, 204):
                    log.warning("Projet Supabase %s en pause : relance demandée", ref)
                else:
                    log.error("Supabase refuse de relancer le projet %s (HTTP %s)", ref, code)
                    if code in (400, 402, 409, 422):
                        _set("restore_refused", f"HTTP {code}")
                        return
            _set("restoring", status)
        elif status in BROKEN:
            _set("broken", status)
            log.error("Projet Supabase %s dans l'état %s : intervention manuelle nécessaire", ref, status)
        elif status == "ACTIVE_HEALTHY":
            with _lock:
                just_restored = _state["restore_at"] and time.monotonic() - _state["restore_at"] < RESTORE_EVERY
            # Juste après une relance, le pooler met un peu de temps à retrouver le projet.
            # Sinon, le projet tourne : si le pooler ne le trouve pas, c'est l'adresse qui est fausse.
            _set("restoring" if just_restored else "active", status)
        else:
            _set("restoring", status or "?")   # en cours de démarrage (ou état inconnu : on patiente)
    except Exception as exc:  # noqa: BLE001 - réseau, JSON... : on réessaiera
        log.warning("Supabase : impossible de vérifier le projet (%s)", exc)
        _set("starting", str(exc)[:200])
    finally:
        with _lock:
            _state["busy"] = False


def project_not_found():
    """À appeler quand le pooler ne trouve pas le projet. Renvoie ce qu'on sait :

    - "no_token"        : pas de SUPABASE_ACCESS_TOKEN (relance automatique désactivée)
    - "no_ref"          : impossible de deviner l'identifiant du projet
    - "checking"        : première vérification en cours
    - "restoring"       : projet en pause ou en train de redémarrer (relance demandée si besoin)
    - "active"          : le projet tourne : c'est l'adresse DATABASE_URL qui est fausse
    - "token_refused", "project_missing", "restore_refused", "broken" : il faut intervenir
    - "starting"        : API injoignable pour l'instant
    """
    if not token():
        return "no_token"
    ref = project_ref()
    if not ref:
        return "no_ref"
    with _lock:
        start = not _state["busy"] and (not _state["checked_at"] or time.monotonic() - _state["checked_at"] > CHECK_EVERY)
        if start:
            _state.update(busy=True, checked_at=time.monotonic())
    if start:
        threading.Thread(target=_work, args=(ref,), daemon=True, name="supabase-wake").start()
    with _lock:
        return _state["phase"] or "checking"


def reset():
    """La base répond de nouveau : on oublie l'état (et pour les tests)."""
    with _lock:
        _state.update(phase=None, detail=None, checked_at=0.0, restore_at=0.0, busy=False)
