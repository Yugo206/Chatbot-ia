"""Compte (mot de passe, style, historique des crédits), recherche sur internet et images créées par l'IA."""
import pytest

import ai
import db
import server
from conftest import PASSWORDS, events, remaining


def logged(browser, name="alice"):
    b = browser()
    assert b.login(name).status_code == 200
    return b


def ask(b, message="salut", **extra):
    r = b.post("/stream", json={"message": message, **extra})
    assert r.status_code == 200, r.get_json()
    return events(r.get_data(as_text=True))


def set_credits(username, n):
    with db.transaction() as cur:
        cur.execute("UPDATE users SET message_restant = %s WHERE username = %s", (n, username))


def last_usage(username="alice"):
    with db.transaction() as cur:
        cur.execute("SELECT status, credits, web_searches, images FROM usage_log WHERE username = %s "
                    "ORDER BY id DESC LIMIT 1", (username,))
        return cur.fetchone()


def system_of(call):
    return call["messages"][0]["content"] if "messages" in call else call["input"][0]["content"]


# ============================================================ changer son mot de passe

NEW_PASSWORD = "un-nouveau-mot-de-passe"


def test_changer_son_mot_de_passe(browser):
    phone, laptop = logged(browser), logged(browser)
    r = laptop.post("/account/password", json={"current": PASSWORDS["alice"], "new": NEW_PASSWORD})
    assert r.status_code == 200 and r.get_json()["success"] is True
    assert laptop.client.get("/me").get_json()["logged"] is True        # cet appareil reste connecté
    assert phone.client.get("/me").get_json()["logged"] is False        # les autres sont déconnectés
    assert browser().login("alice", PASSWORDS["alice"]).status_code == 401
    assert browser().login("alice", NEW_PASSWORD).status_code == 200
    with db.transaction() as cur:
        cur.execute("SELECT mdp FROM users WHERE username = 'alice'")
        assert NEW_PASSWORD not in cur.fetchone()[0]                     # haché, jamais en clair


def test_mot_de_passe_actuel_faux_puis_blocage(browser, monkeypatch):
    monkeypatch.setattr(server, "LOGIN_MAX_FAILURES_PER_USER", 2)
    b = logged(browser)
    for _ in range(2):
        r = b.post("/account/password", json={"current": "pas-le-bon", "new": NEW_PASSWORD})
        assert r.status_code == 400 and r.get_json()["code"] == "wrong_password"
    r = b.post("/account/password", json={"current": PASSWORDS["alice"], "new": NEW_PASSWORD})
    assert r.status_code == 429 and r.get_json()["code"] == "login_locked"
    assert browser().login("alice").status_code == 429                  # compte comme des connexions ratées


@pytest.mark.parametrize("new, why", [
    ("court", "trop court"),
    (PASSWORDS["alice"], "différent"),
    ("alice-1234567890", "nom d'utilisateur"),
    ("x" * 300, "trop long"),
])
def test_nouveau_mot_de_passe_refuse(browser, new, why):
    r = logged(browser).post("/account/password", json={"current": PASSWORDS["alice"], "new": new})
    assert r.status_code == 400 and r.get_json()["code"] == "weak_password"
    assert why in r.get_json()["error"]
    assert browser().login("alice").status_code == 200                  # rien n'a changé


@pytest.mark.parametrize("body", [{}, {"current": "", "new": NEW_PASSWORD}, {"current": 1, "new": NEW_PASSWORD},
                                  {"current": PASSWORDS["alice"], "new": None}])
def test_changer_mot_de_passe_champs_manquants(browser, body):
    r = logged(browser).post("/account/password", json=body)
    assert r.status_code == 400 and r.get_json()["code"] == "missing_fields"


def test_changer_mot_de_passe_exige_session_et_jeton(browser):
    anonymous = browser()
    r = anonymous.post("/account/password", json={"current": PASSWORDS["alice"], "new": NEW_PASSWORD})
    assert r.status_code == 401
    b = logged(browser)
    r = b.post("/account/password", json={"current": PASSWORDS["alice"], "new": NEW_PASSWORD},
               headers={"X-CSRF-Token": "faux"})
    assert r.status_code == 403 and r.get_json()["code"] == "csrf"


# ============================================================ style des réponses

def test_style_par_defaut(browser, fake_openai):
    b = logged(browser)
    assert b.client.get("/me").get_json()["prefs"] == {"length": "normal", "tone": "tu"}
    ask(b)
    system = system_of(fake_openai.calls[-1])
    assert system.startswith(server.SYSTEM_PROMPT)
    assert "Tutoie l'utilisateur." in system and "Nous sommes le " in system


def test_style_enregistre_et_envoye_a_l_ia(browser, fake_openai):
    b = logged(browser)
    r = b.post("/account/style", json={"length": "court", "tone": "vous"})
    assert r.status_code == 200 and r.get_json()["prefs"] == {"length": "court", "tone": "vous"}
    other_device = logged(browser)
    assert other_device.client.get("/me").get_json()["prefs"] == {"length": "court", "tone": "vous"}
    ask(b)
    system = system_of(fake_openai.calls[-1])
    assert "Vouvoie l'utilisateur." in system and "réponses courtes" in system
    b.post("/account/style", json={"length": "detaille"})                # un seul réglage à la fois
    assert b.client.get("/me").get_json()["prefs"] == {"length": "detaille", "tone": "vous"}


@pytest.mark.parametrize("body", [{"length": "enorme"}, {"tone": ["tu"]}, {"tone": None}, {"length": 1}])
def test_style_invalide(browser, body):
    b = logged(browser)
    assert b.post("/account/style", json=body).status_code == 400
    assert b.client.get("/me").get_json()["prefs"] == {"length": "normal", "tone": "tu"}


def test_style_ignore_les_valeurs_inconnues_en_base(browser):
    db.set_prefs("alice", {"length": "<script>", "tone": "vous", "autre": 1})
    assert logged(browser).client.get("/me").get_json()["prefs"] == {"length": "normal", "tone": "vous"}


# ============================================================ historique des crédits

def test_historique_des_credits(browser, fake_openai):
    code = db.create_codes("Classique", 550, 500, 1, "gerant")[0]
    db.redeem_code("alice", code)
    db.adjust_credits("alice", -5, reason="admin", detail="note privée de l'admin", actor="gerant")
    b = logged(browser)
    ask(b)
    fake_openai.fail_on_create = "panne"
    ask(b)                                                               # remboursé : n'apparaît pas
    data = b.client.get("/credits/history").get_json()
    assert [(e["delta"], e["reason"]) for e in data["log"]] == [(-5, "admin"), (550, "code")]
    assert data["log"][0]["detail"] is None                              # les notes de l'admin restent privées
    assert "Classique" in data["log"][1]["detail"]
    assert len(data["days"]) == 1 and data["days"][0]["credits"] == 1 and data["days"][0]["messages"] == 1
    assert data["total_30d"] == 1 and data["messages_restants"] == remaining("alice")


def test_historique_des_credits_prive(browser):
    assert browser().client.get("/credits/history").status_code == 401
    db.adjust_credits("bob", 10, reason="admin")
    assert logged(browser).client.get("/credits/history").get_json()["log"] == []


# ============================================================ recherche sur internet

def test_recherche_activee_coute_un_credit_de_plus(browser, fake_openai):
    b = logged(browser)
    ev = ask(b, "Quel temps fait-il à Paris ?", search="on")
    kinds = [e["type"] for e in ev]
    assert kinds[0] == "start" and ev[0]["cost"] == 2
    assert "searching" in kinds and kinds[-1] == "done"
    assert "".join(e["content"] for e in ev if e["type"] == "token") == "Bonjour le monde"
    assert [s["url"] for s in ev[-1]["sources"]] == ["https://fr.wikipedia.org/wiki/Agent_conversationnel",
                                                      "https://www.service-public.fr/"]
    call = fake_openai.calls[-1]
    assert call["api"] == "responses" and call["tools"] == [{"type": "web_search"}]
    assert "chercher sur internet" in system_of(call)
    assert remaining("alice") == 3
    assert last_usage() == ("done", 2, 1, 0)
    saved = b.client.get("/conversation").get_json()["messages"][-1]
    assert saved["sources"] == ev[-1]["sources"]


def test_ia_propose_une_recherche_sans_rien_decompter(browser, fake_openai):
    fake_openai.tool_call = {"recherche": "météo Paris demain", "raison": "La météo change tous les jours."}
    b = logged(browser)
    ev = ask(b, "Il fera beau demain ?")
    offer = ev[-1]
    assert offer["type"] == "search_offer" and offer["query"] == "météo Paris demain"
    assert offer["reason"] == "La météo change tous les jours." and offer["credits"] == 1
    assert offer["messages_restants"] == 5 and remaining("alice") == 5
    assert last_usage()[0] == "refunded"
    assert fake_openai.calls[-1]["tools"][0]["function"]["name"] == "demander_recherche_internet"
    assert b.client.get("/conversation").get_json()["messages"] == []   # rien d'enregistré
    # L'utilisateur accepte : la question repart avec la recherche (2 crédits)
    fake_openai.tool_call = None
    assert ask(b, "Il fera beau demain ?", search="on")[-1]["type"] == "done"
    assert remaining("alice") == 3


def test_recherche_refusee_reponse_sans_internet(browser, fake_openai):
    fake_openai.tool_call = {"recherche": "x", "raison": "y"}
    ev = ask(logged(browser), "Il fera beau demain ?", search="off")
    assert ev[-1]["type"] == "done"                                      # pas d'outil proposé : réponse normale
    call = fake_openai.calls[-1]
    assert "tools" not in call and "pas accès à internet" in system_of(call)
    assert remaining("alice") == 4


def test_demande_de_recherche_en_mode_demo(browser, fake_openai):
    fake_openai.words = None                                             # mots-clés du mode démo
    ev = ask(logged(browser), "Le prix de l'essence aujourd'hui #internet")
    assert ev[-1]["type"] == "search_offer" and "essence" in ev[-1]["query"]


def test_pas_de_proposition_pendant_une_modification(browser, fake_openai):
    set_credits("alice", 10)
    b = logged(browser)
    first = ask(b, "Bonjour")[-1]["ids"]["user"]
    fake_openai.tool_call = {"recherche": "x", "raison": "y"}
    ev = ask(b, "Bonjour !", edit=first)
    assert ev[-1]["type"] == "done" and "tools" not in fake_openai.calls[-1]


def test_modele_qui_refuse_les_outils(browser, fake_openai):
    fake_openai.reject_params = {"tools"}
    b = logged(browser)
    assert ask(b)[-1]["type"] == "done"
    assert "tools" not in fake_openai.calls[-1]
    assert ai._adjustments[ai.MODEL] == {"no_tools": True}


def test_erreur_pendant_la_recherche_remboursee(browser, fake_openai):
    fake_openai.fail_on_create = "panne"
    ev = ask(logged(browser), search="on")
    assert ev[-1]["type"] == "error" and ev[-1]["refunded"] is True
    assert remaining("alice") == 5


def test_recherche_pas_assez_de_credits(browser):
    set_credits("alice", 1)
    r = logged(browser).post("/stream", json={"message": "salut", "search": "on"})
    assert r.status_code == 402 and r.get_json()["code"] == "not_enough_credits"


def test_recherche_desactivee(browser, fake_openai, monkeypatch):
    monkeypatch.setattr(server, "WEB_SEARCH_ENABLED", False)
    b = logged(browser)
    r = b.post("/stream", json={"message": "salut", "search": "on"})
    assert r.status_code == 403 and r.get_json()["code"] == "search_disabled"
    fake_openai.tool_call = {"recherche": "x", "raison": "y"}
    assert ask(b)[-1]["type"] == "done"
    assert "tools" not in fake_openai.calls[-1] and "internet" not in system_of(fake_openai.calls[-1])
    assert b.client.get("/me").get_json()["search"]["enabled"] is False


@pytest.mark.parametrize("extra", [{"search": "toujours"}, {"search": True}, {"mode": "video"}])
def test_options_invalides(browser, extra):
    r = logged(browser).post("/stream", json={"message": "salut", **extra})
    assert r.status_code == 400


# ============================================================ images

@pytest.fixture
def rich(clean_state):
    set_credits("alice", 20)
    set_credits("bob", 20)


def draw(b, prompt="Un chat astronaute, style aquarelle", **extra):
    return ask(b, prompt, mode="image", **extra)


def test_creer_une_image(browser, fake_openai, rich):
    b = logged(browser)
    ev = draw(b)
    assert [e["type"] for e in ev] == ["start", "drawing", "image", "done"]
    assert ev[0]["cost"] == 5 and ev[-1]["messages_restants"] == 15 and remaining("alice") == 15
    url = ev[2]["url"]
    r = b.client.get(url)
    assert r.status_code == 200 and r.mimetype == "image/jpeg" and r.data[:3] == b"\xff\xd8\xff"
    assert r.headers["Cache-Control"] == "private, max-age=86400"
    assert r.headers["Content-Disposition"].startswith("inline;")
    assert b.client.get(url + "?download=1").headers["Content-Disposition"].startswith("attachment;")
    call = fake_openai.calls[-1]
    assert call["api"] == "images" and call["model"] == ai.IMAGE_MODEL and call["prompt"].startswith("Un chat")
    assert last_usage() == ("done", 5, 0, 1)
    user_msg, bot_msg = b.client.get("/conversation").get_json()["messages"]
    assert user_msg["kind"] == "image" and bot_msg["image"] == ev[2]["id"]


def test_reglage_d_image_refuse_adaptation(browser, fake_openai, rich, monkeypatch):
    monkeypatch.setattr(ai, "_adjustments", {})
    fake_openai.reject_params = {"output_format"}
    b = logged(browser)
    ev = draw(b)
    assert ev[-1]["type"] == "done"
    call = fake_openai.calls[-1]
    assert "output_format" not in call and "output_compression" not in call and call["quality"] == ai.IMAGE_QUALITY
    r = b.client.get(ev[2]["url"])
    assert r.mimetype == "image/png" and r.data[:4] == b"\x89PNG"
    assert r.headers["Content-Disposition"].endswith('.png"')
    n = len(fake_openai.calls)
    draw(b)
    assert len(fake_openai.calls) == n + 1             # réglage mémorisé : plus d'essai inutile


def test_image_visible_uniquement_par_son_auteur(browser, rich):
    url = draw(logged(browser))[2]["url"]
    assert logged(browser, "bob").client.get(url).status_code == 404
    assert browser().client.get(url).status_code == 401
    assert browser().client.get("/images/../../etc/passwd").status_code in (401, 404)


def test_image_refusee_remboursee(browser, fake_openai, rich):
    fake_openai.fail_image = "refus"
    ev = draw(logged(browser))
    assert ev[-1]["type"] == "error" and ev[-1]["code"] == "image_refused" and ev[-1]["refunded"] is True
    assert ev[-1]["retryable"] is False
    assert remaining("alice") == 20


def test_image_panne_remboursee(browser, fake_openai, rich):
    fake_openai.fail_image = "panne"
    ev = draw(logged(browser))
    assert ev[-1]["code"] == "ai_down" and ev[-1]["retryable"] is True and remaining("alice") == 20


def test_image_demande_en_mode_demo(browser, fake_openai, rich):
    fake_openai.words = None
    ev = draw(logged(browser), "Un dragon #erreur-image")
    assert ev[-1]["code"] == "image_refused"


def test_image_sans_piece_jointe_ni_texte_vide(browser, rich):
    b = logged(browser)
    r = b.post("/stream", json={"message": "Un chat", "mode": "image", "attachments": ["abc"]})
    assert r.status_code == 400 and r.get_json()["code"] == "image_no_attachments"
    r = b.post("/stream", json={"message": "  ", "mode": "image"})
    assert r.status_code == 400 and r.get_json()["code"] == "message_empty"


def test_image_pas_assez_de_credits(browser):
    set_credits("alice", 4)
    r = logged(browser).post("/stream", json={"message": "Un chat", "mode": "image"})
    assert r.status_code == 402 and r.get_json()["code"] == "not_enough_credits"


def test_images_desactivees(browser, rich, monkeypatch):
    monkeypatch.setattr(server, "IMAGE_GENERATION_ENABLED", False)
    r = logged(browser).post("/stream", json={"message": "Un chat", "mode": "image"})
    assert r.status_code == 403 and r.get_json()["code"] == "images_disabled"


def test_image_expiree(browser, rich):
    b = logged(browser)
    ev = draw(b)
    with db.transaction() as cur:
        cur.execute("UPDATE generated_images SET expires_at = now() - interval '1 minute'")
    r = b.client.get(ev[2]["url"])
    assert r.status_code == 404 and r.get_json()["code"] == "image_not_found"
    assert db.purge_expired_images() == 1


def test_modifier_une_demande_d_image(browser, fake_openai, rich):
    b = logged(browser)
    first = draw(b)
    ev = ask(b, "Un chien astronaute", edit=first[-1]["ids"]["user"])   # pas besoin de redire « image »
    assert ev[2]["type"] == "image" and ev[2]["id"] != first[2]["id"]
    assert fake_openai.calls[-1]["prompt"] == "Un chien astronaute"
    assert remaining("alice") == 10
    assert len(b.client.get("/conversation").get_json()["messages"]) == 2


def test_l_ia_sait_qu_une_image_a_ete_creee(browser, fake_openai, rich):
    b = logged(browser)
    draw(b)
    ask(b, "Merci !")
    history = fake_openai.calls[-1]["messages"]
    assert history[1]["content"].startswith("(Demande d'image) Un chat")
    assert "Image créée" in history[2]["content"]


def test_image_pas_dans_les_liens_publics(browser, rich):
    b = logged(browser)
    ids = draw(b)[-1]["ids"]
    share = b.post("/shares", json={"ids": [ids["user"], ids["assistant"]]}).get_json()
    page = browser().client.get(share["path"]).get_data(as_text=True)
    assert "les images ne sont pas incluses" in page and "/images/" not in page


def test_sources_dans_les_liens_publics(browser, fake_openai):
    b = logged(browser)
    ids = ask(b, "Actualité ?", search="on")[-1]["ids"]
    share = b.post("/shares", json={"ids": [ids["user"], ids["assistant"]]}).get_json()
    page = browser().client.get(share["path"]).get_data(as_text=True)
    assert "https://www.service-public.fr/" in page and 'rel="noopener noreferrer nofollow"' in page


# ============================================================ coûts (administration)

def test_cout_inclut_recherches_et_images(browser, rich):
    b = logged(browser)
    ask(b, search="on")
    draw(b)
    stats = db.admin_overview()
    assert stats["web_searches_30d"] == 1 and stats["images_30d"] == 1
