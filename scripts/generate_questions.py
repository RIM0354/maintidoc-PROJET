"""Étape 2 (L2.3) : génère des CANDIDATS d'exemples (question, passage pertinent, négatifs difficiles).

Un LLM local (Qwen via Ollama) lit un passage et écrit une question en français à laquelle ce passage
répond. Ces exemples ne sont PAS vérifiés : ils ont le statut "a_relire" tant que rim ne les a pas
validés dans scripts/review_triplets.py.

    python scripts/generate_questions.py --n 1200          # ~10 s par question sur le CPU de rim
    python scripts/generate_questions.py --n 20 --dry-run  # essai rapide

Sortie : data/triplets/candidats.jsonl (reprise automatique si on relance : les passages déjà traités
sont sautés).
"""
import argparse
import json
import os
import random
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from finetune.dataset import BM25, hard_negatives, split_documents  # noqa: E402

PASSAGES = ROOT / "data" / "corpus" / "passages.jsonl"
OUT = ROOT / "data" / "triplets" / "candidats.jsonl"
MODEL = os.getenv("QGEN_MODEL", os.getenv("LLM_MODEL", "qwen2.5:3b"))
PROMPT_VERSION = "qgen_v1"
PROMPT = """Tu prépares un jeu d'évaluation pour un assistant de maintenance industrielle.
Voici un extrait d'un document technique ({equipment}) :
---
{text}
---
Écris UNE question précise, en français, telle qu'un technicien de maintenance la poserait,
à laquelle cet extrait répond clairement. La question doit se comprendre sans voir l'extrait
(ne dis pas « selon l'extrait », « ce document » ou « ci-dessus »). Si l'extrait ne contient
aucune information utile à la maintenance (sommaire, mentions légales, adresse), réponds "AUCUNE".
Réponds uniquement en JSON : {{"question": "...", "reponse_courte": "..."}}"""


def ask_llm(text: str, equipment: str) -> dict | None:
    import ollama

    resp = ollama.chat(model=MODEL, format="json", options={"temperature": 0.3},
                       messages=[{"role": "user", "content": PROMPT.format(text=text[:2500], equipment=equipment)}])
    try:
        data = json.loads(resp["message"]["content"])
    except json.JSONDecodeError:
        return None
    q = (data.get("question") or "").strip()
    if not q or "AUCUNE" in q.upper() or len(q) < 15:
        return None
    return {"question": q, "reponse_courte": (data.get("reponse_courte") or "").strip()}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=1200, help="nombre de passages à essayer")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--dry-run", action="store_true", help="n'écrit rien, affiche seulement")
    args = ap.parse_args()

    passages = [json.loads(line) for line in open(PASSAGES, encoding="utf-8")]
    bm25 = BM25([p["text"] for p in passages])
    by_family = defaultdict(set)
    for p in passages:
        by_family[p["equipment_type"]].add(p["document_id"])
    split = split_documents({k: sorted(v) for k, v in by_family.items()})

    OUT.parent.mkdir(parents=True, exist_ok=True)
    done = set()
    if OUT.exists():
        done = {json.loads(line)["positive_id"] for line in open(OUT, encoding="utf-8")}
    order = list(range(len(passages)))
    random.Random(args.seed).shuffle(order)
    # Équilibre entre documents : on prend les passages à tour de rôle par document
    per_doc = defaultdict(list)
    for i in order:
        per_doc[passages[i]["document_id"]].append(i)
    lists = list(per_doc.values())
    queue = [v[k] for k in range(max(map(len, lists))) for v in lists if k < len(v)]

    kept = tried = 0
    t0 = time.perf_counter()
    out = None if args.dry_run else open(OUT, "a", encoding="utf-8")
    for i in queue:
        if tried >= args.n:
            break
        p = passages[i]
        if p["element_id"] in done:
            continue
        tried += 1
        gen = ask_llm(p["text"], p["equipment_type"])
        if gen is None:
            continue
        hits = [j for j, _ in bm25.search(gen["question"], top_k=20)]
        if i not in hits:  # filtre InPars : la question doit retrouver son passage
            continue
        negs = hard_negatives(bm25, passages, gen["question"], i, n=3)
        rec = {"id": f"q{len(done) + kept + 1:05d}", **gen, "positive_id": p["element_id"],
               "negative_ids": [passages[j]["element_id"] for j in negs],
               "bm25_rank_positive": hits.index(i) + 1, "document_id": p["document_id"],
               "equipment_type": p["equipment_type"], "split": split[p["document_id"]],
               "statut": "a_relire", "generateur": f"{MODEL} / {PROMPT_VERSION}"}
        kept += 1
        if out:
            out.write(json.dumps(rec, ensure_ascii=False) + "\n")
            out.flush()
        else:
            print(json.dumps(rec, ensure_ascii=False))
        if tried % 25 == 0:
            print(f"{tried} passages essayés, {kept} gardés, {time.perf_counter() - t0:.0f} s")
    print(f"Terminé : {tried} passages essayés, {kept} candidats gardés ({time.perf_counter() - t0:.0f} s) -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
