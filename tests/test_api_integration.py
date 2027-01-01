"""Intégration : parcours complet du technicien par l'API, comme dans la démo (doublure du workflow)."""
from api_fixtures import as_user, make_client
from maintidoc.api.workflow import FakeWorkflow

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def test_parcours_complet():
    wf = FakeWorkflow()
    client, _ = make_client(workflow=wf)
    h = as_user("u-tech-pompes")
    # 1. photo + question -> réponse sourcée
    r = client.post("/analyze", files={"image": ("p.png", PNG, "image/png")},
                    data={"question": "bruit de cavitation sur la pompe"}, headers=h).json()
    assert r["status"] == "answered" and r["citations"][0]["document_id"] == "DEMO-POMPES"
    # 2. photo sans question -> clarification
    r = client.post("/analyze", files={"image": ("p.png", PNG, "image/png")}, data={"question": ""}, headers=h).json()
    assert r["status"] == "needs_clarification" and r["clarification_question"]
    # 3. historique MCP
    hist = client.get("/equipment/P-101/history", headers=h).json()["history"]
    assert hist and "joint" in hist[0]["intervention"]
    # 4. brouillon, approbation, ticket ouvert
    d = client.post("/tickets/drafts", json={"equipment_id": "P-101", "title": "Cavitation",
                                             "description": "Bruit à l'aspiration"}, headers=h).json()
    t = client.post(f"/tickets/drafts/{d['draft_id']}/approve", json={"content_hash": d["content_hash"]}, headers=h).json()
    assert t["ticket_id"] == "T-0001"
    assert client.get("/equipment/P-101/tickets", headers=h).json()["tickets"][0]["ticket_id"] == "T-0001"


def test_me_et_sante():
    client, _ = make_client()
    assert client.get("/health").json() == {"status": "ok"}
    me = client.get("/me", headers=as_user("u-tech-moteurs")).json()
    assert me["groups"] == ["moteurs"] and "approve" in me["permissions"]


def test_workflow_async_prefere():
    """Si le workflow de l'étape 3 fournit aask, l'API l'utilise."""
    class AsyncWf(FakeWorkflow):
        called = False
        async def aask(self, user, question, image=None, thread_id="default"):
            AsyncWf.called = True
            return FakeWorkflow.ask(self, user, question, image, thread_id)
    client, _ = make_client(workflow=AsyncWf())
    assert client.post("/ask", json={"question": "cavitation pompe"}, headers=as_user("u-resp")).status_code == 200
    assert AsyncWf.called


def test_erreur_interne_sans_details():
    class Casse(FakeWorkflow):
        def ask(self, *a, **k):
            raise RuntimeError("mot de passe base=secret123")
    from fastapi.testclient import TestClient
    client = TestClient(make_client(workflow=Casse())[0].app, raise_server_exceptions=False)
    r = client.post("/ask", json={"question": "x"}, headers=as_user("u-resp"))
    assert r.status_code == 500 and "secret123" not in r.text


def test_api_avec_le_vrai_graphe_de_l_etape3(monkeypatch, tmp_path):
    """API + vrai graphe LangGraph + vrai serveur MCP (en mémoire), RAG factice : parcours complet."""
    monkeypatch.setenv("MAINTIDOC_SECRET", "secret-de-test-0123456789")
    monkeypatch.delenv("MCP_URL", raising=False)
    monkeypatch.setenv("MAINTIDOC_TICKETS", str(tmp_path / "tickets.json"))
    from maintidoc.api.workflow import build_etape3_demo
    client, _ = make_client(workflow=build_etape3_demo())
    h = as_user("u-tech-pompes")
    r = client.post("/ask", json={"question": "bruit de cavitation sur la pompe"}, headers=h).json()
    assert r["status"] == "answered" and r["citations"][0]["document_id"] == "DEMO-POMPES"
    # question sur l'autre famille : aucun document « moteurs » ne sort
    r = client.post("/ask", json={"question": "roulements du moteur électrique qui chauffent"}, headers=h).json()
    assert all(c["document_id"] != "DEMO-MOTEURS" for c in r["citations"])
    assert client.get("/equipment/M-201/history", headers=h).status_code == 403
    hist = client.get("/equipment/P-101/history", headers=h).json()["history"]
    assert hist
    d = client.post("/tickets/drafts", json={"equipment_id": "P-101", "title": "Cavitation",
                                             "description": "Bruit à l'aspiration"}, headers=h).json()
    assert client.post(f"/tickets/drafts/{d['draft_id']}/approve", json={"content_hash": "0" * 64},
                       headers=h).status_code == 409
    assert client.post(f"/tickets/drafts/{d['draft_id']}/approve", json={"content_hash": d["content_hash"]},
                       headers=as_user("u-lecteur")).status_code == 403
    t = client.post(f"/tickets/drafts/{d['draft_id']}/approve", json={"content_hash": d["content_hash"]}, headers=h).json()
    assert t["id"].startswith("TCK-")
    again = client.post(f"/tickets/drafts/{d['draft_id']}/approve", json={"content_hash": d["content_hash"]}, headers=h)
    assert again.status_code == 404          # déjà traité : pas de second ticket
    opened = client.get("/equipment/P-101/tickets", headers=h).json()["tickets"]
    assert sum(1 for x in opened if x["title"] == "Cavitation") == 1


def test_brouillon_sans_source_est_signale():
    class Wf(FakeWorkflow):
        def ask(self, user, question, image=None, thread_id=None):
            r = super().ask(user, "recette du couscous")
            r["ticket_draft"] = {"draft_id": "x", "content_hash": "0" * 64, "equipment_id": "P-101",
                                 "title": "t", "description": "d", "created_by": user.user_id}
            return r
    client, _ = make_client(workflow=Wf())
    r = client.post("/ask", json={"question": "P-101 fuit"}, headers=as_user("u-tech-pompes")).json()
    assert r["status"] == "abstained" and any("brouillon repose" in u for u in r["uncertainties"])
