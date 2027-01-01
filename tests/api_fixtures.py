"""Outils communs aux tests de l'étape 4 : API avec la doublure, comptes Telegram associés."""
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from maintidoc.api.identity import Directory
from maintidoc.api.main import create_app
from maintidoc.api.workflow import FakeWorkflow

BOT_SECRET = "b" * 40
JWT_SECRET = "j" * 40
TG = {"u-tech-pompes": 1001, "u-tech-moteurs": 1002, "u-resp": 1003, "u-lecteur": 1004}


def make_client(workflow=None, **kw):
    directory = Directory(links_file=Path(tempfile.mkdtemp()) / "links.json")
    for uid, tid in TG.items():
        directory.link_telegram(tid, directory.new_link_code(directory.get(uid)))
    app = create_app(workflow=workflow or FakeWorkflow(), directory=directory,
                     jwt_secret=JWT_SECRET, bot_secret=BOT_SECRET, **kw)
    return TestClient(app), directory


def as_user(uid: str) -> dict:
    return {"X-Bot-Secret": BOT_SECRET, "X-Telegram-User": str(TG[uid])}
