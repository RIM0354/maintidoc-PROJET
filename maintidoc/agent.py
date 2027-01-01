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

from maintidoc.budget import langchain_handler
from maintidoc.prompts import load_prompt
from maintidoc.rag import LLM_MODEL, Answer, RagPipeline, Source, enforce_citations, user_groups

SYSTEM_PROMPT = load_prompt("answer_v2")["agent_system"].rstrip("\n")   # prompts/answer_v2.yaml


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
        if os.getenv("MAINTIDOC_TRADUIRE", "0") == "1" and getattr(self.pipeline, "translate", None) is None \
                and hasattr(self.pipeline, "llm"):
            from maintidoc.rag import make_translator
            self.pipeline.translate = make_translator(self.pipeline.llm)
        # chaque appel du modèle (boucle d'outils comprise) est compté dans le budget de la demande
        config = {"configurable": {"thread_id": thread_id}, "callbacks": [langchain_handler()]}
        out = self.graph.invoke({"messages": [{"role": "user", "content": question}]}, config)
        if not self.sources:
            # Constaté à l'essai réel : le petit modèle répond parfois sans appeler d'outil, donc sans rien à
            # citer. On fait la recherche à sa place (question traduite si MAINTIDOC_TRADUIRE=1) et on la lui donne.
            found = self._collect(self._find("text", question))
            if found:
                msg = (f"Résultats de search_documents :\n{found}\n\nRéponds à la question « {question} » "
                       "uniquement avec ces résultats, en terminant chaque phrase par le numéro [n] qui la prouve.")
                out = self.graph.invoke({"messages": [{"role": "user", "content": msg}]}, config)

        def regenerate(_previous: str) -> str:
            # même fil : l'agent garde ses résultats numérotés et doit seulement les citer
            again = self.graph.invoke({"messages": [{"role": "user", "content": load_prompt("answer_v2")["agent_retry"]}]}, config)
            return again["messages"][-1].content

        return enforce_citations(Answer(out["messages"][-1].content, list(self.sources)), regenerate)


def build_agent(pipeline: RagPipeline | None = None, model: BaseChatModel | None = None) -> MaintiDocAgent:
    return MaintiDocAgent(pipeline, model)


def ask(agent: MaintiDocAgent, question: str, thread_id: str | None = None) -> str:
    return agent.ask(question, thread_id).text
