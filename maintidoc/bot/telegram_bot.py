"""Bot Telegram de MaintiDoc (étape 4, livrable L4.1), avec python-telegram-bot.

Le bot ne décide de rien : il relaie les demandes à l'API FastAPI, qui vérifie l'identité et les
droits. Il s'authentifie avec MAINTIDOC_BOT_SECRET et transmet l'identifiant Telegram de l'auteur ;
un compte Telegram non associé n'a accès à rien.

Commandes : /start /ask /analyze /history /tickets /create_ticket /approve /cancel /help /unlink
Lancement : python -m maintidoc.bot.telegram_bot   (TELEGRAM_BOT_TOKEN lu dans .env, jamais affiché)
"""
from __future__ import annotations

import logging
import os

import httpx
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler,
                          filters)

from maintidoc.api.security import load_env_file, setup_logging

log = logging.getLogger("maintidoc.bot")

HELP = (
    "MaintiDoc : assistant documentaire de maintenance (aide à la décision, ne pilote aucune machine).\n\n"
    "/start CODE : associer votre compte (code obtenu sur l'application web)\n"
    "/ask question : question technique, réponse avec sources\n"
    "/analyze : envoyez ensuite une photo avec une légende (votre question)\n"
    "/history P-101 : dernières interventions sur un équipement\n"
    "/tickets P-101 : tickets ouverts\n"
    "/create_ticket P-101 | titre | description : préparer un brouillon de ticket\n"
    "/approve D-xxxx : approuver le brouillon (création effective)\n"
    "/cancel D-xxxx : annuler le brouillon\n"
    "/unlink : dissocier ce compte Telegram"
)

STATUS_LABEL = {"answered": "Réponse", "needs_clarification": "Précision nécessaire", "abstained": "Pas de réponse sûre"}


class ApiError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


class ApiClient:
    """Petit client de l'API ; chaque appel porte l'identifiant Telegram de l'auteur du message."""

    def __init__(self, base_url: str, bot_secret: str, transport: httpx.AsyncBaseTransport | None = None,
                 platform: str = "telegram"):
        from maintidoc.api.security import REQUEST_TIMEOUT_S

        self.http = httpx.AsyncClient(base_url=base_url, timeout=REQUEST_TIMEOUT_S + 15, transport=transport)
        self.bot_secret, self.platform = bot_secret, platform

    async def _req(self, method: str, path: str, telegram_id: int, **kw) -> dict:
        header = "X-Discord-User" if self.platform == "discord" else "X-Telegram-User"
        headers = {"X-Bot-Secret": self.bot_secret, header: str(telegram_id)}
        r = await self.http.request(method, path, headers=headers, **kw)
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail", r.text)
            except ValueError:
                detail = r.text
            raise ApiError(r.status_code, detail if isinstance(detail, str) else "requête refusée")
        return r.json()

    async def link(self, tid, code):
        return await self._req("POST", "/bot/link", tid, json={f"{self.platform}_id": tid, "code": code})
    async def unlink(self, tid): return await self._req("POST", "/bot/unlink", tid)
    async def ask(self, tid, q, thread_id): return await self._req("POST", "/ask", tid, json={"question": q, "thread_id": thread_id})
    async def analyze(self, tid, image: bytes, q, thread_id):
        return await self._req("POST", "/analyze", tid, files={"image": ("photo.jpg", image, "image/jpeg")},
                               data={"question": q, **({"thread_id": thread_id} if thread_id else {})})
    async def history(self, tid, eq): return await self._req("GET", f"/equipment/{eq}/history", tid)
    async def tickets(self, tid, eq): return await self._req("GET", f"/equipment/{eq}/tickets", tid)
    async def draft(self, tid, eq, title, desc):
        return await self._req("POST", "/tickets/drafts", tid, json={"equipment_id": eq, "title": title, "description": desc})
    async def approve(self, tid, draft_id, chash):
        return await self._req("POST", f"/tickets/drafts/{draft_id}/approve", tid, json={"content_hash": chash})
    async def cancel(self, tid, draft_id): return await self._req("POST", f"/tickets/drafts/{draft_id}/cancel", tid)


# ---------- mise en forme (fonctions pures, testées) ----------
def esc(text: str) -> str:
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def format_answer(res: dict) -> str:
    lines = [f"<b>{STATUS_LABEL.get(res.get('status'), 'Résultat')}</b>"]
    if res.get("answer"):
        lines.append(esc(res["answer"]))
    if res.get("clarification_question"):
        lines.append("❓ " + esc(res["clarification_question"]))
    if res.get("citations"):
        lines.append("\n<b>Sources</b>")
        lines += [f"• {esc(c['document_id'])}, p. {c['page']} ({esc(c['element_id'])})" for c in res["citations"]]
    if res.get("uncertainties"):
        lines.append("\n<b>Incertitudes</b>")
        lines += ["• " + esc(u) for u in res["uncertainties"]]
    if res.get("proposed_action"):
        lines.append("\n➡️ " + esc(res["proposed_action"]))
    lines.append("\n<i>Aide documentaire : vérifiez sur place, intervention réservée à un technicien habilité.</i>")
    return "\n".join(lines)


def format_draft(d: dict) -> str:
    return (f"<b>Brouillon {esc(d['draft_id'])}</b> (en attente de votre approbation)\n"
            f"Équipement : {esc(d['equipment_id'])}\nTitre : {esc(d['title'])}\nDescription : {esc(d['description'])}\n"
            f"Empreinte : <code>{esc(d['content_hash'][:12])}</code>\n\n"
            "Rien n'est créé tant que vous n'avez pas approuvé.")


def parse_create_ticket(args_text: str) -> tuple[str, str, str]:
    parts = [p.strip() for p in args_text.split("|")]
    if len(parts) != 3 or not all(parts):
        raise ValueError("Format : /create_ticket P-101 | titre | description")
    return parts[0].upper(), parts[1], parts[2]


def draft_keyboard(draft_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton("✅ Approuver", callback_data=f"approve:{draft_id}"),
                                  InlineKeyboardButton("❌ Annuler", callback_data=f"cancel:{draft_id}")]])


# ---------- gestionnaires ----------
def api(context: ContextTypes.DEFAULT_TYPE) -> ApiClient:
    return context.application.bot_data["api"]


def thread_of(update: Update) -> None:
    """Chaque question ouvre son propre fil LangGraph (le brouillon éventuel porte l'identifiant de ce fil)."""
    return None


async def reply_error(update: Update, e: ApiError) -> None:
    msg = {401: "Compte non associé. Demandez un code sur l'application web puis tapez /start CODE.",
           403: f"Accès refusé : {e.detail}", 404: f"Introuvable : {e.detail}",
           409: f"Refusé : {e.detail}", 429: "Trop de demandes, réessayez dans une minute.",
           504: "Délai dépassé (60 s)."}.get(e.status, "Erreur du service, réessayez plus tard.")
    await update.effective_message.reply_text(msg)


def remember_draft(context, draft: dict) -> None:
    context.user_data.setdefault("drafts", {})[draft["draft_id"]] = draft["content_hash"]


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if context.args:
        try:
            who = await api(context).link(update.effective_user.id, context.args[0].strip())
            await update.message.reply_text(f"Compte associé : {who['user_id']} ({who['role']}).\n\n{HELP}")
        except ApiError as e:
            await update.message.reply_text("Code invalide ou expiré." if e.status == 400 else "Association impossible.")
        return
    await update.message.reply_text(f"Votre identifiant Telegram : {update.effective_user.id}\n"
                                    "Pour associer ce compte : code obtenu sur l'application web (/start CODE), "
                                    "ou par l'administrateur avec scripts/link_telegram.py.\n\n" + HELP)


async def help_cmd(update, context):
    await update.message.reply_text(HELP)


async def unlink(update, context):
    await api(context).unlink(update.effective_user.id)
    await update.message.reply_text("Compte Telegram dissocié.")


async def send_result(update, context, res: dict) -> None:
    await update.effective_message.reply_text(format_answer(res), parse_mode=ParseMode.HTML)
    if res.get("ticket_draft"):
        remember_draft(context, res["ticket_draft"])
        await update.effective_message.reply_text(format_draft(res["ticket_draft"]), parse_mode=ParseMode.HTML,
                                                  reply_markup=draft_keyboard(res["ticket_draft"]["draft_id"]))


async def ask(update, context):
    question = " ".join(context.args).strip()
    if not question:
        await update.message.reply_text("Écrivez la question après /ask.")
        return
    try:
        await send_result(update, context, await api(context).ask(update.effective_user.id, question, thread_of(update)))
    except ApiError as e:
        await reply_error(update, e)


async def analyze(update, context):
    context.user_data["awaiting_photo"] = True
    await update.message.reply_text("Envoyez la photo, avec votre question en légende (ex. « que signifie ce voyant orange ? »).")


async def photo(update, context):
    context.user_data.pop("awaiting_photo", None)
    file = await update.message.photo[-1].get_file()          # plus grande résolution
    data = bytes(await file.download_as_bytearray())
    question = (update.message.caption or "").strip()
    try:
        await send_result(update, context, await api(context).analyze(update.effective_user.id, data, question, thread_of(update)))
    except ApiError as e:
        await reply_error(update, e)


async def history(update, context):
    if not context.args:
        await update.message.reply_text("Format : /history P-101")
        return
    try:
        res = await api(context).history(update.effective_user.id, context.args[0].upper())
    except ApiError as e:
        return await reply_error(update, e)
    rows = res["history"]
    text = "\n".join(f"• {esc(h.get('date', '?'))} : {esc(h.get('summary') or h.get('intervention') or '')}" for h in rows) or "Aucune intervention enregistrée."
    await update.message.reply_text(f"<b>Historique {esc(res['equipment_id'])}</b>\n{text}", parse_mode=ParseMode.HTML)


async def tickets(update, context):
    if not context.args:
        await update.message.reply_text("Format : /tickets P-101")
        return
    try:
        res = await api(context).tickets(update.effective_user.id, context.args[0].upper())
    except ApiError as e:
        return await reply_error(update, e)
    text = "\n".join(f"• {esc(t.get('ticket_id') or t.get('id'))} : {esc(t['title'])}" for t in res["tickets"]) or "Aucun ticket ouvert."
    await update.message.reply_text(f"<b>Tickets ouverts {esc(res['equipment_id'])}</b>\n{text}", parse_mode=ParseMode.HTML)


async def create_ticket(update, context):
    try:
        eq, title, desc = parse_create_ticket(" ".join(context.args))
        draft = await api(context).draft(update.effective_user.id, eq, title, desc)
    except ValueError as e:
        return await update.message.reply_text(str(e))
    except ApiError as e:
        return await reply_error(update, e)
    remember_draft(context, draft)
    await update.message.reply_text(format_draft(draft), parse_mode=ParseMode.HTML, reply_markup=draft_keyboard(draft["draft_id"]))


async def _approve(update, context, draft_id: str):
    chash = context.user_data.get("drafts", {}).get(draft_id)
    if chash is None:
        return await update.effective_message.reply_text("Brouillon inconnu dans cette conversation.")
    try:
        t = await api(context).approve(update.effective_user.id, draft_id, chash)
    except ApiError as e:
        return await reply_error(update, e)
    context.user_data["drafts"].pop(draft_id, None)
    note = " (déjà créé : aucun doublon)" if t.get("duplicate") or t.get("already_existed") else ""
    await update.effective_message.reply_text(f"Ticket {t.get('ticket_id') or t.get('id')} créé{note} pour {t['equipment_id']}.")


async def _cancel(update, context, draft_id: str):
    try:
        await api(context).cancel(update.effective_user.id, draft_id)
    except ApiError as e:
        return await reply_error(update, e)
    context.user_data.get("drafts", {}).pop(draft_id, None)
    await update.effective_message.reply_text(f"Brouillon {draft_id} annulé : aucun ticket créé.")


async def approve_cmd(update, context):
    if not context.args:
        return await update.message.reply_text("Format : /approve D-xxxx")
    await _approve(update, context, context.args[0])


async def cancel_cmd(update, context):
    if not context.args:
        context.user_data.pop("awaiting_photo", None)
        return await update.message.reply_text("Opération en cours annulée. Pour un brouillon : /cancel D-xxxx")
    await _cancel(update, context, context.args[0])


async def button(update, context):
    q = update.callback_query
    await q.answer()
    action, _, draft_id = (q.data or "").partition(":")
    await q.edit_message_reply_markup(None)          # un seul clic possible
    if action == "approve":
        await _approve(update, context, draft_id)
    elif action == "cancel":
        await _cancel(update, context, draft_id)


def build_application(token: str, api_client: ApiClient) -> Application:
    app = Application.builder().token(token).build()
    app.bot_data["api"] = api_client
    for name, fn in [("start", start), ("help", help_cmd), ("ask", ask), ("analyze", analyze), ("history", history),
                     ("tickets", tickets), ("create_ticket", create_ticket), ("approve", approve_cmd),
                     ("cancel", cancel_cmd), ("unlink", unlink)]:
        app.add_handler(CommandHandler(name, fn))
    app.add_handler(MessageHandler(filters.PHOTO, photo))
    app.add_handler(CallbackQueryHandler(button))
    return app


def main() -> None:
    load_env_file()
    setup_logging()
    token = os.getenv("TELEGRAM_BOT_TOKEN", "")
    if ":" not in token:
        raise SystemExit("TELEGRAM_BOT_TOKEN absent : mettez-le dans le fichier .env (voir docs/ETAPE4.md).")
    client = ApiClient(os.getenv("MAINTIDOC_API_URL", "http://localhost:8000"), os.environ["MAINTIDOC_BOT_SECRET"])
    log.info("bot démarré (jeton non affiché)")
    build_application(token, client).run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
