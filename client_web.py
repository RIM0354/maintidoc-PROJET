"""Client web de l'étape 4 (Streamlit) : tout passe par l'API FastAPI, avec connexion et jeton JWT.

    uvicorn maintidoc.api.main:app --port 8000        # l'API (lit .env)
    streamlit run client_web.py                         # cette page ; MAINTIDOC_API_URL pour une autre adresse

Différence avec app.py (partie 1) : app.py interroge le RAG directement, sans identité. Ici, l'utilisateur se
connecte ; l'API vérifie son rôle et ses groupes à chaque demande, filtre les documents et exige l'approbation
humaine avant la création d'un ticket.
"""
import html
import os

import streamlit as st

from maintidoc.ui import theme
from maintidoc.ui.web_api import WebApiClient, WebApiError, explain

st.set_page_config(page_title="MaintiDoc · client web", page_icon="🛠️", layout="wide")
theme.inject(st)
API_URL = os.getenv("MAINTIDOC_API_URL", "http://127.0.0.1:8000")

if "api" not in st.session_state:
    st.session_state.api = WebApiClient(API_URL)
    st.session_state.me = None
    st.session_state.drafts = {}
api: WebApiClient = st.session_state.api


def show_error(e: WebApiError) -> None:
    st.error(f"{explain(e)} ({html.escape(str(e.detail))[:200]})")


def show_result(res: dict) -> None:
    status = res.get("status")
    label = {"answered": "Réponse sourcée", "needs_clarification": "Précision nécessaire",
             "abstained": "Pas de réponse sûre"}.get(status, status)
    st.markdown(f"**{label}**")
    if res.get("answer"):
        st.markdown(res["answer"])
    if res.get("clarification_question"):
        st.warning(res["clarification_question"])
    if res.get("citations"):
        st.markdown("**Sources citées**")
        for c in res["citations"]:
            st.markdown(f"- `{c['document_id']}` · page {c['page']} · élément `{c['element_id']}`")
    if res.get("visual_observations"):
        st.markdown("**Observations sur la photo** (non sourcées)")
        for o in res["visual_observations"]:
            st.markdown(f"- {o}")
    for u in res.get("uncertainties") or []:
        st.caption(f"⚠ {u}")
    if res.get("proposed_action"):
        st.info(res["proposed_action"])
    if res.get("ticket_draft"):
        d = res["ticket_draft"]
        st.session_state.drafts[d["draft_id"]] = d
    with st.expander("Versions de cette exécution"):
        st.json({"versions": res.get("versions"), "appels modèle": res.get("model_calls")})


# ------------------------------------------------------------------- connexion
with st.sidebar:
    st.header("Connexion")
    if st.session_state.me is None:
        with st.form("login"):
            user = st.text_input("Identifiant", placeholder="u-tech-pompes")
            pwd = st.text_input("Mot de passe", type="password")
            if st.form_submit_button("Se connecter"):
                try:
                    st.session_state.me = api.login(user, pwd)
                    st.rerun()
                except WebApiError as e:
                    show_error(e)
        st.caption(f"API : {API_URL}")
        st.stop()
    me = st.session_state.me
    st.success(f"{me['user_id']} · rôle {me['role']} · groupes {', '.join(me['groups'])}")
    if st.button("Associer mon compte Discord"):
        try:
            st.code(api.link_code()["code"])
            st.caption("Dans Discord : /link CODE (valable 10 min, usage unique).")
        except WebApiError as e:
            show_error(e)
    if st.button("Se déconnecter"):
        api.logout()
        st.session_state.me, st.session_state.drafts = None, {}
        st.rerun()

theme.hero(st, "Client web · API + JWT", None)
tab_q, tab_eq, tab_t = st.tabs(["Question / photo", "Historique et tickets", "Brouillons de tickets"])

with tab_q:
    q = st.text_area("Question", placeholder="Pourquoi la pompe P-101 fuit-elle au niveau de la garniture ?")
    photo = st.file_uploader("Photo (facultatif)", type=["png", "jpg", "jpeg", "webp"])
    if st.button("Envoyer", type="primary"):
        with st.spinner("Recherche dans les manuels autorisés..."):
            try:
                res = api.analyze(photo.getvalue(), q, photo.name, photo.type) if photo else api.ask(q)
                show_result(res)
            except WebApiError as e:
                show_error(e)

with tab_eq:
    eq = st.text_input("Équipement", value="P-101")
    c1, c2 = st.columns(2)
    if c1.button("Historique"):
        try:
            for i in api.history(eq):
                st.markdown(f"- **{i.get('date', '')}** {i.get('summary') or i.get('intervention', '')}")
        except WebApiError as e:
            show_error(e)
    if c2.button("Tickets ouverts"):
        try:
            tickets = api.tickets(eq)
            st.write("Aucun ticket ouvert." if not tickets else "")
            for t in tickets:
                st.markdown(f"- `{t.get('id') or t.get('ticket_id')}` {t.get('title', '')}")
        except WebApiError as e:
            show_error(e)

with tab_t:
    with st.form("draft"):
        deq = st.text_input("Équipement", value="P-101")
        title = st.text_input("Titre")
        desc = st.text_area("Description (constat)")
        if st.form_submit_button("Préparer le brouillon (ne crée rien)"):
            try:
                d = api.draft(deq, title, desc)
                st.session_state.drafts[d["draft_id"]] = d
            except WebApiError as e:
                show_error(e)
    for draft_id, d in list(st.session_state.drafts.items()):
        with st.container(border=True):
            st.markdown(f"**{html.escape(d['title'])}** · {d['equipment_id']}  \n{html.escape(d['description'])}")
            st.caption(f"Empreinte du contenu affiché : {d['content_hash'][:16]}… (l'approbation porte sur ce texte exact)")
            a, b = st.columns(2)
            if a.button("✅ Approuver", key=f"ok-{draft_id}"):
                try:
                    t = api.approve(draft_id, d["content_hash"])
                    st.success(f"Ticket {t.get('id') or t.get('ticket_id')} créé après votre approbation.")
                    st.session_state.drafts.pop(draft_id)
                except WebApiError as e:
                    show_error(e)
            if b.button("❌ Annuler", key=f"ko-{draft_id}"):
                try:
                    api.cancel(draft_id)
                    st.session_state.drafts.pop(draft_id)
                    st.rerun()
                except WebApiError as e:
                    show_error(e)
