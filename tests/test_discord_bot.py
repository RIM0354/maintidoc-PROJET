"""Bot Discord : logique des commandes contre l'API réelle en mémoire (doublure du workflow), sans Discord."""
import asyncio

import httpx
import pytest

from api_fixtures import BOT_SECRET, DC, TG, make_client
from maintidoc.api.workflow import FakeWorkflow
from maintidoc.bot import discord_bot as bot
from maintidoc.bot.telegram_bot import ApiClient

PNG = b"\x89PNG\r\n\x1a\n" + bytes(64)


@pytest.fixture
def env():
    wf = FakeWorkflow()
    client, directory = make_client(workflow=wf)
    api = ApiClient("http://test", BOT_SECRET, transport=httpx.ASGITransport(app=client.app), platform="discord")
    return bot.Handlers(api), wf, directory


def run(c):
    return asyncio.run(c)


def test_parcours_complet(env):
    h, wf, _ = env
    uid = DC["u-tech-pompes"]
    assert "DEMO-POMPES" in run(h.ask(uid, "bruit de cavitation pompe")).text
    assert "Précision" in run(h.analyze(uid, PNG, "")).text
    assert "joint" in run(h.history(uid, "p-101")).text
    r = run(h.create_ticket(uid, "P-101", "Cavitation", "Bruit à l'aspiration"))
    assert r.draft and "Brouillon" in r.text and wf.tickets == {}
    done = run(h.approve(uid, r.draft["draft_id"]))
    assert "T-0001 créé" in done.text and len(wf.tickets) == 1
    assert "T-0001" in run(h.tickets(uid, "P-101")).text


def test_annulation(env):
    h, wf, _ = env
    uid = DC["u-tech-pompes"]
    r = run(h.create_ticket(uid, "P-101", "T", "D"))
    assert "annulé" in run(h.cancel(uid, r.draft["draft_id"])).text and wf.tickets == {}


def test_compte_discord_non_associe(env):
    h, _, _ = env
    assert "non associé" in run(h.ask(123, "pompe")).text
    assert "`123`" in run(h.start(123)).text


def test_identifiant_telegram_ne_vaut_pas_pour_discord(env):
    """Le numéro 1001 est associé sur Telegram, pas sur Discord : refusé."""
    h, _, _ = env
    assert "non associé" in run(h.ask(TG["u-tech-pompes"], "pompe")).text


def test_acces_refuse(env):
    h, _, _ = env
    assert run(h.history(DC["u-tech-pompes"], "M-201")).text.startswith("Accès refusé")


def test_autre_compte_ne_peut_pas_approuver(env):
    h, wf, _ = env
    r = run(h.create_ticket(DC["u-tech-pompes"], "P-101", "T", "D"))
    other = DC["u-tech-moteurs"]
    h.drafts[other] = dict(h.drafts[DC["u-tech-pompes"]])     # même s'il connaissait l'empreinte
    assert "Accès refusé" in run(h.approve(other, r.draft["draft_id"])).text and wf.tickets == {}


def test_association_par_code(env):
    h, _, directory = env
    code = directory.new_link_code(directory.get("u-lecteur"))
    assert "u-lecteur" in run(h.link(555, code)).text
    assert "Accès refusé" in run(h.history(555, "P-101")).text     # lecteur : pas d'historique
    assert "invalide" in run(h.link(556, code)).text                # usage unique


def test_echappement_markdown_et_mentions():
    txt = bot.format_answer({"status": "answered", "answer": "@everyone **gras** [lien](http://x.example)",
                             "citations": [{"document_id": "TM", "page": 2, "element_id": "e"}]})
    assert "@everyone" not in txt and "**gras**" not in txt and "](http" not in txt


def test_jeton_discord_masque():
    import logging
    from maintidoc.api.security import RedactSecrets
    fake = "MTIzNDU2Nzg5MDEyMzQ1Njc4OQ" + ".GAbcDe." + "a" * 38
    rec = logging.LogRecord("discord", logging.INFO, "", 0, "token %s", (fake,), None)
    RedactSecrets().filter(rec)
    assert fake not in rec.getMessage()


def test_commandes_slash_declarees(env):
    """Le client Discord se construit sans intention privilégiée et déclare les commandes de la consigne."""
    h, _, _ = env
    client = bot.build_client(h)
    tree = client.tree if hasattr(client, "tree") else None
    names = {c.name for c in (tree or client._connection._command_tree).get_commands()}
    assert {"start", "ask", "analyze", "history", "tickets", "create_ticket", "approve", "cancel"} <= names
    assert client.intents.message_content is False


def test_message_d_attente_si_la_reponse_tarde(env, monkeypatch):
    """Au-delà de WAIT_NOTICE_S, un seul message d'attente est envoyé avant la réponse."""
    h, _, _ = env
    monkeypatch.setattr(bot, "WAIT_NOTICE_S", 0.05)
    sent = []

    class Followup:
        async def send(self, text, **kw):
            sent.append(text)

    class Response:
        async def defer(self, **kw):
            pass

    class Inter:
        user = type("U", (), {"id": DC["u-tech-pompes"]})()
        followup, response = Followup(), Response()

    async def slow():
        await asyncio.sleep(0.2)
        return bot.Reply("réponse")

    client = bot.build_client(h)
    cmd = client.tree.get_command("start")
    # on réutilise la logique interne via une commande : remplace le gestionnaire par une réponse lente
    monkeypatch.setattr(h, "start", lambda uid: slow())
    asyncio.run(cmd.callback(Inter()))
    assert len(sent) == 2 and sent[0].startswith("⏳") and sent[1] == "réponse"
