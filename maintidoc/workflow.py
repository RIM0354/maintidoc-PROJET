"""Étape 3 : orchestration agentique LangGraph + MCP + validation humaine des tickets.

Graphe d'états (voir docs/ETAPE3.md pour le schéma) :

    START -> verifier_acces -> analyser_image (OCR + VLM, si photo) -> repondre (RAG) -> verifier_citations
          -> consulter_historique (MCP) -> preparer_ticket
          -> validation_humaine (interrupt)  --approve--> creer_ticket (MCP) -> END
                                   |  ^       --reject--> END (annulé)
                                   +--+ edit : nouveau contenu = nouvelle validation

Règles clés :
- Rien n'est créé avant l'approbation : après `interrupt()`, LangGraph RELANCE le nœud
  validation_humaine depuis son début ; ce nœud ne fait donc aucun effet de bord. La création
  (seul effet de bord) est dans un nœud séparé, atteint seulement après « approve ».
- L'approbation est liée à l'utilisateur ET au contenu exact : l'interface renvoie l'empreinte
  (content_hash) du brouillon qu'elle a affiché ; si le brouillon a changé, l'approbation est refusée.
  Le service émet alors un jeton d'approbation signé que le SERVEUR MCP revérifie.
- Idempotence : le serveur MCP ne crée qu'un ticket par (utilisateur, contenu) approuvé.
- Budgets : au plus 3 appels MCP et 6 appels modèle par demande (maintidoc/budget.py).
- Photo : analysée par le VLM (+ OCR local) AVANT la recherche ; photo illisible -> demande de précision.
- Citations : chaque citation doit soutenir sa phrase (maintidoc/evidence.py), sinon elle est retirée.

Le RAG reste derrière une interface simple (DocumentAssistant) : on peut brancher le pipeline de la
partie 1, l'agent LangChain, ou le RAG multimodal avec reranker de l'étape 2 sans toucher au graphe.
"""
import asyncio
import inspect
import re
import threading
import uuid
from pathlib import Path
from typing import Any, Literal, Protocol, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field

from maintidoc.budget import model_budget
from maintidoc.evidence import verify
from maintidoc.maintenance.store import WRITE_ROLES
from maintidoc.mcp_client import BudgetExceeded, McpHttpClient
from maintidoc.security import content_hash, issue_approval_token

MAX_MCP_CALLS = 3
EQUIPMENT_RE = re.compile(r"\b([PM]-\d{3})\b", re.IGNORECASE)
TICKET_WORDS = ("ticket", "intervention", "signaler", "prépare", "prepare", "panne", "fuite", "voyant")
PROMPT_FILE = Path(__file__).resolve().parent.parent / "prompts" / "ticket_draft_v1.yaml"


# --------------------------------------------------------------------------------------------
# Interfaces branchables
# --------------------------------------------------------------------------------------------
class DocumentAssistant(Protocol):
    """Tout objet qui répond à une question documentaire. Renvoie un dict au format MaintiDocOutput."""

    def __call__(self, question: str, image: bytes | None = None) -> dict: ...


def accepts_user(fn: Any) -> bool:
    """True si l'assistant accepte un argument user (filtrage des documents par groupe, §4 et §9 du V2)."""
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
    return "user" in params or any(p.kind is p.VAR_KEYWORD for p in params.values())


def call_assistant(assistant: Any, question: str, image: bytes | None, user: dict) -> Any:
    if accepts_user(assistant):
        return assistant(question, image, user=user)
    return assistant(question, image)


class TicketProposal(BaseModel):
    """Sortie structurée du rédacteur de ticket (prompt prompts/ticket_draft_v1.yaml)."""
    needed: bool = Field(description="True si un nouveau ticket est utile")
    title: str = Field(default="", max_length=120)
    description: str = ""
    reason: str = Field(default="", description="Pourquoi un ticket est (ou n'est pas) proposé")


class TicketDrafter(Protocol):
    def __call__(self, context: dict) -> TicketProposal: ...


def wrap_assistant(obj: Any) -> DocumentAssistant:
    """Adapte RagPipeline (.answer), MaintiDocAgent (.ask) ou une fonction au format MaintiDocOutput."""
    def call(question: str, image: bytes | None = None, user: dict | None = None) -> dict:
        if callable(obj) and not hasattr(obj, "answer") and not hasattr(obj, "ask"):
            out = call_assistant(obj, question, image, user)
        else:
            method = obj.ask if hasattr(obj, "ask") else obj.answer
            out = method(question, user=user) if accepts_user(method) else method(question)
        return to_output(out, image_ignored=image is not None)
    return call


def to_output(out: Any, image_ignored: bool = False) -> dict:
    """Convertit une réponse (Answer de la partie 1, MaintiDocOutput de l'étape 2 ou dict) en dict."""
    if hasattr(out, "model_dump"):
        out = out.model_dump(mode="json")
    if isinstance(out, dict):
        out = {"status": "answered", "answer": "", "citations": [], "uncertainties": [],
               "clarification_question": None, "proposed_action": None, **out}
        out.setdefault("retrieved", list(out["citations"]))
        if image_ignored:
            out["uncertainties"] = [*out["uncertainties"], "Photo jointe non analysée par cet assistant."]
        return out
    # Seules les sources réellement citées ([n]) deviennent des citations. Ne JAMAIS retomber sur toutes les
    # sources récupérées : ce serait attribuer des pages que la réponse ne cite pas (constaté à l'essai réel :
    # « Réponse refusée » affichée avec 4 citations). Une réponse refusée n'a aucune citation.
    if getattr(out, "refused", False):
        sources = []
    elif hasattr(out, "cited"):
        sources = out.cited()
    else:
        sources = getattr(out, "sources", [])
    ref = lambda s: {"document_id": getattr(s, "document_id", None) or "document", "page": s.page,
                     "element_id": getattr(s, "element_id", None) or f"{s.type}-{s.ref}"}
    citations = [ref(s) for s in sources]
    uncertainties = ["Photo jointe non analysée par cet assistant (aucun modèle de vision branché)."] if image_ignored else []
    return {"status": "answered" if citations else "abstained", "answer": out.text, "citations": citations,
            "uncertainties": uncertainties, "clarification_question": None, "proposed_action": None,
            "retrieved": [ref(s) for s in getattr(out, "sources", [])],   # tout ce qui a été récupéré
            # passages cités, pour vérifier qu'ils soutiennent la réponse (retiré avant l'envoi au client)
            "evidence": [{**ref(s), "ref": s.ref, "text": s.text} for s in sources]}


def default_assistant() -> DocumentAssistant:
    from maintidoc.agent import build_agent  # import tardif : charge PGVector, BGE, Ollama

    return wrap_assistant(build_agent())


class RuleTicketDrafter:
    """Rédacteur sans LLM (démo hors ligne, tests) : propose un ticket si la demande signale un problème."""

    def __call__(self, ctx: dict) -> TicketProposal:
        q = ctx["question"]
        if not any(w in q.lower() for w in TICKET_WORDS):
            return TicketProposal(needed=False, reason="La demande ne signale pas de problème.")
        if ctx["open_tickets"]:
            t = ctx["open_tickets"][0]
            return TicketProposal(needed=False, reason=f"Un ticket est déjà ouvert : {t['id']} « {t['title']} ».")
        return TicketProposal(
            needed=True, title=f"{ctx['equipment_id']} : {re.split(r'[.?!]', q)[0].strip()[:100]}",
            description=(f"Constat du technicien : {q}\n"
                         f"Éléments documentaires : {ctx['answer'][:600]}\n"
                         f"Dernière intervention : {ctx['history'][0]['summary'] if ctx['history'] else 'aucune'}\n"
                         "À vérifier sur place par un technicien habilité."),
            reason="Problème signalé, aucun ticket ouvert.")


class LlmTicketDrafter:
    """Rédacteur LLM (Qwen via Ollama) avec sortie structurée Pydantic et prompt versionné."""

    def __init__(self, model=None):
        import yaml

        if model is None:
            import os

            from langchain_ollama import ChatOllama

            model = ChatOllama(model=os.getenv("LLM_MODEL", "qwen2.5:3b"), temperature=0)
        self.prompt = yaml.safe_load(PROMPT_FILE.read_text(encoding="utf-8"))
        self.model = model.with_structured_output(TicketProposal)

    def __call__(self, ctx: dict) -> TicketProposal:
        fmt = lambda items, key: "\n".join(f"- {i.get('id')} {i.get('date', '')} {i[key]}" for i in items) or "aucun"
        user = self.prompt["user"].format(
            equipment_id=ctx["equipment_id"], equipment_name=ctx.get("equipment_name", ""), question=ctx["question"],
            answer=ctx["answer"], history=fmt(ctx["history"], "summary"), open_tickets=fmt(ctx["open_tickets"], "title"))
        return self.model.invoke([("system", self.prompt["system"]), ("user", user)])


# --------------------------------------------------------------------------------------------
# État du graphe
# --------------------------------------------------------------------------------------------
class State(TypedDict, total=False):
    user: dict                      # {user_id, role, groups}
    mode: Literal["question", "ticket"]
    question: str
    equipment_id: str | None
    equipment_name: str
    output: dict                    # réponse au format MaintiDocOutput
    history: list
    open_tickets: list
    mcp_calls: int
    draft: dict | None              # brouillon soumis à validation (avec content_hash)
    decision: dict | None           # décision humaine reçue à la reprise
    ticket: dict | None
    workflow_status: str            # answered, awaiting_approval, ticket_created, cancelled, refused
    search_question: str | None     # question enrichie par l'analyse de la photo
    visual: dict | None             # analyse de la photo (VisualAnalysis)
    error: str | None


def abstain(reason: str | None) -> dict:
    out = {"status": "abstained", "answer": "", "citations": [], "uncertainties": [], "clarification_question": None,
           "proposed_action": None}
    if reason:
        out["answer"] = "Pas de réponse sûre : le budget de la demande est atteint."
        out["uncertainties"] = [reason]
    return out


def make_draft(user_id: str, equipment_id: str, title: str, description: str) -> dict:
    return {"equipment_id": equipment_id, "title": title, "description": description, "created_by": user_id,
            "content_hash": content_hash(equipment_id, title, description), "fictif": True}


def build_graph(assistant: DocumentAssistant, mcp, drafter: TicketDrafter, checkpointer=None, vision=None,
                checker=None):
    """vision : analyseur de photo (maintidoc.vision) ou None ; checker : vérificateur de citations par le
    modèle (maintidoc.evidence.LlmEvidenceChecker) ou None (règle des chiffres seule)."""
    async def mcp_call(state: State, tool: str, **args) -> tuple[dict, int]:
        calls = state.get("mcp_calls", 0) + 1
        if calls > MAX_MCP_CALLS:
            raise BudgetExceeded(f"plus de {MAX_MCP_CALLS} appels MCP pour une même demande")
        return await mcp.call(state["user"]["user_id"], tool, **args), calls

    async def verifier_acces(state: State) -> dict:
        user = state.get("user") or {}
        if not user.get("user_id") or user.get("role") not in WRITE_ROLES | {"lecteur"}:
            return {"workflow_status": "refused", "error": "utilisateur non identifié ou rôle inconnu"}
        eq = state.get("equipment_id")
        if not eq and state.get("question"):
            m = EQUIPMENT_RE.search(state["question"])
            eq = m.group(1).upper() if m else None
        return {"equipment_id": eq, "mcp_calls": 0, "workflow_status": "running", "error": None}

    async def analyser_image(state: State, config: RunnableConfig) -> dict:
        # La photo passe par la configuration (pas dans l'état sauvegardé par le checkpointer).
        image = config.get("configurable", {}).get("image")
        if image is None or vision is None:
            return {"search_question": None, "visual": None}
        try:
            va = await asyncio.to_thread(vision, image, state["question"])
        except BudgetExceeded as exc:
            return {"output": abstain(str(exc)), "workflow_status": "answered"}
        if not va.readable:
            out = abstain(None)
            out.update(status="needs_clarification", clarification_question=va.clarification_question,
                       uncertainties=list(va.notes))
            return {"output": out, "visual": va.model_dump(), "workflow_status": "answered"}
        from maintidoc.vision import enrich_question
        return {"search_question": enrich_question(state["question"], va), "visual": va.model_dump()}

    async def repondre(state: State, config: RunnableConfig) -> dict:
        image = config.get("configurable", {}).get("image")
        visual = state.get("visual")
        question = state.get("search_question") or state["question"]
        # Photo déjà analysée par le VLM : l'assistant reçoit la question enrichie, pas les octets.
        # Appel synchrone (Ollama, PGVector) déplacé dans un thread pour ne pas bloquer la boucle async.
        # L'utilisateur est transmis si l'assistant l'accepte : la recherche peut alors filtrer par groupe
        try:
            out = await asyncio.to_thread(call_assistant, assistant, question, None if visual else image, state["user"])
        except BudgetExceeded as exc:
            return {"output": abstain(str(exc))}
        # un assistant qui rend un objet Answer (RAG de la partie 1) ne lit pas la photo : on le dit
        out = to_output(out, image_ignored=image is not None and not visual and not isinstance(out, dict))
        if visual:
            out["visual_observations"] = list(visual.get("observations", []))
            out["uncertainties"] = [*(f"Observation visuelle (non sourcée) : {o}" for o in visual.get("observations", [])[:4]),
                                    *visual.get("notes", []), *out.get("uncertainties", [])]
        return {"output": out}

    async def verifier_citations(state: State) -> dict:
        out = dict(state.get("output") or {})
        evidence = out.pop("evidence", None) or []
        if evidence:
            out = await asyncio.to_thread(verify, out, evidence, checker)
        return {"output": out}

    async def consulter_historique(state: State) -> dict:
        eq = state["equipment_id"]
        try:
            hist, n = await mcp_call(state, "get_equipment_history", equipment_id=eq)
            tickets, n = await mcp_call({**state, "mcp_calls": n}, "get_open_tickets", equipment_id=eq)
        except (PermissionError, KeyError) as exc:
            return {"workflow_status": "refused", "error": str(exc)}
        return {"history": hist["interventions"], "open_tickets": tickets["tickets"], "mcp_calls": n,
                "equipment_name": hist["equipment"]["name"]}

    async def preparer_ticket(state: State) -> dict:
        if state.get("draft"):       # mode "ticket" : brouillon fourni par l'utilisateur
            return {"workflow_status": "awaiting_approval"}
        out = dict(state.get("output") or {})
        if not state.get("equipment_id"):
            if any(w in state["question"].lower() for w in ("ticket", "intervention")):
                out.update(status="needs_clarification",
                           clarification_question="Sur quel équipement porte la demande (par exemple P-101 ou M-201) ?")
            return {"output": out, "workflow_status": "answered"}
        ctx = {"question": state["question"], "answer": out.get("answer", ""), "equipment_id": state["equipment_id"],
               "equipment_name": state.get("equipment_name", ""), "history": state.get("history", []),
               "open_tickets": state.get("open_tickets", [])}
        proposal = await asyncio.to_thread(drafter, ctx)
        if not proposal.needed:
            out["proposed_action"] = proposal.reason or None
            return {"output": out, "workflow_status": "answered"}
        draft = make_draft(state["user"]["user_id"], state["equipment_id"], proposal.title, proposal.description)
        out["proposed_action"] = "Ticket préparé, en attente de votre approbation : " + proposal.title
        return {"output": out, "draft": draft, "workflow_status": "awaiting_approval"}

    async def validation_humaine(state: State) -> Command:
        # ATTENTION : à la reprise, ce nœud est ré-exécuté depuis le début. Aucun effet de bord ici.
        draft = state["draft"]
        decision = interrupt({"type": "ticket_approval", "draft": draft,
                              "question": "Approuver, modifier ou refuser ce ticket ?"})
        action = decision.get("action")
        if action == "approve":
            if decision.get("content_hash") != draft["content_hash"] or not decision.get("approval_token"):
                return Command(goto=END, update={"workflow_status": "refused", "decision": decision,
                                                  "error": "approbation ne correspondant pas au brouillon affiché"})
            return Command(goto="creer_ticket", update={"decision": decision})
        if action == "edit":   # toute modification = nouveau brouillon = nouvelle validation
            new = make_draft(draft["created_by"], draft["equipment_id"],
                             decision.get("title", draft["title"]), decision.get("description", draft["description"]))
            return Command(goto="validation_humaine", update={"draft": new, "decision": decision})
        return Command(goto=END, update={"workflow_status": "cancelled", "decision": decision})

    async def creer_ticket(state: State) -> dict:
        d, decision = state["draft"], state["decision"]
        try:
            user = {**state["user"], "user_id": decision["approved_by"]}
            ticket, n = await mcp_call({**state, "user": user}, "create_ticket", equipment_id=d["equipment_id"],
                                       title=d["title"], description=d["description"],
                                       approval_token=decision["approval_token"])
        except (PermissionError, KeyError, ValueError) as exc:
            return {"workflow_status": "refused", "error": str(exc)}
        out = dict(state.get("output") or {})
        out["proposed_action"] = f"Ticket {ticket['id']} créé après approbation de {decision['approved_by']}."
        return {"ticket": ticket, "mcp_calls": n, "workflow_status": "ticket_created", "output": out}

    def after_access(state: State) -> str:
        if state.get("workflow_status") == "refused":
            return END
        if state.get("mode") == "ticket":
            return "consulter_historique"
        return "analyser_image"

    def after_image(state: State) -> str:
        return END if state.get("workflow_status") == "answered" else "repondre"

    def after_answer(state: State) -> str:
        return "consulter_historique" if state.get("equipment_id") else "preparer_ticket"

    def after_history(state: State) -> str:
        return END if state.get("workflow_status") == "refused" else "preparer_ticket"

    def after_draft(state: State) -> str:
        return "validation_humaine" if state.get("workflow_status") == "awaiting_approval" else END

    g = StateGraph(State)
    for name, fn in [("verifier_acces", verifier_acces), ("analyser_image", analyser_image), ("repondre", repondre),
                     ("verifier_citations", verifier_citations),
                     ("consulter_historique", consulter_historique), ("preparer_ticket", preparer_ticket),
                     ("creer_ticket", creer_ticket)]:
        g.add_node(name, fn)
    g.add_node("validation_humaine", validation_humaine, destinations=("creer_ticket", "validation_humaine", END))
    g.add_edge(START, "verifier_acces")
    g.add_conditional_edges("verifier_acces", after_access, ["analyser_image", "consulter_historique", END])
    g.add_conditional_edges("analyser_image", after_image, ["repondre", END])
    g.add_edge("repondre", "verifier_citations")
    g.add_conditional_edges("verifier_citations", after_answer, ["consulter_historique", "preparer_ticket"])
    g.add_conditional_edges("consulter_historique", after_history, ["preparer_ticket", END])
    g.add_conditional_edges("preparer_ticket", after_draft, ["validation_humaine", END])
    g.add_edge("creer_ticket", END)
    return g.compile(checkpointer=checkpointer or InMemorySaver())


# --------------------------------------------------------------------------------------------
# Service appelé par les interfaces (Streamlit, FastAPI, bot Discord de l'étape 4)
# --------------------------------------------------------------------------------------------
def _run(coro):
    """Exécute une coroutine depuis du code synchrone, même si une boucle asyncio tourne déjà."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    box = {}

    def target():
        try:
            box["r"] = asyncio.run(coro)
        except BaseException as exc:  # renvoyée dans le thread appelant
            box["e"] = exc
    t = threading.Thread(target=target)
    t.start()
    t.join()
    if "e" in box:
        raise box["e"]
    return box["r"]


def as_user(user: Any) -> dict:
    """Accepte un dict ou un objet (ex. dataclass User de l'API) avec user_id, role, groups."""
    if isinstance(user, dict):
        return {"user_id": user.get("user_id"), "role": user.get("role"), "groups": list(user.get("groups") or [])}
    return {"user_id": getattr(user, "user_id", None), "role": getattr(user, "role", None),
            "groups": list(getattr(user, "groups", None) or [])}


class MaintiDocService:
    """Interface stable de l'étape 3. « user » = {user_id, role, groups}.

    Exceptions : PermissionError (accès refusé), KeyError (brouillon ou équipement inconnu),
    ValueError (contenu modifié, jeton invalide).
    """

    def __init__(self, assistant: DocumentAssistant | None = None, mcp=None, drafter: TicketDrafter | None = None,
                 checkpointer=None, vision=None, checker=None):
        self._assistant = assistant
        self.mcp = mcp or McpHttpClient()
        self.drafter = drafter or RuleTicketDrafter()
        self.graph = build_graph(self._lazy_assistant, self.mcp, self.drafter, checkpointer, vision, checker)

    def _lazy_assistant(self, question: str, image: bytes | None = None, user: dict | None = None) -> dict:
        if self._assistant is None:
            self._assistant = default_assistant()
        return call_assistant(self._assistant, question, image, user)

    # --- résultats ------------------------------------------------------------------------------
    async def _result(self, thread_id: str) -> dict:
        snap = await self.graph.aget_state({"configurable": {"thread_id": thread_id}})
        v = snap.values
        out = dict(v.get("output") or {"status": "abstained", "answer": "", "citations": [], "uncertainties": [],
                                       "clarification_question": None, "proposed_action": None})
        if v.get("workflow_status") == "refused":
            out.setdefault("uncertainties", []).append(f"Action refusée : {v.get('error')}")
        waiting = any(i.value.get("type") == "ticket_approval" for t in snap.tasks for i in t.interrupts)
        out["ticket_draft"] = {**v["draft"], "draft_id": thread_id} if waiting and v.get("draft") else None
        out["ticket"] = v.get("ticket")
        out["workflow_status"] = "awaiting_approval" if waiting else v.get("workflow_status")
        out["thread_id"] = thread_id
        out.pop("evidence", None)
        from maintidoc.schema import validated
        from maintidoc.versions import run_versions
        out = validated(out)               # schéma Pydantic exact du cahier des charges (V2 §7)
        out["versions"] = run_versions()   # modèle, prompts, index, reranker de cette exécution (V2 §7)
        return out

    async def _pending_draft(self, draft_id: str) -> dict:
        snap = await self.graph.aget_state({"configurable": {"thread_id": draft_id}})
        waiting = any(i.value.get("type") == "ticket_approval" for t in snap.tasks for i in t.interrupts)
        if not waiting or not snap.values.get("draft"):
            raise KeyError(f"brouillon inconnu ou déjà traité : {draft_id}")
        return snap.values

    # --- méthodes async (FastAPI) ------------------------------------------------------------------
    async def aask(self, user: dict, question: str, image: bytes | None = None, thread_id: str | None = None) -> dict:
        user = as_user(user)
        thread_id = thread_id or uuid.uuid4().hex
        config = {"configurable": {"thread_id": thread_id}}
        state = {"user": user, "mode": "question", "question": question, "equipment_id": None, "draft": None,
                 "decision": None, "ticket": None, "history": [], "open_tickets": []}
        with model_budget() as budget:   # 6 appels modèle au plus pour cette demande (V2 §9)
            await self.graph.ainvoke(state, {**config, "configurable": {**config["configurable"], "image": image}})
        result = await self._result(thread_id)
        result["model_calls"] = budget.used
        return result

    async def ahistory(self, user: dict, equipment_id: str) -> list[dict]:
        user = as_user(user)
        return (await self.mcp.call(user["user_id"], "get_equipment_history", equipment_id=equipment_id))["interventions"]

    async def aopen_tickets(self, user: dict, equipment_id: str) -> list[dict]:
        user = as_user(user)
        return (await self.mcp.call(user["user_id"], "get_open_tickets", equipment_id=equipment_id))["tickets"]

    async def adraft_ticket(self, user: dict, equipment_id: str, title: str, description: str) -> dict:
        user = as_user(user)
        if user.get("role") not in WRITE_ROLES:
            raise PermissionError(f"le rôle « {user.get('role')} » ne peut pas préparer de ticket")
        draft_id = uuid.uuid4().hex
        state = {"user": user, "mode": "ticket", "question": title, "equipment_id": equipment_id,
                 "draft": make_draft(user["user_id"], equipment_id, title, description), "decision": None,
                 "ticket": None, "output": None}
        await self.graph.ainvoke(state, {"configurable": {"thread_id": draft_id}})
        result = await self._result(draft_id)
        if result["ticket_draft"] is None:   # refusé par le serveur MCP (groupe) ou équipement inconnu
            snap = await self.graph.aget_state({"configurable": {"thread_id": draft_id}})
            err = snap.values.get("error") or "brouillon refusé"
            raise (KeyError if "inconnu" in err else PermissionError)(err)
        return result["ticket_draft"]

    async def aapprove(self, user: dict, draft_id: str, content_hash_: str) -> dict:
        user = as_user(user)
        values = await self._pending_draft(draft_id)
        draft = values["draft"]
        if content_hash_ != draft["content_hash"]:
            raise ValueError("le brouillon a changé depuis son affichage : relire et approuver à nouveau")
        if user.get("role") not in WRITE_ROLES:
            raise PermissionError(f"le rôle « {user.get('role')} » ne peut pas approuver de ticket")
        if user["user_id"] != draft["created_by"] and user.get("role") != "responsable":
            raise PermissionError("seul l'auteur du brouillon ou un responsable peut l'approuver")
        token = issue_approval_token(user["user_id"], draft["equipment_id"], draft["title"], draft["description"])
        decision = {"action": "approve", "approved_by": user["user_id"], "content_hash": content_hash_,
                    "approval_token": token}
        await self.graph.ainvoke(Command(resume=decision), {"configurable": {"thread_id": draft_id}})
        result = await self._result(draft_id)
        if result["workflow_status"] != "ticket_created":
            snap = await self.graph.aget_state({"configurable": {"thread_id": draft_id}})
            raise PermissionError(snap.values.get("error") or "création refusée")
        return result["ticket"]

    async def aedit(self, user: dict, draft_id: str, title: str, description: str) -> dict:
        """Modifie un brouillon : l'ancienne approbation ne vaut plus, il faut approuver le nouveau."""
        user = as_user(user)
        values = await self._pending_draft(draft_id)
        if user["user_id"] != values["draft"]["created_by"] and user.get("role") != "responsable":
            raise PermissionError("seul l'auteur du brouillon ou un responsable peut le modifier")
        await self.graph.ainvoke(Command(resume={"action": "edit", "title": title, "description": description}),
                                 {"configurable": {"thread_id": draft_id}})
        return (await self._result(draft_id))["ticket_draft"]

    async def acancel(self, user: dict, draft_id: str) -> None:
        user = as_user(user)
        values = await self._pending_draft(draft_id)
        if user["user_id"] != values["draft"]["created_by"] and user.get("role") != "responsable":
            raise PermissionError("seul l'auteur du brouillon ou un responsable peut l'annuler")
        await self.graph.ainvoke(Command(resume={"action": "reject", "by": user["user_id"]}),
                                 {"configurable": {"thread_id": draft_id}})

    # --- versions synchrones (Streamlit, scripts) ----------------------------------------------
    def ask(self, user, question, image=None, thread_id=None):
        return _run(self.aask(user, question, image, thread_id))

    def history(self, user, equipment_id):
        return _run(self.ahistory(user, equipment_id))

    def open_tickets(self, user, equipment_id):
        return _run(self.aopen_tickets(user, equipment_id))

    def draft_ticket(self, user, equipment_id, title, description):
        return _run(self.adraft_ticket(user, equipment_id, title, description))

    def approve(self, user, draft_id, content_hash):
        return _run(self.aapprove(user, draft_id, content_hash))

    def edit(self, user, draft_id, title, description):
        return _run(self.aedit(user, draft_id, title, description))

    def cancel(self, user, draft_id):
        return _run(self.acancel(user, draft_id))


def build_workflow(assistant=None, mcp=None, drafter=None, checkpointer=None, llm_drafter: bool = False,
                   vision=None, checker=None):
    """Point d'entrée. Par défaut : RAG de la partie 1 (agent LangChain), serveur MCP en HTTP,
    rédacteur de ticket à règles. llm_drafter=True : rédaction par Qwen (prompt ticket_draft_v1)."""
    if assistant is not None and (hasattr(assistant, "answer") or hasattr(assistant, "ask")):
        assistant = wrap_assistant(assistant)
    if drafter is None and llm_drafter:
        drafter = LlmTicketDrafter()
    return MaintiDocService(assistant, mcp, drafter, checkpointer, vision, checker)
