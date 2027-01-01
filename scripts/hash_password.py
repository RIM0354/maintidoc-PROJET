"""Calcule l'empreinte PBKDF2 d'un mot de passe de démo, à coller dans .env (le mot de passe n'est pas stocké).

    python scripts/hash_password.py u-resp
"""
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from maintidoc.api.identity import hash_password  # noqa: E402

user = sys.argv[1] if len(sys.argv) > 1 else input("Identifiant : ")
pw = getpass.getpass("Mot de passe : ")
print(f"MAINTIDOC_PASSWORD_{user.upper().replace('-', '_')}={hash_password(pw)}")
