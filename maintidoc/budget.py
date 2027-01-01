"""Budget d'appels au modèle par demande (cahier des charges V2, §9 : 6 appels modèle au plus).

Le budget est porté par une variable de contexte : `with model_budget():` autour d'une demande, puis
`charge("...")` avant CHAQUE appel à un modèle (réponse, relance, agent, VLM, vérification, ticket).
asyncio et asyncio.to_thread copient le contexte : le même compteur suit la demande dans tous les nœuds.
"""
from contextlib import contextmanager
from contextvars import ContextVar

from maintidoc.mcp_client import BudgetExceeded

MAX_MODEL_CALLS = 6


class ModelBudget:
    def __init__(self, limit: int = MAX_MODEL_CALLS):
        self.limit, self.used, self.calls = limit, 0, []

    def charge(self, what: str) -> None:
        if self.used >= self.limit:
            raise BudgetExceeded(f"plus de {self.limit} appels modèle pour une même demande (refusé : {what})")
        self.used += 1
        self.calls.append(what)

    def remaining(self) -> int:
        return self.limit - self.used


_current: ContextVar[ModelBudget | None] = ContextVar("maintidoc_model_budget", default=None)


@contextmanager
def model_budget(limit: int = MAX_MODEL_CALLS):
    budget = ModelBudget(limit)
    token = _current.set(budget)
    try:
        yield budget
    finally:
        _current.reset(token)


def current() -> ModelBudget | None:
    return _current.get()


def charge(what: str = "modèle") -> None:
    """Compte un appel au modèle ; sans budget actif (scripts, tests unitaires), ne fait rien."""
    budget = _current.get()
    if budget is not None:
        budget.charge(what)


def remaining() -> int | None:
    budget = _current.get()
    return None if budget is None else budget.remaining()


def langchain_handler():
    """Callback LangChain qui compte chaque appel du modèle de chat (boucle d'outils de l'agent)."""
    from langchain_core.callbacks import BaseCallbackHandler

    class _Counter(BaseCallbackHandler):
        raise_error = True   # sinon LangChain avale l'exception et l'agent continue

        def on_chat_model_start(self, serialized, messages, **kwargs):
            charge("agent")

        def on_llm_start(self, serialized, prompts, **kwargs):
            charge("agent")

    return _Counter()
