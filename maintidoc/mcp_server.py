"""Serveur MCP « service de maintenance » (simulé, données fictives).

SDK choisi et figé : paquet `mcp` version 1.x (`mcp[cli]>=1.27,<2`), API `FastMCP` comme dans les
slides du cours. (L'annexe de l'examen blanc utilise `MCPServer` du SDK 2.x : les deux API ne se
mélangent pas ; le guide de migration officiel conseille `mcp<2` tant qu'on n'a pas migré.)

Trois outils, exactement ceux de la feuille de route :
- get_equipment_history(equipment_id)
- get_open_tickets(equipment_id)
- create_ticket(equipment_id, title, description, approval_token)

Qui appelle ? Le client envoie un jeton d'identité signé dans l'en-tête HTTP
`Authorization: Bearer <jeton>` (transport Streamable HTTP). Le serveur en tire l'identifiant
utilisateur puis applique SES règles (annuaire, groupes, rôles) dans MaintenanceStore.
Les erreurs sont renvoyées sous forme structurée {"error": code, "message": ...} pour que le client
puisse les distinguer (acces_refuse, introuvable, invalide).

Lancement : python scripts/mcp_server.py  ->  http://127.0.0.1:23000/mcp
"""
import os
from collections.abc import Callable

from mcp.server.fastmcp import Context, FastMCP

from maintidoc.maintenance.store import AccessDenied, MaintenanceStore
from maintidoc.security import TokenError, verify_identity_token

HOST = os.getenv("MCP_HOST", "127.0.0.1")   # la spec MCP recommande 127.0.0.1 en local (pas 0.0.0.0)
PORT = int(os.getenv("MCP_PORT", "23000"))


def identity_from_request(ctx: Context) -> str:
    """Identifiant de l'appelant : en-tête Authorization (HTTP) ou variable d'environnement (stdio)."""
    request = getattr(ctx.request_context, "request", None)
    header = request.headers.get("authorization", "") if request is not None else ""
    token = header.removeprefix("Bearer ").strip() or os.getenv("MAINTIDOC_MCP_IDENTITY", "")
    if not token:
        raise AccessDenied("identité absente (en-tête Authorization manquant)")
    try:
        return verify_identity_token(token)
    except TokenError as exc:
        raise AccessDenied(f"identité refusée : {exc}") from exc


def _guard(fn: Callable[[], dict]) -> dict:
    """Transforme les exceptions du service en erreurs structurées (jamais de trace interne)."""
    try:
        return fn()
    except AccessDenied as exc:
        return {"error": "acces_refuse", "message": str(exc)}
    except KeyError as exc:
        return {"error": "introuvable", "message": str(exc.args[0] if exc.args else exc)}
    except ValueError as exc:
        return {"error": "invalide", "message": str(exc)}


def create_server(store: MaintenanceStore | None = None,
                  identity: Callable[[Context], str] = identity_from_request) -> FastMCP:
    store = store or MaintenanceStore(os.getenv("MAINTIDOC_TICKETS", "data/mcp/tickets.json"))
    # stateless_http + json_response : une requête POST = une réponse JSON, sans session côté serveur
    mcp = FastMCP("maintidoc-maintenance", host=HOST, port=PORT, stateless_http=True, json_response=True,
                  log_level=os.getenv("MCP_LOG_LEVEL", "WARNING"),
                  instructions="Service de maintenance SIMULÉ (données fictives). Historique, tickets "
                               "ouverts, et création de ticket UNIQUEMENT avec un jeton d'approbation humaine.")

    @mcp.tool()
    def get_equipment_history(equipment_id: str, ctx: Context) -> dict:
        """Dernières interventions (fictives) sur un équipement, de la plus récente à la plus ancienne."""
        return _guard(lambda: store.equipment_history(identity(ctx), equipment_id))

    @mcp.tool()
    def get_open_tickets(equipment_id: str, ctx: Context) -> dict:
        """Tickets de maintenance encore ouverts (fictifs) pour un équipement."""
        return _guard(lambda: store.open_tickets(identity(ctx), equipment_id))

    @mcp.tool()
    def create_ticket(equipment_id: str, title: str, description: str, approval_token: str,
                      ctx: Context) -> dict:
        """Crée un ticket. Exige un jeton d'approbation humaine lié à l'utilisateur et au contenu exact.
        Idempotent : rappeler avec la même approbation renvoie le même ticket (already_existed=true)."""
        return _guard(lambda: store.create_ticket(identity(ctx), equipment_id, title, description, approval_token))

    mcp.store = store  # accès direct pour les tests et la démo
    return mcp


def main():
    import logging

    logging.basicConfig(level=logging.INFO)
    from maintidoc.security import get_secret

    get_secret()  # échoue tout de suite si MAINTIDOC_SECRET n'est pas défini
    create_server().run(transport="streamable-http")


if __name__ == "__main__":
    main()
