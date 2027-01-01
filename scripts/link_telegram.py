"""Administration locale : associe un compte Telegram à un utilisateur fictif de l'annuaire.

    python scripts/link_telegram.py u-tech-pompes 123456789
L'identifiant Telegram s'affiche quand on tape /start dans le bot. L'API relit le fichier sans redémarrer.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from maintidoc.api.identity import Directory  # noqa: E402

user_id, telegram_id = sys.argv[1], int(sys.argv[2])
d = Directory()
user = d.get(user_id)
if user is None:
    raise SystemExit(f"utilisateur inconnu : {user_id} (voir config/users.yaml)")
d.link_telegram(telegram_id, d.new_link_code(user))
print(f"Telegram {telegram_id} associé à {user_id} ({user.role}, groupes {', '.join(user.groups)}).")
