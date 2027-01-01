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
