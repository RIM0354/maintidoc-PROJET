"""Jetons signés de l'étape 3 : identité de l'appelant et approbation humaine d'un ticket.

Deux jetons, tous deux signés par HMAC-SHA256 avec le secret MAINTIDOC_SECRET (jamais dans Git) :
- jeton d'identité  : « cette requête vient de l'utilisateur u-... » ; envoyé par le client MCP
  dans l'en-tête HTTP Authorization. Le serveur MCP relit ensuite le rôle et les groupes de
  l'utilisateur dans SON annuaire : le client ne peut pas s'attribuer des droits.
- jeton d'approbation : « l'utilisateur u-... a approuvé CE contenu exact » ; il contient l'empreinte
  SHA-256 de (équipement, titre, description). Changer un seul caractère du ticket rend le jeton
  invalide : toute modification demande une nouvelle approbation.

Format d'un jeton : base64url(JSON des champs) + "." + base64url(signature HMAC).
"""
import base64
import hashlib
import hmac
import json
import os
import time
import uuid

APPROVAL_TTL_S = 15 * 60  # une approbation reste valable 15 minutes


class TokenError(ValueError):
    """Jeton absent, mal formé, mal signé, expiré ou d'un autre type."""


def get_secret() -> bytes:
    secret = os.getenv("MAINTIDOC_SECRET", "")
    if len(secret) < 16:
        raise RuntimeError("Définir la variable d'environnement MAINTIDOC_SECRET (au moins 16 caractères), "
                           "la même pour le backend et le serveur MCP. Voir .env.example.")
    return secret.encode()


def content_hash(equipment_id: str, title: str, description: str) -> str:
    """Empreinte du contenu exact d'un ticket (ce que l'humain a lu et approuvé)."""
    payload = json.dumps([equipment_id, title, description], ensure_ascii=False)
    return hashlib.sha256(payload.encode()).hexdigest()


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(claims: dict, secret: bytes | None = None) -> str:
    body = _b64(json.dumps(claims, sort_keys=True).encode())
    sig = hmac.new(secret or get_secret(), body.encode(), hashlib.sha256).digest()
    return f"{body}.{_b64(sig)}"


def _verify(token: str, expected_type: str, secret: bytes | None = None) -> dict:
    try:
        body, sig = token.split(".")
        good = hmac.new(secret or get_secret(), body.encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(good, _unb64(sig)):   # comparaison à temps constant
            raise TokenError("signature invalide")
        claims = json.loads(_unb64(body))
    except TokenError:
        raise
    except Exception as exc:  # jeton tronqué, base64 ou JSON invalide
        raise TokenError("jeton mal formé") from exc
    if claims.get("typ") != expected_type:
        raise TokenError("type de jeton inattendu")
    if claims.get("exp", 0) < time.time():
        raise TokenError("jeton expiré")
    return claims


def issue_identity_token(user_id: str, ttl_s: int = 3600) -> str:
    return _sign({"typ": "identity", "sub": user_id, "exp": int(time.time()) + ttl_s})


def verify_identity_token(token: str) -> str:
    return _verify(token, "identity")["sub"]


def issue_approval_token(user_id: str, equipment_id: str, title: str, description: str,
                         ttl_s: int = APPROVAL_TTL_S) -> str:
    """Émis au moment où l'humain clique sur « Approuver », pour ce contenu exact et cet utilisateur."""
    return _sign({"typ": "approval", "sub": user_id, "eq": equipment_id,
                  "h": content_hash(equipment_id, title, description),
                  "exp": int(time.time()) + ttl_s, "jti": uuid.uuid4().hex})


def verify_approval_token(token: str) -> dict:
    return _verify(token, "approval")
