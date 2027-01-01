"""Point 4 : le pipeline RAG construit un contexte numéroté et renvoie la réponse avec ses sources.

Le retriever (PGVector) et le LLM (Qwen) sont remplacés par des doublures : le test vérifie la logique
du pipeline, pas la qualité du modèle.
"""
from types import SimpleNamespace

from maintidoc.rag import PROMPT, RagPipeline


class FakeRetriever:
    def retrieve(self, question):
        node = lambda text, **meta: SimpleNamespace(node=SimpleNamespace(text=text, metadata=meta))
        return [
            SimpleNamespace(score=0.91, **vars(node("We employ h = 8 parallel attention layers.", type="text", page=5))),
            SimpleNamespace(score=0.55, **vars(node("Figure 2: Multi-Head Attention", type="image", page=4,
                                                    image_path="data/images/page04_img2.png"))),
        ]


class FakeLLM:
    def __init__(self):
        self.prompts = []

    def complete(self, prompt):
        self.prompts.append(prompt)
        return SimpleNamespace(text="  Le modèle de base utilise 8 têtes [1].  ")


def make_pipeline():
    pipeline = RagPipeline.__new__(RagPipeline)   # évite la connexion à PGVector et le chargement de BGE
    pipeline.retriever, pipeline.llm = FakeRetriever(), FakeLLM()
    return pipeline


def test_les_sources_sont_numerotees_avec_page_et_type():
    sources = make_pipeline().retrieve("heads?")
    assert [(s.ref, s.page, s.type) for s in sources] == [(1, 5, "text"), (2, 4, "image")]
    assert sources[1].image_path.endswith("page04_img2.png")
    assert sources[0].image_path is None


def test_le_prompt_contient_le_contexte_et_la_question():
    pipeline = make_pipeline()
    answer = pipeline.answer("How many heads?")
    prompt = pipeline.llm.prompts[0]
    assert "[1] (page 5, text)" in prompt and "[2] (page 4, image)" in prompt
    assert prompt.rstrip().endswith("Question : How many heads?\nRéponse :")
    assert answer.text == "Le modèle de base utilise 8 têtes [1]."
    assert len(answer.sources) == 2


def test_le_prompt_interdit_d_inventer():
    assert "UNIQUEMENT" in PROMPT and "au lieu d'inventer" in PROMPT
