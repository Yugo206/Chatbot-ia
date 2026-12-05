"""Accès PostgreSQL : connexions, schéma, comptes, crédits, codes, liens publics et limites.

Tout ce qui doit rester vrai même avec plusieurs processus (quota de messages,
tentatives de connexion ratées, plafond global quotidien) est stocké ici, dans
la base, et modifié de façon atomique.
"""
import hashlib
import hmac
import json
import logging
import os
import random
import re
import secrets
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field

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

-- Échecs : connexion (login), espace admin (admin), codes prépayés (code)
ALTER TABLE login_failures ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'login';

-- Administrateurs : comptes séparés des utilisateurs, identifiant unique
CREATE TABLE IF NOT EXISTS admins (
    username      TEXT PRIMARY KEY,
    password_hash TEXT NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Codes prépayés : seul le hachage est gardé (un code en clair vaut de l'argent)
CREATE TABLE IF NOT EXISTS credit_codes (
    id           BIGSERIAL PRIMARY KEY,
    code_hash    TEXT NOT NULL UNIQUE,
    hint         TEXT NOT NULL,
    pack         TEXT NOT NULL,
    credits      INTEGER NOT NULL CHECK (credits > 0),
    price_cents  INTEGER NOT NULL DEFAULT 0,
    status       TEXT NOT NULL DEFAULT 'active',
    created_by   TEXT NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    used_by      TEXT,
    used_at      TIMESTAMPTZ,
    cancelled_at TIMESTAMPTZ
);

-- Historique des crédits ajoutés ou retirés hors messages (codes, administration)
CREATE TABLE IF NOT EXISTS credit_log (
    id         BIGSERIAL PRIMARY KEY,
    username   TEXT NOT NULL,
    delta      INTEGER NOT NULL,
    reason     TEXT NOT NULL,
    detail     TEXT,
    actor      TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS credit_log_user_idx ON credit_log (username, created_at);

-- Liens publics : copie figée des messages choisis
CREATE TABLE IF NOT EXISTS shares (
    id         TEXT PRIMARY KEY,
    owner      TEXT NOT NULL,
    messages   JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL,
    views      INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS shares_owner_idx ON shares (owner, created_at);

-- Préférences de chaque compte (style des réponses...)
ALTER TABLE users ADD COLUMN IF NOT EXISTS prefs JSONB NOT NULL DEFAULT '{}'::jsonb;

-- Recherches internet et images créées pour ce message (pour estimer le coût réel)
ALTER TABLE usage_log ADD COLUMN IF NOT EXISTS web_searches INTEGER NOT NULL DEFAULT 0;
ALTER TABLE usage_log ADD COLUMN IF NOT EXISTS images INTEGER NOT NULL DEFAULT 0;

-- Images créées par l'IA : visibles uniquement par leur propriétaire, effacées après expiration
CREATE TABLE IF NOT EXISTS generated_images (
    id         TEXT PRIMARY KEY,
    owner      TEXT NOT NULL,
    prompt     TEXT NOT NULL,
    mime       TEXT NOT NULL,
    data       BYTEA NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS generated_images_owner_idx ON generated_images (owner, created_at);
CREATE INDEX IF NOT EXISTS generated_images_expiry_idx ON generated_images (expires_at);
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


APP_TABLES = ("users", "login_failures", "usage_log", "daily_usage", "admins", "credit_codes", "credit_log", "shares",
              "generated_images")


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
    prefs: dict = field(default_factory=dict)


def get_user(cur, username):
    cur.execute("SELECT username, mdp, message_restant, prefs FROM users WHERE username = %s", (username,))
    row = cur.fetchone()
    return UserRow(row[0], row[1], row[2] or 0, row[3] if isinstance(row[3], dict) else {}) if row else None


def fetch_user(username):
    with transaction() as cur:
        return get_user(cur, username)


def set_password_hash(username, new_hash):
    with transaction() as cur:
        cur.execute("UPDATE users SET mdp = %s WHERE username = %s", (new_hash, username))
        return cur.rowcount == 1


def set_prefs(username, prefs):
    """Remplace les préférences du compte (dictionnaire déjà validé par le serveur)."""
    with transaction() as cur:
        cur.execute("UPDATE users SET prefs = %s WHERE username = %s", (json.dumps(prefs), username))
        return cur.rowcount == 1


# ---------------------------------------------------------------- connexions ratées

def recent_login_failures(cur, ip, username, window_minutes, kind="login"):
    """Échecs récents depuis cette IP et sur ce compte (kind : login, admin ou code)."""
    cur.execute(
        """SELECT
             count(*) FILTER (WHERE ip = %s),
             count(*) FILTER (WHERE username = %s)
           FROM login_failures
           WHERE created_at > now() - make_interval(mins => %s)
             AND kind = %s AND (ip = %s OR username = %s)""",
        (ip, username, window_minutes, kind, ip, username),
    )
    by_ip, by_user = cur.fetchone()
    return by_ip, by_user


def record_login_failure(ip, username, kind="login"):
    with transaction() as cur:
        cur.execute("INSERT INTO login_failures (ip, username, kind) VALUES (%s, %s, %s)", (ip, username[:64], kind))
        if random.random() < 0.02:  # ménage de temps en temps
            cur.execute("DELETE FROM login_failures WHERE created_at < now() - interval '2 days'")


def clear_login_failures(ip, username, kind="login"):
    """Après une connexion réussie : efface seulement les échecs de CE compte depuis CETTE IP.

    (Effacer tous les échecs de l'IP permettrait à un attaquant de remettre à zéro
    son compteur sur le compte d'une victime en se connectant à son propre compte.)
    """
    with transaction() as cur:
        cur.execute("DELETE FROM login_failures WHERE ip = %s AND username = %s AND kind = %s", (ip, username, kind))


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


def finish_reservation(usage_id, status, refund, input_tokens=None, output_tokens=None, web_searches=0, images=0):
    """Clôt une réservation. Ne fait rien si elle est déjà close (pas de double remboursement)."""
    with transaction() as cur:
        cur.execute(
            """UPDATE usage_log SET status = %s, finished_at = now(), input_tokens = %s, output_tokens = %s,
                                    web_searches = %s, images = %s
               WHERE id = %s AND status = %s
               RETURNING username, day, credits""",
            (status, input_tokens, output_tokens, web_searches or 0, images or 0, usage_id, STATUS_RESERVED),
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


# ---------------------------------------------------------------- comptes (création unique)

USERNAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,63}$")


class AccountError(Exception):
    """Création ou modification de compte impossible (message clair)."""


def create_user(username, password_hash, credits, actor=None):
    """Crée un compte utilisateur. L'identifiant ne doit exister ni chez les utilisateurs ni chez les admins."""
    if not USERNAME_RE.match(username or ""):
        raise AccountError("Identifiant invalide : 2 à 64 caractères, lettres, chiffres, point, tiret ou tiret bas.")
    if credits < 0:
        raise AccountError("Le nombre de crédits ne peut pas être négatif.")
    with transaction() as cur:
        # (pas de ON CONFLICT : les anciennes tables users n'ont pas forcément de clé unique)
        cur.execute("LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE")
        cur.execute("SELECT 1 FROM users WHERE lower(username) = lower(%s) UNION ALL "
                    "SELECT 1 FROM admins WHERE lower(username) = lower(%s)", (username, username))
        if cur.fetchone():
            raise AccountError(f"L'identifiant {username!r} est déjà pris.")
        cur.execute("INSERT INTO users (username, mdp, message_restant) VALUES (%s, %s, %s)",
                    (username, password_hash, credits))
        if credits:
            cur.execute("INSERT INTO credit_log (username, delta, reason, detail, actor) VALUES (%s, %s, 'creation', %s, %s)",
                        (username, credits, "crédits de départ", actor))


def list_users():
    with transaction() as cur:
        cur.execute(
            """SELECT u.username, u.message_restant,
                      max(l.created_at),
                      coalesce(sum(l.credits) FILTER (WHERE l.created_at > now() - interval '30 days'
                                                     AND l.status <> %s), 0)
               FROM users u LEFT JOIN usage_log l ON l.username = u.username
               GROUP BY u.username, u.message_restant
               ORDER BY lower(u.username)""",
            (STATUS_REFUNDED,),
        )
        return [{"username": r[0], "credits": r[1] or 0, "last_use": r[2].isoformat() if r[2] else None,
                 "credits_30d": int(r[3])} for r in cur.fetchall()]


def adjust_credits(username, delta, *, reason, detail=None, actor=None):
    """Ajoute (ou retire) des crédits. Le solde ne descend jamais sous zéro. Renvoie le nouveau solde."""
    with transaction() as cur:
        cur.execute("SELECT message_restant FROM users WHERE username = %s FOR UPDATE", (username,))
        row = cur.fetchone()
        if row is None:
            raise AccountError(f"Utilisateur {username!r} introuvable.")
        before = row[0] or 0
        after = max(0, before + delta)
        cur.execute("UPDATE users SET message_restant = %s WHERE username = %s", (after, username))
        if after != before:
            cur.execute("INSERT INTO credit_log (username, delta, reason, detail, actor) VALUES (%s, %s, %s, %s, %s)",
                        (username, after - before, reason, detail, actor))
        return after


# ---------------------------------------------------------------- administrateurs

ADMIN_MIN_PASSWORD = 20
# Identifiants que les robots essaient en premier : refusés pour l'administration
GUESSABLE_ADMIN_NAMES = {
    "admin", "admins", "administrateur", "administrator", "administration", "root", "superuser", "super",
    "sysadmin", "webmaster", "manager", "gerant", "patron", "owner", "proprietaire", "support", "test",
    "demo", "user", "guest", "operator", "moderateur", "moderator", "staff", "chatbot", "chatbotpro",
}


def _guessable_admin_name(username):
    letters = re.sub(r"[^a-z]", "", username.lower())
    return letters in GUESSABLE_ADMIN_NAMES or username.lower() in GUESSABLE_ADMIN_NAMES


@dataclass
class AdminRow:
    username: str
    password_hash: str


def get_admin(cur, username):
    cur.execute("SELECT username, password_hash FROM admins WHERE username = %s", (username,))
    row = cur.fetchone()
    return AdminRow(row[0], row[1]) if row else None


def fetch_admin(username):
    with transaction() as cur:
        return get_admin(cur, username)


def create_admin(username, password):
    if not USERNAME_RE.match(username or ""):
        raise AccountError("Identifiant invalide : 2 à 64 caractères, lettres, chiffres, point, tiret ou tiret bas.")
    if _guessable_admin_name(username):
        raise AccountError(f"L'identifiant {username!r} est trop facile à deviner (c'est le premier essayé par les robots). "
                           f"Choisis un identifiant unique, par exemple « gerant-{secrets.token_hex(2)} ».")
    if len(password) < ADMIN_MIN_PASSWORD:
        raise AccountError(f"Mot de passe administrateur trop court : {ADMIN_MIN_PASSWORD} caractères minimum.")
    if username.lower() in password.lower():
        raise AccountError("Le mot de passe ne doit pas contenir l'identifiant.")
    with transaction() as cur:
        cur.execute("LOCK TABLE admins IN SHARE ROW EXCLUSIVE MODE")
        cur.execute("SELECT 1 FROM users WHERE lower(username) = lower(%s) UNION ALL "
                    "SELECT 1 FROM admins WHERE lower(username) = lower(%s)", (username, username))
        if cur.fetchone():
            raise AccountError(f"L'identifiant {username!r} est déjà pris (par un utilisateur ou un administrateur). "
                               "Choisis un identifiant unique pour l'administration.")
        cur.execute("INSERT INTO admins (username, password_hash) VALUES (%s, %s)", (username, hash_password(password)))


def set_admin_password(username, password):
    if len(password) < ADMIN_MIN_PASSWORD:
        raise AccountError(f"Mot de passe administrateur trop court : {ADMIN_MIN_PASSWORD} caractères minimum.")
    if username.lower() in password.lower():
        raise AccountError("Le mot de passe ne doit pas contenir l'identifiant.")
    with transaction() as cur:
        cur.execute("UPDATE admins SET password_hash = %s WHERE username = %s", (hash_password(password), username))
        if cur.rowcount == 0:
            raise AccountError(f"Administrateur {username!r} introuvable.")


def list_admins():
    with transaction() as cur:
        cur.execute("SELECT username, created_at FROM admins ORDER BY username")
        return cur.fetchall()


def delete_admin(username):
    with transaction() as cur:
        cur.execute("DELETE FROM admins WHERE username = %s", (username,))
        return cur.rowcount == 1


def generate_admin_password():
    return secrets.token_urlsafe(24)   # 32 caractères


# ---------------------------------------------------------------- codes prépayés

# Sans 0/O, 1/I/L : impossible de se tromper en recopiant un code
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 12   # 31^12 ≈ 2^59 possibilités


def normalize_code(text):
    """« k7qf m2xp-9wht » -> « K7QFM2XP9WHT », ou None si ce n'est pas un code possible."""
    raw = re.sub(r"[\s\-_.]", "", str(text or "")).upper()
    if len(raw) != CODE_LENGTH or any(ch not in CODE_ALPHABET for ch in raw):
        return None
    return raw


def format_code(raw):
    return "-".join(raw[i:i + 4] for i in range(0, len(raw), 4))


def _code_hash(raw):
    return hashlib.sha256(("chatbot-code:" + raw).encode()).hexdigest()


def create_codes(pack, credits, price_cents, count, actor):
    """Génère `count` codes. Les codes en clair ne sont renvoyés qu'ici, une seule fois."""
    codes = []
    with transaction() as cur:
        while len(codes) < count:
            raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
            cur.execute(
                """INSERT INTO credit_codes (code_hash, hint, pack, credits, price_cents, created_by)
                   VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (code_hash) DO NOTHING""",
                (_code_hash(raw), raw[-4:], pack, credits, price_cents, actor),
            )
            if cur.rowcount == 1:
                codes.append(format_code(raw))
    return codes


@dataclass
class Redemption:
    status: str            # ok, invalid, used, cancelled
    credits: int = 0
    pack: str = ""
    balance: int = 0
    used_by_you: bool = False


def redeem_code(username, text):
    """Utilise un code : une seule fois, de façon atomique (deux personnes ne peuvent pas l'utiliser en même temps)."""
    raw = normalize_code(text)
    if raw is None:
        return Redemption("invalid")
    digest = _code_hash(raw)
    with transaction() as cur:
        cur.execute(
            """UPDATE credit_codes SET status = 'used', used_by = %s, used_at = now()
               WHERE code_hash = %s AND status = 'active' RETURNING credits, pack, id""",
            (username, digest),
        )
        row = cur.fetchone()
        if row is None:
            cur.execute("SELECT status, used_by FROM credit_codes WHERE code_hash = %s", (digest,))
            found = cur.fetchone()
            if found is None:
                return Redemption("invalid")
            return Redemption(found[0] if found[0] in ("used", "cancelled") else "invalid",
                              used_by_you=found[1] == username)
        credits, pack, code_id = row
        cur.execute("UPDATE users SET message_restant = message_restant + %s WHERE username = %s RETURNING message_restant",
                    (credits, username))
        balance = cur.fetchone()
        if balance is None:
            raise AccountError("Compte introuvable.")   # ROLLBACK : le code reste utilisable
        cur.execute("INSERT INTO credit_log (username, delta, reason, detail, actor) VALUES (%s, %s, 'code', %s, %s)",
                    (username, credits, f"code n°{code_id} ({pack})", username))
        return Redemption("ok", credits=credits, pack=pack, balance=balance[0])


def list_codes(limit=500):
    with transaction() as cur:
        cur.execute(
            """SELECT id, hint, pack, credits, price_cents, status, created_by, created_at, used_by, used_at
               FROM credit_codes ORDER BY created_at DESC, id DESC LIMIT %s""",
            (limit,),
        )
        return [{"id": r[0], "hint": r[1], "pack": r[2], "credits": r[3], "price_cents": r[4], "status": r[5],
                 "created_by": r[6], "created_at": r[7].isoformat(), "used_by": r[8],
                 "used_at": r[9].isoformat() if r[9] else None} for r in cur.fetchall()]


def cancel_code(code_id):
    with transaction() as cur:
        cur.execute("UPDATE credit_codes SET status = 'cancelled', cancelled_at = now() WHERE id = %s AND status = 'active'",
                    (code_id,))
        return cur.rowcount == 1


# ---------------------------------------------------------------- liens publics

SHARE_ID_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
SHARE_ID_LENGTH = 8   # 62^8 ≈ 2^47 : impossible à deviner
SHARE_ID_RE = re.compile(r"^[A-Za-z0-9]{8}$")


class ShareLimit(Exception):
    pass


def create_share(owner, messages, ttl_days, max_per_user):
    with transaction() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(727274002, hashtext(%s))", (owner,))
        cur.execute("SELECT count(*) FROM shares WHERE owner = %s AND expires_at > now()", (owner,))
        if cur.fetchone()[0] >= max_per_user:
            raise ShareLimit()
        for _ in range(5):
            share_id = "".join(secrets.choice(SHARE_ID_ALPHABET) for _ in range(SHARE_ID_LENGTH))
            cur.execute(
                """INSERT INTO shares (id, owner, messages, expires_at)
                   VALUES (%s, %s, %s, now() + make_interval(days => %s))
                   ON CONFLICT (id) DO NOTHING RETURNING expires_at""",
                (share_id, owner, json.dumps(messages, ensure_ascii=False), ttl_days),
            )
            row = cur.fetchone()
            if row:
                return share_id, row[0]
    raise RuntimeError("Impossible de créer un identifiant de lien unique")


def view_share(share_id):
    """Contenu d'un lien encore valide (et compte la visite), ou None."""
    if not SHARE_ID_RE.match(share_id or ""):
        return None
    with transaction() as cur:
        cur.execute(
            """UPDATE shares SET views = views + 1 WHERE id = %s AND expires_at > now()
               RETURNING messages, created_at, expires_at""",
            (share_id,),
        )
        row = cur.fetchone()
        if row is None:
            return None
        messages = row[0] if isinstance(row[0], list) else json.loads(row[0])
        return {"messages": messages, "created_at": row[1].isoformat(), "expires_at": row[2].isoformat()}


def list_shares(owner=None, limit=500):
    with transaction() as cur:
        cur.execute(
            """SELECT id, owner, messages, created_at, expires_at, views FROM shares
               WHERE expires_at > now() AND (%s::text IS NULL OR owner = %s)
               ORDER BY created_at DESC LIMIT %s""",
            (owner, owner, limit),
        )
        result = []
        for share_id, share_owner, messages, created, expires, views in cur.fetchall():
            messages = messages if isinstance(messages, list) else json.loads(messages)
            first = next((m.get("content", "") for m in messages if m.get("role") == "user"), "")
            result.append({"id": share_id, "owner": share_owner, "count": len(messages), "preview": first[:90],
                           "created_at": created.isoformat(), "expires_at": expires.isoformat(), "views": views})
        return result


def delete_share(share_id, owner=None):
    with transaction() as cur:
        cur.execute("DELETE FROM shares WHERE id = %s AND (%s::text IS NULL OR owner = %s)", (share_id, owner, owner))
        return cur.rowcount == 1


def purge_expired_shares():
    with transaction() as cur:
        cur.execute("DELETE FROM shares WHERE expires_at < now()")
        return cur.rowcount


# ---------------------------------------------------------------- images créées par l'IA

IMAGE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{16}$")


def save_image(owner, prompt, mime, data, ttl_days):
    image_id = secrets.token_urlsafe(12)   # 16 caractères, 96 bits : impossible à deviner
    with transaction() as cur:
        cur.execute(
            """INSERT INTO generated_images (id, owner, prompt, mime, data, expires_at)
               VALUES (%s, %s, %s, %s, %s, now() + make_interval(days => %s))""",
            (image_id, owner, prompt[:2000], mime, psycopg2.Binary(data), ttl_days),
        )
    return image_id


def get_image(image_id, owner):
    """L'image (mime, octets) si elle appartient à `owner` et n'a pas expiré, sinon None."""
    if not IMAGE_ID_RE.match(image_id or ""):
        return None
    with transaction() as cur:
        cur.execute("SELECT mime, data FROM generated_images WHERE id = %s AND owner = %s AND expires_at > now()",
                    (image_id, owner))
        row = cur.fetchone()
    return (row[0], bytes(row[1])) if row else None


def purge_expired_images():
    with transaction() as cur:
        cur.execute("DELETE FROM generated_images WHERE expires_at < now()")
        return cur.rowcount


# ---------------------------------------------------------------- historique des crédits (utilisateur)

def credit_history(username, days=30, limit=50):
    """Ce que l'utilisateur voit dans « Mes crédits » : ajouts et consommation par jour."""
    with transaction() as cur:
        cur.execute(
            """SELECT created_at, delta, reason, CASE WHEN reason = 'code' THEN detail END
               FROM credit_log WHERE username = %s ORDER BY created_at DESC, id DESC LIMIT %s""",
            (username, limit),
        )
        log_rows = [{"created_at": r[0].isoformat(), "delta": r[1], "reason": r[2], "detail": r[3]} for r in cur.fetchall()]
        cur.execute(
            """SELECT day, sum(credits), count(*), coalesce(sum(web_searches), 0), coalesce(sum(images), 0)
               FROM usage_log
               WHERE username = %s AND day > current_date - %s AND status <> %s
               GROUP BY day ORDER BY day DESC""",
            (username, days, STATUS_REFUNDED),
        )
        day_rows = [{"day": r[0].isoformat(), "credits": int(r[1]), "messages": r[2],
                     "searches": int(r[3]), "images": int(r[4])} for r in cur.fetchall()]
    return {"log": log_rows, "days": day_rows, "total_30d": sum(d["credits"] for d in day_rows)}


# ---------------------------------------------------------------- statistiques (administration)

def admin_overview():
    with transaction() as cur:
        cur.execute("SELECT count(*), coalesce(sum(message_restant), 0) FROM users")
        users, outstanding = cur.fetchone()
        # Crédits : sans les messages remboursés. Coût : tout ce qu'OpenAI a facturé, remboursé ou non.
        cur.execute(
            """SELECT
                 coalesce(sum(credits) FILTER (WHERE day = current_date AND status <> %s), 0),
                 coalesce(sum(credits) FILTER (WHERE day > current_date - 7 AND status <> %s), 0),
                 coalesce(sum(credits) FILTER (WHERE status <> %s), 0),
                 coalesce(sum(input_tokens), 0), coalesce(sum(output_tokens), 0),
                 count(*) FILTER (WHERE status <> %s),
                 coalesce(sum(web_searches), 0), coalesce(sum(images), 0)
               FROM usage_log WHERE day > current_date - 30""",
            (STATUS_REFUNDED,) * 4,
        )
        today, week, month, tokens_in, tokens_out, messages, searches, images = cur.fetchone()
        cur.execute(
            """SELECT
                 count(*) FILTER (WHERE status = 'active'),
                 coalesce(sum(price_cents) FILTER (WHERE status = 'active'), 0),
                 count(*) FILTER (WHERE status = 'used'),
                 coalesce(sum(price_cents) FILTER (WHERE status = 'used'), 0)
               FROM credit_codes"""
        )
        active_codes, active_value, used_codes, used_value = cur.fetchone()
        cur.execute("SELECT count(*) FROM shares WHERE expires_at > now()")
        shares = cur.fetchone()[0]
    return {
        "users": users, "credits_outstanding": int(outstanding),
        "credits_today": int(today), "credits_7d": int(week), "credits_30d": int(month), "messages_30d": messages,
        "tokens_in_30d": int(tokens_in), "tokens_out_30d": int(tokens_out),
        "web_searches_30d": int(searches), "images_30d": int(images),
        "codes_active": active_codes, "codes_active_cents": int(active_value),
        "codes_used": used_codes, "codes_used_cents": int(used_value), "shares_active": shares,
    }


def usage_by_day(days=30):
    """Crédits et messages par jour (jours sans activité compris), du plus ancien au plus récent."""
    with transaction() as cur:
        cur.execute(
            """SELECT d::date, coalesce(sum(l.credits), 0), count(l.id)
               FROM generate_series(current_date - (%s - 1), current_date, interval '1 day') AS d
               LEFT JOIN usage_log l ON l.day = d::date AND l.status <> %s
               GROUP BY d ORDER BY d""",
            (days, STATUS_REFUNDED),
        )
        return [{"day": r[0].isoformat(), "credits": int(r[1]), "messages": r[2]} for r in cur.fetchall()]


def recent_credit_log(limit=50):
    with transaction() as cur:
        cur.execute("SELECT username, delta, reason, detail, actor, created_at FROM credit_log "
                    "ORDER BY created_at DESC, id DESC LIMIT %s", (limit,))
        return [{"username": r[0], "delta": r[1], "reason": r[2], "detail": r[3], "actor": r[4],
                 "created_at": r[5].isoformat()} for r in cur.fetchall()]
