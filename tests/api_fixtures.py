"""Outils communs aux tests de l'étape 4 : API avec la doublure, comptes Discord associés."""
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from maintidoc.api.identity import Directory
from maintidoc.api.main import create_app
from maintidoc.api.workflow import FakeWorkflow

BOT_SECRET = "b" * 40
JWT_SECRET = "j" * 40
DC = {"u-tech-pompes": 900000000000000001, "u-tech-moteurs": 900000000000000002, "u-resp": 900000000000000003,
      "u-lecteur": 900000000000000004}   # identifiants Discord fictifs


def make_client(workflow=None, **kw):
    directory = Directory(links_file=Path(tempfile.mkdtemp()) / "links.json")
    for uid, did in DC.items():
        directory.link_account(did, directory.new_link_code(directory.get(uid)))
    app = create_app(workflow=workflow or FakeWorkflow(), directory=directory,
                     jwt_secret=JWT_SECRET, bot_secret=BOT_SECRET, **kw)
    return TestClient(app), directory


def as_user(uid: str) -> dict:
    return {"X-Bot-Secret": BOT_SECRET, "X-Discord-User": str(DC[uid])}
