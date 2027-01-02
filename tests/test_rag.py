"""Point 4 : récupération séparée (texte, tableaux, images), contexte en rubriques et réponse citée.

Les retrievers (PGVector) et le LLM (Qwen) sont remplacés par des doublures : le test vérifie la logique
du pipeline, pas la qualité du modèle.
"""
from types import SimpleNamespace

from maintidoc.rag import PROMPT, Answer, RagPipeline, Source, build_context


def hit(text, score, **meta):
    return SimpleNamespace(node=SimpleNamespace(text=text, metadata=meta), score=score)


class FakeRetriever:
    def __init__(self, hits):
        self.hits, self.questions = hits, []

    def retrieve(self, question):
        self.questions.append(question)
        return self.hits


class FakeLLM:
    def __init__(self, reply="  Le modèle de base utilise 8 têtes [1], voir la figure [3].  "):
        self.reply, self.prompts = reply, []

    def complete(self, prompt):
        self.prompts.append(prompt)
        return SimpleNamespace(text=self.reply)


def make_pipeline():
    pipeline = RagPipeline.__new__(RagPipeline)   # évite la connexion à PGVector et le chargement de BGE
    pipeline.use_clip = False
    pipeline.llm = FakeLLM()
    pipeline.retrievers = {
        "text": FakeRetriever([hit("We employ h = 8 parallel attention layers.", 0.91, type="text", page=5)]),
        "table": FakeRetriever([hit("Table 3: Variations | h | 8 |", 0.62, type="table", page=9,
                                    caption="Table 3: Variations")]),
        "image": FakeRetriever([hit("Figure 2: Multi-Head Attention\nCLIP: an architecture diagram", 0.55,
                                    type="image_description", page=4, image_path="data/images/page04_img2.png",
                                    caption="Figure 2: Multi-Head Attention")]),
    }
    return pipeline


def test_chaque_type_est_cherche_dans_sa_propre_table():
    pipeline = make_pipeline()
    sources = pipeline.retrieve("heads?")
    assert all(r.questions == ["heads?"] for r in pipeline.retrievers.values())
    assert [(s.ref, s.type, s.page) for s in sources] == [(1, "text", 5), (2, "table", 9), (3, "image", 4)]
    assert sources[2].image_path.endswith("page04_img2.png") and sources[2].caption.startswith("Figure 2")
    assert sources[0].image_path is None


def test_le_contexte_est_range_en_trois_rubriques():
    context = build_context(make_pipeline().retrieve("heads?"))
    assert context.index("### Passages texte") < context.index("### Tableaux") < context.index("### Images")
    assert "[1] (page 5, text)" in context and "[2] (page 9, table)" in context and "[3] (page 4, image)" in context


def test_le_prompt_contient_le_contexte_et_la_question():
    pipeline = make_pipeline()
    answer = pipeline.answer("How many heads?")
    prompt = pipeline.llm.prompts[0]
    assert "[1] (page 5, text)" in prompt
    assert prompt.rstrip().endswith("Question : How many heads?\nRéponse :")
    assert answer.text == "Le modèle de base utilise 8 têtes [1], voir la figure [3]."
    assert len(answer.sources) == 3


def test_les_sources_citees_sont_reperees_pour_l_affichage():
    answer = make_pipeline().answer("How many heads?")
    assert [(s.ref, s.type) for s in answer.cited()] == [(1, "text"), (3, "image")]
    assert Answer("Aucune citation.", answer.sources).cited() == []


def test_build_context_ignore_les_rubriques_vides():
    context = build_context([Source(1, "text", 2, "abc", 0.5)])
    assert "### Tableaux" not in context and "### Images" not in context


def test_le_prompt_interdit_d_inventer():
    assert "UNIQUEMENT" in PROMPT and "au lieu d'inventer" in PROMPT


class SequenceLLM(FakeLLM):
    def __init__(self, replies):
        super().__init__()
        self.replies = list(replies)

    def complete(self, prompt):
        self.prompts.append(prompt)
        return SimpleNamespace(text=self.replies.pop(0))


def test_sans_citation_le_modele_est_relance_une_fois():
    pipeline = make_pipeline()
    pipeline.llm = SequenceLLM(["Le modèle utilise 8 têtes.", "Le modèle utilise 8 têtes [1]."])
    answer = pipeline.answer("Combien de têtes ?")
    assert answer.attempts == 2 and not answer.refused and answer.cited()[0].page == 5
    assert "ne citait aucune référence" in pipeline.llm.prompts[1]


def test_toujours_sans_citation_refus_clair_sans_citation_inventee():
    pipeline = make_pipeline()
    pipeline.llm = SequenceLLM(["8 têtes.", "Toujours 8 têtes."])
    answer = pipeline.answer("Combien de têtes ?")
    assert answer.refused and answer.cited() == [] and "refusée" in answer.text


def test_abstention_sans_citation_acceptee_sans_relance():
    pipeline = make_pipeline()
    pipeline.llm = SequenceLLM(["Le contexte ne contient pas cette information."])
    answer = pipeline.answer("Recette du couscous ?")
    assert answer.attempts == 1 and not answer.refused and len(pipeline.llm.prompts) == 1


def test_reponse_citee_du_premier_coup_pas_de_relance():
    pipeline = make_pipeline()
    answer = pipeline.answer("Combien de têtes ?")
    assert answer.attempts == 1 and len(pipeline.llm.prompts) == 1


# --- reranker de l'étape 2 branché dans l'assistant (désactivé par défaut) ---

class FakeReranker:
    """Doublure du cross-encoder : note chaque passage selon la présence du mot « pompe »."""
    def __init__(self):
        self.calls = []

    def rerank(self, question, items, text, top_n=None):
        self.calls.append((question, len(items)))
        ranked = sorted(((it, 1.0 if "pompe" in text(it) else 0.0) for it in items), key=lambda x: x[1], reverse=True)
        return ranked[:top_n] if top_n is not None else ranked


def test_sans_reranker_l_ordre_de_la_recherche_est_garde():
    pipeline = make_pipeline()
    sources = pipeline.retrieve_kind("text", "heads?")
    assert [s.score for s in sources] == [0.91]


def test_reranker_reclasse_les_passages_texte_et_garde_top_k():
    from maintidoc.rag import TOP_K
    pipeline = make_pipeline()
    hits = [hit(f"passage {i}" + (" pompe" if i == 7 else ""), 0.9 - i / 100, type="text", page=i) for i in range(10)]
    pipeline.retrievers["text"] = FakeRetriever(hits)
    pipeline.reranker = FakeReranker()
    sources = pipeline.retrieve_kind("text", "débit de la pompe ?")
    assert pipeline.reranker.calls == [("débit de la pompe ?", 10)]
    assert len(sources) == TOP_K["text"]
    assert sources[0].page == 7 and sources[0].score == 1.0 and sources[0].ref == 1


def test_reranker_ne_touche_pas_tableaux_ni_images():
    pipeline = make_pipeline()
    pipeline.reranker = FakeReranker()
    pipeline.retrieve(question="heads?")
    assert pipeline.reranker.calls == [("heads?", 1)]


def test_reranker_desactive_par_defaut(monkeypatch):
    from maintidoc.rag import RERANK_CANDIDATES, TOP_K, make_reranker
    assert make_reranker("") is None
    from maintidoc.rerank import RERANKER_MODEL
    assert make_reranker("1").name == RERANKER_MODEL
    assert make_reranker("models/reranker-maintidoc-v2").name == "models/reranker-maintidoc-v2"
    pipeline = make_pipeline()
    assert pipeline._top_k("text") == TOP_K["text"]
    pipeline.reranker = FakeReranker()
    assert pipeline._top_k("text") == RERANK_CANDIDATES and pipeline._top_k("table") == TOP_K["table"]


# --- fusion hybride BM25 + vectoriel (RRF), désactivée par défaut ---

class FakeBM25:
    def __init__(self, order):
        self.order = order

    def search(self, query, top_k=20):
        return [(i, 10.0 - r) for r, i in enumerate(self.order)][:top_k]


def lex_node(nid, text, groups):
    return SimpleNamespace(node_id=nid, text=text, metadata={"type": "text", "page": int(nid[1:]), "groups": groups})


def fusion_pipeline():
    pipeline = make_pipeline()
    pipeline.fusion = True
    pipeline.reranker = None
    dense = [SimpleNamespace(node=lex_node("p1", "densité", ["pompes"]), score=0.9),
             SimpleNamespace(node=lex_node("p2", "commun", ["pompes"]), score=0.8)]
    pipeline.retrievers["text"] = FakeRetriever(dense)
    # avec un filtre par groupe, PGVector filtre lui-même la recherche vectorielle (ici : que des passages « pompes »)
    pipeline.indexes = {"text": SimpleNamespace(as_retriever=lambda **kw: FakeRetriever(dense))}
    nodes = [lex_node("p2", "commun", ["pompes"]), lex_node("p3", "lexical", ["pompes"]),
             lex_node("p9", "secret moteurs", ["moteurs"])]
    pipeline.lexical = (nodes, FakeBM25([2, 0, 1]))   # BM25 classe d'abord le passage « moteurs »
    return pipeline


def test_fusion_desactivee_par_defaut():
    from maintidoc.rag import FUSION
    assert FUSION is False


def test_fusion_rrf_fait_remonter_le_passage_trouve_par_les_deux_recherches():
    pipeline = fusion_pipeline()
    sources = pipeline.retrieve_kind("text", "question", groups=None)
    assert sources[0].page == 2          # présent dans BM25 ET dans la recherche vectorielle
    assert {s.page for s in sources} == {1, 2, 3, 9}


def test_fusion_bm25_respecte_le_filtre_par_groupe():
    pipeline = fusion_pipeline()
    sources = pipeline.retrieve_kind("text", "question", groups=["pompes"])
    assert 9 not in {s.page for s in sources}     # passage du groupe « moteurs » jamais renvoyé
    assert {s.page for s in sources} == {1, 2, 3}


def test_fusion_puis_reranker():
    pipeline = fusion_pipeline()
    pipeline.reranker = FakeReranker()
    pipeline.retrieve_kind("text", "question", groups=["pompes"])
    assert pipeline.reranker.calls == [("question", 3)]
