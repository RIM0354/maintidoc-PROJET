"""Étape 3 : graphe LangGraph, brouillon de ticket, interruption pour approbation humaine, création MCP.

Modèles factices : le RAG est une fonction qui renvoie une réponse sourcée fixe et le rédacteur de
ticket est RuleTicketDrafter (sans LLM). Le serveur MCP est le vrai, relié en mémoire.
"""
import asyncio

import pytest

from maintidoc.maintenance.store import MaintenanceStore
from maintidoc.mcp_client import McpMemoryClient
from maintidoc.workflow import MAX_MCP_CALLS, TicketProposal, build_workflow, to_output

TECH = {"user_id": "u-tech-pompes", "role": "technicien", "groups": ["pompes"]}
TECH_M = {"user_id": "u-tech-moteurs", "role": "technicien", "groups": ["moteurs"]}
RESP = {"user_id": "u-resp", "role": "responsable", "groups": ["pompes", "moteurs"]}
LECTEUR = {"user_id": "u-lecteur", "role": "lecteur", "groups": ["pompes"]}


@pytest.fixture(autouse=True)
def secret(monkeypatch):
    monkeypatch.setenv("MAINTIDOC_SECRET", "secret-de-test-0123456789")


class FakeRag:
    def __init__(self):
        self.questions = []

    def __call__(self, question, image=None):
        self.questions.append((question, image))
        return {"status": "answered", "answer": "Une fuite à la garniture indique une usure [1] (p. 1).",
                "citations": [{"document_id": "DEMO-DOC", "page": 1, "element_id": "text-1"}]}


class CountingMcp(McpMemoryClient):
    def __init__(self, store):
        super().__init__(store)
        self.calls = []

    async def call(self, user_id, tool, **args):
        self.calls.append(tool)
        return await super().call(user_id, tool, **args)


@pytest.fixture
def env(tmp_path):
    store = MaintenanceStore(tmp_path / "tickets.json")
    mcp, rag = CountingMcp(store), FakeRag()
    return build_workflow(assistant=rag, mcp=mcp), mcp, rag, store


def test_question_simple_sans_equipement(env):
    svc, mcp, rag, _ = env
    out = svc.ask(TECH, "Comment purger une pompe ?")
    assert out["status"] == "answered" and out["citations"][0]["page"] == 1
    assert out["ticket_draft"] is None and mcp.calls == []   # pas d'équipement : pas d'appel MCP


def test_graphe_contient_les_noeuds_attendus(env):
    nodes = set(env[0].graph.get_graph().nodes)
    assert {"verifier_acces", "repondre", "consulter_historique", "preparer_ticket",
            "validation_humaine", "creer_ticket"} <= nodes


def test_historique_brouillon_puis_interruption_sans_creation(env):
    svc, mcp, _, store = env
    before = len(store.tickets)
    out = svc.ask(TECH, "Fuite sur la pompe P-101, consulte l'historique et prépare un ticket")
    assert mcp.calls == ["get_equipment_history", "get_open_tickets"]
    assert out["workflow_status"] == "awaiting_approval"
    draft = out["ticket_draft"]
    assert draft["equipment_id"] == "P-101" and draft["created_by"] == "u-tech-pompes" and draft["content_hash"]
    assert "Garniture" in draft["description"] or "garniture" in draft["description"]   # historique utilisé
    assert len(store.tickets) == before        # RIEN n'est créé avant l'approbation
    assert "create_ticket" not in mcp.calls


def test_approbation_cree_le_ticket_une_seule_fois(env):
    svc, mcp, _, store = env
    draft = svc.ask(TECH, "Fuite sur P-101, prépare un ticket")["ticket_draft"]
    ticket = svc.approve(TECH, draft["draft_id"], draft["content_hash"])
    assert ticket["title"] == draft["title"] and ticket["approved_by"] == "u-tech-pompes"
    assert mcp.calls.count("create_ticket") == 1 and len(mcp.calls) <= MAX_MCP_CALLS
    with pytest.raises(KeyError):           # brouillon déjà traité : pas de seconde création
        svc.approve(TECH, draft["draft_id"], draft["content_hash"])
    assert sum(t["id"] == ticket["id"] for t in store.tickets) == 1


def test_approbation_refusee_si_contenu_change(env):
    svc, _, _, store = env
    draft = svc.ask(TECH, "Fuite sur P-101, prépare un ticket")["ticket_draft"]
    with pytest.raises(ValueError):
        svc.approve(TECH, draft["draft_id"], "0" * 64)
    assert all(t["title"] != draft["title"] for t in store.tickets)


def test_modification_exige_une_nouvelle_approbation(env):
    svc, _, _, _ = env
    draft = svc.ask(TECH, "Fuite sur P-101, prépare un ticket")["ticket_draft"]
    new = svc.edit(TECH, draft["draft_id"], "P-101 : fuite garniture", "Fuite constatée, à vérifier.")
    assert new["content_hash"] != draft["content_hash"]
    with pytest.raises(ValueError):                         # l'ancienne empreinte ne vaut plus
        svc.approve(TECH, draft["draft_id"], draft["content_hash"])
    ticket = svc.approve(TECH, new["draft_id"], new["content_hash"])
    assert ticket["title"] == "P-101 : fuite garniture"


def test_annulation(env):
    svc, mcp, _, _ = env
    draft = svc.ask(TECH, "Fuite sur P-101, prépare un ticket")["ticket_draft"]
    svc.cancel(TECH, draft["draft_id"])
    assert "create_ticket" not in mcp.calls
    with pytest.raises(KeyError):
        svc.approve(TECH, draft["draft_id"], draft["content_hash"])


def test_droits_d_approbation(env):
    svc, _, _, _ = env
    draft = svc.ask(TECH, "Fuite sur P-101, prépare un ticket")["ticket_draft"]
    with pytest.raises(PermissionError):
        svc.approve(LECTEUR, draft["draft_id"], draft["content_hash"])
    with pytest.raises(PermissionError):                    # autre technicien
        svc.approve(TECH_M, draft["draft_id"], draft["content_hash"])
    ticket = svc.approve(RESP, draft["draft_id"], draft["content_hash"])   # un responsable peut approuver
    assert ticket["approved_by"] == "u-resp"


def test_acces_refuse_a_un_equipement_d_un_autre_groupe(env):
    svc, mcp, _, _ = env
    out = svc.ask(TECH, "Voyant orange sur le moteur M-201, prépare un ticket")
    assert out["workflow_status"] == "refused" and out["ticket_draft"] is None
    assert any("refusée" in u for u in out["uncertainties"])
    with pytest.raises(PermissionError):
        svc.history(TECH, "M-201")


def test_pas_de_doublon_si_un_ticket_est_deja_ouvert(env):
    svc, _, _, _ = env
    out = svc.ask(TECH_M, "Voyant orange sur le moteur M-201, prépare un ticket")
    assert out["ticket_draft"] is None and "TCK-0001" in out["proposed_action"]


def test_demande_de_ticket_sans_equipement_clarification(env):
    out = env[0].ask(TECH, "Prépare un ticket pour la pompe")
    assert out["status"] == "needs_clarification" and "P-101" in out["clarification_question"]


def test_brouillon_manuel_draft_ticket(env):
    svc, _, _, store = env
    d = svc.draft_ticket(TECH, "P-102", "Crépine colmatée", "Constat visuel.")
    assert d["title"] == "Crépine colmatée" and d["draft_id"]
    with pytest.raises(PermissionError):
        svc.draft_ticket(TECH, "M-202", "x", "y")
    with pytest.raises(PermissionError):
        svc.draft_ticket(LECTEUR, "P-102", "x", "y")
    with pytest.raises(KeyError):
        svc.draft_ticket(TECH, "P-999", "x", "y")
    assert svc.approve(TECH, d["draft_id"], d["content_hash"])["equipment_id"] == "P-102"


def test_historique_et_tickets_via_service(env):
    svc, _, _, _ = env
    assert svc.history(RESP, "M-201")[0]["id"] == "INT-0005"
    assert [t["id"] for t in svc.open_tickets(RESP, "M-201")] == ["TCK-0001"]


def test_version_async_dans_une_boucle(env):
    svc, _, _, _ = env

    async def scenario():
        out = await svc.aask(TECH, "Fuite sur P-101, prépare un ticket")
        d = out["ticket_draft"]
        return await svc.aapprove(TECH, d["draft_id"], d["content_hash"])
    assert asyncio.run(scenario())["equipment_id"] == "P-101"


def test_photo_transmise_au_rag(env):
    svc, _, rag, _ = env
    svc.ask(TECH, "Que signifie ce voyant ?", image=b"\x89PNG")
    assert rag.questions[-1] == ("Que signifie ce voyant ?", b"\x89PNG")


def test_redacteur_llm_refuse_le_doublon():
    """Le rédacteur LLM (sortie structurée Pydantic) est branché sur un modèle factice."""
    from maintidoc.workflow import LlmTicketDrafter

    class FakeStructured:
        def __init__(self):
            self.seen = None

        def with_structured_output(self, schema):
            return self

        def invoke(self, messages):
            self.seen = messages
            return TicketProposal(needed=True, title="P-101 : fuite", description="Constat.")

    fake = FakeStructured()
    p = LlmTicketDrafter(fake)({"question": "Fuite", "answer": "a", "equipment_id": "P-101", "history": [],
                                "open_tickets": []})
    assert p.needed and "DONNÉES" in fake.seen[0][1]      # consigne anti-injection dans le prompt versionné


def test_conversion_reponse_partie1():
    pytest.importorskip("llama_index.vector_stores.postgres")   # dépendances de la partie 1
    from maintidoc.rag import Answer, Source

    out = to_output(Answer("8 têtes [1]", [Source(1, "text", 5, "h = 8", 0.9)]))
    assert out["status"] == "answered" and out["citations"] == [{"document_id": "document", "page": 5,
                                                                  "element_id": "text-1"}]


def test_utilisateur_objet_et_retrieved(env):
    """L'API de l'étape 4 passe un objet User (dataclass) ; la sortie contient « retrieved »."""
    from dataclasses import dataclass

    @dataclass
    class User:
        user_id: str
        role: str
        groups: list

    svc = env[0]
    out = svc.ask(User("u-tech-pompes", "technicien", ["pompes"]), "Fuite sur P-101, prépare un ticket")
    assert out["retrieved"] == [{"document_id": "DEMO-DOC", "page": 1, "element_id": "text-1"}]
    d = out["ticket_draft"]
    assert svc.approve(User("u-tech-pompes", "technicien", ["pompes"]), d["draft_id"], d["content_hash"])["id"]


def test_utilisateur_transmis_au_rag_pour_le_filtrage(tmp_path):
    """Un assistant qui accepte « user » le reçoit (filtrage par groupe avant la récupération)."""
    seen = []

    def rag(question, image=None, user=None):
        seen.append(user["groups"])
        return {"status": "abstained", "answer": "rien"}

    svc = build_workflow(assistant=rag, mcp=McpMemoryClient(MaintenanceStore(tmp_path / "t.json")))
    svc.ask(TECH, "Comment purger ?")
    assert seen == [["pompes"]]


def test_reponse_refusee_ou_non_citee_n_a_aucune_citation():
    """Constaté à l'essai réel : un refus s'affichait avec les 4 pages récupérées comme « citations »."""
    from maintidoc.rag import Answer, Source
    srcs = [Source(1, "text", 15, "a", 0.9, document_id="D", element_id="D_p15"),
            Source(2, "text", 24, "b", 0.8, document_id="D", element_id="D_p24")]
    refused = to_output(Answer("Réponse refusée : ...", srcs, attempts=2, refused=True))
    assert refused["citations"] == [] and refused["status"] == "abstained"
    uncited = to_output(Answer("Texte sans marque.", srcs))
    assert uncited["citations"] == [] and uncited["status"] == "abstained"
    cited = to_output(Answer("Fait [2].", srcs))
    assert cited["citations"] == [{"document_id": "D", "page": 24, "element_id": "D_p24"}]
    assert len(cited["retrieved"]) == 2
