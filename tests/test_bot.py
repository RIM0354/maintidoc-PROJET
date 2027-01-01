"""Bot Telegram : mise en forme, commandes et dialogue avec l'API réelle (doublure du workflow), sans réseau."""
import asyncio
from types import SimpleNamespace

import httpx
import pytest

from api_fixtures import BOT_SECRET, TG, make_client
from maintidoc.api.workflow import FakeWorkflow
from maintidoc.bot import telegram_bot as bot


def test_parse_create_ticket():
    assert bot.parse_create_ticket("p-101 | Fuite | Fuite au joint") == ("P-101", "Fuite", "Fuite au joint")
    with pytest.raises(ValueError):
        bot.parse_create_ticket("P-101 | titre seul")


def test_format_answer_echappe_le_html():
    txt = bot.format_answer({"status": "answered", "answer": "<b>x</b> & y",
                             "citations": [{"document_id": "TM", "page": 3, "element_id": "e<1>"}]})
    assert "&lt;b&gt;x&lt;/b&gt; &amp; y" in txt and "p. 3" in txt and "e&lt;1&gt;" in txt
    assert "technicien habilité" in txt


class Msg:
    def __init__(self, caption=None, photo=None):
        self.sent, self.caption, self.photo = [], caption, photo

    async def reply_text(self, text, **kw):
        self.sent.append((text, kw))


def fake_update(telegram_id, msg=None):
    msg = msg or Msg()
    return SimpleNamespace(effective_user=SimpleNamespace(id=telegram_id), effective_chat=SimpleNamespace(id=telegram_id),
                           message=msg, effective_message=msg, callback_query=None)


@pytest.fixture
def ctx_factory():
    wf = FakeWorkflow()
    client, _ = make_client(workflow=wf)
    api = bot.ApiClient("http://test", BOT_SECRET, transport=httpx.ASGITransport(app=client.app))
    user_data = {}

    def make(*args):
        return SimpleNamespace(args=list(args), user_data=user_data,
                               application=SimpleNamespace(bot_data={"api": api}))
    return make, wf


def run(coro):
    return asyncio.run(coro)


def test_parcours_telegram_ask_ticket_approve(ctx_factory):
    make, wf = ctx_factory
    tid = TG["u-tech-pompes"]
    u = fake_update(tid)
    run(bot.ask(u, make("bruit", "de", "cavitation", "pompe")))
    assert "DEMO-POMPES" in u.message.sent[-1][0]
    u = fake_update(tid)
    run(bot.history(u, make("p-101")))
    assert "joint" in u.message.sent[-1][0]
    u = fake_update(tid)
    run(bot.create_ticket(u, make("P-101", "|", "Cavitation", "|", "Bruit", "aspiration")))
    text, kw = u.message.sent[-1]
    assert "Brouillon" in text and kw["reply_markup"] is not None and wf.tickets == {}
    draft_id = next(iter(wf.drafts))
    u = fake_update(tid)
    run(bot.approve_cmd(u, make(draft_id)))
    assert "T-0001 créé" in u.message.sent[-1][0] and len(wf.tickets) == 1


def test_annulation_par_le_bot(ctx_factory):
    make, wf = ctx_factory
    tid = TG["u-tech-pompes"]
    run(bot.create_ticket(fake_update(tid), make("P-101", "|", "T", "|", "D")))
    draft_id = next(iter(wf.drafts))
    u = fake_update(tid)
    run(bot.cancel_cmd(u, make(draft_id)))
    assert "annulé" in u.message.sent[-1][0] and wf.tickets == {}


def test_compte_non_associe(ctx_factory):
    make, _ = ctx_factory
    u = fake_update(424242)
    run(bot.ask(u, make("pompe")))
    assert "non associé" in u.message.sent[-1][0]


def test_acces_refuse_relaye(ctx_factory):
    make, _ = ctx_factory
    u = fake_update(TG["u-tech-pompes"])
    run(bot.history(u, make("M-201")))
    assert u.message.sent[-1][0].startswith("Accès refusé")


def test_approbation_par_un_autre_compte(ctx_factory):
    """Un autre compte Telegram ne connaît pas l'empreinte et, même avec, l'API refuse."""
    make, wf = ctx_factory
    run(bot.create_ticket(fake_update(TG["u-tech-pompes"]), make("P-101", "|", "T", "|", "D")))
    draft_id = next(iter(wf.drafts))
    u = fake_update(TG["u-tech-moteurs"])  # même user_data dans la doublure : l'API doit refuser
    run(bot.approve_cmd(u, make(draft_id)))
    assert "Accès refusé" in u.message.sent[-1][0] and wf.tickets == {}


def test_jeton_du_bot_masque_dans_les_logs():
    import logging
    rec = logging.LogRecord("httpx", logging.INFO, "", 0, "POST https://api.telegram.org/bot123456789:%s/getUpdates",
                            ("AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsaw",), None)
    from maintidoc.api.security import RedactSecrets
    RedactSecrets().filter(rec)
    assert "AAHdqTcv" not in rec.getMessage() and "[MASQUÉ]" in rec.getMessage()
