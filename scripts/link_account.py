"""Administration locale : associe un compte Discord à un utilisateur fictif de l'annuaire.

    python scripts/link_account.py u-tech-pompes 123456789012345678
L'identifiant Discord s'affiche avec la commande /start du bot. L'API relit le fichier sans redémarrer.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from maintidoc.api.identity import Directory  # noqa: E402

if len(sys.argv) != 3:
    raise SystemExit("usage : python scripts/link_account.py UTILISATEUR IDENTIFIANT_DISCORD")
user_id, discord_id = sys.argv[1], int(sys.argv[2])
d = Directory()
user = d.get(user_id)
if user is None:
    raise SystemExit(f"utilisateur inconnu : {user_id} (voir config/users.yaml)")
d.link_account(discord_id, d.new_link_code(user))
print(f"Discord {discord_id} associé à {user_id} ({user.role}, groupes {', '.join(user.groups)}).")
