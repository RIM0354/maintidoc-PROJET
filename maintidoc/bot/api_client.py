"""Client HTTP de l'API FastAPI utilisé par le bot Discord.

Chaque appel porte le secret partagé du bot (MAINTIDOC_BOT_SECRET) et l'identifiant Discord de l'auteur ;
l'API relit le rôle et les groupes dans son annuaire : un compte Discord non associé n'a accès à rien.
"""
import httpx

STATUS_LABEL = {"answered": "Réponse", "needs_clarification": "Précision nécessaire", "abstained": "Pas de réponse sûre"}


class ApiError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


class ApiClient:
    def __init__(self, base_url: str, bot_secret: str, transport: httpx.AsyncBaseTransport | None = None):
        from maintidoc.api.security import REQUEST_TIMEOUT_S

        self.http = httpx.AsyncClient(base_url=base_url, timeout=REQUEST_TIMEOUT_S + 15, transport=transport)
        self.bot_secret = bot_secret

    async def _req(self, method: str, path: str, discord_id: int, **kw) -> dict:
        headers = {"X-Bot-Secret": self.bot_secret, "X-Discord-User": str(discord_id)}
        r = await self.http.request(method, path, headers=headers, **kw)
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail", r.text)
            except ValueError:
                detail = r.text
            raise ApiError(r.status_code, detail if isinstance(detail, str) else "requête refusée")
        return r.json()

    async def link(self, did, code):
        return await self._req("POST", "/bot/link", did, json={"discord_id": did, "code": code})
    async def unlink(self, did): return await self._req("POST", "/bot/unlink", did)
    async def ask(self, did, q, thread_id): return await self._req("POST", "/ask", did, json={"question": q, "thread_id": thread_id})
    async def analyze(self, did, image: bytes, q, thread_id):
        return await self._req("POST", "/analyze", did, files={"image": ("photo.jpg", image, "image/jpeg")},
                               data={"question": q, **({"thread_id": thread_id} if thread_id else {})})
    async def history(self, did, eq): return await self._req("GET", f"/equipment/{eq}/history", did)
    async def tickets(self, did, eq): return await self._req("GET", f"/equipment/{eq}/tickets", did)
    async def draft(self, did, eq, title, desc):
        return await self._req("POST", "/tickets/drafts", did, json={"equipment_id": eq, "title": title, "description": desc})
    async def approve(self, did, draft_id, chash):
        return await self._req("POST", f"/tickets/drafts/{draft_id}/approve", did, json={"content_hash": chash})
    async def cancel(self, did, draft_id): return await self._req("POST", f"/tickets/drafts/{draft_id}/cancel", did)
