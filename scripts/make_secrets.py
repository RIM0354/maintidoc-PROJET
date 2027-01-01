"""Crée ou complète le fichier .env local (ignoré par Git) avec des secrets aléatoires, sans rien afficher.

    python scripts/make_secrets.py
Si .env existe déjà, seules les lignes manquantes sont ajoutées ; les valeurs présentes ne sont jamais
modifiées ni affichées. Les jetons des bots se collent ensuite à la main (DISCORD_BOT_TOKEN=).
"""
import secrets
from pathlib import Path

GENERATED = ("MAINTIDOC_JWT_SECRET", "MAINTIDOC_BOT_SECRET", "MAINTIDOC_SECRET", "GRAFANA_ADMIN_PASSWORD")
root = Path(__file__).resolve().parents[1]
env, example = root / ".env", (root / ".env.example").read_text(encoding="utf-8").splitlines()

existing = env.read_text(encoding="utf-8").splitlines() if env.exists() else []
present = {line.split("=", 1)[0].strip() for line in existing if "=" in line and not line.lstrip().startswith("#")}
added = []
for line in example:
    key = line.split("=", 1)[0].strip()
    if "=" not in line or line.lstrip().startswith("#") or key in present:
        continue
    added.append(f"{key}={secrets.token_urlsafe(48)}" if key in GENERATED else line)
env.write_text("\n".join(existing + added) + "\n", encoding="utf-8")
names = [a.split("=", 1)[0] for a in added]
print(f".env {'complété' if existing else 'créé'} : {len(added)} ligne(s) ajoutée(s) {names}" if added else ".env déjà complet.")
