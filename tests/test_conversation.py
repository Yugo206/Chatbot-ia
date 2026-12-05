"""Conversation : identifiants, modification d'une question, résumé automatique, liens publics."""
import pytest

import db
import fake_ai
import server
from conftest import events, remaining


def logged(browser, name="alice"):
    b = browser()
    assert b.login(name).status_code == 200
    return b


def ask(b, message, **extra):
    r = b.post("/stream", json={"message": message, **extra})
    assert r.status_code == 200, r.get_json()
    return events(r.get_data(as_text=True))


def history(b):
    return b.client.get("/conversation").get_json()


@pytest.fixture
def credits(clean_state):
    with db.transaction() as cur:
        cur.execute("UPDATE users SET message_restant = 100")


# ============================================================ identifiants

def test_ids_renvoyes_et_conserves(browser):
    b = logged(browser)
    done = ask(b, "Première question")[-1]
    data = history(b)
    assert [m["id"] for m in data["messages"]] == [done["ids"]["user"], done["ids"]["assistant"]]
    assert data["summary"] is None
    assert "seq" not in data["messages"][0]


def test_ids_differents_entre_messages(browser, credits):
    b = logged(browser)
    ids = set()
    for i in range(3):
        done = ask(b, f"q{i}")[-1]
        ids.update(done["ids"].values())
    assert len(ids) == 6


# ============================================================ modifier une question

def test_modifier_une_question(browser, fake_openai, credits):
    b = logged(browser)
    first = ask(b, "Capitale de l'Italie ?")[-1]["ids"]
    ask(b, "Et de l'Espagne ?")
    ev = ask(b, "Capitale de la France ?", edit=first["user"])
    assert ev[-1]["type"] == "done" and ev[-1]["messages_restants"] == 97   # coûte comme une nouvelle question

    sent = fake_openai.calls[-1]["messages"]
    assert [m["role"] for m in sent] == ["system", "user"]                  # rien d'avant la question modifiée
    messages = history(b)["messages"]
    assert [m["content"] for m in messages] == ["Capitale de la France ?", "Bonjour le monde"]
    assert messages[0]["id"] == ev[-1]["ids"]["user"] != first["user"]


def test_modifier_garde_ce_qui_precede(browser, fake_openai, credits):
    b = logged(browser)
    ask(b, "A")
    second = ask(b, "B")[-1]["ids"]
    ask(b, "C")
    ask(b, "B bis", edit=second["user"])
    assert [m["content"] for m in fake_openai.calls[-1]["messages"][1:]] == ["A", "Bonjour le monde", "B bis"]
    assert [m["content"] for m in history(b)["messages"] if m["role"] == "user"] == ["A", "B bis"]


@pytest.mark.parametrize("edit", ["inconnu", 42, "x" * 65])
def test_modifier_question_introuvable(browser, edit):
    b = logged(browser)
    r = b.post("/stream", json={"message": "Nouvelle version", "edit": edit})
    assert r.status_code == 409 and r.get_json()["code"] == "edit_unavailable"
    assert remaining("alice") == 5


def test_impossible_de_modifier_une_reponse(browser):
    b = logged(browser)
    bot_id = ask(b, "Question")[-1]["ids"]["assistant"]
    r = b.post("/stream", json={"message": "Piratage", "edit": bot_id})
    assert r.status_code == 409 and remaining("alice") == 4


def test_modifier_la_question_d_un_autre(browser):
    alice = logged(browser)
    target = ask(alice, "Question d'alice")[-1]["ids"]["user"]
    r = logged(browser, "carol").post("/stream", json={"message": "x", "edit": target})
    assert r.status_code == 409
    assert history(alice)["messages"][0]["content"] == "Question d'alice"


def test_modification_echouee_ne_change_rien(browser, fake_openai, credits):
    b = logged(browser)
    first = ask(b, "Question 1")[-1]["ids"]
    ask(b, "Question 2")
    fake_openai.fail_on_create = "surcharge"
    ev = ask(b, "Question 1 corrigée", edit=first["user"])
    assert ev[-1]["type"] == "error" and ev[-1]["refunded"]
    assert [m["content"] for m in history(b)["messages"] if m["role"] == "user"] == ["Question 1", "Question 2"]


# ============================================================ résumé automatique

@pytest.fixture
def short_context(monkeypatch, credits):
    monkeypatch.setattr(server, "MAX_CONTEXT_MESSAGES", 4)
    monkeypatch.setattr(server, "USER_MESSAGES_PER_MINUTE", 100)


def test_resume_des_longues_conversations(browser, fake_openai, short_context):
    b = logged(browser)
    for i in range(3):
        ev = ask(b, f"Question {i}")
        assert not any(e["type"] in ("summarizing", "summary") for e in ev)
    ev = ask(b, "Question 3")
    kinds = [e["type"] for e in ev]
    assert kinds.index("summarizing") < kinds.index("summary") < kinds.index("token")
    assert ev[-1]["messages_restants"] == 96          # le résumé est gratuit

    summary_call, answer_call = fake_openai.calls[-2:]
    assert summary_call["messages"][0]["content"] == server.SUMMARY_SYSTEM_PROMPT
    assert summary_call["messages"][0]["content"].startswith(fake_ai.SUMMARY_MARKER)
    assert summary_call["stream"] is False
    assert "Utilisateur : Question 0" in summary_call["messages"][1]["content"]
    assert "Question 2" not in summary_call["messages"][1]["content"]   # les derniers échanges restent mot pour mot

    sent = answer_call["messages"]
    assert sent[1]["role"] == "system" and "Résumé (démo)" in sent[1]["content"]
    assert [m["content"] for m in sent[2:]] == ["Question 2", "Bonjour le monde", "Question 3"]

    data = history(b)
    covered = data["messages"][3]["id"]
    assert data["summary"]["upto"] == covered == next(e for e in ev if e["type"] == "summary")["upto"]
    assert len(data["messages"]) == 8                 # l'affichage garde tout


def test_jetons_du_resume_comptes(browser, short_context):
    b = logged(browser)
    for i in range(4):
        ask(b, f"Question {i}")
    with db.transaction() as cur:
        cur.execute("SELECT input_tokens, output_tokens FROM usage_log ORDER BY id DESC LIMIT 1")
        assert cur.fetchone() == (42 + 30, 5 + 12)


def test_resume_reutilise_puis_complete(browser, fake_openai, short_context):
    b = logged(browser)
    for i in range(6):
        ask(b, f"Question {i}")
    summaries = [c for c in fake_openai.calls if c["messages"][0]["content"] == server.SUMMARY_SYSTEM_PROMPT]
    assert len(summaries) == 2
    assert "Résumé des messages encore plus anciens" in summaries[1]["messages"][1]["content"]


def test_resume_en_echec_la_reponse_arrive_quand_meme(browser, fake_openai, short_context):
    fake_openai.fail_summary = "panne"
    b = logged(browser)
    for i in range(4):
        ev = ask(b, f"Question {i}")
    assert ev[-1]["type"] == "done"
    assert not any(e["type"] == "summary" for e in ev)
    assert history(b)["summary"] is None
    assert len(fake_openai.calls[-1]["messages"]) == 1 + 4 + 1


def test_resume_desactive(browser, fake_openai, short_context, monkeypatch):
    monkeypatch.setattr(server, "SUMMARY_ENABLED", False)
    b = logged(browser)
    for i in range(5):
        ask(b, f"Question {i}")
    assert all(c["stream"] for c in fake_openai.calls)
    assert browser().client.get("/me").get_json()["summary"] is False


def test_modifier_une_question_deja_resumee_oublie_le_resume(browser, fake_openai, short_context):
    b = logged(browser)
    first = ask(b, "Question 0")[-1]["ids"]["user"]
    for i in range(1, 4):
        ask(b, f"Question {i}")
    assert history(b)["summary"] is not None
    ask(b, "Question 0 corrigée", edit=first)
    assert history(b)["summary"] is None
    assert [m["role"] for m in fake_openai.calls[-1]["messages"]] == ["system", "user"]


# ============================================================ liens publics

def share(b, ids):
    return b.post("/shares", json={"ids": ids})


def test_creer_et_voir_un_lien_public(browser):
    b = logged(browser)
    done = ask(b, "Explique <script>alert(1)</script> la photosynthèse")[-1]
    r = share(b, [done["ids"]["user"], done["ids"]["assistant"]])
    data = r.get_json()
    assert r.status_code == 200 and data["count"] == 2 and data["missing"] == 0
    assert data["path"] == f"/p/{data['id']}" and len(data["id"]) == 8

    visitor = browser().client.get(data["path"])
    html = visitor.get_data(as_text=True)
    assert visitor.status_code == 200
    assert "noindex" in visitor.headers["X-Robots-Tag"] and 'name="robots"' in html
    assert "la photosynthèse" in html and "Bonjour le monde" in html
    assert "<script>alert(1)" not in html and "&lt;script&gt;alert(1)" in html
    assert db.list_shares(owner="alice")[0]["views"] == 1


def test_lien_public_sans_fichiers(browser):
    import base64
    b = logged(browser)
    png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
    up = b.client.post("/attachments", data={"file": (__import__("io").BytesIO(png), "photo-vacances.png")},
                       headers={"X-CSRF-Token": b.csrf}, content_type="multipart/form-data")
    assert up.status_code == 200, up.get_json()
    done = ask(b, "Regarde", attachments=[up.get_json()["attachment"]["id"]])[-1]
    path = share(b, [done["ids"]["user"]]).get_json()["path"]
    html = browser().client.get(path).get_data(as_text=True)
    assert "photo-vacances.png" in html and "data:image" not in html and "base64" not in html


def test_lien_public_messages_choisis_seulement(browser, credits):
    b = logged(browser)
    first = ask(b, "Secret : mon code est 1234")[-1]["ids"]
    second = ask(b, "Question publique")[-1]["ids"]
    path = share(b, [second["user"], "inconnu"]).get_json()["path"]
    html = browser().client.get(path).get_data(as_text=True)
    assert "Question publique" in html and "1234" not in html
    assert first


def test_lien_public_messages_introuvables(browser):
    b = logged(browser)
    r = share(b, ["inconnu"])
    assert r.status_code == 409 and r.get_json()["code"] == "share_unavailable"
    for bad in ([], "abc", [1], ["x" * 65]):
        assert share(b, bad).status_code == 400


def test_lien_public_d_un_autre_impossible(browser):
    alice = logged(browser)
    target = ask(alice, "Message privé d'alice")[-1]["ids"]["user"]
    r = share(logged(browser, "carol"), [target])
    assert r.status_code == 409


def test_mes_liens_et_suppression(browser):
    b = logged(browser)
    done = ask(b, "À partager")[-1]
    share_id = share(b, [done["ids"]["user"]]).get_json()["id"]
    mine = b.client.get("/shares").get_json()
    assert [s["id"] for s in mine["shares"]] == [share_id] and mine["shares"][0]["preview"] == "À partager"

    carol = logged(browser, "carol")
    assert carol.client.get("/shares").get_json()["shares"] == []
    assert carol.delete(f"/shares/{share_id}").status_code == 404
    assert b.delete(f"/shares/{share_id}").status_code == 200
    assert browser().client.get(f"/p/{share_id}").status_code == 404


def test_lien_public_expire(browser):
    b = logged(browser)
    done = ask(b, "Bientôt expiré")[-1]
    share_id = share(b, [done["ids"]["user"]]).get_json()["id"]
    with db.transaction() as cur:
        cur.execute("UPDATE shares SET expires_at = now() - interval '1 minute'")
    r = browser().client.get(f"/p/{share_id}")
    assert r.status_code == 404 and "expiré" in r.get_data(as_text=True)
    assert db.purge_expired_shares() == 1


@pytest.mark.parametrize("share_id", ["court", "abcdefgh1", "abc-efgh", "../../etc"])
def test_lien_public_identifiant_invalide(browser, share_id):
    assert browser().client.get(f"/p/{share_id}").status_code == 404


def test_limite_de_liens_par_personne(browser, monkeypatch):
    monkeypatch.setattr(server, "SHARES_MAX_PER_USER", 2)
    b = logged(browser)
    message = ask(b, "Q")[-1]["ids"]["user"]
    assert share(b, [message]).status_code == 200
    assert share(b, [message]).status_code == 200
    r = share(b, [message])
    assert r.status_code == 409 and r.get_json()["code"] == "share_limit"


def test_admin_voit_et_supprime_les_liens(browser):
    db.create_admin("gerant-7f3k", "un-mot-de-passe-vraiment-long-42")
    b = logged(browser)
    share_id = share(b, [ask(b, "Q")[-1]["ids"]["user"]]).get_json()["id"]
    admin = browser()
    admin.csrf = admin.post("/admin/api/login", json={"username": "gerant-7f3k",
                                                      "password": "un-mot-de-passe-vraiment-long-42"}).get_json()["csrf_token"]
    listed = admin.client.get("/admin/api/shares").get_json()["shares"]
    assert listed[0]["id"] == share_id and listed[0]["owner"] == "alice"
    assert admin.delete(f"/admin/api/shares/{share_id}").status_code == 200
    assert browser().client.get(f"/p/{share_id}").status_code == 404


def test_micro_autorise_pour_la_dictee(browser):
    r = browser().client.get("/")
    assert "microphone=(self)" in r.headers["Permissions-Policy"]
    assert "camera=()" in r.headers["Permissions-Policy"]
