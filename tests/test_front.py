"""Porte d'entrée (front/) : réglage FRONT_URL, /health lisible depuis une autre adresse, construction."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

import server

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("value, expected", [
    ("", ""),
    ("https://chatbot-ia-accueil.onrender.com/", "https://chatbot-ia-accueil.onrender.com"),
    ("http://localhost:9000", "http://localhost:9000"),
])
def test_front_url_valide(monkeypatch, value, expected):
    monkeypatch.setenv("FRONT_URL", value)
    assert server._front_url() == expected


@pytest.mark.parametrize("value", ["http://exemple.com", "https://exemple.com/chemin", "ftp://exemple.com",
                                   "https://moi:mdp@exemple.com", "pas une adresse"])
def test_front_url_refusee(monkeypatch, value):
    monkeypatch.setenv("FRONT_URL", value)
    with pytest.raises(ValueError, match="FRONT_URL"):
        server._front_url()


def test_health_lisible_depuis_la_porte_d_entree(browser, monkeypatch):
    monkeypatch.setattr(server.db, "ping", lambda: None)
    r = browser().client.get("/health", headers={"Origin": "https://ailleurs.example"})
    assert r.headers["Access-Control-Allow-Origin"] == "*"
    assert r.headers["Access-Control-Expose-Headers"] == "X-Chatbot-App"
    assert "Access-Control-Allow-Credentials" not in r.headers

    monkeypatch.setattr(server, "FRONT_URL", "https://accueil.example")
    r = browser().client.get("/health")
    assert r.headers["Access-Control-Allow-Origin"] == "https://accueil.example"


def test_autres_pages_non_lisibles_depuis_ailleurs(browser):
    b = browser()
    for path in ("/me", "/", "/conversation"):
        assert "Access-Control-Allow-Origin" not in b.client.get(path, headers={"Origin": "https://ailleurs.example"}).headers


def test_liens_publics_vers_la_porte_d_entree(browser, monkeypatch):
    assert browser().client.get("/me").get_json()["front_url"] == ""
    monkeypatch.setattr(server, "FRONT_URL", "https://accueil.example")
    assert browser().client.get("/me").get_json()["front_url"] == "https://accueil.example"


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js absent")
def test_construction_de_la_porte_d_entree(tmp_path):
    env = {**os.environ, "CHATBOT_URL": "https://chatbot-ia-test.onrender.com/"}
    subprocess.run(["node", str(ROOT / "front" / "build.mjs")], env=env, check=True, capture_output=True)
    dist = ROOT / "front" / "dist"
    page = (dist / "index.html").read_text()
    assert '<script src="/static/front.js" defer></script>' in page and "wake.js" not in page
    assert 'class="startup" hidden' in page and "{%" not in page and 'id="mascot"' in page
    assert (dist / "config.js").read_text() == 'window.CHATBOT_URL = "https://chatbot-ia-test.onrender.com";\n'
    for f in ("static/wait.js", "static/front.js", "static/style.css", "static/icons/favicon.svg"):
        assert (dist / f).is_file()

    bad = subprocess.run(["node", str(ROOT / "front" / "build.mjs")], env={**os.environ, "CHATBOT_URL": "http://exemple.com"},
                         capture_output=True, text=True)
    assert bad.returncode == 1 and "https" in bad.stderr
