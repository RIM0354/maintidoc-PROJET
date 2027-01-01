"""Étape 2 (L2.5) : compare la recherche SANS reranker, avec le reranker D'ORIGINE et avec le reranker ADAPTÉ.

    python scripts/eval_reranker.py --adapte models/reranker-maintidoc-v1
    python scripts/eval_reranker.py --sans-dense      # plus rapide sur CPU (BM25 seul avant fusion)

Sur les questions de TEST vérifiées (documents jamais vus à l'entraînement) :
    bm25            recherche lexicale seule
    dense           BGE-M3 (multilingue) seul
    rrf             fusion RRF de bm25 + dense            -> « sans reranker »
    rrf+origine     les 20 premiers de rrf reclassés par bge-reranker-v2-m3
    rrf+adapte      idem avec le reranker fine-tuné
Métriques : Recall@5, MRR@10, nDCG@5 + test de randomisation apparié (adapté vs origine).
Les chiffres sont écrits tels quels dans docs/resultats_reranker.md, même sans gain.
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

from finetune.dataset import BM25  # noqa: E402
from finetune.metrics import evaluate, ndcg_at, paired_randomization_test  # noqa: E402
from maintidoc.fusion import rrf  # noqa: E402
from maintidoc.rerank import Reranker  # noqa: E402

PASSAGES = ROOT / "data" / "corpus" / "passages.jsonl"
TEST = ROOT / "data" / "triplets" / "test.jsonl"
DENSE_MODEL = "BAAI/bge-m3"
CANDIDATES = 20


def dense_index(texts, model_name):
    import numpy as np
    from sentence_transformers import SentenceTransformer

    cache = ROOT / "data" / "corpus" / f"emb_{model_name.replace('/', '_')}_{len(texts)}.npy"
    model = SentenceTransformer(model_name)
    if cache.exists():
        emb = np.load(cache)
    else:
        emb = model.encode(texts, batch_size=16, normalize_embeddings=True, show_progress_bar=True)
        np.save(cache, emb)
    return model, emb


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--adapte", help="dossier du reranker fine-tuné")
    ap.add_argument("--origine", default="BAAI/bge-reranker-v2-m3")
    ap.add_argument("--sans-dense", action="store_true")
    ap.add_argument("--sortie", default=str(ROOT / "docs" / "resultats_reranker_recherche"))
    args = ap.parse_args()

    passages = [json.loads(line) for line in open(PASSAGES, encoding="utf-8")]
    ids = [p["element_id"] for p in passages]
    texts = [p["text"] for p in passages]
    tests = [json.loads(line) for line in open(TEST, encoding="utf-8")]
    qrels = {t["query"]: {t["positive_id"]} for t in tests}
    manquants = [t["positive_id"] for t in tests if t["positive_id"] not in set(ids)]
    if manquants:  # protocole : on ne mesure pas si une bonne réponse a disparu du corpus reconstruit
        print("Bonnes réponses absentes de", PASSAGES, ":", manquants)
        return 1
    bm25 = BM25(texts)
    runs = {"bm25": {}}
    timings = {}

    t = time.perf_counter()
    for q in qrels:
        runs["bm25"][q] = [ids[i] for i, _ in bm25.search(q, top_k=50)]
    timings["bm25"] = time.perf_counter() - t

    if not args.sans_dense:
        import numpy as np

        t = time.perf_counter()
        model, emb = dense_index(texts, DENSE_MODEL)
        qemb = model.encode(list(qrels), batch_size=16, normalize_embeddings=True)
        sims = qemb @ emb.T
        runs["dense"] = {q: [ids[i] for i in np.argsort(-sims[k])[:50]] for k, q in enumerate(qrels)}
        timings["dense"] = time.perf_counter() - t
        runs["rrf"] = {q: [d for d, _ in rrf([runs["bm25"][q], runs["dense"][q]])] for q in qrels}
    else:
        runs["rrf"] = runs["bm25"]
    text_of = dict(zip(ids, texts))

    for name, model_name in (("rrf+origine", args.origine), ("rrf+adapte", args.adapte)):
        if not model_name:
            continue
        t = time.perf_counter()
        rr = Reranker(name=model_name)
        runs[name] = {}
        for q in qrels:
            cands = runs["rrf"][q][:CANDIDATES]
            runs[name][q] = [d for d, _ in rr.rerank(q, cands, text=text_of.get)] + runs["rrf"][q][CANDIDATES:]
        timings[name] = time.perf_counter() - t

    results = {name: evaluate(run, qrels) for name, run in runs.items()}
    rangs = {q: {name: (run[q].index(next(iter(qrels[q]))) + 1 if next(iter(qrels[q])) in run[q] else None)
                 for name, run in runs.items()} for q in qrels}
    p_value = None
    if "rrf+adapte" in runs and "rrf+origine" in runs:
        a = [ndcg_at(runs["rrf+adapte"][q], qrels[q]) for q in qrels]
        b = [ndcg_at(runs["rrf+origine"][q], qrels[q]) for q in qrels]
        p_value = paired_randomization_test(a, b)

    meta = {"date": datetime.now().isoformat(timespec="seconds"), "machine": platform.processor() or platform.machine(),
            "questions_test": len(qrels), "candidats_reranker": CANDIDATES, "dense": None if args.sans_dense else DENSE_MODEL,
            "reranker_origine": args.origine, "reranker_adapte": args.adapte, "passages": len(passages),
            "p_value_ndcg5_adapte_vs_origine": p_value, "durees_s": {k: round(v, 1) for k, v in timings.items()}}
    out = Path(args.sortie)
    out.with_suffix(".json").write_text(json.dumps({"meta": meta, "resultats": results, "rang_bonne_reponse_par_question": rangs}, indent=2, ensure_ascii=False),
                                        encoding="utf-8")
    lines = [f"# Reranker : résultats mesurés ({meta['date']})", "",
             f"{meta['questions_test']} questions de test vérifiées, {meta['passages']} passages, "
             f"{CANDIDATES} candidats reclassés. Produit par `scripts/eval_reranker.py`, chiffres non retouchés.", "",
             "| Configuration | Recall@5 | MRR@10 | nDCG@5 | durée (s) |", "|---|---|---|---|---|"]
    for name, r in results.items():
        lines.append(f"| {name} | {r['recall@5']:.3f} | {r['mrr@10']:.3f} | {r['ndcg@5']:.3f} | "
                     f"{meta['durees_s'].get(name, '')} |")
    if p_value is not None:
        lines += ["", f"Test de randomisation apparié sur nDCG@5 (adapté vs origine) : p = {p_value:.4f} "
                      "(en dessous de 0,05, l'écart a peu de chances d'être dû au hasard)."]
    lines += ["", "Rang de la bonne réponse, question par question (vide = absente des 50 premiers) :", "",
              "| Question | " + " | ".join(runs) + " |", "|---|" + "---|" * len(runs)]
    for q, r in rangs.items():
        lines.append(f"| {q[:70]} | " + " | ".join("" if r[n] is None else str(r[n]) for n in runs) + " |")
    out.with_suffix(".md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
