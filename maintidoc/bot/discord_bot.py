"""Bot Discord de MaintiDoc (étape 4, livrable L4.1), avec discord.py et des commandes slash.

Comme le bot Telegram, il ne décide de rien : il relaie les demandes à l'API FastAPI, qui vérifie
l'identité et les droits. Il s'authentifie avec MAINTIDOC_BOT_SECRET et transmet l'identifiant Discord
de l'auteur ; un compte Discord non associé n'a accès à rien.

Choix de sécurité :
- commandes slash uniquement : pas besoin de l'intention privilégiée « Message Content », le bot ne lit
  aucun message du salon ;
- réponses éphémères (visibles seulement par la personne qui a tapé la commande) ;
- invitation avec la permission 0 (aucune) : les réponses aux commandes slash n'en demandent pas.

Commandes : /start /link /ask /analyze /history /tickets /create_ticket /approve /cancel /unlink
Lancement : python -m maintidoc.bot.discord_bot   (DISCORD_BOT_TOKEN lu dans .env, jamais affiché)
"""
from __future__ import annotations

import asyncio
import logging
import os
from dataclasses import dataclass

import discord
from discord import app_commands

from maintidoc.api.security import MAX_IMAGE_BYTES, REQUEST_TIMEOUT_S, load_env_file, setup_logging
from maintidoc.bot.telegram_bot import STATUS_LABEL, ApiClient, ApiError

log = logging.getLogger("maintidoc.discord")

HELP = (
    "**MaintiDoc** : assistant documentaire de maintenance (aide à la décision, ne pilote aucune machine).\n"
    "`/link code` associer votre compte · `/ask` question · `/analyze` photo + question\n"
    "`/history P-101` · `/tickets P-101` · `/create_ticket` préparer un brouillon\n"
    "`/approve D-xxxx` créer le ticket après relecture · `/cancel D-xxxx` annuler · `/unlink` dissocier"
)
LIMIT = 1900   # Discord refuse les messages de plus de 2 000 caractères
WAIT_NOTICE_S = 8   # au-delà, un message d'attente prévient que le modèle tourne sur processeur
WAIT_NOTICE = ("⏳ Recherche dans les documents et génération en cours. Le modèle tourne sur le processeur : "
               "cela peut prendre jusqu'à {budget} s.")


def md(text) -> str:
    """Neutralise la mise en forme Discord, les liens masqués et les mentions (@everyone...) d'un texte
    venant des documents ou de l'API."""
    from discord.utils import escape_markdown, escape_mentions

    return escape_mentions(escape_markdown(str(text))).replace("](", "]\\(")


def format_answer(res: dict) -> str:
    lines = [f"**{STATUS_LABEL.get(res.get('status'), 'Résultat')}**"]
    if res.get("answer"):
        lines.append(md(res["answer"]))
    if res.get("clarification_question"):
        lines.append("❓ " + md(res["clarification_question"]))
    if res.get("citations"):
        lines.append("\n**Sources**")
        lines += [f"• {md(c['document_id'])}, p. {c['page']} ({md(c['element_id'])})" for c in res["citations"]]
    if res.get("uncertainties"):
        lines.append("\n**Incertitudes**")
        lines += ["• " + md(u) for u in res["uncertainties"]]
    if res.get("proposed_action"):
        lines.append("\n➡️ " + md(res["proposed_action"]))
    lines.append("\n*Aide documentaire : vérifiez sur place, intervention réservée à un technicien habilité.*")
    text = "\n".join(lines)
    return text if len(text) <= LIMIT else text[:LIMIT] + "…"


def format_draft(d: dict) -> str:
    return (f"**Brouillon {md(d['draft_id'])}** (en attente de votre approbation)\n"
            f"Équipement : {md(d['equipment_id'])}\nTitre : {md(d['title'])}\nDescription : {md(d['description'])}\n"
            f"Empreinte : `{d['content_hash'][:12]}`\n\nRien n'est créé tant que vous n'avez pas approuvé.")[:LIMIT]


ERRORS = {401: "Compte non associé. Tapez /start pour voir votre identifiant, puis /link CODE.",
          429: "Trop de demandes, réessayez dans une minute.", 504: "Délai dépassé (60 s)."}


def error_text(e: ApiError) -> str:
    if e.status in ERRORS:
        return ERRORS[e.status]
    prefix = {403: "Accès refusé", 404: "Introuvable", 409: "Refusé", 422: "Demande invalide"}.get(e.status)
    return f"{prefix} : {md(e.detail)}" if prefix else "Erreur du service, réessayez plus tard."


@dataclass
class Reply:
    text: str
    draft: dict | None = None        # si présent, le bot affiche les boutons Approuver / Annuler


class Handlers:
    """Logique des commandes, sans Discord : testée directement contre l'API (tests/test_discord_bot.py)."""

    def __init__(self, api: ApiClient):
        self.api = api
        self.drafts: dict[int, dict[str, str]] = {}      # utilisateur Discord -> {brouillon: empreinte affichée}

    def _remember(self, uid: int, draft: dict) -> None:
        self.drafts.setdefault(uid, {})[draft["draft_id"]] = draft["content_hash"]

    async def start(self, uid: int) -> Reply:
        return Reply(f"Votre identifiant Discord : `{uid}`\n"
                     "Pour associer ce compte : `/link CODE` (code obtenu sur l'application web), "
                     "ou par l'administrateur avec `scripts/link_account.py`.\n\n" + HELP)

    async def link(self, uid: int, code: str) -> Reply:
        try:
            who = await self.api.link(uid, code.strip())
        except ApiError as e:
            return Reply("Code invalide ou expiré." if e.status == 400 else "Association impossible.")
        return Reply(f"Compte associé : {md(who['user_id'])} ({md(who['role'])}).")

    async def unlink(self, uid: int) -> Reply:
        await self.api.unlink(uid)
        return Reply("Compte Discord dissocié.")

    async def _answer(self, uid: int, coro) -> Reply:
        try:
            res = await coro
        except ApiError as e:
            return Reply(error_text(e))
        if res.get("ticket_draft"):
            self._remember(uid, res["ticket_draft"])
            return Reply(format_answer(res) + "\n\n" + format_draft(res["ticket_draft"]), res["ticket_draft"])
        return Reply(format_answer(res))

    async def ask(self, uid: int, question: str) -> Reply:
        if not question.strip():
            return Reply("Écrivez une question.")
        return await self._answer(uid, self.api.ask(uid, question, None))

    async def analyze(self, uid: int, image: bytes, question: str) -> Reply:
        return await self._answer(uid, self.api.analyze(uid, image, question, None))

    async def history(self, uid: int, equipment: str) -> Reply:
        try:
            res = await self.api.history(uid, equipment.strip().upper())
        except ApiError as e:
            return Reply(error_text(e))
        rows = "\n".join(f"• {md(h.get('date', '?'))} : {md(h.get('summary') or h.get('intervention') or '')}"
                         for h in res["history"]) or "Aucune intervention enregistrée."
        return Reply(f"**Historique {md(res['equipment_id'])}**\n{rows}"[:LIMIT])

    async def tickets(self, uid: int, equipment: str) -> Reply:
        try:
            res = await self.api.tickets(uid, equipment.strip().upper())
        except ApiError as e:
            return Reply(error_text(e))
        rows = "\n".join(f"• {md(t.get('ticket_id') or t.get('id'))} : {md(t['title'])}" for t in res["tickets"]) \
            or "Aucun ticket ouvert."
        return Reply(f"**Tickets ouverts {md(res['equipment_id'])}**\n{rows}"[:LIMIT])

    async def create_ticket(self, uid: int, equipment: str, title: str, description: str) -> Reply:
        try:
            draft = await self.api.draft(uid, equipment.strip().upper(), title.strip(), description.strip())
        except ApiError as e:
            return Reply(error_text(e))
        self._remember(uid, draft)
        return Reply(format_draft(draft), draft)

    async def approve(self, uid: int, draft_id: str) -> Reply:
        chash = self.drafts.get(uid, {}).get(draft_id)
        if chash is None:
            return Reply("Brouillon inconnu : il doit avoir été affiché pour vous dans cette session du bot.")
        try:
            t = await self.api.approve(uid, draft_id, chash)
        except ApiError as e:
            return Reply(error_text(e))
        self.drafts[uid].pop(draft_id, None)
        note = " (déjà créé : aucun doublon)" if t.get("duplicate") or t.get("already_existed") else ""
        return Reply(f"✅ Ticket {md(t.get('ticket_id') or t.get('id'))} créé{note} pour {md(t['equipment_id'])}.")

    async def cancel(self, uid: int, draft_id: str) -> Reply:
        try:
            await self.api.cancel(uid, draft_id)
        except ApiError as e:
            return Reply(error_text(e))
        self.drafts.get(uid, {}).pop(draft_id, None)
        return Reply(f"❌ Brouillon {md(draft_id)} annulé : aucun ticket créé.")


# ----------------------------------------------------------------------------------------------
# Partie Discord (non testable sans serveur Discord : testée à la main, voir docs/ETAPE4.md)
# ----------------------------------------------------------------------------------------------
def build_client(handlers: Handlers):
    intents = discord.Intents.none()
    intents.guilds = True                      # aucune intention privilégiée (pas de lecture des messages)
    client = discord.Client(intents=intents)
    tree = app_commands.CommandTree(client)
    client.tree = tree

    class DraftView(discord.ui.View):
        def __init__(self, draft_id: str, author_id: int):
            super().__init__(timeout=900)
            self.draft_id, self.author_id = draft_id, author_id

        async def interaction_check(self, interaction: discord.Interaction) -> bool:
            if interaction.user.id != self.author_id:   # l'API revérifie de toute façon
                await interaction.response.send_message("Ce brouillon n'est pas le vôtre.", ephemeral=True)
                return False
            return True

        async def _done(self, interaction, reply: Reply):
            for item in self.children:
                item.disabled = True                      # un seul clic possible
            await interaction.response.edit_message(view=self)
            await interaction.followup.send(reply.text, ephemeral=True)
            self.stop()

        @discord.ui.button(label="Approuver", style=discord.ButtonStyle.success, emoji="✅")
        async def approve(self, interaction: discord.Interaction, _button):
            await self._done(interaction, await handlers.approve(interaction.user.id, self.draft_id))

        @discord.ui.button(label="Annuler", style=discord.ButtonStyle.danger, emoji="❌")
        async def cancel(self, interaction: discord.Interaction, _button):
            await self._done(interaction, await handlers.cancel(interaction.user.id, self.draft_id))

    async def send(interaction: discord.Interaction, reply: Reply):
        view = DraftView(reply.draft["draft_id"], interaction.user.id) if reply.draft else discord.utils.MISSING
        await interaction.followup.send(reply.text, ephemeral=True, view=view)

    async def patient(interaction: discord.Interaction, coro) -> Reply:
        """Attend la réponse ; si elle tarde, envoie une seule fois un message d'attente (le jeton d'interaction
        Discord reste valable 15 min)."""
        task = asyncio.ensure_future(coro)
        done, _ = await asyncio.wait({task}, timeout=WAIT_NOTICE_S)
        if not done:
            await interaction.followup.send(WAIT_NOTICE.format(budget=int(REQUEST_TIMEOUT_S)), ephemeral=True)
        return await task

    async def run(interaction: discord.Interaction, coro):
        await interaction.response.defer(ephemeral=True, thinking=True)   # le workflow peut dépasser 3 s
        await send(interaction, await patient(interaction, coro))

    @tree.command(name="start", description="Aide et identifiant Discord")
    async def start(interaction: discord.Interaction):
        await run(interaction, handlers.start(interaction.user.id))

    @tree.command(name="link", description="Associer votre compte avec un code")
    @app_commands.describe(code="Code à 8 chiffres obtenu sur l'application web")
    async def link(interaction: discord.Interaction, code: str):
        await run(interaction, handlers.link(interaction.user.id, code))

    @tree.command(name="unlink", description="Dissocier ce compte Discord")
    async def unlink(interaction: discord.Interaction):
        await run(interaction, handlers.unlink(interaction.user.id))

    @tree.command(name="ask", description="Question technique, réponse avec sources")
    async def ask(interaction: discord.Interaction, question: str):
        await run(interaction, handlers.ask(interaction.user.id, question))

    @tree.command(name="analyze", description="Analyser une photo d'équipement")
    @app_commands.describe(photo="Photo (PNG, JPEG ou WEBP, 8 Mo max)", question="Votre question sur la photo")
    async def analyze(interaction: discord.Interaction, photo: discord.Attachment, question: str = ""):
        if photo.size > MAX_IMAGE_BYTES or not (photo.content_type or "").startswith("image/"):
            await interaction.response.send_message("Envoyez une image PNG, JPEG ou WEBP de 8 Mo au plus.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        data = await photo.read()
        await send(interaction, await patient(interaction, handlers.analyze(interaction.user.id, data, question)))

    @tree.command(name="history", description="Dernières interventions sur un équipement")
    async def history(interaction: discord.Interaction, equipement: str):
        await run(interaction, handlers.history(interaction.user.id, equipement))

    @tree.command(name="tickets", description="Tickets ouverts sur un équipement")
    async def tickets(interaction: discord.Interaction, equipement: str):
        await run(interaction, handlers.tickets(interaction.user.id, equipement))

    @tree.command(name="create_ticket", description="Préparer un brouillon de ticket (rien n'est créé sans approbation)")
    async def create_ticket(interaction: discord.Interaction, equipement: str, titre: str, description: str):
        await run(interaction, handlers.create_ticket(interaction.user.id, equipement, titre, description))

    @tree.command(name="approve", description="Approuver un brouillon : création effective du ticket")
    async def approve(interaction: discord.Interaction, brouillon: str):
        await run(interaction, handlers.approve(interaction.user.id, brouillon))

    @tree.command(name="cancel", description="Annuler un brouillon")
    async def cancel(interaction: discord.Interaction, brouillon: str):
        await run(interaction, handlers.cancel(interaction.user.id, brouillon))

    async def sync(guild):
        # commandes publiées serveur par serveur : visibles tout de suite (la publication globale prend jusqu'à 1 h)
        tree.copy_global_to(guild=guild)
        await tree.sync(guild=guild)

    @client.event
    async def on_ready():
        for guild in client.guilds:
            await sync(guild)
        log.info("bot Discord prêt sur %d serveur(s) (jeton non affiché)", len(client.guilds))

    @client.event
    async def on_guild_join(guild):
        await sync(guild)
        log.info("bot ajouté à un serveur : commandes publiées (%d serveur(s))", len(client.guilds))

    return client


def main() -> None:
    load_env_file()
    setup_logging()
    token = os.getenv("DISCORD_BOT_TOKEN", "")
    if token.count(".") != 2:
        raise SystemExit("DISCORD_BOT_TOKEN absent : mettez-le dans le fichier .env (voir docs/ETAPE4.md).")
    api = ApiClient(os.getenv("MAINTIDOC_API_URL", "http://localhost:8000"), os.environ["MAINTIDOC_BOT_SECRET"],
                    platform="discord")
    build_client(Handlers(api)).run(token, log_handler=None)   # log_handler=None : garde nos journaux filtrés


if __name__ == "__main__":
    main()
