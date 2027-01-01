"""Relecture humaine des exemples du reranker (interface Streamlit).

    streamlit run scripts/review_triplets.py

Pour chaque candidat : la question, le passage censé y répondre, et les négatifs difficiles.
rim choisit : Valider / Corriger la question / Rejeter, et signale un négatif qui répond en fait
aussi à la question (faux négatif, retiré des négatifs). Chaque décision est enregistrée aussitôt dans
finetune/relectures.jsonl (versionné dans Git : identifiants et questions seulement, pas le texte
des documents). Seuls les exemples "valide" ou "corrige" comptent comme vérifiés.
"""
import json
import sys
from datetime import datetime
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from finetune.dataset import allowed_documents, doc_of, split_of  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PASSAGES = ROOT / "data" / "corpus" / "passages.jsonl"
CANDIDATES = ROOT / "data" / "triplets" / "candidats.jsonl"
REVIEWS = ROOT / "finetune" / "relectures.jsonl"


@st.cache_data
def load_passages():
    return {p["element_id"]: p for p in map(json.loads, open(PASSAGES, encoding="utf-8"))}


def load_reviews() -> dict:
    if not REVIEWS.exists():
        return {}
    return {r["id"]: r for r in map(json.loads, open(REVIEWS, encoding="utf-8"))}  # la dernière décision gagne


def save(rec: dict):
    REVIEWS.parent.mkdir(parents=True, exist_ok=True)
    with open(REVIEWS, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


st.set_page_config(page_title="Relecture MaintiDoc", layout="wide")
passages = load_passages()
allowed = allowed_documents(ROOT / "corpus" / "manifest.csv")
cands = []
for c in map(json.loads, open(CANDIDATES, encoding="utf-8")):
    # seulement les documents encore dans le corpus, et présents dans passages.jsonl
    if doc_of(c["positive_id"]) not in allowed or c["positive_id"] not in passages:
        continue
    c["negative_ids"] = [n for n in c["negative_ids"] if doc_of(n) in allowed and n in passages]
    c["split"] = split_of(doc_of(c["positive_id"]))
    if c["negative_ids"]:
        cands.append(c)
reviews = load_reviews()
split_filter = st.sidebar.radio("Jeu", ["test d'abord", "tous"], index=0)
order = sorted(cands, key=lambda c: (c["split"] != "test", c["id"])) if split_filter == "test d'abord" else cands
todo = [c for c in order if c["id"] not in reviews]
n_ok = sum(r["decision"] in ("valide", "corrige") for r in reviews.values())
st.sidebar.metric("Relus", f"{len(reviews)} / {len(cands)}")
st.sidebar.metric("Vérifiés (validés ou corrigés)", n_ok)
st.sidebar.caption("Critère : le passage VERT répond-il vraiment et complètement à la question ? "
                   "Une question vague ou qui cite « le document » est à rejeter ou à corriger.")
if not todo:
    st.success("Tous les candidats sont relus.")
    sys.exit(0)

c = todo[0]
pos = passages[c["positive_id"]]
st.subheader(f"{c['id']} · {c['split']} · {c['equipment_type']}")
question = st.text_area("Question (modifiable)", c["question"], key=f"q_{c['id']}")
st.caption(f"Réponse courte proposée par le LLM : {c.get('reponse_courte', '')}")
st.markdown(f"**Passage pertinent** : {pos['document_id']}, page {pos['page']} ({pos['type']})")
st.success(pos["text"])
false_neg = []
for j, nid in enumerate(c["negative_ids"]):
    neg = passages[nid]
    with st.expander(f"Négatif {j + 1} : {neg['document_id']}, page {neg['page']}"):
        st.write(neg["text"])
        if st.checkbox("Ce passage répond AUSSI à la question (faux négatif)", key=f"fn_{c['id']}_{j}"):
            false_neg.append(nid)

col1, col2, col3 = st.columns(3)
decision = None
if col1.button("✅ Valider", use_container_width=True):
    decision = "corrige" if question.strip() != c["question"] else "valide"
if col2.button("✏️ Enregistrer la correction", use_container_width=True):
    decision = "corrige"
if col3.button("❌ Rejeter", use_container_width=True):
    decision = "rejete"
if decision:
    save({"id": c["id"], "decision": decision, "question": question.strip(), "positive_id": c["positive_id"],
          "negative_ids": [n for n in c["negative_ids"] if n not in false_neg], "faux_negatifs": false_neg,
          "split": c["split"], "relu_par": "rim", "date": datetime.now().isoformat(timespec="seconds")})
    st.rerun()
