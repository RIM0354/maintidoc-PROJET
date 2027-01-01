"""Interface Streamlit de MaintiDoc : assistant RAG agentique multimodal (thème futuriste industriel)."""
import html
from pathlib import Path

import streamlit as st

from maintidoc.agent import build_agent
from maintidoc.ingest import ingest_pdf
from maintidoc.rag import RagPipeline
from maintidoc.ui import theme

UPLOAD_DIR = Path("data/uploads")
EXAMPLES = [
    "How many attention heads does the base Transformer use?",
    "Which figure shows the Transformer architecture?",
    "What BLEU score does the big model reach on English-to-German?",
]

st.set_page_config(page_title="MaintiDoc", page_icon="🛠️", layout="wide")
theme.inject(st)
st.session_state.setdefault("messages", [])
st.session_state.setdefault("document", None)


@st.cache_resource
def get_pipeline() -> RagPipeline:
    return RagPipeline()


@st.cache_resource
def get_agent():
    return build_agent(get_pipeline())


def photo_context(photo) -> str:
    """Photo jointe (panneau, voyant...) : le modèle vision la décrit et CLIP cherche les figures
    du document qui lui ressemblent ; les deux enrichissent la question."""
    from maintidoc.images import describe_image, photo_hint, search_similar_images  # import tardif : modèles lourds

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    path = UPLOAD_DIR / photo.name
    path.write_bytes(photo.getvalue())
    return photo_hint(describe_image(str(path)), search_similar_images(str(path)))


def clean_table(text: str) -> str:
    """Tableau Markdown extrait du PDF : les retours à la ligne des cellules deviennent « / »."""
    return text.replace("<br>", " / ")


def render_multimodal(sources, cited) -> None:
    """Réponse multimodale : images et tableaux cités dans la réponse, avec leur page source."""
    images = [s for s in cited if s.type == "image" and s.image_path and Path(s.image_path).exists()]
    tables = [s for s in cited if s.type == "table"]
    if images:
        st.markdown("###### Images pertinentes")
        cols = st.columns(min(len(images), 3))
        for col, s in zip(cols * 3, images):
            col.image(s.image_path, caption=f"[{s.ref}] page {s.page} · {s.caption or 'image'}")
    for s in tables:
        st.markdown(f"###### Tableau pertinent [{s.ref}] · page {s.page}")
        st.markdown(clean_table(s.text))
    if sources:
        st.markdown("###### Sources")
    for s in sources:
        score = f" · score {s.score:.2f}" if s.score is not None else ""
        with st.expander(f"[{s.ref}] page {s.page} · {s.type}{score}"):
            st.markdown(f'<span class="mdoc-badge b-{s.type}">{s.type}</span>', unsafe_allow_html=True)
            if s.image_path and Path(s.image_path).exists():
                st.image(s.image_path)
            if s.type == "table":
                st.markdown(clean_table(s.text))
            else:
                st.markdown(f'<div class="mdoc-src">{html.escape(s.text[:900])}</div>', unsafe_allow_html=True)


with st.sidebar:
    st.header("Document")
    uploaded = st.file_uploader("PDF technique", type="pdf")
    with_images = st.toggle("Analyser les images (CLIP + descriptions)", value=True)
    if uploaded and st.button("Indexer le document", use_container_width=True):
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        path = UPLOAD_DIR / uploaded.name
        path.write_bytes(uploaded.getvalue())
        with st.spinner("Extraction, embeddings et indexation..."):
            counts = ingest_pdf(path, with_images)
        st.session_state["document"] = uploaded.name
        st.success(f"Indexé : {counts}")

    st.header("Assistant")
    agent_mode = st.toggle("Mode agent (LangChain)", value=True,
                           help="L'agent choisit lui-même ses outils : recherche texte/tableaux ou images.")
    photo = st.file_uploader("Photo à analyser (optionnel)", type=["png", "jpg", "jpeg"],
                             help="Ex. photo d'un panneau de commande : elle est décrite, comparée aux figures du document (CLIP) puis jointe à votre question.")
    if st.button("Nouvelle conversation", use_container_width=True):
        st.session_state["messages"] = []
        st.rerun()

theme.hero(st, "Agent" if agent_mode else "RAG", st.session_state["document"])

if not st.session_state["messages"]:
    st.markdown("##### Essayez une question")
    cols = st.columns(len(EXAMPLES))
    for col, example in zip(cols, EXAMPLES):
        if col.button(example, key=example, use_container_width=True):
            st.session_state["pending"] = example
            st.rerun()

for m in st.session_state["messages"]:
    with st.chat_message(m["role"], avatar="🤖" if m["role"] == "assistant" else "🧑‍🔧"):
        st.markdown(m["content"])
        if m.get("photo"):
            st.image(m["photo"], width=240)
        render_multimodal(m.get("sources", []), m.get("cited", []))

question = st.chat_input("Posez votre question technique...") or st.session_state.pop("pending", None)
if question:
    entry = {"role": "user", "content": question}
    full_question = question
    if photo:
        with st.spinner("Analyse de la photo..."):
            full_question = f"{question}\n\n{photo_context(photo)}"
        entry["photo"] = str(UPLOAD_DIR / photo.name)
    st.session_state["messages"].append(entry)
    with st.chat_message("user", avatar="🧑‍🔧"):
        st.markdown(question)
        if entry.get("photo"):
            st.image(entry["photo"], width=240)
    with st.chat_message("assistant", avatar="🤖"):
        with st.spinner("L'agent consulte l'index..." if agent_mode else "Recherche et génération..."):
            if agent_mode:
                result = get_agent().ask(full_question, thread_id="streamlit")
            else:
                result = get_pipeline().answer(full_question)
        reply = {"role": "assistant", "content": result.text, "sources": result.sources, "cited": result.cited()}
        st.markdown(reply["content"])
        render_multimodal(reply["sources"], reply["cited"])
    st.session_state["messages"].append(reply)

st.markdown('<div class="mdoc-foot">MaintiDoc ne pilote aucun équipement et ne remplace pas un technicien habilité. '
            "La création d'un ticket nécessite une validation humaine.</div>", unsafe_allow_html=True)
