"""Administration locale : associe un compte Discord (ou Telegram) à un utilisateur fictif de l'annuaire.

    python scripts/link_account.py discord u-tech-pompes 123456789012345678
L'identifiant s'affiche avec la commande /whoami du bot. L'API relit le fichier sans redémarrer.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from maintidoc.api.identity import Directory  # noqa: E402

if len(sys.argv) != 4 or sys.argv[1] not in ("discord", "telegram"):
    raise SystemExit("usage : python scripts/link_account.py discord|telegram UTILISATEUR IDENTIFIANT")
platform, user_id, chat_id = sys.argv[1], sys.argv[2], int(sys.argv[3])
d = Directory()
user = d.get(user_id)
if user is None:
    raise SystemExit(f"utilisateur inconnu : {user_id} (voir config/users.yaml)")
d.link_telegram(chat_id, d.new_link_code(user), platform)
print(f"{platform} {chat_id} associé à {user_id} ({user.role}, groupes {', '.join(user.groups)}).")
