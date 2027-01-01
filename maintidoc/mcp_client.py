"""Client MCP de MaintiDoc : appelle les outils du serveur de maintenance au nom d'un utilisateur.

- McpHttpClient : client réel, `MultiServerMCPClient` de langchain-mcp-adapters (comme dans le cours),
  transport Streamable HTTP, avec le jeton d'identité de l'utilisateur dans l'en-tête Authorization.
- McpMemoryClient : même protocole MCP, mais serveur et client reliés en mémoire (tests, démo sans réseau).

Les deux renvoient le résultat structuré de l'outil (dict) et transforment les erreurs du serveur en
exceptions Python : acces_refuse -> PermissionError, introuvable -> KeyError, invalide -> ValueError.
"""
import json
import os
from contextlib import asynccontextmanager

from maintidoc.security import issue_identity_token

MCP_URL = os.getenv("MCP_URL", "http://127.0.0.1:23000/mcp")
ERRORS = {"acces_refuse": PermissionError, "introuvable": KeyError, "invalide": ValueError}


class BudgetExceeded(RuntimeError):
    """Plus de 3 appels MCP pour une même demande (budget du cahier des charges)."""


def _result(res) -> dict:
    if res.isError:
        raise RuntimeError("erreur du serveur MCP : " + " ".join(getattr(c, "text", "") for c in res.content))
    data = res.structuredContent
    if data is None:  # anciens serveurs : JSON dans le premier bloc texte
        data = json.loads(res.content[0].text)
    data = data.get("result", data) if isinstance(data, dict) and set(data) == {"result"} else data
    if isinstance(data, dict) and "error" in data:
        raise ERRORS.get(data["error"], RuntimeError)(data.get("message", data["error"]))
    return data


class _BaseClient:
    tool_names = ("get_equipment_history", "get_open_tickets", "create_ticket")

    async def call(self, user_id: str, tool: str, **args) -> dict:
        if tool not in self.tool_names:
            raise ValueError(f"outil MCP non autorisé : {tool}")
        async with self._session(user_id) as session:
            res = await session.call_tool(tool, args)
        return _result(res)  # hors du contexte : l'exception n'est pas emballée dans un ExceptionGroup

    async def list_tools(self, user_id: str) -> list[str]:
        async with self._session(user_id) as session:
            return [t.name for t in (await session.list_tools()).tools]


class McpHttpClient(_BaseClient):
    def __init__(self, url: str = MCP_URL):
        self.url = url

    @asynccontextmanager
    async def _session(self, user_id: str):
        from langchain_mcp_adapters.client import MultiServerMCPClient

        client = MultiServerMCPClient({"maintenance": {
            "transport": "streamable_http", "url": self.url,
            "headers": {"Authorization": f"Bearer {issue_identity_token(user_id, ttl_s=300)}"}}})
        async with client.session("maintenance") as session:
            yield session

    async def langchain_tools(self, user_id: str):
        """Les outils MCP sous forme d'outils LangChain (pour un agent create_agent, si besoin)."""
        from langchain_mcp_adapters.client import MultiServerMCPClient

        client = MultiServerMCPClient({"maintenance": {
            "transport": "streamable_http", "url": self.url,
            "headers": {"Authorization": f"Bearer {issue_identity_token(user_id, ttl_s=300)}"}}})
        return await client.get_tools()


class McpMemoryClient(_BaseClient):
    """Serveur MCP lancé dans le même processus ; l'identité est passée comme le ferait l'en-tête HTTP."""

    def __init__(self, store=None):
        from maintidoc.maintenance.store import MaintenanceStore

        self.store = store or MaintenanceStore()
        self._current_token = None

    @asynccontextmanager
    async def _session(self, user_id: str):
        from mcp.shared.memory import create_connected_server_and_client_session

        from maintidoc.mcp_server import create_server
        from maintidoc.security import verify_identity_token

        token = issue_identity_token(user_id, ttl_s=300)
        server = create_server(self.store, identity=lambda ctx: verify_identity_token(token))
        async with create_connected_server_and_client_session(server) as session:
            yield session
