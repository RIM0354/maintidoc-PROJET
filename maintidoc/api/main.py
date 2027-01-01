"""Backend FastAPI de MaintiDoc (étape 4, livrable L4.2).

Toute requête est authentifiée (JWT pour le web, secret partagé + compte Discord ou Telegram associé pour les bots),
puis autorisée côté serveur selon le rôle. Le workflow de l'étape 3 reçoit l'identité vérifiée.

Lancement : uvicorn maintidoc.api.main:app --port 8000
"""
from __future__ import annotations

import asyncio
import hmac
import inspect
import logging
import time
import uuid

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, Field

from maintidoc.api import security
from maintidoc.api.metrics import Metrics
from maintidoc.api.identity import PERMISSIONS, Directory, make_jwt, read_jwt, require_secret
from maintidoc.api.workflow import User, Workflow, load_workflow

log = logging.getLogger("maintidoc.api")


class AskIn(BaseModel):
    question: str = Field(max_length=security.MAX_QUESTION_CHARS)
    thread_id: str | None = Field(default=None, max_length=64)


class DraftIn(BaseModel):
    equipment_id: str = Field(max_length=32)
    title: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=1, max_length=2000)


class ApproveIn(BaseModel):
    content_hash: str = Field(min_length=64, max_length=64)


class LinkIn(BaseModel):
    telegram_id: int | None = None          # compte Telegram
    discord_id: int | None = None           # ou compte Discord
    code: str = Field(min_length=8, max_length=8)


def create_app(workflow: Workflow | None = None, directory: Directory | None = None,
               jwt_secret: str | None = None, bot_secret: str | None = None,
               rate_per_minute: int = security.REQUESTS_PER_MINUTE,
               timeout_s: float = security.REQUEST_TIMEOUT_S) -> FastAPI:
    jwt_secret = jwt_secret or require_secret("MAINTIDOC_JWT_SECRET")
    bot_secret = bot_secret or require_secret("MAINTIDOC_BOT_SECRET")
    directory = directory or Directory()
    workflow = workflow or load_workflow()
    limiter = security.RateLimiter(rate_per_minute)
    login_limiter = security.RateLimiter(5)

    app = FastAPI(title="MaintiDoc API", version="4.0.0",
                  description="Assistant documentaire de maintenance. Ne pilote aucun équipement.")
    app.state.workflow, app.state.directory = workflow, directory
    metrics = app.state.metrics = Metrics()

    @app.middleware("http")
    async def audit(request: Request, call_next):
        """Journalisation minimale : qui, quelle route, quel code, combien de temps. Jamais le contenu."""
        rid, start = uuid.uuid4().hex[:8], time.perf_counter()
        response = await call_next(request)
        route = getattr(request.scope.get("route"), "path", "autre")   # modèle de route : pas d'identifiant
        metrics.observe_request(route, request.method, response.status_code, time.perf_counter() - start)
        log.info("rid=%s user=%s %s %s -> %s %.0fms", rid, getattr(request.state, "user_id", "-"),
                 request.method, request.url.path, response.status_code, (time.perf_counter() - start) * 1000)
        response.headers["X-Request-Id"] = rid
        return response

    # ---------- authentification ----------
    async def current_user(request: Request, authorization: str | None = Header(default=None),
                           x_bot_secret: str | None = Header(default=None),
                           x_telegram_user: int | None = Header(default=None),
                           x_discord_user: int | None = Header(default=None)) -> User:
        user = None
        if authorization and authorization.lower().startswith("bearer "):
            uid = read_jwt(authorization[7:], jwt_secret)
            user = directory.get(uid) if uid else None
        elif x_bot_secret is not None and (x_telegram_user is not None or x_discord_user is not None):
            if hmac.compare_digest(x_bot_secret.encode(), bot_secret.encode()):
                user = (directory.by_telegram(x_discord_user, "discord") if x_discord_user is not None
                        else directory.by_telegram(x_telegram_user))
        if user is None:
            raise HTTPException(401, "identité non reconnue")
        request.state.user_id = user.user_id
        if not limiter.allow(user.user_id):
            raise HTTPException(429, "trop de requêtes, réessayez dans une minute")
        return user

    def require(action: str):
        async def dep(user: User = Depends(current_user)) -> User:
            if action not in PERMISSIONS.get(user.role, set()):
                raise HTTPException(403, f"le rôle « {user.role} » ne permet pas : {action}")
            return user
        return dep

    def bot_only(x_bot_secret: str | None = Header(default=None)) -> None:
        if x_bot_secret is None or not hmac.compare_digest(x_bot_secret.encode(), bot_secret.encode()):
            raise HTTPException(401, "réservé au bot")

    async def call(name: str, *args):
        """Appelle la version async du workflow si elle existe (étape 3), sinon un thread ; budget de temps."""
        afn = getattr(workflow, "a" + name, None)
        coro = afn(*args) if afn and inspect.iscoroutinefunction(afn) else run_in_threadpool(getattr(workflow, name), *args)
        try:
            return await asyncio.wait_for(coro, timeout_s)
        except asyncio.TimeoutError:
            raise HTTPException(504, f"budget de {timeout_s:.0f} s dépassé")
        except PermissionError as e:
            raise HTTPException(403, str(e) or "accès refusé")
        except KeyError as e:
            raise HTTPException(404, str(e).strip("'\"") or "introuvable")
        except ValueError as e:
            raise HTTPException(409, str(e))
        except RuntimeError as e:
            if type(e).__name__ == "BudgetExceeded":      # budget d'appels MCP de l'étape 3
                raise HTTPException(429, str(e))
            raise

    def finish(result: dict) -> dict:
        retrieved = result.get("retrieved")
        ids = {(r["document_id"], r["page"], r["element_id"]) for r in retrieved} if retrieved is not None else None
        out = security.guard_output(result, ids)
        out.pop("retrieved", None)
        metrics.observe_answer(out)
        if out.get("ticket_draft") and out.get("status") != "answered":
            # constaté à l'essai réel : brouillon prêt mais réponse « pas d'information » -> on dit pourquoi
            out.setdefault("uncertainties", []).append(
                "Aucune source documentaire trouvée : le brouillon repose seulement sur votre description et "
                "l'historique de l'équipement. Relisez-le avant d'approuver.")
        return out

    # ---------- routes ----------
    @app.get("/health")
    async def health():
        return {"status": "ok"}

    @app.get("/metrics", include_in_schema=False)
    async def prometheus_metrics():
        # compteurs et durées seulement, aucun contenu ; l'API n'écoute que sur 127.0.0.1 / réseau Docker
        return Response(metrics.render(), media_type=metrics.content_type)

    @app.post("/auth/token")
    async def login(form: OAuth2PasswordRequestForm = Depends()):
        if not login_limiter.allow(form.username):        # contre les essais de mots de passe en rafale
            raise HTTPException(429, "trop de tentatives")
        user = directory.authenticate(form.username, form.password)
        if user is None:
            raise HTTPException(401, "identifiants invalides")
        return {"access_token": make_jwt(user, jwt_secret), "token_type": "bearer"}

    @app.get("/me")
    async def me(user: User = Depends(current_user)):
        return {"user_id": user.user_id, "role": user.role, "groups": list(user.groups),
                "permissions": sorted(PERMISSIONS.get(user.role, set()))}

    @app.post("/auth/link-code")
    async def link_code(user: User = Depends(current_user)):
        return {"code": directory.new_link_code(user), "expires_in": 600}

    @app.post("/bot/link", dependencies=[Depends(bot_only)])
    async def bot_link(body: LinkIn):
        if (body.telegram_id is None) == (body.discord_id is None):
            raise HTTPException(422, "donner telegram_id OU discord_id")
        user = (directory.link_telegram(body.discord_id, body.code, "discord") if body.discord_id is not None
                else directory.link_telegram(body.telegram_id, body.code))
        if user is None:
            raise HTTPException(400, "code invalide ou expiré")
        return {"user_id": user.user_id, "role": user.role}

    @app.post("/bot/unlink", dependencies=[Depends(bot_only)])
    async def bot_unlink(x_telegram_user: int | None = Header(default=None),
                         x_discord_user: int | None = Header(default=None)):
        if x_discord_user is not None:
            directory.unlink_telegram(x_discord_user, "discord")
        elif x_telegram_user is not None:
            directory.unlink_telegram(x_telegram_user)
        return {"unlinked": True}

    @app.post("/ask")
    async def ask(body: AskIn, user: User = Depends(require("ask"))):
        try:
            question = security.check_question(body.question)
        except ValueError as e:
            raise HTTPException(422, str(e))
        result = await call("ask", user, question, None, body.thread_id)
        return finish(result)

    @app.post("/analyze")
    async def analyze(image: UploadFile = File(...), question: str = Form(""), thread_id: str | None = Form(None),
                      user: User = Depends(require("analyze"))):
        data = await image.read(security.MAX_IMAGE_BYTES + 1)
        try:
            question = security.check_question(question)
            security.check_image(data)
        except ValueError as e:
            raise HTTPException(422, str(e))
        result = await call("ask", user, question, data, thread_id)
        return finish(result)

    @app.get("/equipment/{equipment_id}/history")
    async def history(equipment_id: str, user: User = Depends(require("history"))):
        return {"equipment_id": equipment_id, "history": await call("history", user, equipment_id)}

    @app.get("/equipment/{equipment_id}/tickets")
    async def tickets(equipment_id: str, user: User = Depends(require("tickets"))):
        return {"equipment_id": equipment_id, "tickets": await call("open_tickets", user, equipment_id)}

    @app.post("/tickets/drafts")
    async def draft(body: DraftIn, user: User = Depends(require("create_ticket"))):
        return await call("draft_ticket", user, body.equipment_id, body.title, body.description)

    @app.post("/tickets/drafts/{draft_id}/approve")
    async def approve(draft_id: str, body: ApproveIn, user: User = Depends(require("approve"))):
        ticket = await call("approve", user, draft_id, body.content_hash)
        metrics.tickets.inc()
        return ticket

    @app.post("/tickets/drafts/{draft_id}/cancel")
    async def cancel(draft_id: str, user: User = Depends(require("cancel"))):
        await call("cancel", user, draft_id)
        return {"draft_id": draft_id, "status": "cancelled"}

    @app.exception_handler(Exception)
    async def unexpected(request: Request, exc: Exception):
        log.error("rid=- erreur interne %s sur %s", type(exc).__name__, request.url.path)  # pas de détails sensibles
        return JSONResponse({"detail": "erreur interne"}, status_code=500)

    return app


def __getattr__(name):
    # `uvicorn maintidoc.api.main:app` : l'application n'est construite qu'au lancement (secrets lus à ce moment).
    if name == "app":
        security.load_env_file()
        security.setup_logging()
        return create_app()
    raise AttributeError(name)
