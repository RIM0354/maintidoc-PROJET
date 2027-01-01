"""Service de maintenance SIMULÉ derrière le serveur MCP (données fictives, voir donnees_fictives.json).

Toutes les règles d'accès sont appliquées ICI, côté serveur, quelle que soit l'interface appelante :
- l'utilisateur doit exister dans l'annuaire du service ;
- il doit appartenir au groupe de l'équipement (pompes ou moteurs) pour lire ou écrire ;
- seuls les rôles « technicien » et « responsable » peuvent créer un ticket (pas « lecteur ») ;
- la création exige un jeton d'approbation valide, émis pour CET utilisateur et CE contenu exact ;
- idempotence : une même approbation (même utilisateur, même contenu) ne crée qu'un seul ticket.
"""
import json
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path

from maintidoc.security import TokenError, content_hash, verify_approval_token

FIXTURES = Path(__file__).with_name("donnees_fictives.json")
WRITE_ROLES = {"technicien", "responsable"}
MAX_TITLE, MAX_DESCRIPTION = 120, 4000

log = logging.getLogger("maintidoc.mcp")  # journalisation minimale : identifiants seulement, jamais le contenu


class AccessDenied(PermissionError):
    pass


class MaintenanceStore:
    def __init__(self, tickets_path: str | Path | None = None, fixtures: str | Path = FIXTURES):
        data = json.loads(Path(fixtures).read_text(encoding="utf-8"))
        self.users, self.equipments = data["users"], data["equipments"]
        self.interventions = data["interventions"]
        self.tickets_path = Path(tickets_path) if tickets_path else None
        self._lock = threading.Lock()
        if self.tickets_path and self.tickets_path.exists():
            self.tickets = json.loads(self.tickets_path.read_text(encoding="utf-8"))
        else:
            self.tickets = data["tickets"]

    # --- contrôles d'accès -------------------------------------------------------------------
    def user(self, user_id: str) -> dict:
        if user_id not in self.users:
            raise AccessDenied("utilisateur inconnu du service de maintenance")
        return self.users[user_id]

    def check(self, user_id: str, equipment_id: str, write: bool = False) -> dict:
        """Vérifie les droits et renvoie l'équipement. Lève AccessDenied ou KeyError."""
        user = self.user(user_id)
        if equipment_id not in self.equipments:
            raise KeyError(f"équipement inconnu : {equipment_id}")
        equipment = self.equipments[equipment_id]
        if equipment["group"] not in user["groups"]:
            log.warning("refus lecture/écriture user=%s equipment=%s", user_id, equipment_id)
            raise AccessDenied(f"{user_id} n'a pas accès au groupe « {equipment['group']} »")
        if write and user["role"] not in WRITE_ROLES:
            raise AccessDenied(f"le rôle « {user['role']} » ne peut pas créer de ticket")
        return equipment

    # --- lecture -------------------------------------------------------------------------------
    def equipment_history(self, user_id: str, equipment_id: str, limit: int = 10) -> dict:
        equipment = self.check(user_id, equipment_id)
        items = sorted((i for i in self.interventions if i["equipment_id"] == equipment_id),
                       key=lambda i: i["date"], reverse=True)[:limit]
        return {"equipment_id": equipment_id, "equipment": equipment, "interventions": items, "fictif": True}

    def open_tickets(self, user_id: str, equipment_id: str) -> dict:
        self.check(user_id, equipment_id)
        items = [t for t in self.tickets if t["equipment_id"] == equipment_id and t["status"] == "ouvert"]
        return {"equipment_id": equipment_id, "tickets": items, "fictif": True}

    # --- écriture ------------------------------------------------------------------------------
    def create_ticket(self, caller_id: str, equipment_id: str, title: str, description: str,
                      approval_token: str) -> dict:
        try:
            claims = verify_approval_token(approval_token)
        except TokenError as exc:
            raise AccessDenied(f"approbation refusée : {exc}") from exc
        if claims["sub"] != caller_id:
            raise AccessDenied("le jeton d'approbation appartient à un autre utilisateur")
        if claims["eq"] != equipment_id or claims["h"] != content_hash(equipment_id, title, description):
            raise AccessDenied("le contenu du ticket ne correspond pas à ce qui a été approuvé")
        if not title.strip() or len(title) > MAX_TITLE or len(description) > MAX_DESCRIPTION:
            raise ValueError("titre vide ou trop long, ou description trop longue")
        self.check(caller_id, equipment_id, write=True)

        key = f"{caller_id}:{claims['h']}"   # clé d'idempotence : même personne + même contenu
        with self._lock:
            for t in self.tickets:
                if t.get("idempotency_key") == key:
                    log.info("ticket déjà créé id=%s (idempotence)", t["id"])
                    return {**t, "already_existed": True}
            ticket = {"id": f"TCK-{len(self.tickets) + 1:04d}", "equipment_id": equipment_id,
                      "title": title, "description": description, "status": "ouvert",
                      "created_by": caller_id, "approved_by": claims["sub"],
                      "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                      "idempotency_key": key, "fictif": True}
            self.tickets.append(ticket)
            self._save()
        log.info("ticket créé id=%s equipment=%s user=%s", ticket["id"], equipment_id, caller_id)
        return {**ticket, "already_existed": False}

    def _save(self):
        if self.tickets_path:
            self.tickets_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.tickets_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.tickets, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self.tickets_path)
