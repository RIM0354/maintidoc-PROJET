"""Contrôle d'accès : identités, rôles et groupes vérifiés côté serveur (étape 4)."""
import pytest

from api_fixtures import BOT_SECRET, as_user, make_client
from maintidoc.api.identity import hash_password


@pytest.fixture
def client():
    return make_client()[0]


def test_sans_identite_tout_est_refuse(client):
    for method, path in [("post", "/ask"), ("get", "/equipment/P-101/history"), ("post", "/tickets/drafts")]:
        assert client.request(method.upper(), path, json={}).status_code == 401


def test_mauvais_secret_du_bot(client):
    r = client.post("/ask", json={"question": "pompe"}, headers={"X-Bot-Secret": "faux", "X-Telegram-User": "1001"})
    assert r.status_code == 401


def test_compte_telegram_non_associe(client):
    r = client.post("/ask", json={"question": "pompe"}, headers={"X-Bot-Secret": BOT_SECRET, "X-Telegram-User": "999"})
    assert r.status_code == 401


def test_le_client_ne_peut_pas_choisir_son_role(client):
    h = as_user("u-lecteur") | {"X-Role": "responsable"}
    r = client.post("/tickets/drafts", json={"equipment_id": "P-101", "title": "t", "description": "d"}, headers=h)
    assert r.status_code == 403


def test_lecteur_ne_peut_que_questionner(client):
    h = as_user("u-lecteur")
    assert client.post("/ask", json={"question": "cavitation pompe"}, headers=h).status_code == 200
    assert client.get("/equipment/P-101/history", headers=h).status_code == 403
    assert client.post("/tickets/drafts", json={"equipment_id": "P-101", "title": "t", "description": "d"},
                       headers=h).status_code == 403


def test_pas_de_fuite_entre_groupes(client):
    h = as_user("u-tech-pompes")
    assert client.get("/equipment/M-201/history", headers=h).status_code == 403
    assert client.get("/equipment/P-101/history", headers=h).status_code == 200
    # la réponse ne cite jamais un document du groupe « moteurs »
    r = client.post("/ask", json={"question": "échauffement des roulements du moteur électrique"}, headers=h).json()
    assert all(c["document_id"] != "DEMO-MOTEURS" for c in r["citations"])
    assert r["status"] == "abstained"


def test_responsable_voit_les_deux_familles(client):
    h = as_user("u-resp")
    assert client.get("/equipment/M-201/history", headers=h).status_code == 200
    assert client.get("/equipment/P-101/history", headers=h).status_code == 200


def test_equipement_inconnu(client):
    assert client.get("/equipment/X-999/history", headers=as_user("u-resp")).status_code == 404


def test_jwt_et_association_telegram(monkeypatch):
    monkeypatch.setenv("MAINTIDOC_PASSWORD_U_RESP", hash_password("demo-mdp"))
    client, directory = make_client()
    assert client.post("/auth/token", data={"username": "u-resp", "password": "faux"}).status_code == 401
    # Directory a été construit avant le monkeypatch : on relit l'empreinte
    directory.password_hashes["u-resp"] = hash_password("demo-mdp")
    tok = client.post("/auth/token", data={"username": "u-resp", "password": "demo-mdp"}).json()["access_token"]
    auth = {"Authorization": f"Bearer {tok}"}
    assert client.get("/me", headers=auth).json()["role"] == "responsable"
    assert client.get("/me", headers={"Authorization": "Bearer " + tok[:-2] + "xx"}).status_code == 401
    code = client.post("/auth/link-code", headers=auth).json()["code"]
    r = client.post("/bot/link", json={"telegram_id": 5555, "code": code}, headers={"X-Bot-Secret": BOT_SECRET})
    assert r.json()["user_id"] == "u-resp"
    # code à usage unique
    r = client.post("/bot/link", json={"telegram_id": 6666, "code": code}, headers={"X-Bot-Secret": BOT_SECRET})
    assert r.status_code == 400


def test_quota_par_utilisateur():
    client, _ = make_client(rate_per_minute=3)
    h = as_user("u-resp")
    codes = [client.post("/ask", json={"question": "pompe"}, headers=h).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]


def test_budget_de_temps():
    import time
    from maintidoc.api.workflow import FakeWorkflow

    class Lent(FakeWorkflow):
        def ask(self, *a, **k):
            time.sleep(0.5)
            return super().ask(*a, **k)

    client, _ = make_client(workflow=Lent(), timeout_s=0.1)
    assert client.post("/ask", json={"question": "pompe"}, headers=as_user("u-resp")).status_code == 504


def test_association_par_script_relue_sans_redemarrer():
    client, directory = make_client()
    other = type(directory)(links_file=directory.links_file)    # comme scripts/link_telegram.py
    other.link_telegram(7777, other.new_link_code(other.get("u-resp")))
    import os, time
    os.utime(directory.links_file, (time.time() + 5, time.time() + 5))
    r = client.get("/me", headers={"X-Bot-Secret": BOT_SECRET, "X-Telegram-User": "7777"})
    assert r.status_code == 200 and r.json()["user_id"] == "u-resp"
