"""Mesure la RECHERCHE seule (sans modèle de langage) sur les scénarios réels : Recall@5, nDCG@5, MRR@10.

    python eval/mesure_recherche.py --scenarios eval/scenarios_reels.yaml --passages CHEMIN\\passages.jsonl

Deux mesures sur les mêmes pages attendues (document, page), avec le filtre par groupe de l'utilisateur :
- « questions » : la question du scénario, telle quelle (ce que voit le vrai système) ;
- « contrôle » : le texte même d'un passage de la page attendue comme requête. Si ce contrôle est bas, c'est
  l'identification des pages (index, métadonnées) qui est en cause ; s'il est haut et les questions basses,
  c'est la recherche elle-même (par exemple questions en français contre un modèle d'embeddings anglais).
Rapide (aucune génération), indépendant des délais du processeur. Les pages attendues ne sont jamais modifiées.
"""
import argparse
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "eval"))
from run_scenarios import _load_env  # noqa: E402  (lit le .env : base et préfixe des tables de test)

_load_env(ROOT / ".env")
GROUPS = {"u-tech-pompes": ["pompes"], "u-tech-moteurs": ["moteurs"], "u-resp": ["pompes", "moteurs"],
          "u-lecteur": ["pompes"]}


def scores(ranked: list[tuple], rel: set[tuple]) -> dict:
    hits = [k in rel for k in ranked]
    dcg = sum(1 / math.log2(i + 1) for i, h in enumerate(hits[:5], 1) if h)
    ideal = sum(1 / math.log2(i + 1) for i in range(1, min(5, len(rel)) + 1))
    return {"recall@5": len(set(ranked[:5]) & rel) / len(rel),
            "mrr@10": next((1 / i for i, h in enumerate(hits[:10], 1) if h), 0.0), "ndcg@5": dcg / ideal}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenarios", type=Path, default=ROOT / "eval" / "scenarios_reels.yaml")
    ap.add_argument("--passages", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=ROOT / "docs" / "mesure_recherche_reelle.json")
    ap.add_argument("--traduire", action="store_true",
                    help="cherche aussi la traduction anglaise de la question (1 appel Qwen par question), fusion RRF")
    args = ap.parse_args()
    from maintidoc import rag as rag_module
    from maintidoc.rag import RagPipeline

    rag_module.TOP_K = {**rag_module.TOP_K, "text": 10}   # 10 résultats pour calculer MRR@10 (le système en garde 4)

    sc = [s for s in yaml.safe_load(args.scenarios.read_text(encoding="utf-8"))["scenarios"]
          if s["category"] == "texte" and s.get("expect", {}).get("relevant")]
    wanted = {(r["document_id"], r["page"]) for s in sc for r in s["expect"]["relevant"]}
    page_text = {}
    with args.passages.open(encoding="utf-8") as f:
        for line in f:
            p = json.loads(line)
            key = (p["document_id"], int(p["page"]))
            if key in wanted and key not in page_text and len(p.get("text", "")) > 80:
                page_text[key] = p["text"][:500]
    rag = RagPipeline(use_clip=False)
    if args.traduire:
        from maintidoc.rag import make_translator
        rag.translate = make_translator(rag.llm)
    res, rows = defaultdict(list), []
    for s in sc:
        rel = {(r["document_id"], r["page"]) for r in s["expect"]["relevant"]}
        groups = GROUPS.get(s["user"], [])
        row = {"id": s["id"], "attendu": sorted(rel)}
        for mode, query in (("questions", s["question"]), ("controle", page_text.get(next(iter(rel))))):
            if not query:
                continue
            got = rag.retrieve_kind("text", query, groups=groups)
            ranked = list(dict.fromkeys((x.document_id, x.page) for x in got))
            sc_ = scores(ranked, rel)
            res[mode].append(sc_)
            row[mode] = {"top5": ranked[:5], **sc_}
        rows.append(row)
    summary = {m: {k: round(sum(x[k] for x in v) / len(v), 3) for k in ("recall@5", "ndcg@5", "mrr@10")} | {"n": len(v)}
               for m, v in res.items()}
    args.out.write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=1, default=list),
                        encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
