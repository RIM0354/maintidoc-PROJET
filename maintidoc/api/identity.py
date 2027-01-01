"""Identités, rôles et comptes Telegram associés (étape 4, livrable L4.2).

- L'annuaire (config/users.yaml) donne le rôle et les groupes : c'est le serveur qui fait foi,
  jamais le client (le bot ne peut pas « dire » quel rôle a l'utilisateur).
- Connexion web : mot de passe -> jeton JWT signé (HS256), valable 1 h.
- Association Discord ou Telegram : l'utilisateur connecté demande un code à usage unique (10 min) puis
  le tape dans le bot (/link CODE sur Discord, /start CODE sur Telegram), ou l'administrateur associe le
  compte en local (scripts/link_account.py). Le bot s'authentifie auprès de l'API avec un secret partagé.
  Un compte de messagerie inconnu n'a accès à rien.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from pathlib import Path

import jwt
import yaml

from maintidoc.api.workflow import User

ROOT = Path(__file__).resolve().parents[2]
USERS_FILE = Path(os.getenv("MAINTIDOC_USERS_FILE", ROOT / "config" / "users.yaml"))
LINKS_FILE = Path(os.getenv("MAINTIDOC_LINKS_FILE", ROOT / "data" / "telegram_links.json"))

# Actions autorisées par rôle (vérifiées côté serveur à chaque requête)
PERMISSIONS = {
    "lecteur": {"ask", "analyze"},
    "technicien": {"ask", "analyze", "history", "tickets", "create_ticket", "approve", "cancel"},
    "responsable": {"ask", "analyze", "history", "tickets", "create_ticket", "approve", "cancel"},
}

JWT_TTL = 3600
LINK_CODE_TTL = 600


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 200_000)
    return f"pbkdf2_sha256:200000:{salt.hex()}:{digest.hex()}"  # sans « $ » (interprété par Docker Compose)


def verify_password(password: str, stored: str) -> bool:
    try:
        _, rounds, salt, digest = stored.split(":")
    except ValueError:
        return False
    test = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(rounds))
    return hmac.compare_digest(test.hex(), digest)


def require_secret(name: str, min_len: int = 32) -> str:
    """Secret lu dans l'environnement (fichier .env local). Refuse de démarrer s'il manque ou est trop court."""
    value = os.getenv(name, "")
    if len(value) < min_len:
        raise RuntimeError(f"{name} manquant ou trop court (>= {min_len} caractères) : voir .env.example")
    return value


class Directory:
    def __init__(self, users_file: Path = USERS_FILE, links_file: Path = LINKS_FILE):
        data = yaml.safe_load(users_file.read_text(encoding="utf-8"))["users"]
        self.users = {uid: User(uid, info["role"], tuple(info.get("groups", []))) for uid, info in data.items()}
        # Empreintes des mots de passe : variable MAINTIDOC_PASSWORD_<ID> (ex. MAINTIDOC_PASSWORD_U_RESP)
        self.password_hashes = {uid: os.getenv("MAINTIDOC_PASSWORD_" + uid.upper().replace("-", "_"), "")
                                for uid in self.users}
        self.links_file = links_file
        self.links: dict[str, str] = json.loads(links_file.read_text()) if links_file.exists() else {}
        self.codes: dict[str, tuple[str, float]] = {}
        self.lock = threading.Lock()

    def get(self, user_id: str) -> User | None:
        return self.users.get(user_id)

    def authenticate(self, user_id: str, password: str) -> User | None:
        stored = self.password_hashes.get(user_id, "")
        if not stored or not verify_password(password, stored):
            return None
        return self.users[user_id]

    # --- comptes Telegram ---
    def new_link_code(self, user: User) -> str:
        code = f"{secrets.randbelow(10**8):08d}"
        with self.lock:
            self.codes[code] = (user.user_id, time.time() + LINK_CODE_TTL)
        return code

    @staticmethod
    def _key(chat_id: int, platform: str = "telegram") -> str:
        # Telegram : identifiant seul (compatibilité) ; autres messageries : « plateforme:identifiant »
        return str(chat_id) if platform == "telegram" else f"{platform}:{chat_id}"

    def link_telegram(self, telegram_id: int, code: str, platform: str = "telegram") -> User | None:
        with self.lock:
            entry = self.codes.pop(code, None)      # usage unique, même en cas d'échec
            if entry is None or entry[1] < time.time():
                return None
            self.links[self._key(telegram_id, platform)] = entry[0]
            self.links_file.parent.mkdir(parents=True, exist_ok=True)
            self.links_file.write_text(json.dumps(self.links))
            self._mtime = self.links_file.stat().st_mtime
        return self.users[entry[0]]

    def unlink_telegram(self, telegram_id: int, platform: str = "telegram") -> None:
        with self.lock:
            self.links.pop(self._key(telegram_id, platform), None)
            self.links_file.parent.mkdir(parents=True, exist_ok=True)
            self.links_file.write_text(json.dumps(self.links))

    def by_telegram(self, telegram_id: int, platform: str = "telegram") -> User | None:
        # relit le fichier s'il a été modifié par scripts/link_telegram.py (administration locale)
        if self.links_file.exists() and self.links_file.stat().st_mtime != getattr(self, "_mtime", None):
            with self.lock:
                self.links = json.loads(self.links_file.read_text())
                self._mtime = self.links_file.stat().st_mtime
        uid = self.links.get(self._key(telegram_id, platform))
        return self.users.get(uid) if uid else None


def make_jwt(user: User, secret: str) -> str:
    now = int(time.time())
    return jwt.encode({"sub": user.user_id, "iat": now, "exp": now + JWT_TTL}, secret, algorithm="HS256")


def read_jwt(token: str, secret: str) -> str | None:
    try:
        return jwt.decode(token, secret, algorithms=["HS256"], options={"require": ["exp", "sub"]})["sub"]
    except jwt.PyJWTError:
        return None
