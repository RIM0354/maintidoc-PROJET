"""Démonstration de bout en bout de l'étape 3 (L3.6).

Scénario : un technicien signale un problème sur la pompe P-101 -> réponse documentaire ->
historique et tickets ouverts via MCP -> brouillon de ticket -> ARRÊT pour approbation ->
l'humain approuve (ou refuse) -> création du ticket via MCP -> seconde approbation : aucun doublon.

    python scripts/demo_etape3.py                 # tout en mémoire, RAG factice (aucun modèle requis)
    python scripts/demo_etape3.py --reel          # serveur MCP HTTP (scripts/mcp_server.py) + vrai RAG (Ollama, PGVector)
    python scripts/demo_etape3.py --reel --llm    # + rédaction du ticket par Qwen (prompts/ticket_draft_v1.yaml)
    python scripts/demo_etape3.py --jeton u-resp  # affiche un jeton d'identité pour l'inspecteur MCP
"""
import argparse
import json
import os
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from maintidoc.workflow import build_workflow  # noqa: E402

TECH = {"user_id": "u-tech-pompes", "role": "technicien", "groups": ["pompes"]}
QUESTION = "Fuite d'eau au niveau de la garniture de la pompe P-101. Consulte les dernières interventions et prépare un ticket si nécessaire."


def fake_rag(question, image=None):
    return {"status": "answered", "answer": "(RAG factice) Une fuite à la garniture mécanique indique en général "
            "une usure ou un mauvais montage ; vérifier l'alignement et l'état des faces [1].",
            "citations": [{"document_id": "exemple-factice", "page": 1, "element_id": "text-1"}],
            "uncertainties": ["Réponse factice : le vrai RAG n'est pas utilisé dans ce mode."]}


def show(title, obj):
    print(f"\n=== {title} ===")
    print(json.dumps(obj, ensure_ascii=False, indent=2) if not isinstance(obj, str) else obj)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reel", action="store_true", help="serveur MCP HTTP + vrai RAG")
    ap.add_argument("--llm", action="store_true", help="rédaction du ticket par Qwen")
    ap.add_argument("--refuser", action="store_true", help="refuser le ticket au lieu de l'approuver")
    ap.add_argument("--jeton", metavar="USER_ID", help="affiche un jeton d'identité et quitte")
    args = ap.parse_args()

    if not args.reel and not os.getenv("MAINTIDOC_SECRET"):
        os.environ["MAINTIDOC_SECRET"] = secrets.token_urlsafe(32)   # démo en mémoire : secret jetable
    if args.jeton:
        from maintidoc.security import issue_identity_token

        print(issue_identity_token(args.jeton))
        return

    if args.reel:
        svc = build_workflow(llm_drafter=args.llm)            # MCP HTTP + agent LangChain de la partie 1
    else:
        from maintidoc.mcp_client import McpMemoryClient

        svc = build_workflow(assistant=fake_rag, mcp=McpMemoryClient(), llm_drafter=args.llm)

    print("Données d'équipements, d'interventions et de tickets : FICTIVES.")
    show("1. Question du technicien (u-tech-pompes)", QUESTION)
    out = svc.ask(TECH, QUESTION)
    show("2. Réponse + historique consulté via MCP", {k: out[k] for k in ("status", "answer", "citations", "proposed_action")})
    draft = out["ticket_draft"]
    if not draft:
        show("Pas de ticket proposé", out.get("proposed_action") or out.get("uncertainties"))
        return
    show("3. Brouillon soumis à validation (le graphe est ARRÊTÉ, rien n'est créé)", draft)

    if args.refuser:
        svc.cancel(TECH, draft["draft_id"])
        show("4. Refusé par l'humain", "Aucun ticket créé.")
        return
    ticket = svc.approve(TECH, draft["draft_id"], draft["content_hash"])
    show("4. Approuvé -> ticket créé via MCP create_ticket", ticket)
    try:
        svc.approve(TECH, draft["draft_id"], draft["content_hash"])
    except KeyError as exc:
        show("5. Seconde approbation du même brouillon", f"refusée : {exc} (pas de doublon)")
    show("6. Tickets ouverts sur P-101", [t["id"] + " " + t["title"] for t in svc.open_tickets(TECH, "P-101")])


if __name__ == "__main__":
    main()
