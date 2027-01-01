"""Évaluation de la partie 1 : pose une série de questions au RAG et à l'agent, et enregistre
les vraies réponses, les sources citées et le temps de réponse.

Prérequis : docker compose up -d, Ollama (qwen2.5:3b, qwen2.5vl:3b), PDF indexé
(scripts/index_pdf.py puis scripts/index_images.py).

    python scripts/evaluate.py                 # RAG + agent + photo
    python scripts/evaluate.py --sans-agent    # plus rapide sur CPU

Résultats : docs/resultats_evaluation.md (lisible) et docs/resultats_evaluation.json (brut).
"""
import argparse
import json
import platform
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from langchain_core.messages import AIMessage  # noqa: E402

from maintidoc.agent import build_agent  # noqa: E402
from maintidoc.rag import LLM_MODEL, RagPipeline  # noqa: E402

# (question, page(s) où se trouve la bonne réponse dans l'article, réponse attendue)
QUESTIONS = [
    ("How many attention heads does the base Transformer use?", [5], "8 têtes (h = 8)"),
    ("What BLEU score does the big model reach on English-to-German?", [8], "28.4 BLEU (Table 2)"),
    ("Which figure shows the Transformer architecture?", [3], "Figure 1, page 3"),
    ("What is the complexity per layer of self-attention compared to recurrent layers?", [6],
     "O(n²·d) contre O(n·d²) (Table 1)"),
    ("How long was the big model trained, and on what hardware?", [7], "3,5 jours sur 8 GPU P100"),
    ("Quelle est la dimension d_model du modèle de base ?", [3, 5], "512"),
    ("What is the recommended oil change interval for a hydraulic pump?", [], "absent du document : doit le dire"),
]
PHOTO = ("data/images/page03_img1.png", "What does this diagram show? Which part of the document describes it?")


def sources_json(ans):
    return [{"ref": x.ref, "page": x.page, "type": x.type, "score": round(x.score or 0, 3),
             "image": x.image_path, "legende": x.caption} for x in ans.sources]


def run_rag(pipeline, question):
    t = time.perf_counter()
    ans = pipeline.answer(question)
    return {"reponse": ans.text, "duree_s": round(time.perf_counter() - t, 1),
            "sources": sources_json(ans), "citees": [x.ref for x in ans.cited()]}


def run_agent(agent, question, thread_id):
    t = time.perf_counter()
    ans = agent.ask(question, thread_id)
    duree = round(time.perf_counter() - t, 1)
    msgs = agent.graph.get_state({"configurable": {"thread_id": thread_id}}).values["messages"]
    calls = [{"outil": c["name"], "requete": c["args"].get("query")}
             for m in msgs if isinstance(m, AIMessage) for c in m.tool_calls]
    return {"reponse": ans.text, "duree_s": duree, "outils_appeles": calls,
            "sources": sources_json(ans), "citees": [x.ref for x in ans.cited()]}


SHORT = {"text": "txt", "table": "tab", "image": "img"}


def cited_media(r):
    """Images et tableaux cités : ce que l'interface affiche sous la réponse."""
    items = [f"{x['type']} p. {x['page']}" + (f" ({x['legende'][:50]})" if x["legende"] else "")
             for x in r["sources"] if x["ref"] in r["citees"] and x["type"] in ("image", "table")]
    return ", ".join(items) or "aucun"


def to_markdown(res):
    lines = [f"# Résultats d'évaluation (exécution réelle du {res['date']})", "",
             f"Machine : {res['machine']} · LLM : `{res['llm']}` · embeddings : `BAAI/bge-small-en-v1.5`", "",
             "Ce fichier est produit par `python scripts/evaluate.py` : les réponses ne sont pas retouchées.", ""]
    for i, q in enumerate(res["questions"], 1):
        lines += [f"## Q{i}. {q['question']}", "",
                  f"Réponse attendue : {q['attendu']} (page(s) {q['pages_attendues'] or 'aucune'})", ""]
        if "rag" in q:
            r = q["rag"]
            pages = " ".join(f"{SHORT[s['type']]}{s['page']}" for s in r["sources"])
            found = {s["page"] for s in r["sources"]}
            ok = "oui" if found & set(q["pages_attendues"]) else ("—" if not q["pages_attendues"] else "non")
            lines += [f"**RAG** ({r['duree_s']} s) · sources récupérées (txt/tab/img + page) "
                      f"{pages} · bonne page trouvée : {ok} · images/tableaux cités : {cited_media(r)}", "",
                      "> " + r["reponse"].replace("\n", "\n> "), ""]
        if "agent" in q:
            a = q["agent"]
            outils = ", ".join(f"{c['outil']}({c['requete']!r})" for c in a["outils_appeles"]) or "aucun"
            lines += [f"**Agent** ({a['duree_s']} s) · outils : {outils} · images/tableaux cités : {cited_media(a)}", "",
                      "> " + a["reponse"].replace("\n", "\n> "), ""]
        if "erreur" in q:
            lines += [f"Erreur : `{q['erreur']}`", ""]
    if res.get("photo"):
        p = res["photo"]
        lines += ["## Photo jointe", "", f"Image : `{p['image']}` · question : {p['question']}", "",
                  f"Description par le modèle vision ({p['duree_description_s']} s) :", "",
                  "> " + p["description"].replace("\n", "\n> "), "",
                  f"Figures proches selon CLIP (image -> image) : {p['images_proches_clip']}", "",
                  f"Réponse RAG ({p['rag']['duree_s']} s), pages {[s['page'] for s in p['rag']['sources']]} :", "",
                  "> " + p["rag"]["reponse"].replace("\n", "\n> "), ""]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sans-agent", action="store_true")
    parser.add_argument("--sans-photo", action="store_true")
    args = parser.parse_args()

    pipeline = RagPipeline()
    agent = None if args.sans_agent else build_agent(pipeline)
    res = {"date": datetime.now().strftime("%Y-%m-%d %H:%M"), "llm": LLM_MODEL,
           "machine": f"{platform.system()} {platform.machine()}, {platform.processor() or 'CPU'}", "questions": []}
    for i, (question, pages, attendu) in enumerate(QUESTIONS, 1):
        print(f"[{i}/{len(QUESTIONS)}] {question}", flush=True)
        q = {"question": question, "pages_attendues": pages, "attendu": attendu}
        try:
            q["rag"] = run_rag(pipeline, question)
            if agent:
                q["agent"] = run_agent(agent, question, thread_id=f"eval-{i}")
        except Exception as e:  # on garde la trace de l'échec plutôt que d'arrêter toute l'évaluation
            q["erreur"] = f"{type(e).__name__}: {e}"
        res["questions"].append(q)

    if not args.sans_photo and (ROOT / PHOTO[0]).exists():
        from maintidoc.images import describe_image, photo_hint, search_similar_images

        print("[photo] description + CLIP + RAG", flush=True)
        path = str(ROOT / PHOTO[0])
        t = time.perf_counter()
        desc = describe_image(path)
        similar = search_similar_images(path)
        res["photo"] = {"image": PHOTO[0], "question": PHOTO[1], "description": desc,
                        "duree_description_s": round(time.perf_counter() - t, 1),
                        "images_proches_clip": [{"page": m["page"], "legende": m.get("caption", ""),
                                                 "similarite": round(sc, 3)} for sc, m in similar],
                        "rag": run_rag(pipeline, f"{PHOTO[1]}\n\n{photo_hint(desc, similar)}")}

    out = ROOT / "docs"
    out.mkdir(exist_ok=True)
    (out / "resultats_evaluation.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "resultats_evaluation.md").write_text(to_markdown(res), encoding="utf-8")
    print("Écrit : docs/resultats_evaluation.md")


if __name__ == "__main__":
    main()
