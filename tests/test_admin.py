"""Espace d'administration : comptes séparés, identifiant unique, mot de passe long."""
import time

import pytest

import db
import server
from conftest import PASSWORDS, remaining

ADMIN = "gerant-7f3k"
ADMIN_PASSWORD = "un-mot-de-passe-vraiment-long-42"


@pytest.fixture
def admin(browser):
    db.create_admin(ADMIN, ADMIN_PASSWORD)
    b = browser()
    r = b.post("/admin/api/login", json={"username": ADMIN, "password": ADMIN_PASSWORD})
    assert r.status_code == 200, r.get_json()
    b.csrf = r.get_json()["csrf_token"]
    return b


# ============================================================ création des administrateurs

def test_mot_de_passe_admin_long_obligatoire():
    with pytest.raises(db.AccountError, match="20 caractères"):
        db.create_admin(ADMIN, "trop-court")


@pytest.mark.parametrize("name", ["alice", "ALICE", "Bob"])
def test_identifiant_admin_different_des_utilisateurs(name):
    with pytest.raises(db.AccountError, match="déjà pris"):
        db.create_admin(name, ADMIN_PASSWORD)


def test_utilisateur_ne_peut_pas_prendre_le_nom_d_un_admin():
    db.create_admin(ADMIN, ADMIN_PASSWORD)
    with pytest.raises(db.AccountError, match="déjà pris"):
        db.create_user(ADMIN.upper(), db.hash_password("x" * 12), 5)


@pytest.mark.parametrize("name", ["admin", "Admin", "admin2", "administrateur", "root", "ROOT_1", "gerant", "test"])
def test_identifiant_admin_trop_facile_refuse(name):
    with pytest.raises(db.AccountError, match="trop facile"):
        db.create_admin(name, ADMIN_PASSWORD)


def test_mot_de_passe_admin_sans_identifiant():
    with pytest.raises(db.AccountError, match="identifiant"):
        db.create_admin(ADMIN, "mon-identifiant-" + ADMIN + "-123")


def test_admin_stocke_hache():
    db.create_admin(ADMIN, ADMIN_PASSWORD)
    stored = db.fetch_admin(ADMIN).password_hash
    assert ADMIN_PASSWORD not in stored and db.is_hashed(stored)


# ============================================================ connexion

def test_page_admin_non_indexee(browser):
    r = browser().client.get("/admin")
    assert r.status_code == 200 and "noindex" in r.headers["X-Robots-Tag"]


def test_connexion_admin(admin):
    me = admin.client.get("/admin/api/me").get_json()
    assert me["logged"] and me["username"] == ADMIN


def test_comptes_admin_et_utilisateur_separes(browser):
    db.create_admin(ADMIN, ADMIN_PASSWORD)
    b = browser()
    # Un utilisateur ne peut pas entrer dans l'admin, et l'admin ne peut pas se connecter au chat
    r = b.post("/admin/api/login", json={"username": "alice", "password": PASSWORDS["alice"]})
    assert r.status_code == 401
    r = b.post("/login", json={"username": ADMIN, "password": ADMIN_PASSWORD})
    assert r.status_code == 401


def test_session_utilisateur_n_ouvre_pas_l_admin(browser):
    b = browser()
    b.login("alice")
    for path in ("/admin/api/users", "/admin/api/codes", "/admin/api/overview", "/admin/api/shares"):
        r = b.client.get(path)
        assert r.status_code == 401 and r.get_json()["code"] == "admin_session_expired"
    r = b.post("/admin/api/users/alice/credits", json={"delta": 1000})
    assert r.status_code == 401 and remaining("alice") == 5


def test_connexion_admin_deconnecte_le_chat(admin):
    assert admin.client.get("/me").get_json()["logged"] is False


def test_mauvais_mot_de_passe_puis_blocage(browser, monkeypatch):
    monkeypatch.setattr(server, "ADMIN_MAX_FAILURES_PER_USER", 3)
    db.create_admin(ADMIN, ADMIN_PASSWORD)
    b = browser()
    for _ in range(3):
        r = b.post("/admin/api/login", json={"username": ADMIN, "password": "mauvais-mot-de-passe-long"})
        assert r.status_code == 401
    r = b.post("/admin/api/login", json={"username": ADMIN, "password": ADMIN_PASSWORD})
    assert r.status_code == 429 and r.get_json()["code"] == "login_locked"


def test_echecs_admin_et_utilisateur_comptes_a_part(browser, monkeypatch):
    monkeypatch.setattr(server, "ADMIN_MAX_FAILURES_PER_USER", 2)
    b = browser()
    for _ in range(2):
        b.post("/admin/api/login", json={"username": "alice", "password": "nimporte-quoi-de-long"})
    assert b.login("alice").status_code == 200   # la connexion au chat d'alice n'est pas bloquée


def test_session_admin_expire(admin):
    with admin.client.session_transaction() as sess:
        sess["admin_at"] = int(time.time()) - server.ADMIN_SESSION_MINUTES * 60 - 5
    r = admin.client.get("/admin/api/users")
    assert r.status_code == 401
    assert admin.client.get("/admin/api/me").get_json()["logged"] is False


def test_changement_mot_de_passe_admin_deconnecte(admin):
    db.set_admin_password(ADMIN, ADMIN_PASSWORD + "-nouveau")
    assert admin.client.get("/admin/api/users").status_code == 401


def test_admin_supprime_deconnecte(admin):
    assert db.delete_admin(ADMIN)
    assert admin.client.get("/admin/api/users").status_code == 401


def test_actions_admin_exigent_le_jeton_csrf(admin):
    r = admin.client.post("/admin/api/users/alice/credits", json={"delta": 10})
    assert r.status_code == 403 and remaining("alice") == 5


def test_deconnexion_admin(admin):
    r = admin.post("/admin/api/logout")
    assert r.status_code == 200
    assert admin.client.get("/admin/api/users").status_code == 401


# ============================================================ comptes utilisateurs

def test_liste_des_utilisateurs(admin):
    users = admin.client.get("/admin/api/users").get_json()["users"]
    assert [(u["username"], u["credits"]) for u in users] == [("alice", 5), ("bob", 5), ("carol", 5)]


def test_ajouter_et_retirer_des_credits(admin):
    r = admin.post("/admin/api/users/alice/credits", json={"delta": 100, "note": "payé 1 €"})
    assert r.get_json() == {"success": True, "username": "alice", "credits": 105}
    r = admin.post("/admin/api/users/alice/credits", json={"delta": -200})
    assert r.get_json()["credits"] == 0
    entry = db.recent_credit_log()[1]
    assert entry["actor"] == ADMIN and entry["detail"] == "payé 1 €" and entry["delta"] == 100


@pytest.mark.parametrize("delta", [0, "10", 1.5, True, None, 10_000_000])
def test_credits_invalides(admin, delta):
    r = admin.post("/admin/api/users/alice/credits", json={"delta": delta})
    assert r.status_code == 400 and remaining("alice") == 5


def test_credits_utilisateur_inconnu(admin):
    r = admin.post("/admin/api/users/personne/credits", json={"delta": 5})
    assert r.status_code == 404


def test_creer_un_compte(admin, browser):
    r = admin.post("/admin/api/users", json={"username": "dora", "credits": 100})
    data = r.get_json()
    assert r.status_code == 200 and data["generated"] and len(data["password"]) >= 12
    b = browser()
    assert b.login("dora", data["password"]).get_json()["messages_restants"] == 100
    assert db.recent_credit_log()[0]["reason"] == "creation"

    again = admin.post("/admin/api/users", json={"username": "Dora", "credits": 1})
    assert again.status_code == 409 and "déjà pris" in again.get_json()["error"]
    bad = admin.post("/admin/api/users", json={"username": "a b", "credits": 1})
    assert bad.status_code == 409 and "Identifiant invalide" in bad.get_json()["error"]


def test_creer_un_compte_avec_mot_de_passe_choisi(admin, browser):
    r = admin.post("/admin/api/users", json={"username": "eve", "credits": 0, "password": "mot-de-passe-eve"})
    assert r.get_json()["generated"] is False
    assert browser().login("eve", "mot-de-passe-eve").status_code == 200
    short = admin.post("/admin/api/users", json={"username": "fred", "credits": 0, "password": "court"})
    assert short.status_code == 409


def test_reinitialiser_un_mot_de_passe(admin, browser):
    user = browser()
    user.login("alice")
    r = admin.post("/admin/api/users/alice/password", json={})
    new_password = r.get_json()["password"]
    assert r.status_code == 200 and new_password != PASSWORDS["alice"]
    # L'ancienne session d'alice est fermée, l'ancien mot de passe ne marche plus
    assert user.client.get("/me").get_json()["logged"] is False
    assert browser().login("alice").status_code == 401
    assert browser().login("alice", new_password).status_code == 200


# ============================================================ codes

def test_generer_lister_annuler_des_codes(admin, browser):
    r = admin.post("/admin/api/codes", json={"pack": "classique", "count": 3})
    data = r.get_json()
    assert r.status_code == 200 and data["credits"] == 550 and data["price_cents"] == 500
    assert len(data["codes"]) == 3 and all(len(c) == 14 and c.count("-") == 2 for c in data["codes"])

    listed = admin.client.get("/admin/api/codes").get_json()["codes"]
    assert len(listed) == 3 and all(c["status"] == "active" for c in listed)
    assert all(c["hint"] == code[-4:] for c, code in zip(sorted(listed, key=lambda c: c["hint"]),
                                                         sorted(data["codes"], key=lambda c: c[-4:])))
    assert not any(code in str(listed) for code in data["codes"])

    target = listed[0]
    assert admin.post(f"/admin/api/codes/{target['id']}/cancel").status_code == 200
    assert admin.post(f"/admin/api/codes/{target['id']}/cancel").status_code == 409

    b = browser()
    b.login("alice")
    used = next(code for code in data["codes"] if code.endswith(listed[1]["hint"]))
    assert b.post("/codes/redeem", json={"code": used}).status_code == 200
    statuses = {c["id"]: (c["status"], c["used_by"]) for c in admin.client.get("/admin/api/codes").get_json()["codes"]}
    assert statuses[target["id"]] == ("cancelled", None)
    assert statuses[listed[1]["id"]] == ("used", "alice")


def test_codes_sur_mesure(admin):
    r = admin.post("/admin/api/codes", json={"pack": "", "credits": 42, "price_cents": 0, "count": 1})
    assert r.get_json()["pack"] == "Sur mesure" and r.get_json()["credits"] == 42


@pytest.mark.parametrize("body", [{"pack": "classique", "count": 0}, {"pack": "classique", "count": 101},
                                  {"pack": "inconnu"}, {"credits": 0}, {"credits": 10, "price_cents": -1}])
def test_codes_requete_invalide(admin, body):
    assert admin.post("/admin/api/codes", json=body).status_code == 400


# ============================================================ tableau de bord

def test_vue_d_ensemble(admin, browser):
    b = browser()
    b.login("alice")
    b.ask().get_data()
    db.create_codes("Grand", 1200, 1000, 2, ADMIN)
    data = admin.client.get("/admin/api/overview").get_json()
    stats = data["stats"]
    assert stats["users"] == 3 and stats["credits_today"] == 1 and stats["messages_30d"] == 1
    assert stats["codes_active"] == 2 and stats["codes_active_cents"] == 2000
    assert len(data["days"]) == 30 and data["days"][-1]["credits"] == 1
