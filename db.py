"""Accès PostgreSQL : connexions, schéma, comptes, quotas et limites.

Tout ce qui doit rester vrai même avec plusieurs processus (quota de messages,
tentatives de connexion ratées, plafond global quotidien) est stocké ici, dans
la base, et modifié de façon atomique.
"""
import hashlib
import hmac
import logging
import os
import random
import secrets
import threading
from contextlib import contextmanager
from dataclasses import dataclass

import psycopg2
from werkzeug.security import check_password_hash, generate_password_hash

log = logging.getLogger("chatbot.db")

# Statuts possibles d'une ligne de usage_log
STATUS_RESERVED = "reserved"   # message décompté, réponse en cours
STATUS_DONE = "done"           # réponse complète envoyée
STATUS_ABORTED = "aborted"     # l'utilisateur est parti pendant la réponse (pas de remboursement)
STATUS_FAILED = "failed"       # erreur après le début de la réponse (pas de remboursement)
STATUS_REFUNDED = "refunded"   # OpenAI n'a rien facturé : message rendu à l'utilisateur


class DatabaseUnavailable(Exception):
    """La base ne répond pas (souvent : elle est en train de se réveiller)."""


class ReservationError(Exception):
    """Le message ne peut pas être envoyé (quota, limite, réponse déjà en cours...)."""

    def __init__(self, status, code, message, retry_after=None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.retry_after = retry_after


# ---------------------------------------------------------------- connexions

def connect():
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        raise RuntimeError("DATABASE_URL manquant. Configure la base PostgreSQL.")
    try:
        return psycopg2.connect(
            dsn=dsn,
            sslmode=os.environ.get("DATABASE_SSLMODE", "require"),
            connect_timeout=int(os.environ.get("DATABASE_CONNECT_TIMEOUT", "10")),
            application_name="chatbot-ia",
        )
    except psycopg2.OperationalError as exc:
        raise DatabaseUnavailable(str(exc)) from exc


_schema_ready = False
_schema_lock = threading.Lock()


@contextmanager
def transaction():
    """Ouvre une connexion, donne un curseur, valide (ou annule) puis ferme TOUJOURS."""
    conn = connect()
    try:
        _ensure_schema(conn)
        with conn:              # COMMIT si tout va bien, ROLLBACK sinon
            with conn.cursor() as cur:
                yield cur
    except psycopg2.OperationalError as exc:
        raise DatabaseUnavailable(str(exc)) from exc
    finally:
        conn.close()


# ---------------------------------------------------------------- schéma

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    username        TEXT PRIMARY KEY,
    mdp             TEXT NOT NULL,
    message_restant INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS login_failures (
    id         BIGSERIAL PRIMARY KEY,
    ip         TEXT NOT NULL,
    username   TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS login_failures_ip_idx   ON login_failures (ip, created_at);
CREATE INDEX IF NOT EXISTS login_failures_user_idx ON login_failures (username, created_at);
CREATE INDEX IF NOT EXISTS login_failures_time_idx ON login_failures (created_at);

CREATE TABLE IF NOT EXISTS usage_log (
    id          BIGSERIAL PRIMARY KEY,
    username    TEXT NOT NULL,
    ip          TEXT NOT NULL,
    day         DATE NOT NULL,
    status      TEXT NOT NULL DEFAULT 'reserved',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS usage_log_user_idx ON usage_log (username, created_at);
ALTER TABLE usage_log ADD COLUMN IF NOT EXISTS input_tokens INTEGER;
ALTER TABLE usage_log ADD COLUMN IF NOT EXISTS output_tokens INTEGER;
-- Crédits décomptés pour ce message (1 + pièces jointes) : c'est ce qui est remboursé en cas d'échec
ALTER TABLE usage_log ADD COLUMN IF NOT EXISTS credits INTEGER NOT NULL DEFAULT 1;

CREATE TABLE IF NOT EXISTS daily_usage (
    day   DATE PRIMARY KEY,
    count INTEGER NOT NULL
);
"""


def _ensure_schema(conn):
    """Crée les tables manquantes une seule fois par processus (idempotent)."""
    global _schema_ready
    if _schema_ready:
        return
    with _schema_lock:
        if _schema_ready:
            return
        with conn:
            with conn.cursor() as cur:
                # Verrou pour éviter que deux processus créent les tables en même temps
                cur.execute("SELECT pg_advisory_xact_lock(727274001)")
                cur.execute(SCHEMA_SQL)
                # Un mot de passe haché fait ~160 caractères : on élargit la colonne si besoin
                cur.execute(
                    """SELECT data_type FROM information_schema.columns
                       WHERE table_schema = current_schema()
                         AND table_name = 'users' AND column_name = 'mdp'"""
                )
                row = cur.fetchone()
                if row and row[0] != "text":
                    log.warning("Conversion de users.mdp (%s) en TEXT pour stocker les hachages", row[0])
                    cur.execute("ALTER TABLE users ALTER COLUMN mdp TYPE TEXT")
                _lock_down_tables(cur)
        _schema_ready = True


APP_TABLES = ("users", "login_failures", "usage_log", "daily_usage")


def _lock_down_tables(cur):
    """Supabase publie automatiquement les tables du schéma public via son API REST.

    On active la Row Level Security (sans aucune règle) : l'API publique ne voit
    plus rien, tandis que l'application, propriétaire des tables, y accède
    normalement. On retire aussi les droits des rôles publics de Supabase s'ils
    existent. Sans effet gênant sur un PostgreSQL classique.
    """
    cur.execute(
        """SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
           WHERE n.nspname = current_schema() AND c.relkind = 'r' AND c.relname = ANY(%s)
             AND pg_get_userbyid(c.relowner) = current_user AND NOT c.relrowsecurity""",
        (list(APP_TABLES),),
    )
    for (table,) in cur.fetchall():
        log.warning("Activation de la Row Level Security sur la table %s", table)
        cur.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
    cur.execute("SELECT rolname FROM pg_roles WHERE rolname IN ('anon', 'authenticated')")
    public_roles = [r[0] for r in cur.fetchall()]
    if public_roles:
        cur.execute("SAVEPOINT revoke_public")
        try:
            for table in APP_TABLES:
                cur.execute(f'REVOKE ALL ON TABLE "{table}" FROM {", ".join(public_roles)}')
            cur.execute("RELEASE SAVEPOINT revoke_public")
        except psycopg2.Error as exc:
            cur.execute("ROLLBACK TO SAVEPOINT revoke_public")
            log.warning("Impossible de retirer les droits des rôles publics Supabase : %s", exc)


def ping():
    with transaction() as cur:
        cur.execute("SELECT 1")
        cur.fetchone()


# ---------------------------------------------------------------- mots de passe

_HASH_PREFIXES = ("scrypt:", "pbkdf2:")
_DUMMY_HASH = generate_password_hash(secrets.token_hex(16))


def is_hashed(stored):
    return isinstance(stored, str) and stored.startswith(_HASH_PREFIXES)


def hash_password(password):
    return generate_password_hash(password)  # scrypt + sel aléatoire


def verify_password(stored, candidate):
    """Vérifie un mot de passe en temps à peu près constant.

    Accepte encore les anciens mots de passe en clair (pour la migration),
    qui sont ensuite remplacés par un hachage à la connexion suivante.
    """
    if stored is None or not is_hashed(stored):
        # Même coût de calcul que pour un vrai compte : ne révèle pas si le compte existe
        check_password_hash(_DUMMY_HASH, candidate)
        if stored is None:
            return False
        return hmac.compare_digest(stored.encode("utf-8"), candidate.encode("utf-8"))
    return check_password_hash(stored, candidate)


def password_fingerprint(stored, secret_key):
    """Empreinte du mot de passe stocké, mise dans la session.

    Si le mot de passe change, l'empreinte change et toutes les anciennes
    sessions deviennent invalides. HMAC avec la clé secrète : impossible d'en
    déduire quoi que ce soit côté client (le cookie de session est lisible).
    """
    return hmac.new(secret_key.encode("utf-8"), stored.encode("utf-8"), hashlib.sha256).hexdigest()[:32]


def generate_password():
    return secrets.token_urlsafe(18)


# ---------------------------------------------------------------- comptes

@dataclass
class UserRow:
    username: str
    stored_password: str
    remaining: int


def get_user(cur, username):
    cur.execute("SELECT username, mdp, message_restant FROM users WHERE username = %s", (username,))
    row = cur.fetchone()
    return UserRow(row[0], row[1], row[2] or 0) if row else None


def fetch_user(username):
    with transaction() as cur:
        return get_user(cur, username)


def set_password_hash(username, new_hash):
    with transaction() as cur:
        cur.execute("UPDATE users SET mdp = %s WHERE username = %s", (new_hash, username))
        return cur.rowcount == 1


# ---------------------------------------------------------------- connexions ratées

def recent_login_failures(cur, ip, username, window_minutes):
    cur.execute(
        """SELECT
             count(*) FILTER (WHERE ip = %s),
             count(*) FILTER (WHERE username = %s)
           FROM login_failures
           WHERE created_at > now() - make_interval(mins => %s)
             AND (ip = %s OR username = %s)""",
        (ip, username, window_minutes, ip, username),
    )
    by_ip, by_user = cur.fetchone()
    return by_ip, by_user


def record_login_failure(ip, username):
    with transaction() as cur:
        cur.execute("INSERT INTO login_failures (ip, username) VALUES (%s, %s)", (ip, username[:64]))
        if random.random() < 0.02:  # ménage de temps en temps
            cur.execute("DELETE FROM login_failures WHERE created_at < now() - interval '2 days'")


def clear_login_failures(ip, username):
    """Après une connexion réussie : efface seulement les échecs de CE compte depuis CETTE IP.

    (Effacer tous les échecs de l'IP permettrait à un attaquant de remettre à zéro
    son compteur sur le compte d'une victime en se connectant à son propre compte.)
    """
    with transaction() as cur:
        cur.execute("DELETE FROM login_failures WHERE ip = %s AND username = %s", (ip, username))


# ---------------------------------------------------------------- quota de messages

@dataclass
class Reservation:
    usage_id: int
    username: str
    remaining: int


def reserve_message(username, ip, *, per_minute, per_hour, daily_limit, stale_seconds, cost=1):
    """Décompte les crédits d'UN message (cost) AVANT d'appeler OpenAI, en une seule transaction.

    Vérifie dans l'ordre : compte existant, crédits suffisants, pas d'autre réponse
    en cours, limite par minute/heure, plafond global de crédits du jour. Si une
    vérification échoue, rien n'est modifié (ROLLBACK).
    """
    cost = max(1, int(cost))
    with transaction() as cur:
        # FOR UPDATE : deux requêtes du même compte passent l'une après l'autre
        cur.execute("SELECT message_restant FROM users WHERE username = %s FOR UPDATE", (username,))
        row = cur.fetchone()
        if row is None:
            raise ReservationError(401, "session_expired", "Ta session a expiré. Reconnecte-toi pour continuer.")
        available = row[0] or 0
        if available <= 0:
            raise ReservationError(402, "quota_exhausted", "Tu as utilisé tous tes crédits. "
                                   "Demande à l'administrateur de t'en ajouter.")
        if available < cost:
            raise ReservationError(402, "not_enough_credits", f"Ce message coûte {cost} crédits mais il ne t'en reste "
                                   f"que {available}. Retire une pièce jointe ou demande des crédits à l'administrateur.")

        cur.execute(
            """SELECT
                 count(*) FILTER (WHERE status = %s AND created_at > now() - make_interval(secs => %s)),
                 count(*) FILTER (WHERE created_at > now() - interval '1 minute'),
                 count(*),
                 EXTRACT(EPOCH FROM min(created_at) FILTER (WHERE created_at > now() - interval '1 minute')
                                    + interval '1 minute' - now()),
                 EXTRACT(EPOCH FROM min(created_at) + interval '1 hour' - now())
               FROM usage_log
               WHERE username = %s AND created_at > now() - interval '1 hour'""",
            (STATUS_RESERVED, stale_seconds, username),
        )
        in_flight, last_minute, last_hour, wait_minute, wait_hour = cur.fetchone()
        if in_flight:
            raise ReservationError(409, "busy_reply", "Une réponse est déjà en cours (peut-être dans un autre onglet). "
                                   "Attends qu'elle se termine.")
        if last_minute >= per_minute:
            wait = max(1, int(float(wait_minute or 60)) + 1)
            raise ReservationError(429, "user_rate_limited", f"Tu envoies des messages trop vite. "
                                   f"Réessaie dans {_human_delay(wait)}.", retry_after=wait)
        if last_hour >= per_hour:
            wait = max(1, int(float(wait_hour or 3600)) + 1)
            raise ReservationError(429, "user_rate_limited", f"Tu as atteint la limite de {per_hour} messages par heure. "
                                   f"Réessaie dans {_human_delay(wait)}.", retry_after=wait)

        # Plafond global : incrément atomique, refusé si la limite est atteinte
        cur.execute(
            """INSERT INTO daily_usage (day, count)
               SELECT current_date, %(cost)s WHERE %(cost)s <= %(limit)s
               ON CONFLICT (day) DO UPDATE SET count = daily_usage.count + %(cost)s
               WHERE daily_usage.count + %(cost)s <= %(limit)s
               RETURNING day""",
            {"cost": cost, "limit": daily_limit},
        )
        day_row = cur.fetchone()
        if day_row is None:
            log.warning("Plafond global quotidien atteint (%s crédits)", daily_limit)
            raise ReservationError(503, "daily_limit", "Le chatbot a atteint sa limite d'utilisation pour "
                                   "aujourd'hui. Reviens demain !")

        cur.execute(
            "UPDATE users SET message_restant = message_restant - %s WHERE username = %s RETURNING message_restant",
            (cost, username),
        )
        remaining = cur.fetchone()[0]
        cur.execute(
            "INSERT INTO usage_log (username, ip, day, credits) VALUES (%s, %s, %s, %s) RETURNING id",
            (username, ip, day_row[0], cost),
        )
        return Reservation(cur.fetchone()[0], username, remaining)


def finish_reservation(usage_id, status, refund, input_tokens=None, output_tokens=None):
    """Clôt une réservation. Ne fait rien si elle est déjà close (pas de double remboursement)."""
    with transaction() as cur:
        cur.execute(
            """UPDATE usage_log SET status = %s, finished_at = now(), input_tokens = %s, output_tokens = %s
               WHERE id = %s AND status = %s
               RETURNING username, day, credits""",
            (status, input_tokens, output_tokens, usage_id, STATUS_RESERVED),
        )
        row = cur.fetchone()
        if row and refund:
            username, day, credits = row
            cur.execute("UPDATE users SET message_restant = message_restant + %s WHERE username = %s", (credits, username))
            cur.execute("UPDATE daily_usage SET count = GREATEST(count - %s, 0) WHERE day = %s", (credits, day))


def _human_delay(seconds):
    if seconds < 60:
        return f"{seconds} seconde{'s' if seconds > 1 else ''}"
    minutes = (seconds + 59) // 60
    return f"{minutes} minute{'s' if minutes > 1 else ''}"


def get_remaining(username):
    with transaction() as cur:
        cur.execute("SELECT message_restant FROM users WHERE username = %s", (username,))
        row = cur.fetchone()
        return (row[0] or 0) if row else 0
