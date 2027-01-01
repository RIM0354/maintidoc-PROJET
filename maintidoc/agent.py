"""Orchestration agentique : un agent LangChain choisit ses outils de recherche.

Trois outils, un par type de contenu (comme les trois tables PGVector) :
- search_documents : passages de texte ;
- search_tables    : tableaux ;
- search_images    : figures et photos (descriptions + recherche CLIP).
Chaque résultat reçoit un numéro [n] ; l'agent cite ces numéros et l'interface affiche
ensuite les images et tableaux correspondants avec leurs pages.
"""
import os

from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver

from maintidoc.rag import LLM_MODEL, Answer, RagPipeline, Source, enforce_citations, user_groups

SYSTEM_PROMPT = """Tu es MaintiDoc, un assistant pour techniciens de maintenance.
Tu disposes d'outils pour interroger l'index du document :
- search_documents : passages de texte (à utiliser pour toute question factuelle) ;
- search_tables : tableaux (chiffres, scores, comparaisons, caractéristiques) ;
- search_images : figures, schémas et photos.
Utilise les outils avant de répondre, reformule ta recherche si le résultat est insuffisant.
Réponds uniquement à partir des résultats, en citant leur numéro et leur page, par exemple [2] (p. 4).
Si l'information est absente, dis-le clairement.
Réponds dans la langue de la question (en français si la question est en français)."""


class MaintiDocAgent:
    """Agent LangChain + liste des sources trouvées par ses outils pendant la dernière question."""

    def __init__(self, pipeline: RagPipeline | None = None, model: BaseChatModel | None = None):
        self.pipeline = pipeline or RagPipeline()
        if model is None:
            from langchain_ollama import ChatOllama

            model = ChatOllama(model=os.getenv("LLM_MODEL", LLM_MODEL), temperature=0.1)
        self.sources: list[Source] = []
        self.groups = None        # groupes d'accès de l'utilisateur de la question en cours (None = pas de filtre)
        # InMemorySaver = mémoire de conversation : le contexte est conservé par thread_id
        self.graph = create_agent(model, self._tools(), system_prompt=SYSTEM_PROMPT, checkpointer=InMemorySaver())

    def _collect(self, found: list[Source]) -> str:
        """Numérote les nouveaux résultats à la suite des précédents et les formate pour le modèle."""
        lines = []
        for s in found:
            s.ref = len(self.sources) + 1
            self.sources.append(s)
            where = f"{s.document_id}, p. {s.page}" if s.document_id else f"p. {s.page}"
            lines.append(f"[{s.ref}] ({where}, {s.type}) {s.text}"
                         + (f" -> {s.image_path}" if s.image_path else ""))
        return "\n\n".join(lines)

    def _find(self, kind: str, query: str) -> list[Source]:
        """Recherche filtrée par les groupes de l'utilisateur quand ils sont connus (API, bots)."""
        if self.groups is None:
            return self.pipeline.retrieve_kind(kind, query)
        return self.pipeline.retrieve_kind(kind, query, groups=self.groups)

    def _tools(self) -> list:
        @tool
        def search_documents(query: str) -> str:
            """Cherche dans les passages de texte du document ceux qui sont liés à la requête."""
            return self._collect(self._find("text", query)) or "Aucun résultat."

        @tool
        def search_tables(query: str) -> str:
            """Cherche dans les tableaux du document (chiffres, scores, comparaisons)."""
            return self._collect(self._find("table", query)) or "Aucun tableau."

        @tool
        def search_images(query: str) -> str:
            """Cherche dans les figures, schémas et photos du document (descriptions + CLIP)."""
            return self._collect(self._find("image", query)) or "Aucune image."

        return [search_documents, search_tables, search_images]

    def ask(self, question: str, thread_id: str | None = None, user=None) -> Answer:
        # Sans thread_id, chaque question a sa propre mémoire : sinon une question précédente « fuit »
        # dans la réponse suivante (constaté à l'essai réel de l'étape 4). Streamlit passe son propre fil.
        import uuid

        thread_id = thread_id or uuid.uuid4().hex
        self.groups = user_groups(user)
        self.sources = []
        config = {"configurable": {"thread_id": thread_id}}
        out = self.graph.invoke({"messages": [{"role": "user", "content": question}]}, config)

        def regenerate(_previous: str) -> str:
            # même fil : l'agent garde ses résultats numérotés et doit seulement les citer
            again = self.graph.invoke({"messages": [{"role": "user", "content":
                "Ta réponse ne cite aucune référence. Réécris-la en gardant tous ses chiffres et faits, avec le "
                "numéro du résultat entre crochets après chaque information, par exemple « ... 28,4 [1]. », ou dis "
                "que l'information est absente. Donne directement la réponse corrigée, sans phrase d'introduction "
                "et sans recopier les résultats."}]}, config)
            return again["messages"][-1].content

        return enforce_citations(Answer(out["messages"][-1].content, list(self.sources)), regenerate)


def build_agent(pipeline: RagPipeline | None = None, model: BaseChatModel | None = None) -> MaintiDocAgent:
    return MaintiDocAgent(pipeline, model)


def ask(agent: MaintiDocAgent, question: str, thread_id: str | None = None) -> str:
    return agent.ask(question, thread_id).text
