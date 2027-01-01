"""Pipeline RAG multimodal : récupération séparée (texte, tableaux, images) + réponse de Qwen (Ollama).

Les trois étapes du schéma de l'activité :
1. Récupération contextuelle : passages texte, tableaux et images pertinents, chacun dans sa table.
2. Construction du contexte : trois rubriques numérotées [1], [2]... avec page et type.
3. Génération : Qwen répond uniquement à partir de ce contexte et cite les numéros.
La réponse renvoie aussi les sources, pour afficher les images et tableaux pertinents avec leurs pages.
"""
import os
import re
from dataclasses import dataclass, field

from llama_index.core.base.embeddings.base import BaseEmbedding
from llama_index.core.llms import LLM

from maintidoc.index import get_embed_model, load_index

LLM_MODEL = os.getenv("LLM_MODEL", "qwen2.5:3b")
TOP_K = {"text": 4, "table": 2, "image": 2}  # nombre de résultats récupérés par type

PROMPT = """Tu es MaintiDoc, un assistant pour techniciens de maintenance.
Réponds à la question en utilisant UNIQUEMENT le contexte ci-dessous.
Cite chaque information avec sa référence, par exemple [1] ou [2].
Si un tableau ou une image du contexte répond à la question, cite-le aussi.
Si le contexte ne contient pas la réponse, dis-le clairement au lieu d'inventer.

Contexte :
{context}

Question : {question}
Réponse :"""

SECTION_TITLES = {"text": "Passages texte", "table": "Tableaux", "image": "Images (description CLIP + modèle vision)"}


@dataclass
class Source:
    ref: int
    type: str  # "text", "table" ou "image"
    page: int
    text: str
    score: float | None
    image_path: str | None = None
    caption: str = ""


@dataclass
class Answer:
    text: str
    sources: list[Source] = field(default_factory=list)

    def cited(self) -> list[Source]:
        """Sources citées dans la réponse ([n]) : ce sont elles qu'on montre en premier."""
        refs = {int(n) for n in re.findall(r"\[(\d+)\]", self.text)}
        return [s for s in self.sources if s.ref in refs]


def build_context(sources: list[Source]) -> str:
    blocks = []
    for kind, title in SECTION_TITLES.items():
        items = [s for s in sources if s.type == kind]
        if items:
            blocks.append(f"### {title}\n" + "\n\n".join(f"[{s.ref}] (page {s.page}, {s.type})\n{s.text}"
                                                          for s in items))
    return "\n\n".join(blocks)


class RagPipeline:
    def __init__(self, llm: LLM | None = None, embed_model: BaseEmbedding | None = None, use_clip: bool = True):
        from llama_index.llms.ollama import Ollama

        self.use_clip = use_clip
        self.embed_model = embed_model or get_embed_model()
        self.llm = llm or Ollama(model=LLM_MODEL, request_timeout=300, temperature=0.1)
        self.retrievers = {
            "text": load_index("text", self.embed_model).as_retriever(similarity_top_k=TOP_K["text"]),
            "table": load_index("table", self.embed_model).as_retriever(similarity_top_k=TOP_K["table"]),
            "image": load_index("image_description", self.embed_model).as_retriever(similarity_top_k=TOP_K["image"]),
        }

    def retrieve_kind(self, kind: str, question: str, start: int = 1) -> list[Source]:
        """Récupère les nœuds d'un seul type ("text", "table" ou "image"), numérotés à partir de start."""
        sources = []
        for i, r in enumerate(self.retrievers[kind].retrieve(question), start=start):
            m = r.node.metadata
            sources.append(Source(i, kind, m["page"], r.node.text, r.score, m.get("image_path"), m.get("caption", "")))
        if kind == "image" and self.use_clip:
            sources += self._clip_images(question, {s.image_path for s in sources}, start + len(sources))
        return sources

    def _clip_images(self, question: str, already: set, start: int, top_k: int = 1) -> list[Source]:
        """Complète par la recherche CLIP (texte -> image) : ajoute l'image la plus proche si elle manque."""
        from maintidoc.images import search_images  # import tardif : CLIP est lourd

        hits = [(score, m) for score, m in search_images(question, top_k) if m["image_path"] not in already]
        return [Source(start + i, "image", m["page"], m.get("description") or m.get("caption", ""), score,
                       m["image_path"], m.get("caption", "")) for i, (score, m) in enumerate(hits)]

    def retrieve(self, question: str) -> list[Source]:
        """Récupération contextuelle : texte, puis tableaux, puis images, numérotés à la suite."""
        sources: list[Source] = []
        for kind in ("text", "table", "image"):
            sources += self.retrieve_kind(kind, question, start=len(sources) + 1)
        return sources

    def answer(self, question: str) -> Answer:
        sources = self.retrieve(question)
        reply = self.llm.complete(PROMPT.format(context=build_context(sources), question=question))
        return Answer(reply.text.strip(), sources)
