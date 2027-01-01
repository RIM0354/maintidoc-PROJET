"""Observabilité : GET /metrics au format Prometheus, sans aucun contenu de question ni de réponse."""
from tests.api_fixtures import as_user, make_client


def test_metrics_compte_les_requetes_et_les_refus_sans_contenu():
    client, _ = make_client()
    secret_question = "Question très confidentielle sur la pompe P-101"
    assert client.post("/ask", json={"question": secret_question}, headers=as_user("u-tech-pompes")).status_code == 200
    assert client.get("/equipment/M-201/history", headers=as_user("u-tech-pompes")).status_code == 403
    assert client.post("/ask", json={"question": "x"}).status_code == 401
    r = client.get("/metrics")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    body = r.text
    assert 'maintidoc_requests_total{code="200",method="POST",route="/ask"} 1.0' in body
    assert 'route="/equipment/{equipment_id}/history"' in body          # modèle de route, pas M-201
    assert 'maintidoc_refusals_total{reason="droits"} 1.0' in body
    assert 'maintidoc_refusals_total{reason="identite"} 1.0' in body
    assert "maintidoc_answers_total" in body and "maintidoc_request_seconds_bucket" in body
    assert "confidentielle" not in body and "M-201" not in body


def test_ticket_cree_compte():
    client, _ = make_client()
    h = as_user("u-tech-pompes")
    d = client.post("/tickets/drafts", json={"equipment_id": "P-101", "title": "Fuite", "description": "Goutte."},
                    headers=h).json()
    assert client.post(f"/tickets/drafts/{d['draft_id']}/approve", json={"content_hash": d["content_hash"]},
                       headers=h).status_code == 200
    assert "maintidoc_tickets_created_total 1.0" in client.get("/metrics").text
