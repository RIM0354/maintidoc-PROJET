"""Point 6 : l'agent LangChain appelle un outil de recherche puis répond à partir du résultat.

Le modèle Qwen est remplacé par un modèle factice qui joue un scénario fixé : 1) appeler
search_documents, 2) répondre. On vérifie que l'outil est vraiment exécuté et que le contexte
de conversation est conservé par thread_id.
"""
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, ToolMessage

from maintidoc.agent import ask, build_agent, build_tools
from maintidoc.rag import Source


class FakePipeline:
    def __init__(self, sources):
        self.sources, self.queries = sources, []

    def retrieve(self, query):
        self.queries.append(query)
        return self.sources


class ToolCallingFake(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):   # create_agent attache les outils au modèle
        return self


HEADS = Source(1, "text", 5, "We employ h = 8 parallel attention layers, or heads.", 0.9)


def test_outil_search_documents_formate_page_et_type():
    search_documents, _ = build_tools(FakePipeline([HEADS]))
    out = search_documents.invoke({"query": "attention heads"})
    assert out == "(p. 5, text) We employ h = 8 parallel attention layers, or heads."


def test_outil_search_documents_sans_resultat():
    search_documents, _ = build_tools(FakePipeline([]))
    assert search_documents.invoke({"query": "x"}) == "Aucun résultat."


def test_l_agent_utilise_l_outil_puis_repond():
    pipeline = FakePipeline([HEADS])
    model = ToolCallingFake(messages=iter([
        AIMessage(content="", tool_calls=[{"name": "search_documents", "args": {"query": "number of heads"},
                                            "id": "call_1"}]),
        AIMessage(content="Le modèle de base utilise 8 têtes (p. 5)."),
    ]))
    agent = build_agent(pipeline, model)
    assert ask(agent, "How many heads?", thread_id="t1") == "Le modèle de base utilise 8 têtes (p. 5)."
    assert pipeline.queries == ["number of heads"]

    # la mémoire (InMemorySaver) garde tout l'échange pour ce thread_id
    history = agent.get_state({"configurable": {"thread_id": "t1"}}).values["messages"]
    tool_msgs = [m for m in history if isinstance(m, ToolMessage)]
    assert len(tool_msgs) == 1 and "(p. 5, text)" in tool_msgs[0].content
