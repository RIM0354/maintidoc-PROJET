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

from maintidoc.budget import charge
from maintidoc.index import get_embed_model, load_index
from maintidoc.prompts import load_prompt

LLM_MODEL = os.getenv("LLM_MODEL", "qwen2.5:3b")
TOP_K = {"text": 4, "table": 2, "image": 2}  # nombre de résultats récupérés par type

# Reranker de l'étape 2 (cross-encoder), DÉSACTIVÉ par défaut : sur CPU il ajoute plusieurs secondes par question.
# MAINTIDOC_RERANKER="" -> désactivé ; "1" -> modèle d'origine (RERANKER_MODEL) ; sinon nom ou dossier du modèle
# (ex. models/reranker-maintidoc-v2, le reranker adapté). Quand il est actif, on récupère RERANK_CANDIDATES
# passages texte par similarité, le cross-encoder les relit avec la question, et on garde les TOP_K["text"] meilleurs.
RERANKER = os.getenv("MAINTIDOC_RERANKER", "").strip()
RERANK_CANDIDATES = int(os.getenv("MAINTIDOC_RERANK_CANDIDATES", "20"))

# Fusion hybride (étape 2, cahier V2 §5), DÉSACTIVÉE par défaut : MAINTIDOC_FUSION=1 ajoute une recherche lexicale
# BM25 sur les passages texte déjà stockés dans PGVector, filtrée par groupe d'accès AVANT la fusion (aucune fuite),
# puis fusionne BM25 et la recherche vectorielle par RRF (maintidoc/fusion.py) ; le reranker, s'il est actif, trie ensuite.
FUSION = os.getenv("MAINTIDOC_FUSION", "").strip().lower() in ("1", "true", "oui", "bm25")
BM25_POOL = 200   # résultats BM25 examinés avant le filtre par groupe

# Prompts versionnés : prompts/answer_v2.yaml (cahier des charges V2, §7)
ANSWER_PROMPT = load_prompt("answer_v2")
PROMPT = ANSWER_PROMPT["rag"].rstrip("\n")

# Si la réponse n'a aucune marque [n], on redemande une fois ; si elle manque encore, on refuse clairement
# (jamais de citation ajoutée au hasard). Une abstention (« le contexte ne contient pas... ») n'a pas besoin de citation.
CITE_REMINDER = ANSWER_PROMPT["cite_reminder"].rstrip("\n")
REFUSAL = ("Réponse refusée : le modèle n'a cité aucune source vérifiable, même après un second essai. "
           "Reformulez la question ou consultez directement le document.")
NO_ANSWER_RE = re.compile(r"ne contient pas|ne (trouve|dispose) pas|pas d'information|aucune information|"
                          r"je ne sais pas|n'est pas (mentionn|indiqu|précis)|does not contain|not (mentioned|provided)|"
                          r"no information|cannot find", re.IGNORECASE)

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
    document_id: str | None = None   # manuels de l'étape 2 : identifiant du document et de l'élément cités
    element_id: str | None = None


@dataclass
class Answer:
    text: str
    sources: list[Source] = field(default_factory=list)
    attempts: int = 1          # nombre de générations (2 si une relance a été nécessaire)
    refused: bool = False      # True : aucune citation après relance, réponse remplacée par un refus

    def is_abstention(self) -> bool:
        return bool(NO_ANSWER_RE.search(self.text))

    def cited(self) -> list[Source]:
        """Sources citées dans la réponse ([n]) : ce sont elles qu'on montre en premier."""
        refs = {int(n) for n in re.findall(r"\[(\d+)\]", self.text)}
        return [s for s in self.sources if s.ref in refs]


def enforce_citations(answer: Answer, regenerate) -> Answer:
    """Garantit qu'une réponse affirmative cite au moins une source récupérée.

    `regenerate(previous_text) -> str` produit un second essai. Sans marque valide après ce second essai,
    la réponse est remplacée par REFUSAL (refused=True)."""
    if answer.cited() or answer.is_abstention():
        return answer
    second = Answer(regenerate(answer.text).strip(), answer.sources, attempts=2)
    if second.cited() or second.is_abstention():
        return second
    return Answer(REFUSAL, answer.sources, attempts=2, refused=True)


def build_context(sources: list[Source]) -> str:
    blocks = []
    for kind, title in SECTION_TITLES.items():
        items = [s for s in sources if s.type == kind]
        if items:
            blocks.append(f"### {title}\n" + "\n\n".join(f"[{s.ref}] (page {s.page}, {s.type})\n{s.text}"
                                                          for s in items))
    return "\n\n".join(blocks)


def group_filter(groups) -> "MetadataFilters | None":
    """Filtre PGVector : seuls les passages dont un groupe d'accès (métadonnée « groups ») est celui de
    l'utilisateur sont récupérés (cahier des charges V2 §4 et §9 : filtrage AVANT la recherche).
    Un passage sans « groups » n'est alors jamais renvoyé."""
    import re as _re

    from llama_index.core.vector_stores.types import FilterOperator, MetadataFilter, MetadataFilters

    groups = [g for g in (groups or []) if _re.fullmatch(r"[a-z0-9_-]{1,32}", g)]   # valeurs insérées en SQL
    if not groups:
        groups = ["__aucun__"]
    return MetadataFilters(filters=[MetadataFilter(key="groups", value=groups, operator=FilterOperator.ANY)])


def user_groups(user) -> list[str] | None:
    if user is None:
        return None
    return list(user.get("groups") or []) if isinstance(user, dict) else list(getattr(user, "groups", []) or [])


def make_reranker(setting: str):
    """None si le reranker est désactivé ; sinon un Reranker (modèle chargé à la première question)."""
    if not setting:
        return None
    from maintidoc.rerank import RERANKER_MODEL, Reranker

    return Reranker(name=RERANKER_MODEL if setting == "1" else setting)


def make_translator(llm):
    """Traduit la question en anglais (1 appel modèle, mis en cache) : les manuels et BGE-small sont anglais."""
    from functools import lru_cache

    @lru_cache(maxsize=256)
    def translate(question: str) -> str:
        if not re.search(r"[a-zàâçéèêëîïôûùüÿœ]", question, re.IGNORECASE) or question.isascii() and \
                not re.search(r"\b(le|la|les|des|une?|quel|quelle|comment|pourquoi)\b", question, re.IGNORECASE):
            return question   # déjà en anglais (ou sans texte) : aucun appel
        charge("traduction de la question")
        out = llm.complete(ANSWER_PROMPT["translate"].format(question=question)).text.strip()
        return out.splitlines()[0][:300] if out else question
    return translate


class RagPipeline:
    def __init__(self, llm: LLM | None = None, embed_model: BaseEmbedding | None = None, use_clip: bool = True,
                 reranker=None, translate=None):
        from llama_index.llms.ollama import Ollama

        self.use_clip = use_clip
        self.reranker = reranker or make_reranker(RERANKER)
        self.fusion = FUSION
        self.lexical = None   # (nœuds texte, index BM25), construit à la première question si la fusion est active
        self.translate = translate   # question -> anglais (manuels en anglais), ou None
        self.embed_model = embed_model or get_embed_model()
        self.llm = llm or Ollama(model=LLM_MODEL, request_timeout=300, temperature=0.1)
        self.indexes = {"text": load_index("text", self.embed_model), "table": load_index("table", self.embed_model),
                        "image": load_index("image_description", self.embed_model)}
        self.retrievers = {k: idx.as_retriever(similarity_top_k=self._top_k(k)) for k, idx in self.indexes.items()}

    def _top_k(self, kind: str) -> int:
        """Nombre de candidats à récupérer : plus de passages texte quand le reranker va les trier."""
        active = getattr(self, "reranker", None) or getattr(self, "fusion", False)
        return RERANK_CANDIDATES if kind == "text" and active else TOP_K[kind]

    def _lexical_index(self):
        """Index BM25 de tous les passages texte de PGVector (une seule fois, en mémoire)."""
        if self.lexical is None:
            from finetune.dataset import BM25

            nodes = self.indexes["text"].vector_store.get_nodes()
            self.lexical = (nodes, BM25([n.get_content() for n in nodes]))
        return self.lexical

    def _bm25_hits(self, question: str, groups) -> list:
        """Passages texte classés par BM25, en ne gardant que ceux des groupes de l'utilisateur (filtre avant fusion)."""
        from types import SimpleNamespace

        nodes, bm25 = self._lexical_index()
        allowed = None if groups is None else set(group_filter(groups).filters[0].value)
        hits = []
        for i, score in bm25.search(question, top_k=BM25_POOL):
            node = nodes[i]
            if allowed is not None and not (set(node.metadata.get("groups") or []) & allowed):
                continue
            hits.append(SimpleNamespace(node=node, score=score))
        return hits[:RERANK_CANDIDATES]

    def _retriever(self, kind: str, groups):
        if groups is None:
            return self.retrievers[kind]
        return self.indexes[kind].as_retriever(similarity_top_k=self._top_k(kind), filters=group_filter(groups))

    def _search(self, kind: str, question: str, groups) -> list:
        """Résultats bruts ; avec un traducteur, la question ET sa traduction anglaise sont cherchées, puis
        fusionnées par RRF (les manuels sont en anglais, le modèle d'embeddings aussi)."""
        retriever = self._retriever(kind, groups)
        tr = getattr(self, "translate", None)
        english = tr(question) if tr else None
        if not english or english.strip().lower() == question.strip().lower():
            return retriever.retrieve(question)
        score, node = {}, {}
        for hits in (retriever.retrieve(english), retriever.retrieve(question)):
            for rank, r in enumerate(hits, 1):
                key = getattr(r.node, "node_id", id(r.node))
                score[key] = score.get(key, 0.0) + 1 / (60 + rank)
                node.setdefault(key, r)
        return [node[k] for k in sorted(score, key=score.get, reverse=True)][:self._top_k(kind)]

    def retrieve_kind(self, kind: str, question: str, start: int = 1, groups=None) -> list[Source]:
        """Récupère les nœuds d'un seul type ("text", "table" ou "image"), numérotés à partir de start.
        groups : groupes d'accès de l'utilisateur (None = pas de filtre, ex. interface Streamlit locale)."""
        sources = []
        hits = [(r, r.score) for r in self._search(kind, question, groups)]
        reranker = getattr(self, "reranker", None)
        if kind == "text" and getattr(self, "fusion", False):
            from maintidoc.fusion import rrf

            dense = [r for r, _ in hits]
            hits = rrf([dense, self._bm25_hits(question, groups)], key=lambda r: getattr(r.node, "node_id", r.node.text),
                       top_n=RERANK_CANDIDATES)
            if reranker is None:
                hits = hits[:TOP_K["text"]]
        if kind == "text" and reranker is not None and hits:
            hits = reranker.rerank(question, [r for r, _ in hits], lambda r: r.node.text, top_n=TOP_K["text"])
        for i, (r, score) in enumerate(hits, start=start):
            m = r.node.metadata
            sources.append(Source(i, kind, m["page"], r.node.text, score, m.get("image_path"), m.get("caption", ""),
                                  m.get("document_id"), m.get("element_id")))
        # la table CLIP n'a pas de groupes d'accès : pas de recherche CLIP quand on filtre par groupe
        if kind == "image" and self.use_clip and groups is None:
            sources += self._clip_images(question, {s.image_path for s in sources}, start + len(sources))
        return sources

    def _clip_images(self, question: str, already: set, start: int, top_k: int = 1) -> list[Source]:
        """Complète par la recherche CLIP (texte -> image) : ajoute l'image la plus proche si elle manque."""
        from maintidoc.images import search_images  # import tardif : CLIP est lourd

        hits = [(score, m) for score, m in search_images(question, top_k) if m["image_path"] not in already]
        return [Source(start + i, "image", m["page"], m.get("description") or m.get("caption", ""), score,
                       m["image_path"], m.get("caption", "")) for i, (score, m) in enumerate(hits)]

    def retrieve(self, question: str, groups=None) -> list[Source]:
        """Récupération contextuelle : texte, puis tableaux, puis images, numérotés à la suite."""
        sources: list[Source] = []
        for kind in ("text", "table", "image"):
            sources += self.retrieve_kind(kind, question, start=len(sources) + 1, groups=groups)
        return sources

    def answer(self, question: str, user=None) -> Answer:
        if getattr(self, "translate", None) is None and os.getenv("MAINTIDOC_TRADUIRE", "0") == "1" and hasattr(self, "llm"):
            self.translate = make_translator(self.llm)
        sources = self.retrieve(question, groups=user_groups(user))
        prompt = PROMPT.format(context=build_context(sources), question=question)
        charge("réponse")
        first = Answer(self.llm.complete(prompt).text.strip(), sources)

        def regenerate(prev: str) -> str:
            charge("relance citations")
            return self.llm.complete(prompt + CITE_REMINDER.format(previous=prev)).text
        return enforce_citations(first, regenerate)
