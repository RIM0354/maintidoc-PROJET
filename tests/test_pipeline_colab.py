import json

from finetune import pipeline_colab as pc

TXT = ("The centrifugal pump impeller must be inspected for wear and cavitation damage every six months. "
       "Replace the mechanical seal when leakage exceeds the limit given by the manufacturer, and check the "
       "bearing temperature during operation to detect lubrication problems before they cause failure. ")


def _passages():
    ps = []
    for d in ("USARMY-TM-5-813-9", "DOC-A", "DOC-B"):
        for k in range(6):
            ps.append({"element_id": f"{d}:p{k + 1}:t0", "document_id": d, "page": k + 1, "type": "text",
                       "equipment_type": "pompe", "text": f"{TXT} Section {d} {k} " + "valve " * k})
    ps.append({"element_id": "DOC-A:p99:t0", "document_id": "DOC-A", "page": 99, "type": "text",
               "text": "Chapter 1 ........ 3\nChapter 2 ........ 9\nChapter 3 ....... 12\n" * 5})
    return ps


def test_passage_utile_et_choix():
    ps = _passages()
    assert pc.passage_utile(ps[0]) and not pc.passage_utile(ps[-1])
    idx = pc.choisir_passages(ps, total=10, par_document=4)
    assert len(idx) == 10 and len(ps) - 1 not in idx
    assert {ps[i]["document_id"] for i in idx[:3]} == {"USARMY-TM-5-813-9", "DOC-A", "DOC-B"}


def test_extraire_json():
    assert pc._extraire_json('bla {"question": "Quand faut-il remplacer la garniture mécanique ?", "reponse_courte": "x"}')
    assert pc._extraire_json('{"question": "AUCUNE"}') is None
    assert pc._extraire_json('{"question": "Que dit cet extrait sur la pompe ?"}') is None


class FausseRecherche:
    def __init__(self, n):
        self.n = n

    def chercher(self, questions, k=50):
        return [{"bm25": list(range(self.n)), "dense": list(range(self.n)), "rrf": list(range(self.n))} for _ in questions]


class FauxCE:
    def predict(self, pairs, **kw):
        return [len(t) for _, t in pairs]


def test_filtre_negatifs_figer_mesurer(tmp_path):
    ps = _passages()
    qs = [{"question": "Quand remplacer la garniture ?", "positive_id": ps[i]["element_id"],
           "document_id": ps[i]["document_id"]} for i in (0, 7, 13)]
    gardes, stats = pc.filtrer_et_negatifs(ps, qs, FausseRecherche(len(ps)))
    assert stats["gardes"] == 3
    for t in gardes:  # négatifs du même jeu, jamais la même page du même document
        for n in t["negative_ids"]:
            assert pc.split_of(n.split(":p")[0]) == t["split"]
            assert n != t["positive_id"]
    juges = [{**t, "decision": "valide", "verifie_par": "controle automatique", "negative_ids": t["negative_ids"][:3]} for t in gardes]
    gel = pc.figer(ps, juges, tmp_path)
    assert gel["test"]["n"] == 1 and gel["train"]["n"] == 2
    test_rows = pc.lire_jsonl(tmp_path / "test.jsonl")
    m = pc.mesurer(ps, test_rows, FausseRecherche(len(ps)), {"origine": FauxCE(), "adapte": FauxCE()})
    assert set(m["resultats"]) >= {"bm25", "dense", "rrf (sans reranker)", "origine", "adapte"}
    assert m["rangs_par_question"][0]["rrf (sans reranker)"] == 1
    json.dumps(m)
