"""Tests de sécurité : ils tournent contre une VRAIE base PostgreSQL de test.

  TEST_DATABASE_URL=postgresql://postgres@localhost:5432/chatbot_test pytest

ATTENTION : la base indiquée est VIDÉE à chaque test. Ne mets jamais la base de production.
"""
import os
import sys

import pytest

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
if not TEST_DATABASE_URL:
    pytest.skip("TEST_DATABASE_URL non défini : tests ignorés", allow_module_level=True)

os.environ.update({
    # Configuration de production (OpenAI, gpt-6-luna) ; le client est remplacé par le faux modèle
    "AI_PROVIDER": "openai",
    "OPENAI_API_KEY": "sk-test-factice",
    "SECRET_KEY": "t" * 64,
    "DATABASE_URL": TEST_DATABASE_URL,
    "DATABASE_SSLMODE": os.environ.get("TEST_DATABASE_SSLMODE", "disable"),
    "LOG_LEVEL": "WARNING",
})
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ai  # noqa: E402
import db  # noqa: E402
import server  # noqa: E402
from fake_ai import FakeOpenAI  # noqa: E402
import supabase_wake  # noqa: E402

PASSWORDS = {"alice": "alice-mot-de-passe", "bob": "bob-ancien-mdp", "carol": "carol-mot-de-passe"}


# ------------------------------------------------------------------ fixtures

@pytest.fixture(autouse=True)
def clean_state(monkeypatch):
    with db.transaction() as cur:
        cur.execute("DROP TABLE IF EXISTS users, login_failures, usage_log, daily_usage, "
                    "admins, credit_codes, credit_log, shares, generated_images")
        # Table "à l'ancienne" : colonne courte et mots de passe en clair, comme avant la correction
        cur.execute("CREATE TABLE users (username VARCHAR(50), mdp VARCHAR(50), message_restant INTEGER)")
    db._schema_ready = False
    with db.transaction() as cur:
        cur.execute("INSERT INTO users VALUES (%s, %s, 5)", ("alice", db.hash_password(PASSWORDS["alice"])))
        cur.execute("INSERT INTO users VALUES (%s, %s, 5)", ("bob", PASSWORDS["bob"]))  # ancien mot de passe en clair
        cur.execute("INSERT INTO users VALUES (%s, %s, 5)", ("carol", db.hash_password(PASSWORDS["carol"])))

    fake = FakeOpenAI()
    fake.words = ["Bonjour", " ", "le", " ", "monde"]
    fake.delay = 0.0
    monkeypatch.setattr(ai, "client", fake)
    monkeypatch.setattr(ai, "_adjustments", {})
    monkeypatch.setattr(server, "stream_queue", server.FairQueue(slots=1, max_waiting=20))
    monkeypatch.setattr(server, "conversations", server.ConversationStore(max_messages=10))
    for limiter in (server.flood_limiter, server.login_limiter, server.stream_limiter, server.upload_limiter,
                    server.code_limiter, server.share_limiter, server.admin_login_limiter):
        limiter.reset()
    server.attachment_store.clear()
    server._health.update(at=0.0, cause=None)
    supabase_wake.reset()
    monkeypatch.delenv("SUPABASE_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("SUPABASE_PROJECT_REF", raising=False)
    yield fake


@pytest.fixture
def fake_openai(clean_state):
    return clean_state


class Browser:
    """Un navigateur simulé : cookies + jeton CSRF, comme le vrai front."""

    def __init__(self, environ=None):
        self.client = server.app.test_client()
        if environ:
            self.client.environ_base.update(environ)
        self.csrf = self.client.get("/me").get_json()["csrf_token"]

    def post(self, path, json=None, headers=None, **kwargs):
        h = {"X-CSRF-Token": self.csrf}
        h.update(headers or {})
        return self.client.post(path, json=json, headers=h, **kwargs)

    def delete(self, path, headers=None, **kwargs):
        h = {"X-CSRF-Token": self.csrf}
        h.update(headers or {})
        return self.client.delete(path, headers=h, **kwargs)

    def login(self, username, password=None):
        r = self.post("/login", json={"username": username, "password": password or PASSWORDS[username]})
        if r.status_code == 200:
            self.csrf = r.get_json()["csrf_token"]
        return r

    def ask(self, message="salut", **kwargs):
        return self.post("/stream", json={"message": message}, **kwargs)


@pytest.fixture
def browser():
    return Browser


def remaining(username):
    with db.transaction() as cur:
        cur.execute("SELECT message_restant FROM users WHERE username = %s", (username,))
        return cur.fetchone()[0]


def events(body):
    """Découpe une réponse SSE en liste d'événements."""
    import json
    return [json.loads(chunk[len("data: "):]) for chunk in body.split("\n\n") if chunk.startswith("data: ")]
