"""Étape 2 : jeu d'adaptation (BM25, négatifs difficiles, découpage par document) et métriques."""
import pytest

from finetune.dataset import BM25, group_of, hard_negatives, split_documents
from finetune.metrics import evaluate, mrr_at, ndcg_at, paired_randomization_test, recall_at

PASSAGES = [
    {"document_id": "WEG-W60-2022", "page": 30, "text": "Intervalle de relubrification des roulements : 20 000 heures."},
    {"document_id": "WEG-W60-2022", "page": 30, "text": "Graisse recommandée pour les roulements : Mobil Polyrex EM."},
    {"document_id": "WEG-W60-2022", "page": 31, "text": "Les roulements à rouleaux demandent une relubrification plus fréquente."},
    {"document_id": "EDU-POMPE-TLS-DTR", "page": 5, "text": "Historique : remplacement des roulements de la pompe."},
    {"document_id": "EDU-POMPE-TLS-DTR", "page": 7, "text": "Accouplement magnétique entre moteur et pompe."},
]


def test_bm25_retrouve_le_passage_le_plus_proche():
    bm25 = BM25([p["text"] for p in PASSAGES])
    assert bm25.search("accouplement magnétique", top_k=1)[0][0] == 4


def test_negatifs_difficiles_partagent_le_vocabulaire_mais_pas_la_page():
    bm25 = BM25([p["text"] for p in PASSAGES])
    negs = hard_negatives(bm25, PASSAGES, "relubrification des roulements intervalle", positive_idx=0, n=2)
    assert 0 not in negs and 1 not in negs  # 1 = même page du même document : écarté
    assert negs[0] == 2  # même vocabulaire (relubrification, roulements), autre information


def test_decoupage_par_groupe_sans_fuite():
    docs = {"pompe": ["EDU-POMPE-TLS-DTR", "EDU-POMPE-TLS-E2A", "EDU-POMPE-DIJ-DTR", "EDU-POMPE-DIJ-E2A",
                      "EDU-POMPE-CRE-DTR", "EDU-POMPE-CRE-DTR-ANC"],
            "moteur": ["WEG-W60-2022", "WEG-W60-13503932", "WEG-LIGNE-M-CAGE"]}
    split = split_documents(docs)
    assert group_of("EDU-POMPE-CRE-DTR-ANC") == group_of("EDU-POMPE-CRE-E2A") == "EDU-POMPE-CRE"
    assert split["EDU-POMPE-TLS-DTR"] == split["EDU-POMPE-TLS-E2A"]
    assert split["WEG-W60-2022"] == split["WEG-W60-13503932"]
    for fam in docs.values():
        assert {split[d] for d in fam} == {"train", "test"}  # chaque famille a du test et de l'entraînement
    assert split == split_documents(docs)  # reproductible


def test_metriques_sur_un_exemple_calcule_a_la_main():
    ranked, rel = ["a", "b", "c", "d", "e", "f"], {"c"}
    assert recall_at(ranked, rel, 5) == 1.0 and recall_at(ranked, {"f"}, 5) == 0.0
    assert mrr_at(ranked, rel, 10) == pytest.approx(1 / 3)
    assert ndcg_at(ranked, rel, 5) == pytest.approx(0.5)  # 1/log2(4) / 1
    res = evaluate({"q1": ranked, "q2": ["c"]}, {"q1": rel, "q2": {"c"}})
    assert res["n"] == 2 and res["mrr@10"] == pytest.approx((1 / 3 + 1) / 2)


def test_randomisation_identique_donne_p_eleve():
    assert paired_randomization_test([0.5, 0.7, 0.2], [0.5, 0.7, 0.2], trials=200) == 1.0
    assert paired_randomization_test([1.0] * 12, [0.0] * 12, trials=2000) < 0.01
