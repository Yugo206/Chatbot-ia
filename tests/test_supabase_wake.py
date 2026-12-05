"""Relance automatique d'un projet Supabase mis en pause (supabase_wake + /health)."""
import pytest

import db
import server
import supabase_wake

REF = "ossvmhopadbedrhsvlnr"
POOLER_ERROR = f'connection to server failed: FATAL:  (ENOTFOUND) tenant/user postgres.{REF} not found'


class SyncThread:
    """Exécute la vérification tout de suite (pas de vrai thread dans les tests)."""

    def __init__(self, target, args=(), **_):
        self.target, self.args = target, args

    def start(self):
        self.target(*self.args)


@pytest.fixture
def supabase(monkeypatch):
    """Faux Supabase : état du projet modifiable, appels enregistrés."""
    api = {"status": "INACTIVE", "get_code": 200, "restore_code": 201, "calls": []}

    def call(method, path):
        api["calls"].append((method, path))
        if method == "GET":
            return api["get_code"], {"id": REF, "status": api["status"]}
        if api["restore_code"] < 300:
            api["status"] = "COMING_UP"
        return api["restore_code"], {}

    monkeypatch.setattr(supabase_wake, "_call", call)
    monkeypatch.setattr(supabase_wake.threading, "Thread", SyncThread)
    monkeypatch.setenv("SUPABASE_ACCESS_TOKEN", "sbp_jeton_de_test")
    monkeypatch.setenv("DATABASE_URL", f"postgresql://postgres.{REF}:secret@aws-1-eu-central-1.pooler.supabase.com:6543/postgres")
    return api


def base_absente(monkeypatch, error=POOLER_ERROR):
    def ping():
        raise db.DatabaseUnavailable(error)
    monkeypatch.setattr(db, "ping", ping)


def check(browser):
    server._health["at"] = 0.0
    supabase_wake._state["checked_at"] = 0.0
    r = browser().client.get("/health")
    assert r.status_code == 503
    return r.get_json()


@pytest.mark.parametrize("dsn, ref", [
    (f"postgresql://postgres.{REF}:mdp@aws-1-eu-central-1.pooler.supabase.com:6543/postgres", REF),
    (f"postgresql://postgres:mdp@db.{REF}.supabase.co:5432/postgres", REF),
    ("postgresql://postgres:mdp@localhost:5432/chatbot", None),
    ("postgresql://postgres.court:mdp@hote/base", None),
    ("pas une adresse", None),
])
def test_identifiant_du_projet(dsn, ref):
    assert supabase_wake.project_ref(dsn) == ref


def test_identifiant_force(monkeypatch):
    monkeypatch.setenv("SUPABASE_PROJECT_REF", "abcdefghijklmnopqrst")
    assert supabase_wake.project_ref("postgresql://x@localhost/y") == "abcdefghijklmnopqrst"


def test_projet_en_pause_relance_une_seule_fois(browser, monkeypatch, supabase):
    base_absente(monkeypatch)
    data = check(browser)
    assert data["state"] == "resuming" and "2 à 5 minutes" in data["message"]
    assert supabase["calls"] == [("GET", f"/v1/projects/{REF}"), ("POST", f"/v1/projects/{REF}/restore")]

    # Pendant le redémarrage : on vérifie l'état, sans redemander de relance
    data = check(browser)
    assert data["state"] == "resuming"
    assert supabase["calls"][-1] == ("GET", f"/v1/projects/{REF}")
    assert sum(1 for c in supabase["calls"] if c[0] == "POST") == 1

    # Toujours en pause 2 minutes plus tard : pas de nouvelle demande avant 10 minutes
    supabase["status"] = "INACTIVE"
    check(browser)
    assert sum(1 for c in supabase["calls"] if c[0] == "POST") == 1
    supabase_wake._state["restore_at"] -= supabase_wake.RESTORE_EVERY + 1
    check(browser)
    assert sum(1 for c in supabase["calls"] if c[0] == "POST") == 2


def test_juste_apres_la_relance_on_patiente(browser, monkeypatch, supabase):
    base_absente(monkeypatch)
    check(browser)                       # relance demandée
    supabase["status"] = "ACTIVE_HEALTHY"
    assert check(browser)["state"] == "resuming"   # le pooler n'a pas encore retrouvé le projet
    supabase_wake._state["restore_at"] -= supabase_wake.RESTORE_EVERY + 1
    assert check(browser)["state"] == "misconfigured"


def test_base_revenue(browser, monkeypatch, supabase):
    base_absente(monkeypatch)
    check(browser)
    monkeypatch.setattr(db, "ping", lambda: None)
    server._health["at"] = 0.0
    r = browser().client.get("/health")
    assert r.status_code == 200 and r.get_json()["ready"] is True
    assert supabase_wake._state["phase"] is None


def test_verifications_espacees(browser, monkeypatch, supabase):
    """Beaucoup de visiteurs : une seule vérification auprès de Supabase toutes les 30 s."""
    base_absente(monkeypatch)
    check(browser)
    calls = len(supabase["calls"])
    for _ in range(5):
        server._health["at"] = 0.0
        browser().client.get("/health")
    assert len(supabase["calls"]) == calls


@pytest.mark.parametrize("setup, state, needle", [
    ({"status": "ACTIVE_HEALTHY"}, "misconfigured", "DATABASE_URL"),
    ({"get_code": 401}, "misconfigured", "Supabase"),
    ({"get_code": 404}, "misconfigured", "Supabase"),
    ({"status": "RESTORE_FAILED"}, "misconfigured", "Supabase"),
    ({"restore_code": 402}, "misconfigured", "Supabase"),
    ({"get_code": 500}, "resuming", "redémarre"),
    ({"status": "RESTORING"}, "resuming", "redémarre"),
    ({"status": "ACTIVE_UNHEALTHY"}, "resuming", "redémarre"),
])
def test_etats_du_projet(browser, monkeypatch, supabase, setup, state, needle):
    supabase.update(setup)
    base_absente(monkeypatch)
    data = check(browser)
    assert data["state"] == state and needle in data["message"]
    if setup.get("status") == "RESTORING":
        assert not any(c[0] == "POST" for c in supabase["calls"])


def test_sans_jeton_on_explique(browser, monkeypatch, supabase):
    monkeypatch.delenv("SUPABASE_ACCESS_TOKEN")
    base_absente(monkeypatch)
    data = check(browser)
    assert data["state"] == "misconfigured" and "Restore" in data["message"]
    assert supabase["calls"] == []


def test_api_injoignable(browser, monkeypatch, supabase):
    def boom(method, path):
        raise OSError("réseau coupé")
    monkeypatch.setattr(supabase_wake, "_call", boom)
    base_absente(monkeypatch)
    data = check(browser)
    assert data["state"] == "resuming"


def test_autres_erreurs_sans_appel_supabase(browser, monkeypatch, supabase):
    base_absente(monkeypatch, "timeout expired")
    assert check(browser)["state"] == "starting"
    assert supabase["calls"] == []


def test_jeton_jamais_dans_la_reponse(browser, monkeypatch, supabase):
    base_absente(monkeypatch)
    r = browser().client.get("/health")
    assert b"sbp_jeton_de_test" not in r.data and REF.encode() not in r.data
