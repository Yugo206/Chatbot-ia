"""Modèle d'IA, messages d'erreur, conversation, santé de la base et Supabase."""
import os
import subprocess
import sys

import pytest

import ai
import db
import server
from conftest import events, remaining

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def logged(browser, who="alice"):
    b = browser()
    assert b.login(who).status_code == 200
    return b


# ============================================================ modèle et paramètres

def test_parametres_envoyes_au_modele(browser, fake_openai):
    logged(browser).ask().get_data()
    call = fake_openai.calls[-1]
    assert call["model"] == "gpt-6-luna"
    assert call["reasoning_effort"] == "none"
    assert call["max_completion_tokens"] == server.MAX_OUTPUT_TOKENS
    assert call["stream"] is True and call["stream_options"] == {"include_usage": True}
    assert "temperature" not in call and "max_tokens" not in call
    assert call["messages"][0]["role"] == "system"


def test_parametre_refuse_adaptation_automatique(browser, fake_openai):
    fake_openai.reject_params = {"reasoning_effort"}
    b = logged(browser)
    assert events(b.ask().get_data(as_text=True))[-1]["type"] == "done"
    assert "reasoning_effort" not in fake_openai.calls[-1]
    n = len(fake_openai.calls)
    b.ask().get_data()
    assert len(fake_openai.calls) == n + 1           # réglage mémorisé : plus d'essai inutile
    assert remaining("alice") == 3


def test_streaming_interdit_repli_sans_streaming(browser, fake_openai):
    fake_openai.forbid_stream = True
    ev = events(logged(browser).ask().get_data(as_text=True))
    tokens = [e["content"] for e in ev if e["type"] == "token"]
    assert tokens == ["Bonjour le monde"]
    assert ev[-1]["type"] == "done"
    assert fake_openai.calls[-1]["stream"] is False


@pytest.mark.parametrize("kind, code, retryable", [
    ("credit", "ai_no_credit", False),
    ("cle", "ai_config", False),
    ("modele", "ai_config", False),
    ("surcharge", "ai_busy", True),
    ("panne", "ai_down", True),
    ("delai", "ai_timeout", True),
    ("contexte", "conversation_too_long", False),
])
def test_erreurs_openai_traduites_en_messages_clairs(browser, fake_openai, kind, code, retryable):
    fake_openai.fail_on_create = kind
    ev = events(logged(browser).ask().get_data(as_text=True))[-1]
    assert ev["type"] == "error" and ev["code"] == code
    assert ev["retryable"] is retryable and ev["refunded"] is True
    assert "pas été décompté" in ev["content"]
    for jargon in ("quota", "API", "Error", "429", "500", "Traceback"):
        assert jargon not in ev["content"]
    assert remaining("alice") == 5


def test_coupure_en_plein_milieu(browser, fake_openai):
    fake_openai.fail_after = 2
    ev = events(logged(browser).ask().get_data(as_text=True))[-1]
    assert ev["code"] == "ai_unreachable" and ev["refunded"] is False
    assert ev["content"].startswith("La réponse a été interrompue")


def test_reponse_trop_longue_signalee(browser, fake_openai):
    fake_openai.finish_reason = "length"
    ev = events(logged(browser).ask().get_data(as_text=True))
    assert any(e["type"] == "notice" and "trop longue" in e["content"] for e in ev)
    assert ev[-1]["type"] == "done"


def test_mots_cles_du_mode_demo(browser, fake_openai):
    fake_openai.words = None   # comportement démo
    b = logged(browser)
    assert events(b.ask("test #erreur-credit").get_data(as_text=True))[-1]["code"] == "ai_no_credit"
    text = "".join(e.get("content", "") for e in events(b.ask("montre #code").get_data(as_text=True)) if e["type"] == "token")
    assert "```python" in text


def test_tokens_consommes_enregistres(browser):
    logged(browser).ask().get_data()
    with db.transaction() as cur:
        cur.execute("SELECT status, input_tokens, output_tokens FROM usage_log")
        assert cur.fetchall() == [("done", 42, 5)]


def test_mode_demo_demarre_sans_cle_openai():
    env = {"AI_PROVIDER": "fake", "SECRET_KEY": "s" * 40, "DATABASE_URL": "postgresql://x", "PATH": os.environ.get("PATH", "")}
    r = subprocess.run([sys.executable, "-c", "import server, ai; print(ai.DEMO_MODE, ai.MODEL)"],
                       cwd=ROOT, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "True demo"


def test_cle_openai_obligatoire_hors_mode_demo():
    env = {"SECRET_KEY": "s" * 40, "DATABASE_URL": "postgresql://x", "PATH": os.environ.get("PATH", "")}
    r = subprocess.run([sys.executable, "-c", "import server"], cwd=ROOT, env=env, capture_output=True, text=True)
    assert r.returncode != 0 and "OPENAI_API_KEY" in r.stderr


# ============================================================ messages d'erreur côté HTTP

def test_toutes_les_erreurs_ont_un_code_et_un_message(browser):
    b = browser()
    for r in (b.client.get("/nexiste-pas"), b.client.get("/stream"), b.ask(),
              b.post("/login", json={"username": "", "password": ""})):
        data = r.get_json()
        assert r.status_code >= 400
        assert data["code"] and len(data["error"]) > 10


def test_session_expiree_code_clair(browser):
    r = browser().ask()
    assert r.status_code == 401 and r.get_json()["code"] == "session_expired"


def test_jeton_perime_code_csrf(browser):
    b = browser()
    r = b.client.post("/login", json={"username": "a", "password": "b"}, headers={"X-CSRF-Token": "vieux"})
    assert r.status_code == 403 and r.get_json()["code"] == "csrf"


def test_delai_indique_quand_on_envoie_trop_vite(browser, monkeypatch):
    monkeypatch.setattr(server, "USER_MESSAGES_PER_MINUTE", 1)
    b = logged(browser)
    b.ask().get_data()
    r = b.ask()
    assert r.status_code == 429 and r.get_json()["code"] == "user_rate_limited"
    assert 1 <= int(r.headers["Retry-After"]) <= 61
    assert "Réessaie dans" in r.get_json()["error"] and ("seconde" in r.get_json()["error"] or "minute" in r.get_json()["error"])


def test_blocage_connexion_indique_la_duree(browser, monkeypatch):
    monkeypatch.setattr(server, "LOGIN_MAX_FAILURES_PER_USER", 1)
    browser().login("alice", "faux")
    r = browser().login("alice")
    assert r.get_json()["code"] == "login_locked" and r.get_json()["retry_after"] == 900
    assert "15 minutes" in r.get_json()["error"]


def test_erreur_inattendue_avec_reference(browser, monkeypatch):
    b = logged(browser)

    def boom(_username):
        raise RuntimeError("secret interne")
    monkeypatch.setattr(db, "fetch_user", boom)
    r = b.client.get("/me")
    data = r.get_json()
    assert r.status_code == 500 and data["code"] == "server_error"
    assert "référence" in data["error"] and "secret interne" not in data["error"]


def test_base_endormie_message_clair(browser, monkeypatch):
    b = browser()
    monkeypatch.setattr(db, "transaction", lambda: (_ for _ in ()).throw(db.DatabaseUnavailable("timeout expired")))
    r = b.post("/login", json={"username": "alice", "password": "x"})
    assert r.status_code == 503 and r.get_json()["code"] == "db_unavailable"
    assert "se réveille" in r.get_json()["error"] and r.headers["Retry-After"] == "5"


# ============================================================ santé

def test_healthz_sans_base(browser, monkeypatch):
    monkeypatch.setattr(db, "ping", lambda: (_ for _ in ()).throw(AssertionError("ne doit pas toucher la base")))
    r = browser().client.get("/healthz")
    assert r.status_code == 200 and r.get_json() == {"ok": True}


@pytest.mark.parametrize("error, state", [
    ("timeout expired", "starting"),
    ("connection refused", "starting"),
    ('FATAL: password authentication failed for user "postgres"', "misconfigured"),
    ("FATAL: Tenant or user not found", "misconfigured"),
    ("FATAL:  (ENOTFOUND) tenant/user postgres.abcdefghijklmnopqrst not found", "misconfigured"),
])
def test_health_distingue_reveil_et_mauvaise_config(browser, monkeypatch, error, state):
    monkeypatch.setattr(db, "ping", lambda: (_ for _ in ()).throw(db.DatabaseUnavailable(error)))
    r = browser().client.get("/health")
    assert r.status_code == 503
    assert r.get_json()["state"] == state and r.get_json()["message"]
    if "tenant" in error.lower():
        assert "pause" in r.get_json()["message"]


# ============================================================ conversation

def test_conversation_restauree_et_reinitialisee(browser):
    b = logged(browser)
    b.ask("première question").get_data()
    msgs = b.client.get("/conversation").get_json()["messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant"]
    assert msgs[0]["content"] == "première question"

    assert b.post("/conversation/reset").get_json() == {"success": True}
    assert b.client.get("/conversation").get_json()["messages"] == []


def test_conversation_protegee(browser):
    b = browser()
    assert b.client.get("/conversation").status_code == 401
    b.login("alice")
    assert b.client.post("/conversation/reset").status_code == 403   # sans jeton CSRF


def test_me_expose_les_reglages_publics(browser):
    data = logged(browser).client.get("/me").get_json()
    assert data["model"] == "gpt-6-luna" and data["demo"] is False
    assert data["max_input_chars"] == server.MAX_INPUT_CHARS == 1000
    assert data["messages_restants"] == 5


def test_message_de_900_caracteres_accepte(browser):
    r = logged(browser).ask("é" * 900)
    assert r.status_code == 200
    r.get_data()


# ============================================================ Supabase

def test_tables_verrouillees_pour_lapi_publique_supabase():
    with db.transaction() as cur:
        for role in ("anon", "authenticated"):
            cur.execute(f"DO $$ BEGIN CREATE ROLE {role} NOLOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END $$")
            cur.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON users, usage_log TO {role}")
    db._schema_ready = False
    db.ping()   # relance la vérification du schéma
    with db.transaction() as cur:
        cur.execute("SELECT relname, relrowsecurity FROM pg_class WHERE relname = ANY(%s)", (list(db.APP_TABLES),))
        assert all(rls for _, rls in cur.fetchall())
        cur.execute("SELECT has_table_privilege('anon', 'users', 'SELECT'), has_table_privilege('authenticated', 'usage_log', 'INSERT')")
        assert cur.fetchone() == (False, False)
    # l'application, propriétaire des tables, fonctionne toujours
    assert db.fetch_user("alice").remaining == 5
