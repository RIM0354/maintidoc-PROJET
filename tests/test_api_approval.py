"""Approbation humaine : rien n'est créé sans accord explicite, lié à l'utilisateur et au contenu exact."""
import pytest

from api_fixtures import as_user, make_client
from maintidoc.api.workflow import FakeWorkflow


@pytest.fixture
def setup():
    wf = FakeWorkflow()
    client, _ = make_client(workflow=wf)
    return client, wf


def draft(client, uid="u-tech-pompes", eq="P-101"):
    r = client.post("/tickets/drafts", json={"equipment_id": eq, "title": "Fuite", "description": "Fuite au joint"},
                    headers=as_user(uid))
    assert r.status_code == 200, r.text
    return r.json()


def test_brouillon_ne_cree_rien(setup):
    client, wf = setup
    d = draft(client)
    assert d["status"] == "pending_approval" and wf.tickets == {}
    assert client.get("/equipment/P-101/tickets", headers=as_user("u-tech-pompes")).json()["tickets"] == []


def test_approbation_cree_le_ticket_une_seule_fois(setup):
    client, wf = setup
    d = draft(client)
    h = as_user("u-tech-pompes")
    t1 = client.post(f"/tickets/drafts/{d['draft_id']}/approve", json={"content_hash": d["content_hash"]}, headers=h).json()
    t2 = client.post(f"/tickets/drafts/{d['draft_id']}/approve", json={"content_hash": d["content_hash"]}, headers=h).json()
    assert t1["ticket_id"] == t2["ticket_id"] and t2["duplicate"] is True
    assert len(wf.tickets) == 1
    assert len(client.get("/equipment/P-101/tickets", headers=h).json()["tickets"]) == 1


def test_contenu_modifie_refuse(setup):
    client, wf = setup
    d = draft(client)
    wf.drafts[d["draft_id"]]["description"] = "Contenu changé après affichage"
    r = client.post(f"/tickets/drafts/{d['draft_id']}/approve", json={"content_hash": d["content_hash"]},
                    headers=as_user("u-tech-pompes"))
    assert r.status_code == 409 and wf.tickets == {}


def test_mauvaise_empreinte_refusee(setup):
    client, wf = setup
    d = draft(client)
    r = client.post(f"/tickets/drafts/{d['draft_id']}/approve", json={"content_hash": "0" * 64},
                    headers=as_user("u-tech-pompes"))
    assert r.status_code == 409 and wf.tickets == {}


def test_autre_utilisateur_ne_peut_pas_approuver(setup):
    client, wf = setup
    d = draft(client)
    for uid in ("u-tech-moteurs", "u-lecteur"):
        r = client.post(f"/tickets/drafts/{d['draft_id']}/approve", json={"content_hash": d["content_hash"]},
                        headers=as_user(uid))
        assert r.status_code == 403
    assert wf.tickets == {}


def test_responsable_peut_approuver(setup):
    """Même règle que l'étape 3 : l'auteur ou un responsable du groupe."""
    client, wf = setup
    d = draft(client)
    r = client.post(f"/tickets/drafts/{d['draft_id']}/approve", json={"content_hash": d["content_hash"]},
                    headers=as_user("u-resp"))
    assert r.status_code == 200 and len(wf.tickets) == 1


def test_annulation(setup):
    client, wf = setup
    d = draft(client)
    h = as_user("u-tech-pompes")
    assert client.post(f"/tickets/drafts/{d['draft_id']}/cancel", headers=h).status_code == 200
    r = client.post(f"/tickets/drafts/{d['draft_id']}/approve", json={"content_hash": d["content_hash"]}, headers=h)
    assert r.status_code == 409 and wf.tickets == {}


def test_brouillon_hors_groupe_refuse(setup):
    client, _ = setup
    r = client.post("/tickets/drafts", json={"equipment_id": "M-201", "title": "t", "description": "d"},
                    headers=as_user("u-tech-pompes"))
    assert r.status_code == 403


def test_brouillon_inconnu(setup):
    client, _ = setup
    r = client.post("/tickets/drafts/D-nexistepas/approve", json={"content_hash": "0" * 64},
                    headers=as_user("u-tech-pompes"))
    assert r.status_code == 404
