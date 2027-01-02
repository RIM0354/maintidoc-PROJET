"""Étape 2 : fusion RRF, reranker (doublure du cross-encoder) et sortie Pydantic. Sans base ni modèle."""
import pytest
from pydantic import ValidationError

from maintidoc.fusion import rrf
from maintidoc.rerank import Reranker
from maintidoc.schema import MaintiDocOutput, invalid_citations, validated


def test_rrf_favorise_un_element_present_dans_plusieurs_listes():
    texte = ["a", "b", "c"]
    images = ["c", "d"]
    fused = rrf([texte, images])
    assert fused[0][0] == "c"  # 1/63 + 1/61 > 1/61 (a)
    assert [x for x, _ in fused][:2] == ["c", "a"]
    assert fused[0][1] == pytest.approx(1 / 63 + 1 / 61)


def test_rrf_utilise_la_cle_et_ignore_les_doublons_d_une_liste():
    l1 = [{"id": "x", "src": "bge"}, {"id": "x", "src": "bge"}, {"id": "y"}]
    l2 = [{"id": "x", "src": "clip"}]
    fused = rrf([l1, l2], key=lambda d: d["id"], top_n=1)
    assert len(fused) == 1 and fused[0][0]["src"] == "bge"
    assert fused[0][1] == pytest.approx(2 / 61)


class FakeCrossEncoder:
    def predict(self, pairs):
        return [float(p.count("roulement")) for _, p in pairs]


def test_le_reranker_reclasse_selon_le_score_du_cross_encoder():
    rr = Reranker(model=FakeCrossEncoder())
    items = ["graissage du palier", "remplacer le roulement, roulement 6205", "roulement"]
    ranked = rr.rerank("bruit de roulement ?", items, text=lambda s: s)
    assert [x for x, _ in ranked] == [items[1], items[2], items[0]]
    assert rr.rerank("q", [], text=str) == []


def test_sortie_pydantic_valide_et_citations_verifiees():
    out = MaintiDocOutput.model_validate({
        "status": "answered", "answer": "Regraisser toutes les 20 000 h [1].",
        "citations": [{"document_id": "WEG-W60-2022", "page": 31, "element_id": "WEG-W60-2022:p31:table1"},
                      {"document_id": "WEG-W60-2022", "page": 99, "element_id": "WEG-W60-2022:p99:text1"}],
        "uncertainties": ["L'intervalle dépend de la vitesse du moteur."],
    })
    retrieved = [{"document_id": "WEG-W60-2022", "page": 31, "element_id": "WEG-W60-2022:p31:table1"}]
    assert [c.page for c in invalid_citations(out, retrieved)] == [99]


@pytest.mark.parametrize("data", [
    {"status": "answered", "answer": "sans source"},                 # réponse sans citation
    {"status": "needs_clarification"},                               # clarification sans question
    {"status": "abstained", "confidence": 0.93},                    # champ inventé (pourcentage de confiance)
])
def test_sorties_invalides_refusees(data):
    with pytest.raises(ValidationError):
        MaintiDocOutput.model_validate(data)


CITATION = {"document_id": "TM-5-692-2", "page": 12, "element_id": "TM-5-692-2:p12:text1"}


def test_validated_garde_une_bonne_reponse_et_ses_champs_techniques():
    out = validated({"status": "answered", "answer": "Graisser [1].", "citations": [CITATION], "thread_id": "t1"})
    assert out["status"] == "answered" and out["citations"] == [CITATION] and out["thread_id"] == "t1"


@pytest.mark.parametrize("mauvais", [
    {"status": "answered", "answer": "sans source", "citations": []},
    {"status": "answered", "answer": "x", "citations": [{"document_id": "TM", "page": 0, "element_id": "e"}]},
    {"status": "inconnu", "answer": "x"},
])
def test_le_service_transforme_une_sortie_non_conforme_en_abstention(mauvais):
    import asyncio

    from maintidoc.maintenance.store import MaintenanceStore
    from maintidoc.mcp_client import McpMemoryClient
    from maintidoc.workflow import build_workflow

    service = build_workflow(assistant=lambda q, image=None: dict(mauvais), mcp=McpMemoryClient(MaintenanceStore()))
    out = asyncio.run(service.aask({"user_id": "u-resp", "role": "responsable", "groups": ["pompes"]}, "Question ?"))
    assert out["status"] == "abstained" and out["citations"] == []
    assert "contrôle de format" in " ".join(out["uncertainties"]) and out["answer"] != mauvais["answer"]
