"""Étape 3 : serveur MCP de maintenance (données fictives) et ses contrôles côté serveur.

Les appels passent par le vrai protocole MCP (client et serveur reliés en mémoire), puis une fois
par HTTP (Streamable HTTP + en-tête Authorization) avec le client MultiServerMCPClient du cours.
"""
import asyncio
import socket
import threading
import time

import pytest

from maintidoc.maintenance.store import MaintenanceStore
from maintidoc.mcp_client import McpHttpClient, McpMemoryClient
from maintidoc.security import issue_approval_token, issue_identity_token


@pytest.fixture(autouse=True)
def secret(monkeypatch):
    monkeypatch.setenv("MAINTIDOC_SECRET", "secret-de-test-0123456789")


@pytest.fixture
def client(tmp_path):
    return McpMemoryClient(MaintenanceStore(tmp_path / "tickets.json"))


def run(coro):
    return asyncio.run(coro)


def test_les_trois_outils_exposes(client):
    assert run(client.list_tools("u-tech-pompes")) == ["get_equipment_history", "get_open_tickets", "create_ticket"]


def test_historique_et_tickets_ouverts(client):
    hist = run(client.call("u-tech-pompes", "get_equipment_history", equipment_id="P-101"))
    assert hist["fictif"] is True
    assert [i["id"] for i in hist["interventions"]] == ["INT-0002", "INT-0001"]   # plus récente d'abord
    tickets = run(client.call("u-tech-moteurs", "get_open_tickets", equipment_id="M-201"))
    assert [t["id"] for t in tickets["tickets"]] == ["TCK-0001"]
    assert run(client.call("u-tech-pompes", "get_open_tickets", equipment_id="P-102"))["tickets"] == []  # TCK-0002 est clos


def test_acces_refuse_hors_de_son_groupe(client):
    with pytest.raises(PermissionError):
        run(client.call("u-tech-pompes", "get_equipment_history", equipment_id="M-201"))
    with pytest.raises(PermissionError):
        run(client.call("u-inconnu", "get_open_tickets", equipment_id="P-101"))
    with pytest.raises(KeyError):
        run(client.call("u-resp", "get_equipment_history", equipment_id="X-999"))


def create(client, user, title="Fuite au presse-étoupe", description="Constat : goutte à goutte.", token=None,
           equipment="P-101"):
    token = token or issue_approval_token(user, equipment, title, description)
    return run(client.call(user, "create_ticket", equipment_id=equipment, title=title, description=description,
                           approval_token=token))


def test_creation_avec_approbation_puis_idempotence(client):
    token = issue_approval_token("u-tech-pompes", "P-101", "Fuite", "desc")
    first = create(client, "u-tech-pompes", "Fuite", "desc", token)
    again = create(client, "u-tech-pompes", "Fuite", "desc", token)
    assert first["id"] == again["id"] and again["already_existed"] is True
    assert first["fictif"] is True and first["approved_by"] == "u-tech-pompes"
    # même contenu, nouvelle approbation : toujours pas de doublon
    assert create(client, "u-tech-pompes", "Fuite", "desc")["id"] == first["id"]
    assert sum(t["title"] == "Fuite" for t in client.store.tickets) == 1


def test_sans_approbation_valide_rien_n_est_cree(client):
    before = len(client.store.tickets)
    with pytest.raises(PermissionError, match="approbation"):
        create(client, "u-tech-pompes", token="faux.jeton")
    with pytest.raises(PermissionError, match="approbation"):          # un jeton d'identité n'est pas une approbation
        create(client, "u-tech-pompes", token=issue_identity_token("u-tech-pompes"))
    with pytest.raises(PermissionError, match="expiré"):
        create(client, "u-tech-pompes", token=issue_approval_token("u-tech-pompes", "P-101", "Fuite au presse-étoupe",
                                                                   "Constat : goutte à goutte.", ttl_s=-1))
    assert len(client.store.tickets) == before


def test_approbation_liee_au_contenu_exact(client):
    token = issue_approval_token("u-tech-pompes", "P-101", "Fuite", "desc")
    with pytest.raises(PermissionError, match="contenu"):
        create(client, "u-tech-pompes", "Fuite", "desc modifiée", token)
    with pytest.raises(PermissionError, match="contenu"):
        create(client, "u-tech-pompes", "Fuite", "desc", token, equipment="P-102")


def test_approbation_liee_a_l_utilisateur(client):
    token = issue_approval_token("u-tech-pompes", "P-101", "Fuite", "desc")
    with pytest.raises(PermissionError, match="autre utilisateur"):
        create(client, "u-resp", "Fuite", "desc", token)


def test_roles_et_groupes_verifies_a_la_creation(client):
    with pytest.raises(PermissionError, match="lecteur"):
        create(client, "u-lecteur")
    with pytest.raises(PermissionError, match="moteurs"):
        create(client, "u-tech-pompes", equipment="M-201")


def test_jeton_signe_avec_un_autre_secret_refuse(client, monkeypatch):
    monkeypatch.setenv("MAINTIDOC_SECRET", "un-autre-secret-0123456789")
    forged = issue_approval_token("u-tech-pompes", "P-101", "Fuite", "desc")
    monkeypatch.setenv("MAINTIDOC_SECRET", "secret-de-test-0123456789")
    with pytest.raises(PermissionError, match="signature"):
        create(client, "u-tech-pompes", "Fuite", "desc", forged)


def test_tickets_persistes_sur_disque(tmp_path):
    path = tmp_path / "tickets.json"
    c = McpMemoryClient(MaintenanceStore(path))
    tid = create(c, "u-tech-pompes")["id"]
    assert any(t["id"] == tid for t in MaintenanceStore(path).tickets)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_par_http_avec_en_tete_authorization(tmp_path):
    """Vrai serveur Streamable HTTP + client MultiServerMCPClient (langchain-mcp-adapters)."""
    import uvicorn

    from maintidoc.mcp_server import create_server

    port = free_port()
    server = create_server(MaintenanceStore(tmp_path / "t.json"))
    uv = uvicorn.Server(uvicorn.Config(server.streamable_http_app(), host="127.0.0.1", port=port, log_level="error"))
    th = threading.Thread(target=uv.run, daemon=True)
    th.start()
    for _ in range(100):
        if uv.started:
            break
        time.sleep(0.05)
    try:
        http = McpHttpClient(f"http://127.0.0.1:{port}/mcp")
        hist = run(http.call("u-tech-pompes", "get_equipment_history", equipment_id="P-101"))
        assert hist["interventions"][0]["id"] == "INT-0002"
        with pytest.raises(PermissionError):
            run(http.call("u-tech-pompes", "get_equipment_history", equipment_id="M-201"))
        tools = run(http.langchain_tools("u-resp"))
        assert {t.name for t in tools} == {"get_equipment_history", "get_open_tickets", "create_ticket"}
    finally:
        uv.should_exit = True
        th.join(5)


def test_sans_identite_http_refuse(tmp_path):
    """Sans en-tête Authorization, le serveur refuse (identité absente)."""
    from types import SimpleNamespace

    from maintidoc.mcp_server import identity_from_request

    ctx = SimpleNamespace(request_context=SimpleNamespace(request=SimpleNamespace(headers={})))
    with pytest.raises(PermissionError, match="identité absente"):
        identity_from_request(ctx)
