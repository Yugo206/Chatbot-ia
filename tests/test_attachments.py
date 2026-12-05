"""Pièces jointes (photos, PDF, texte), crédits, page d'attente et service worker."""
import io

import pytest
from PIL import Image
from pypdf import PdfWriter

import attachments
import db
import server
from conftest import events, remaining


def logged(browser, who="alice"):
    b = browser()
    assert b.login(who).status_code == 200
    return b


def set_credits(username, n):
    with db.transaction() as cur:
        cur.execute("UPDATE users SET message_restant = %s WHERE username = %s", (n, username))


def upload(b, name, data):
    return b.client.post("/attachments", data={"file": (io.BytesIO(data), name)},
                         headers={"X-CSRF-Token": b.csrf}, content_type="multipart/form-data")


def upload_ok(b, name, data):
    r = upload(b, name, data)
    assert r.status_code == 200, r.get_json()
    return r.get_json()["attachment"]


def ask(b, message="Que vois-tu ?", ids=()):
    return b.post("/stream", json={"message": message, "attachments": list(ids)})


def image(fmt="PNG", size=(64, 48), color=(249, 115, 22), **save):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, fmt, **save)
    return buf.getvalue()


def pdf(text=None, password=None):
    """PDF minimal écrit à la main (une page, police standard), ou page blanche via pypdf."""
    if text is None:
        writer = PdfWriter()
        writer.add_blank_page(width=595, height=842)
        if password:
            writer.encrypt(user_password=password, algorithm="RC4-128")
        out = io.BytesIO()
        writer.write(out)
        return out.getvalue()
    stream = b"BT /F1 18 Tf 72 760 Td (" + text.encode("latin-1") + b") Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return out


def stored(attachment_id):
    return server.attachment_store._items[attachment_id]


# ============================================================ photos

def test_photo_nettoyee_redimensionnee_et_remise_droite(browser):
    exif = Image.Exif()
    exif[0x010F] = "MarqueSecrete"     # appareil photo
    exif[0x0112] = 6                   # téléphone tenu en portrait
    data = image("JPEG", size=(3000, 1500), exif=exif.tobytes())
    att = upload_ok(logged(browser), "IMG_0001.jpg", data)
    assert att["kind"] == "image" and att["credits"] == attachments.CREDITS_PER_IMAGE
    assert set(att) == {"id", "name", "kind", "credits", "truncated"}     # rien d'interne n'est exposé

    kept = stored(att["id"])
    with Image.open(io.BytesIO(kept.data)) as img:
        assert img.size == (1024, 2048)                  # remise droite PUIS réduite à 2048 px
        assert "MarqueSecrete".encode() not in kept.data  # métadonnées supprimées
        assert not img.getexif()


def test_type_reconnu_par_le_contenu_pas_par_le_nom(browser):
    b = logged(browser)
    assert upload_ok(b, "deguise.txt", image("PNG"))["kind"] == "image"
    r = upload(b, "faux.png", b"ceci n'est pas une image")
    assert r.status_code == 415 and r.get_json()["code"] == "unsupported_file"
    r = upload(b, "notes.txt", b"MZ\x90\x00\x03\x00\x00\x00programme")
    assert r.status_code == 415 and r.get_json()["code"] == "unsupported_file"
    assert "Formats acceptés" in r.get_json()["error"]


def test_photo_abimee(browser):
    data = image("PNG")
    r = upload(logged(browser), "cassee.png", data[:60])
    assert r.status_code == 415 and r.get_json()["code"] == "file_unreadable"
    assert "illisible" in r.get_json()["error"]


def test_bombe_de_decompression_refusee(browser):
    buf = io.BytesIO()
    Image.new("1", (9000, 9000)).save(buf, "PNG")     # 81 millions de pixels dans un petit fichier
    assert len(buf.getvalue()) < 1024 * 1024
    r = upload(logged(browser), "bombe.png", buf.getvalue())
    assert r.status_code == 413 and r.get_json()["code"] == "image_too_large"


def test_photo_heic_explique_quoi_faire(browser):
    r = upload(logged(browser), "IMG_0002.HEIC", b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00" + b"\x00" * 64)
    assert r.status_code == 415 and "JPG" in r.get_json()["error"]


# ============================================================ documents

def test_pdf_reduit_a_son_texte(browser):
    att = upload_ok(logged(browser), "cours.pdf", pdf("Bonjour depuis le PDF"))
    assert att["kind"] == "document" and att["pages"] == 1 and att["credits"] == 1
    assert "Bonjour depuis le PDF" in stored(att["id"]).text


@pytest.mark.parametrize("data, code", [
    (pdf(), "pdf_no_text"),
    (pdf(password="secret"), "pdf_protected"),
    (b"%PDF-1.4\nn'importe quoi", "file_unreadable"),
])
def test_pdf_refuses_avec_explication(browser, data, code):
    r = upload(logged(browser), "doc.pdf", data)
    assert r.get_json()["code"] == code
    assert r.status_code in (415, 422)


def test_long_document_coute_plus_et_est_tronque(browser):
    b = logged(browser)
    att = upload_ok(b, "roman.txt", ("a" * 45_000).encode())
    assert att["credits"] == 3 and att["truncated"] is False
    att = upload_ok(b, "encyclopedie.md", ("b" * 70_000).encode())
    assert att["truncated"] is True and att["credits"] == 3          # 60 000 caractères gardés
    assert len(stored(att["id"]).text) == attachments.MAX_TEXT_CHARS


def test_texte_windows_et_fichier_vide(browser):
    b = logged(browser)
    att = upload_ok(b, "accents.csv", "élève;note\r\nZoé;18\r\n".encode("cp1252"))
    assert stored(att["id"]).text == "élève;note\nZoé;18"
    r = upload(b, "vide.txt", b"   \n")
    assert r.status_code == 400 and r.get_json()["code"] == "file_empty"


def test_fichier_trop_lourd(browser, monkeypatch):
    b = logged(browser)
    monkeypatch.setattr(attachments, "MAX_DOCUMENT_BYTES", 1000)
    r = upload(b, "gros.txt", b"x" * 2000)
    assert r.status_code == 413 and r.get_json()["code"] == "file_too_large"
    # Requête plus grosse que tout ce qui est permis : coupée avant même d'être lue
    monkeypatch.setattr(attachments, "MAX_UPLOAD_BYTES", 1000)
    r = upload(b, "enorme.txt", b"x" * 200_000)
    assert r.status_code == 413 and r.get_json()["code"] == "file_too_large"


def test_nom_de_fichier_nettoye(browser):
    att = upload_ok(logged(browser), "../../etc/‮passwd.txt", b"contenu")
    assert att["name"] == "passwd.txt"
    long_name = "x" * 300 + ".txt"
    assert attachments.clean_name(long_name).endswith(".txt") and len(attachments.clean_name(long_name)) <= 120


# ============================================================ envoi, crédits, remboursement

def test_message_avec_photo_et_fichier(browser, fake_openai):
    b = logged(browser)
    photo = upload_ok(b, "photo.png", image())
    notes = upload_ok(b, "notes.txt", "1/2 + 1/4 = 3/4".encode())
    ev = events(ask(b, "Corrige-moi", [photo["id"], notes["id"]]).get_data(as_text=True))
    assert ev[0] == {"type": "start", "cost": 3}
    assert ev[-1]["type"] == "done" and ev[-1]["messages_restants"] == 2
    assert set(ev[-1]["ids"]) == {"user", "assistant"}
    assert remaining("alice") == 2

    content = fake_openai.calls[-1]["messages"][-1]["content"]
    assert isinstance(content, list)
    assert content[0]["type"] == "text" and content[0]["text"].startswith("Corrige-moi")
    assert "--- Fichier joint « notes.txt » ---\n1/2 + 1/4 = 3/4" in content[0]["text"]
    assert content[1]["type"] == "image_url"
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert content[1]["image_url"]["detail"] == attachments.IMAGE_DETAIL

    # Utilisées avec succès : effacées du serveur, impossible de les « rejouer » gratuitement
    r = ask(b, "encore", [photo["id"]])
    assert r.status_code == 410 and r.get_json()["code"] == "attachment_expired"


def test_photo_seule_sans_texte(browser, fake_openai):
    b = logged(browser)
    photo = upload_ok(b, "photo.png", image())
    assert events(ask(b, "", [photo["id"]]).get_data(as_text=True))[-1]["type"] == "done"
    assert fake_openai.calls[-1]["messages"][-1]["content"][0]["text"].startswith("Voici des pièces jointes")
    assert ask(b, "   ").get_json()["code"] == "message_empty"


def test_pas_assez_de_credits_rien_n_est_decompte(browser):
    b = logged(browser)
    set_credits("alice", 2)
    ids = [upload_ok(b, f"p{i}.png", image())["id"] for i in range(2)]
    r = ask(b, "deux photos", ids)
    assert r.status_code == 402
    body = r.get_json()
    assert body["code"] == "not_enough_credits"
    assert "coûte 3 crédits" in body["error"] and "que 2" in body["error"]
    assert remaining("alice") == 2
    # Les pièces jointes restent disponibles : en retirant une photo, ça passe
    assert events(ask(b, "une photo", ids[:1]).get_data(as_text=True))[-1]["type"] == "done"
    assert remaining("alice") == 0
    assert ask(b, "plus rien").get_json()["code"] == "quota_exhausted"


def test_erreur_de_l_ia_rembourse_tous_les_credits(browser, fake_openai):
    b = logged(browser)
    photo = upload_ok(b, "photo.png", image())
    fake_openai.fail_on_create = "surcharge"
    ev = events(ask(b, "Que vois-tu ?", [photo["id"]]).get_data(as_text=True))
    assert ev[0] == {"type": "start", "cost": 2}
    assert ev[-1]["type"] == "error" and ev[-1]["refunded"] is True
    assert remaining("alice") == 5
    # La pièce jointe est gardée pour le bouton « Réessayer »
    fake_openai.fail_on_create = None
    assert events(ask(b, "Que vois-tu ?", [photo["id"]]).get_data(as_text=True))[-1]["type"] == "done"
    assert remaining("alice") == 3


def test_pieces_jointes_privees(browser):
    alice, bob = logged(browser, "alice"), logged(browser, "bob")
    photo = upload_ok(alice, "privee.png", image())
    r = ask(bob, "je vole la photo", [photo["id"]])
    assert r.status_code == 410 and r.get_json()["code"] == "attachment_expired"
    bob.client.delete(f"/attachments/{photo['id']}", headers={"X-CSRF-Token": bob.csrf})
    assert photo["id"] in server.attachment_store._items            # bob n'a rien pu effacer
    alice.client.delete(f"/attachments/{photo['id']}", headers={"X-CSRF-Token": alice.csrf})
    assert photo["id"] not in server.attachment_store._items


def test_envoi_protege(browser):
    anonymous = browser()
    r = upload(anonymous, "photo.png", image())
    assert r.status_code == 401 and r.get_json()["code"] == "session_expired"
    b = logged(browser)
    r = b.client.post("/attachments", data={"file": (io.BytesIO(image()), "p.png")}, content_type="multipart/form-data")
    assert r.status_code == 403 and r.get_json()["code"] == "csrf"
    r = b.client.post("/attachments", data={}, headers={"X-CSRF-Token": b.csrf}, content_type="multipart/form-data")
    assert r.status_code == 400 and r.get_json()["code"] == "no_file"


@pytest.mark.parametrize("ids", [["x" * 65], [1, 2], "pas-une-liste"])
def test_liste_de_pieces_jointes_invalide(browser, ids):
    r = logged(browser).post("/stream", json={"message": "salut", "attachments": ids})
    assert r.status_code == 400 and r.get_json()["code"] == "bad_request"


def test_nombre_de_pieces_jointes_limite(browser, monkeypatch):
    b = logged(browser)
    ids = [upload_ok(b, f"n{i}.txt", b"texte")["id"] for i in range(attachments.MAX_PER_MESSAGE + 1)]
    r = ask(b, "trop", ids)
    assert r.status_code == 400 and r.get_json()["code"] == "too_many_attachments"
    for i in range(server.attachment_store.max_per_user - len(ids)):
        upload_ok(b, f"m{i}.txt", b"texte")
    r = upload(b, "de-trop.txt", b"texte")                            # trop de fichiers en attente
    assert r.status_code == 429 and r.get_json()["code"] == "too_many_attachments"


def test_envois_de_fichiers_limites_par_minute(browser, monkeypatch):
    monkeypatch.setattr(server, "upload_limiter", server.FixedWindowLimiter(limit=2, window=60))
    b = logged(browser)
    upload_ok(b, "a.txt", b"a")
    upload_ok(b, "b.txt", b"b")
    r = upload(b, "c.txt", b"c")
    assert r.status_code == 429 and r.get_json()["retry_after"] == 60


def test_memoire_bornee_et_expiration():
    store = attachments.AttachmentStore(ttl=60, max_per_user=8, max_total_bytes=100)
    store.add("alice", attachments.Attachment(name="a", kind="document", credits=1, size=80))
    with pytest.raises(attachments.AttachmentError) as exc:
        store.add("bob", attachments.Attachment(name="b", kind="document", credits=1, size=30))
    assert exc.value.code == "attachments_busy"
    store.ttl = 0                                                     # 30 minutes plus tard...
    store.add("bob", attachments.Attachment(name="b", kind="document", credits=1, size=30))
    assert [a.owner for a in store._items.values()] == ["bob"]


def test_historique_garde_seulement_les_noms(browser, fake_openai):
    b = logged(browser)
    photo = upload_ok(b, "schema.png", image())
    ask(b, "Explique ce schéma", [photo["id"]]).get_data()
    conv = b.client.get("/conversation").get_json()["messages"]
    assert conv[0]["attachments"] == [{"name": "schema.png", "kind": "image"}]
    ask(b, "Et ensuite ?").get_data()
    history = fake_openai.calls[-1]["messages"]
    assert history[1] == {"role": "user", "content": "Explique ce schéma\n[Pièces jointes envoyées avec ce message : schema.png]"}
    assert "base64" not in str(history)                              # l'image n'est pas renvoyée à chaque message


def test_deconnexion_efface_les_pieces_jointes(browser):
    b = logged(browser)
    upload_ok(b, "photo.png", image())
    b.post("/logout")
    assert not server.attachment_store._items


def test_plafond_quotidien_compte_les_credits(browser, monkeypatch):
    monkeypatch.setattr(server, "GLOBAL_DAILY_CREDIT_LIMIT", 3)
    b = logged(browser)
    ids = [upload_ok(b, f"p{i}.png", image())["id"] for i in range(3)]
    r = ask(b, "trois photos", ids)                                   # 4 crédits > plafond de 3
    assert r.status_code == 503 and r.get_json()["code"] == "daily_limit"
    assert events(ask(b, "deux photos", ids[:2]).get_data(as_text=True))[-1]["type"] == "done"
    assert ask(b, "encore un").get_json()["code"] == "daily_limit"
    assert remaining("alice") == 2


def test_pieces_jointes_desactivables(browser, monkeypatch):
    monkeypatch.setattr(attachments, "ENABLED", False)
    b = logged(browser)
    r = upload(b, "photo.png", image())
    assert r.status_code == 403 and r.get_json()["code"] == "attachments_disabled"
    assert b.client.get("/me").get_json()["attachments"]["enabled"] is False


def test_reglages_publics_des_credits(browser):
    me = logged(browser).client.get("/me").get_json()
    assert me["credits"] == {"message": 1, "image": 1, "chars_per_credit": 20_000}
    assert me["attachments"]["max_per_message"] == attachments.MAX_PER_MESSAGE
    assert ".pdf" in me["attachments"]["accept"] and "image/png" in me["attachments"]["accept"]


# ============================================================ page d'attente et service worker

def test_page_d_attente(browser):
    r = browser().client.get("/attente")
    html = r.get_data(as_text=True)
    assert r.status_code == 200
    assert 'class="wait-card"' in html and "noindex" in html
    assert 'src="/static/wake.js"' in html                           # adresses fixes, gardées hors ligne


def test_service_worker(browser, monkeypatch):
    client = browser().client
    r = client.get("/sw.js")
    js = r.get_data(as_text=True)
    assert r.status_code == 200 and r.mimetype == "text/javascript"
    assert f'const VERSION = "{server.WAIT_ASSETS_VERSION}"' in js
    assert '"X-Chatbot-App"' in js and "/attente" in js
    assert "no-store" in r.headers["Cache-Control"]                  # toujours la dernière version
    monkeypatch.setattr(server, "SERVICE_WORKER_ENABLED", False)
    js = client.get("/sw.js").get_data(as_text=True)
    assert "unregister()" in js and "caches" not in js
    assert client.get("/me").get_json()["service_worker"] is False


def test_toutes_les_reponses_signees_par_l_application(browser, monkeypatch):
    """Le service worker distingue NOTRE serveur de la page de l'hébergeur grâce à cet en-tête."""
    client = browser().client
    for path in ("/", "/health", "/healthz", "/me", "/attente", "/sw.js", "/static/wait.js", "/page-inconnue"):
        assert client.get(path).headers.get("X-Chatbot-App") == "1", path
    monkeypatch.setattr(db, "ping", lambda: (_ for _ in ()).throw(db.DatabaseUnavailable("timeout expired")))
    server._health["at"] = 0.0
    r = client.get("/health")
    assert r.status_code == 503 and r.headers.get("X-Chatbot-App") == "1"


def test_csp_autorise_le_service_worker_et_les_apercus(browser):
    csp = browser().client.get("/").headers["Content-Security-Policy"]
    assert "worker-src 'self'" in csp and "img-src 'self' data: blob:" in csp
    assert "unsafe-inline" not in csp
