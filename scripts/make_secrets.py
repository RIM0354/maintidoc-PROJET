"""Crée le fichier .env local (ignoré par Git) avec des secrets aléatoires, sans rien afficher.

    python scripts/make_secrets.py
Le jeton Telegram se colle ensuite à la main dans .env (ligne TELEGRAM_BOT_TOKEN=).
"""
import secrets
from pathlib import Path

env = Path(__file__).resolve().parents[1] / ".env"
if env.exists():
    raise SystemExit(".env existe déjà : rien n'est modifié.")
example = (env.parent / ".env.example").read_text(encoding="utf-8")
out = []
for line in example.splitlines():
    key = line.split("=", 1)[0]
    if key in ("MAINTIDOC_JWT_SECRET", "MAINTIDOC_BOT_SECRET", "MAINTIDOC_SECRET"):
        line = f"{key}={secrets.token_urlsafe(48)}"
    out.append(line)
env.write_text("\n".join(out) + "\n", encoding="utf-8")
print(".env créé. Ajoutez maintenant votre jeton Telegram sur la ligne TELEGRAM_BOT_TOKEN=.")
