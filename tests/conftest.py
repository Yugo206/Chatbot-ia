"""Tests de sécurité : ils tournent contre une VRAIE base PostgreSQL de test.

  TEST_DATABASE_URL=postgresql://postgres@localhost:5432/chatbot_test pytest

ATTENTION : la base indiquée est VIDÉE à chaque test. Ne mets jamais la base de production.
"""
import os
import sys
import threading
import time
import types

import pytest

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
if not TEST_DATABASE_URL:
    pytest.skip("TEST_DATABASE_URL non défini : tests ignorés", allow_module_level=True)

os.environ.update({
    "OPENAI_API_KEY": "sk-test-factice",
    "SECRET_KEY": "t" * 64,
    "DATABASE_URL": TEST_DATABASE_URL,
    "DATABASE_SSLMODE": os.environ.get("TEST_DATABASE_SSLMODE", "disable"),
    "LOG_LEVEL": "WARNING",
})
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402
import server  # noqa: E402

PASSWORDS = {"alice": "alice-mot-de-passe", "bob": "bob-ancien-mdp", "carol": "carol-mot-de-passe"}


# ------------------------------------------------------------------ faux OpenAI

class FakeStream:
    def __init__(self, owner):
        self.owner = owner
        self.closed = False

    def __iter__(self):
        for i, word in enumerate(self.owner.words):
            if self.owner.fail_after is not None and i >= self.owner.fail_after:
                raise RuntimeError("panne OpenAI simulée (détail secret)")
            time.sleep(self.owner.delay)
            yield types.SimpleNamespace(choices=[types.SimpleNamespace(delta=types.SimpleNamespace(content=word))])

    def close(self):
        self.closed = True


class FakeOpenAI:
    def __init__(self):
        self.words = ["Bonjour", " ", "le", " ", "monde"]
        self.delay = 0.0
        self.fail_on_create = False
        self.fail_after = None
        self.calls = []
        self.streams = []
        self._lock = threading.Lock()
        self.chat = types.SimpleNamespace(completions=types.SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        with self._lock:
            self.calls.append(kwargs)
        if self.fail_on_create:
            raise RuntimeError("clé OpenAI invalide (détail secret)")
        stream = FakeStream(self)
        self.streams.append(stream)
        return stream


# ------------------------------------------------------------------ fixtures

@pytest.fixture(autouse=True)
def clean_state(monkeypatch):
    with db.transaction() as cur:
        cur.execute("DROP TABLE IF EXISTS users, login_failures, usage_log, daily_usage")
        # Table "à l'ancienne" : colonne courte et mots de passe en clair, comme avant la correction
        cur.execute("CREATE TABLE users (username VARCHAR(50), mdp VARCHAR(50), message_restant INTEGER)")
    db._schema_ready = False
    with db.transaction() as cur:
        cur.execute("INSERT INTO users VALUES (%s, %s, 5)", ("alice", db.hash_password(PASSWORDS["alice"])))
        cur.execute("INSERT INTO users VALUES (%s, %s, 5)", ("bob", PASSWORDS["bob"]))  # ancien mot de passe en clair
        cur.execute("INSERT INTO users VALUES (%s, %s, 5)", ("carol", db.hash_password(PASSWORDS["carol"])))

    fake = FakeOpenAI()
    monkeypatch.setattr(server, "client", fake)
    monkeypatch.setattr(server, "stream_queue", server.FairQueue(slots=1, max_waiting=20))
    monkeypatch.setattr(server, "conversations", server.ConversationStore(max_messages=10))
    for limiter in (server.flood_limiter, server.login_limiter, server.stream_limiter):
        limiter.reset()
    server._health["at"] = 0.0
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
