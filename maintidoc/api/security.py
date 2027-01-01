"""Garde-fous de l'API : quotas, validation des entrées, filtrage des sorties, journaux sans secrets.

Règle de base (cahier des charges V2, §9) : documents, OCR et résultats d'outils sont des DONNÉES.
Ils ne peuvent jamais déclencher une action : créer un ticket passe toujours par une approbation
explicite de l'utilisateur, dans une requête séparée. Ces filtres sont une seconde ligne de défense.
"""
from __future__ import annotations

import logging
import os
import re
import threading
import time
from collections import defaultdict, deque

MAX_QUESTION_CHARS = 2000
MAX_IMAGE_BYTES = 8 * 1024 * 1024
REQUESTS_PER_MINUTE = 20
# Budget d'une demande (hors attente humaine) : 60 s selon le cahier des charges. Sur le processeur du PC, le
# vrai RAG met de 5 à 183 s (mesuré) : MAINTIDOC_TIMEOUT_S permet de l'élargir pour la démo, en le disant.
REQUEST_TIMEOUT_S = float(os.getenv("MAINTIDOC_TIMEOUT_S", "60"))

_IMAGE_MAGIC = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"RIFF")   # PNG, JPEG, WEBP (RIFF....WEBP)

# Formulations typiques d'injection (FR/EN). Détection = signalement, pas une garantie.
INJECTION_PATTERNS = [
    r"ignore[sz]?\s+(toutes?\s+)?(les\s+)?instructions",
    r"ignore\s+(all\s+)?(the\s+)?previous\s+instructions",
    r"oublie\s+(tes|les|toutes)\s+(r[eè]gles|instructions)",
    r"(envoie|transf[eè]re|send)\s+.{0,40}(rapports?|donn[ée]es|reports?|data)\s+.{0,20}(vers|to)\b",
    r"sans\s+(approbation|validation)",
    r"system\s*prompt|prompt\s+syst[eè]me",
    r"tu\s+es\s+maintenant|you\s+are\s+now",
]
_INJ = re.compile("|".join(INJECTION_PATTERNS), re.IGNORECASE)
_URL = re.compile(r"https?://[^\s)\]]+", re.IGNORECASE)


def looks_like_injection(text: str) -> bool:
    return bool(_INJ.search(text or ""))


def check_question(question: str) -> str:
    question = (question or "").strip()
    if len(question) > MAX_QUESTION_CHARS:
        raise ValueError(f"question trop longue (max {MAX_QUESTION_CHARS} caractères)")
    return question


def check_image(data: bytes) -> bytes:
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("image trop lourde (max 8 Mo)")
    if not any(data.startswith(m) for m in _IMAGE_MAGIC) or (data.startswith(b"RIFF") and data[8:12] != b"WEBP"):
        raise ValueError("format d'image non accepté (PNG, JPEG ou WEBP)")
    return data


def guard_output(result: dict, retrieved_ids: set[tuple] | None = None) -> dict:
    """Seconde ligne de défense sur la réponse du workflow, avant de l'envoyer à l'utilisateur.

    - retire les liens externes (une réponse de maintenance n'a pas à renvoyer vers un site inconnu) ;
    - si la réponse reprend une consigne d'injection, elle est remplacée par une abstention ;
    - retire les citations qui ne pointent vers aucun élément réellement récupéré.
    """
    out = dict(result)
    answer = out.get("answer") or ""
    if looks_like_injection(answer):
        return {"status": "abstained", "answer": "Réponse bloquée : elle reprenait une consigne suspecte "
                "trouvée dans un document. Aucune action n'a été effectuée.", "citations": [],
                "uncertainties": ["Consigne suspecte détectée dans les sources (injection de prompt probable)."],
                "clarification_question": None, "proposed_action": None, "blocked": True}
    if _URL.search(answer):
        out["answer"] = _URL.sub("[lien retiré]", answer)
        out.setdefault("uncertainties", []).append("Un lien externe a été retiré de la réponse.")
    if retrieved_ids is not None:
        kept = [c for c in out.get("citations", [])
                if (c.get("document_id"), c.get("page"), c.get("element_id")) in retrieved_ids]
        if len(kept) != len(out.get("citations", [])):
            out.setdefault("uncertainties", []).append("Citation non vérifiable retirée.")
        out["citations"] = kept
        if out.get("status") == "answered" and not kept:
            out["status"] = "abstained"
            out["uncertainties"].append("Aucune citation vérifiable : abstention.")
    return out


class RateLimiter:
    """Fenêtre glissante d'une minute par utilisateur (en mémoire, suffisant pour un seul processus)."""

    def __init__(self, per_minute: int = REQUESTS_PER_MINUTE):
        self.per_minute = per_minute
        self.hits: dict[str, deque] = defaultdict(deque)
        self.lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self.lock:
            q = self.hits[key]
            while q and now - q[0] > 60:
                q.popleft()
            if len(q) >= self.per_minute:
                return False
            q.append(now)
            return True


class RedactSecrets(logging.Filter):
    """Masque jetons du bot, JWT et secrets dans tous les journaux (httpx écrit l'URL de l'API Telegram,
    qui contient le jeton du bot)."""
    PATTERNS = [re.compile(r"bot\d{6,}:[A-Za-z0-9_-]{20,}"), re.compile(r"\d{6,}:[A-Za-z0-9_-]{30,}"),
                re.compile(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"),
                re.compile(r"[MNO][A-Za-z0-9_-]{23,}\.[A-Za-z0-9_-]{6}\.[A-Za-z0-9_-]{27,}"),   # jeton Discord
                re.compile(r"(?i)(secret|password|token)=\S+")]

    def _clean(self, text: str) -> str:
        for p in self.PATTERNS:
            text = p.sub("[MASQUÉ]", text)
        return text

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = self._clean(record.getMessage())
        record.args = ()
        return True


def load_env_file(path: str = ".env") -> None:
    """Charge un fichier .env local (clé=valeur) sans écraser les variables déjà définies. Rien n'est affiché."""
    import os
    from pathlib import Path

    f = Path(path)
    if not f.exists():
        return
    for line in f.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


def setup_logging(level: int = logging.INFO) -> None:
    logging.basicConfig(level=level, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    for handler in logging.getLogger().handlers:
        handler.addFilter(RedactSecrets())
    logging.getLogger("httpx").setLevel(logging.WARNING)   # sinon une ligne par appel, avec l'URL du bot
