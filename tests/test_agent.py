"""Point 6 : l'agent LangChain appelle ses outils de recherche puis répond à partir des résultats.

Le modèle Qwen est remplacé par un modèle factice qui joue un scénario fixé : 1) appeler
search_documents, 2) appeler search_images, 3) répondre. On vérifie que les outils sont vraiment
exécutés, que les résultats sont numérotés à la suite et que le contexte est gardé par thread_id.
"""
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, ToolMessage

from maintidoc.agent import ask, build_agent
from maintidoc.rag import Source


class FakePipeline:
    def __init__(self, results):
        self.results, self.calls = results, []

    def retrieve_kind(self, kind, query, start=1):
        self.calls.append((kind, query))
        return [Source(0, s.type, s.page, s.text, s.score, s.image_path, s.caption) for s in self.results.get(kind, [])]


class ToolCallingFake(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):   # create_agent attache les outils au modèle
        return self


HEADS = Source(0, "text", 5, "We employ h = 8 parallel attention layers, or heads.", 0.9)
FIG1 = Source(0, "image", 3, "Figure 1: The Transformer - model architecture.", 0.7,
              "data/images/page03_img1.png", "Figure 1: The Transformer - model architecture.")


def call(name, query, i):
    return AIMessage(content="", tool_calls=[{"name": name, "args": {"query": query}, "id": f"call_{i}"}])


def agent_with(script, results):
    pipeline = FakePipeline(results)
    return build_agent(pipeline, ToolCallingFake(messages=iter(script))), pipeline


def test_les_trois_outils_existent():
    agent, _ = agent_with([], {})
    assert set(agent.graph.get_graph().nodes) >= {"model", "tools"}
    assert [t.name for t in agent._tools()] == ["search_documents", "search_tables", "search_images"]


def test_outil_sans_resultat():
    agent, _ = agent_with([], {})
    search_tables = agent._tools()[1]
    assert search_tables.invoke({"query": "x"}) == "Aucun tableau."


def test_l_agent_utilise_les_outils_puis_repond():
    agent, pipeline = agent_with([
        call("search_documents", "number of heads", 1),
        call("search_images", "Transformer architecture", 2),
        AIMessage(content="8 têtes [1] (p. 5) ; architecture en figure 1 [2] (p. 3)."),
    ], {"text": [HEADS], "image": [FIG1]})

    answer = agent.ask("How many heads? Show the architecture.", thread_id="t1")
    assert pipeline.calls == [("text", "number of heads"), ("image", "Transformer architecture")]
    assert answer.text.startswith("8 têtes [1]")
    assert [(s.ref, s.type, s.page) for s in answer.sources] == [(1, "text", 5), (2, "image", 3)]
    assert [s.ref for s in answer.cited()] == [1, 2]   # l'image citée sera affichée par l'interface

    history = agent.graph.get_state({"configurable": {"thread_id": "t1"}}).values["messages"]
    tool_msgs = [m.content for m in history if isinstance(m, ToolMessage)]
    assert tool_msgs[0].startswith("[1] (p. 5, text)") and tool_msgs[1].startswith("[2] (p. 3, image)")


def test_la_numerotation_repart_de_1_a_chaque_question():
    agent, _ = agent_with([
        call("search_documents", "q1", 1), AIMessage(content="r1 [1]"),
        call("search_documents", "q2", 2), AIMessage(content="r2 [1]"),
    ], {"text": [HEADS]})
    assert ask(agent, "Q1", thread_id="t") == "r1 [1]"
    second = agent.ask("Q2", thread_id="t")
    assert [s.ref for s in second.sources] == [1]
    # même thread_id : la conversation précédente est toujours dans la mémoire
    history = agent.graph.get_state({"configurable": {"thread_id": "t"}}).values["messages"]
    assert [m.content for m in history if m.type == "human"] == ["Q1", "Q2"]


def test_sans_thread_id_chaque_question_a_sa_propre_memoire():
    """Constaté à l'essai réel : avec un fil commun, la question précédente fuyait dans la réponse suivante."""
    import inspect
    from maintidoc.agent import MaintiDocAgent
    assert inspect.signature(MaintiDocAgent.ask).parameters["thread_id"].default is None


def test_les_groupes_de_l_utilisateur_sont_transmis_a_la_recherche():
    from maintidoc.agent import MaintiDocAgent

    class P(FakePipeline):
        def retrieve_kind(self, kind, query, start=1, groups=None):
            self.calls.append((kind, query, groups))
            return []
    agent = MaintiDocAgent.__new__(MaintiDocAgent)
    agent.pipeline, agent.sources, agent.groups = P({}), [], ["pompes"]
    agent._find("text", "cavitation")
    assert agent.pipeline.calls == [("text", "cavitation", ["pompes"])]
