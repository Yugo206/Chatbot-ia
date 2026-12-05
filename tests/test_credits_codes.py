"""Packs de crédits et codes prépayés (paiement en main propre)."""
import threading

import pytest

import db
import packs
import server
from conftest import remaining


def logged(browser, name="alice"):
    b = browser()
    assert b.login(name).status_code == 200
    return b


def new_code(pack="Classique", credits=550, price=500):
    return db.create_codes(pack, credits, price, 1, "test-admin")[0]


# ============================================================ packs

def test_packs_par_defaut_dans_les_reglages(browser):
    data = browser().client.get("/me").get_json()
    assert [(p["name"], p["credits"], p["price_cents"], p["bonus"]) for p in data["packs"]] == [
        ("Découverte", 100, 100, 0), ("Classique", 550, 500, 10), ("Grand", 1200, 1000, 20)]
    assert data["packs"][1]["badge"] == "Le plus choisi"
    assert "main propre" in data["payment"]


def test_packs_personnalises():
    result = packs.parse_packs("🎁 Mini|50|0,50 ; Maxi|1000|5|Promo")
    assert result[0] == {"id": "mini", "emoji": "🎁", "name": "Mini", "credits": 50, "price_cents": 50,
                         "badge": None, "bonus": 0}
    assert result[1]["bonus"] == 100 and result[1]["badge"] == "Promo"


@pytest.mark.parametrize("raw", ["", "Mini|abc|1", "Mini|10", "Mini|10|0", "A|1|1;A|2|2"])
def test_packs_invalides(raw):
    with pytest.raises(packs.PackError):
        packs.parse_packs(raw)


# ============================================================ codes

def test_code_utilise_une_seule_fois(browser):
    code = new_code()
    b = logged(browser)
    r = b.post("/codes/redeem", json={"code": code})
    assert r.status_code == 200
    assert r.get_json() == {"success": True, "credits": 550, "pack": "Classique", "messages_restants": 555}
    assert remaining("alice") == 555

    again = b.post("/codes/redeem", json={"code": code})
    assert again.status_code == 409 and again.get_json()["code"] == "code_used"
    assert "déjà utilisé ce code" in again.get_json()["error"]

    other = logged(browser, "carol").post("/codes/redeem", json={"code": code})
    assert other.status_code == 409 and "Ce code a déjà été utilisé" in other.get_json()["error"]
    assert remaining("alice") == 555 and remaining("carol") == 5


def test_code_tolere_minuscules_espaces_et_tirets(browser):
    code = new_code(credits=100, price=100)
    messy = "  " + code.lower().replace("-", " ") + " "
    r = logged(browser).post("/codes/redeem", json={"code": messy})
    assert r.status_code == 200 and r.get_json()["credits"] == 100


def test_code_jamais_stocke_en_clair():
    code = new_code()
    with db.transaction() as cur:
        cur.execute("SELECT * FROM credit_codes")
        row = " ".join(str(v) for v in cur.fetchone())
    assert code.replace("-", "") not in row and code not in row


def test_code_inconnu_puis_blocage(browser, monkeypatch):
    monkeypatch.setattr(server, "CODE_MAX_FAILURES_PER_USER", 3)
    b = logged(browser)
    for _ in range(3):
        r = b.post("/codes/redeem", json={"code": "AAAA-BBBB-CCCC"})
        assert r.status_code == 400 and r.get_json()["code"] == "code_invalid"
    good = new_code()
    r = b.post("/codes/redeem", json={"code": good})
    assert r.status_code == 429 and r.get_json()["code"] == "code_locked"
    assert remaining("alice") == 5
    # Le blocage ne vise que les codes : la connexion et les messages restent possibles
    assert b.ask().status_code == 200


def test_code_mal_forme(browser):
    b = logged(browser)
    for bad in ("", "   ", "x" * 65):
        r = b.post("/codes/redeem", json={"code": bad})
        assert r.status_code == 400 and r.get_json()["code"] == "code_missing"
    r = b.post("/codes/redeem", json={"code": "O0O0-1111-IIII"})   # caractères exclus des codes
    assert r.get_json()["code"] == "code_invalid"


def test_code_annule(browser):
    code = new_code()
    code_id = db.list_codes()[0]["id"]
    assert db.cancel_code(code_id)
    assert not db.cancel_code(code_id)
    r = logged(browser).post("/codes/redeem", json={"code": code})
    assert r.status_code == 409 and r.get_json()["code"] == "code_cancelled"
    assert remaining("alice") == 5


def test_code_utilise_par_deux_personnes_en_meme_temps():
    code = new_code(credits=100, price=100)
    results = []
    barrier = threading.Barrier(4)

    def redeem(name):
        barrier.wait()
        results.append(db.redeem_code(name, code).status)

    threads = [threading.Thread(target=redeem, args=(n,)) for n in ("alice", "bob", "carol", "alice")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == ["ok", "used", "used", "used"]
    assert remaining("alice") + remaining("bob") + remaining("carol") == 15 + 100


def test_code_demande_une_session_et_le_jeton_csrf(browser):
    code = new_code()
    anonymous = browser()
    assert anonymous.post("/codes/redeem", json={"code": code}).status_code == 401
    b = logged(browser)
    r = b.client.post("/codes/redeem", json={"code": code})   # sans X-CSRF-Token
    assert r.status_code == 403 and r.get_json()["code"] == "csrf"
    assert remaining("alice") == 5


def test_historique_des_credits():
    code = new_code(credits=100, price=100)
    db.redeem_code("alice", code)
    db.adjust_credits("alice", -50, reason="admin", detail="erreur de saisie", actor="gerant")
    log = db.recent_credit_log()
    assert [(e["username"], e["delta"], e["reason"]) for e in log] == [("alice", -50, "admin"), ("alice", 100, "code")]


def test_retrait_de_credits_jamais_negatif():
    assert db.adjust_credits("alice", -1000, reason="admin") == 0
    assert remaining("alice") == 0
