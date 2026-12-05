"""Chaque faille de l'audit (SECURITE.md) a son test : il échouait avant la correction."""
import threading
import time
import types

import pytest
from flask.sessions import SecureCookieSessionInterface

import db
import server
from conftest import PASSWORDS, events, remaining


# ============================================================ 1. sessions falsifiées

def forge_cookie(secret, payload):
    fake_app = types.SimpleNamespace(secret_key=secret, config=server.app.config)
    return SecureCookieSessionInterface().get_signing_serializer(fake_app).dumps(payload)


def test_cookie_forge_avec_ancienne_cle_publique_refuse(browser):
    b = browser()
    b.client.set_cookie(server.app.config["SESSION_COOKIE_NAME"], forge_cookie("dev-secret-key", {"user": "alice"}))
    assert b.client.get("/me").get_json()["logged"] is False
    assert b.ask().status_code in (401, 403)


def test_cookie_sans_empreinte_mot_de_passe_refuse(browser):
    # Même avec la bonne clé, une session sans empreinte valide du mot de passe ne vaut rien
    b = browser()
    cookie = forge_cookie(server.SECRET_KEY, {"user": "alice", "pwv": "0" * 32, "csrf": "x"})
    b.client.set_cookie(server.app.config["SESSION_COOKIE_NAME"], cookie)
    assert b.client.get("/me").get_json()["logged"] is False


def test_changer_le_mot_de_passe_deconnecte_les_sessions(browser):
    b = browser()
    assert b.login("alice").status_code == 200
    assert b.client.get("/me").get_json()["logged"] is True
    db.set_password_hash("alice", db.hash_password("nouveau-mot-de-passe-solide"))
    assert b.client.get("/me").get_json()["logged"] is False


def test_secret_key_faible_refusee():
    import subprocess
    import sys
    env = {"OPENAI_API_KEY": "x", "DATABASE_URL": "postgresql://x", "SECRET_KEY": "dev-secret-key", "PATH": ""}
    r = subprocess.run([sys.executable, "-c", "import server"], cwd=server.app.root_path, env=env, capture_output=True, text=True)
    assert r.returncode != 0 and "SECRET_KEY" in r.stderr


# ============================================================ 2. mots de passe

def test_mot_de_passe_en_clair_migre_au_login(browser):
    assert not db.is_hashed(db.fetch_user("bob").stored_password)
    assert browser().login("bob").status_code == 200
    stored = db.fetch_user("bob").stored_password
    assert db.is_hashed(stored) and PASSWORDS["bob"] not in stored
    # et on peut toujours se connecter après la migration
    assert browser().login("bob").status_code == 200


def test_mauvais_mot_de_passe(browser):
    r = browser().login("alice", "faux")
    assert r.status_code == 401
    assert r.get_json()["code"] == "invalid_credentials"
    # même message pour un compte qui n'existe pas (pas d'énumération des comptes)
    assert browser().login("inconnu", "faux").get_json() == r.get_json()


def test_session_regeneree_au_login(browser):
    b = browser()
    old = b.csrf
    b.login("alice")
    assert b.csrf != old


# ============================================================ 3. force brute

def test_blocage_par_compte_meme_avec_des_ip_differentes(browser, monkeypatch):
    monkeypatch.setattr(server, "LOGIN_MAX_FAILURES_PER_USER", 3)
    for i in range(3):
        b = browser({"REMOTE_ADDR": f"203.0.113.{i + 1}"})
        assert b.login("alice", "faux").status_code == 401
    # même le BON mot de passe est refusé pendant le blocage
    r = browser({"REMOTE_ADDR": "203.0.113.99"}).login("alice")
    assert r.status_code == 429
    # les autres comptes ne sont pas touchés
    assert browser({"REMOTE_ADDR": "203.0.113.99"}).login("carol").status_code == 200


def test_blocage_par_ip_publique(browser, monkeypatch):
    monkeypatch.setattr(server, "LOGIN_MAX_FAILURES_PER_IP", 3)
    for name in ("x1", "x2", "x3"):
        assert browser({"REMOTE_ADDR": "93.184.216.7"}).login(name, "faux").status_code == 401
    assert browser({"REMOTE_ADDR": "93.184.216.7"}).login("alice").status_code == 429
    assert browser({"REMOTE_ADDR": "93.184.216.8"}).login("alice").status_code == 200


def test_ip_du_proxy_ne_bloque_pas_tout_le_monde(browser, monkeypatch):
    # Sans TRUST_PROXY_HOPS, une IP privée = sans doute le proxy de l'hébergeur : pas de blocage global
    monkeypatch.setattr(server, "LOGIN_MAX_FAILURES_PER_IP", 3)
    for name in ("x1", "x2", "x3", "x4"):
        browser({"REMOTE_ADDR": "10.0.0.1"}).login(name, "faux")
    assert browser({"REMOTE_ADDR": "10.0.0.1"}).login("alice").status_code == 200


def test_connexion_reussie_ne_remet_pas_a_zero_le_compteur_dune_victime(browser, monkeypatch):
    monkeypatch.setattr(server, "LOGIN_MAX_FAILURES_PER_USER", 3)
    ip = {"REMOTE_ADDR": "203.0.113.50"}
    for _ in range(2):
        browser(ip).login("alice", "faux")
    assert browser(ip).login("carol").status_code == 200  # l'attaquant se connecte à SON compte
    browser(ip).login("alice", "faux")
    assert browser(ip).login("alice").status_code == 429


def test_anti_flood_login_en_memoire(browser, monkeypatch):
    monkeypatch.setattr(server, "login_limiter", server.FixedWindowLimiter(limit=3, window=60))
    codes = [browser().login("alice", "faux").status_code for _ in range(5)]
    assert codes[-1] == 429


# ============================================================ 4. CSRF / origine

def test_csrf_obligatoire_partout(browser):
    b = browser()
    b.login("alice")
    for path, body in (("/login", {"username": "alice", "password": PASSWORDS["alice"]}), ("/stream", {"message": "x"}), ("/logout", None)):
        assert b.client.post(path, json=body).status_code == 403, path
        assert b.client.post(path, json=body, headers={"X-CSRF-Token": "faux"}).status_code == 403, path


def test_origine_etrangere_refusee(browser):
    b = browser()
    b.login("alice")
    r = b.ask(headers={"Origin": "https://site-pirate.example"})
    assert r.status_code == 403
    assert remaining("alice") == 5


def test_logout_en_get_interdit(browser):
    b = browser()
    b.login("alice")
    assert b.client.get("/logout").status_code == 405
    assert b.client.get("/me").get_json()["logged"] is True


# ============================================================ 5. quota de messages

def test_un_message_coute_un_credit(browser):
    b = browser()
    b.login("alice")
    r = b.ask()
    ev = events(r.get_data(as_text=True))
    assert "".join(e["content"] for e in ev if e["type"] == "token") == "Bonjour le monde"
    assert ev[-1]["type"] == "done" and ev[-1]["messages_restants"] == 4
    assert set(ev[-1]["ids"]) == {"user", "assistant"}
    assert remaining("alice") == 4


def test_quota_epuise(browser):
    with db.transaction() as cur:
        cur.execute("UPDATE users SET message_restant = 0 WHERE username = 'alice'")
    b = browser()
    b.login("alice")
    assert b.ask().status_code == 402


def test_requetes_simultanees_ne_depassent_pas_le_quota(browser, fake_openai):
    with db.transaction() as cur:
        cur.execute("UPDATE users SET message_restant = 1 WHERE username = 'alice'")
    fake_openai.delay = 0.05
    b = browser()
    b.login("alice")
    statuses = []

    def go():
        r = b.ask()
        statuses.append(r.status_code)
        r.get_data()

    threads = [threading.Thread(target=go) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert statuses.count(200) == 1
    assert len(fake_openai.calls) == 1
    assert remaining("alice") == 0


def test_fermer_la_page_pendant_la_reponse_ne_rend_pas_le_message_gratuit(browser, fake_openai):
    fake_openai.delay = 0.05
    b = browser()
    b.login("alice")
    r = b.ask(buffered=False)
    it = iter(r.response)
    next(it), next(it), next(it)  # start, generating, 1er mot
    r.close()
    assert remaining("alice") == 4                 # le message est bien décompté
    assert fake_openai.streams[0].closed           # et OpenAI est coupé tout de suite


def test_erreur_openai_avant_le_premier_mot_rembourse(browser, fake_openai):
    fake_openai.fail_on_create = "panne"
    b = browser()
    b.login("alice")
    body = b.ask().get_data(as_text=True)
    assert "server had an error" not in body       # pas de fuite d'erreur interne
    assert events(body)[-1]["type"] == "error"
    assert remaining("alice") == 5


def test_erreur_openai_apres_des_mots_ne_rembourse_pas(browser, fake_openai):
    fake_openai.fail_after = 2
    b = browser()
    b.login("alice")
    body = b.ask().get_data(as_text=True)
    assert "Connection reset" not in body
    assert remaining("alice") == 4


def test_limite_par_minute(browser, monkeypatch):
    monkeypatch.setattr(server, "USER_MESSAGES_PER_MINUTE", 2)
    b = browser()
    b.login("alice")
    for _ in range(2):
        r = b.ask()
        assert r.status_code == 200
        r.get_data()  # on lit la réponse jusqu'au bout
    assert b.ask().status_code == 429
    assert remaining("alice") == 3


def test_plafond_global_quotidien(browser, monkeypatch):
    monkeypatch.setattr(server, "GLOBAL_DAILY_CREDIT_LIMIT", 2)
    a, c = browser(), browser()
    a.login("alice")
    c.login("carol")
    for who in (a, c):
        r = who.ask()
        assert r.status_code == 200
        r.get_data()
    r = a.ask()
    assert r.status_code == 503 and r.get_json()["code"] == "daily_limit"
    assert remaining("alice") == 4


def test_message_trop_long_refuse_explicitement(browser):
    b = browser()
    b.login("alice")
    r = b.ask("x" * (server.MAX_INPUT_CHARS + 1))
    assert r.status_code == 413 and r.get_json()["code"] == "message_too_long"
    assert remaining("alice") == 5


@pytest.mark.parametrize("payload", [None, [], {"message": 42}, {"message": ["a"]}, {"message": "   "}])
def test_entrees_invalides(browser, payload):
    b = browser()
    b.login("alice")
    r = b.client.post("/stream", json=payload, headers={"X-CSRF-Token": b.csrf})
    assert r.status_code == 400
    assert r.get_json()["code"] in ("bad_request", "message_empty")
    assert remaining("alice") == 5


def test_corps_trop_gros(browser):
    b = browser()
    r = b.client.post("/login", data="x" * 100_000, content_type="application/json", headers={"X-CSRF-Token": b.csrf})
    assert r.status_code == 413


# ============================================================ 6. file d'attente

def test_fermer_longlet_pendant_la_reponse_ne_bloque_pas_les_autres(browser, fake_openai):
    fake_openai.delay = 0.05
    a, c = browser(), browser()
    a.login("alice")
    c.login("carol")
    r = a.ask(buffered=False)
    it = iter(r.response)
    next(it), next(it), next(it)
    r.close()  # alice ferme l'onglet en plein milieu
    assert server.stream_queue.snapshot() == (0, 0)
    body = c.ask().get_data(as_text=True)
    assert events(body)[-1]["type"] == "done"


def test_quitter_la_file_dattente_ne_bloque_pas_les_autres(browser, fake_openai):
    fake_openai.delay = 0.1
    a, b_, c = browser(), browser(), browser()
    a.login("alice")
    b_.login("bob")
    c.login("carol")
    ra = a.ask(buffered=False)
    ita = iter(ra.response)
    next(ita), next(ita)                         # alice est servie
    rb = b_.ask(buffered=False)
    itb = iter(rb.response)
    assert next(itb).startswith(b"data: ")       # start
    assert b'"queue"' in next(itb)                # bob attend
    rb.close()                                    # bob s'impatiente
    assert remaining("bob") == 5                  # pas de réponse = pas décompté
    for _ in ita:
        pass                                      # alice termine
    body = c.ask().get_data(as_text=True)
    assert events(body)[-1]["type"] == "done"     # carol passe


def test_deconnexion_avant_le_debut_du_flux(browser):
    b = browser()
    b.login("alice")
    r = b.ask(buffered=False)
    r.close()                                     # le générateur n'a jamais démarré
    assert server.stream_queue.snapshot() == (0, 0)
    assert remaining("alice") == 5


def test_deuxieme_message_pendant_une_reponse_refuse_clairement(browser, fake_openai):
    fake_openai.delay = 0.1
    b = browser()
    b.login("alice")
    r1 = b.ask(buffered=False)
    it = iter(r1.response)
    next(it), next(it)
    r2 = b.ask()
    assert r2.status_code == 409 and r2.get_json()["code"] == "busy_reply"
    for _ in it:
        pass
    r1.close()
    assert events(b.ask().get_data(as_text=True))[-1]["type"] == "done"


def test_file_pleine(browser, fake_openai, monkeypatch):
    monkeypatch.setattr(server, "stream_queue", server.FairQueue(slots=1, max_waiting=1))
    fake_openai.delay = 0.1
    a, c = browser(), browser()
    a.login("alice")
    c.login("carol")
    ra = a.ask(buffered=False)
    ita = iter(ra.response)
    next(ita)                                     # alice a un ticket dans la file (pas encore servie)
    r = c.ask()
    assert r.status_code == 503
    assert remaining("carol") == 5
    ra.close()


def test_attente_trop_longue_rembourse(browser, fake_openai, monkeypatch):
    monkeypatch.setattr(server, "QUEUE_TIMEOUT_SECONDS", 1)
    fake_openai.delay = 0.6
    a, c = browser(), browser()
    a.login("alice")
    c.login("carol")
    ra = a.ask(buffered=False)
    ita = iter(ra.response)
    next(ita), next(ita)
    body = c.ask().get_data(as_text=True)
    assert "pas été décompté" in events(body)[-1]["content"]
    assert remaining("carol") == 5
    ra.close()


# ============================================================ 7. divers

def test_entetes_de_securite(browser):
    r = browser().client.get("/")
    csp = r.headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "unsafe-inline" not in csp and "frame-ancestors 'none'" in csp
    assert r.headers["X-Frame-Options"] == "DENY"
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert "max-age" in r.headers["Strict-Transport-Security"]
    assert "Access-Control-Allow-Origin" not in r.headers


def test_cookie_de_session_durci(browser):
    b = browser()
    r = b.login("alice")
    cookie = r.headers["Set-Cookie"]
    assert cookie.startswith("__Host-chatbot=")
    for flag in ("Secure", "HttpOnly", "SameSite=Strict", "Path=/"):
        assert flag in cookie


def test_pas_de_cors_pour_les_autres_sites(browser):
    r = browser().client.get("/me", headers={"Origin": "https://site-pirate.example"})
    assert "Access-Control-Allow-Origin" not in r.headers
    assert "Access-Control-Allow-Credentials" not in r.headers


def test_historique_efface_a_la_deconnexion(browser, fake_openai):
    b = browser()
    b.login("alice")
    b.ask("je m'appelle Alice").get_data()
    b.post("/logout")
    b.csrf = b.client.get("/me").get_json()["csrf_token"]
    b.login("alice")
    b.ask("comment je m'appelle ?").get_data()
    last_call = fake_openai.calls[-1]["messages"]
    assert all("Alice" not in m["content"] for m in last_call)


def test_historique_conserve_entre_deux_messages(browser, fake_openai):
    b = browser()
    b.login("alice")
    b.ask("premier").get_data()
    b.ask("second").get_data()
    roles = [m["role"] for m in fake_openai.calls[-1]["messages"]]
    assert roles == ["system", "user", "assistant", "user"]


def test_colonne_mdp_elargie_pour_les_hachages():
    with db.transaction() as cur:
        cur.execute("SELECT data_type FROM information_schema.columns WHERE table_name='users' AND column_name='mdp'")
        assert cur.fetchone()[0] == "text"


def test_health_mis_en_cache(browser, monkeypatch):
    calls = []
    monkeypatch.setattr(db, "ping", lambda: calls.append(1))
    b = browser()
    for _ in range(10):
        assert b.client.get("/health").status_code == 200
    assert len(calls) <= 1
