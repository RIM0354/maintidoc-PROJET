"""Construit les fichiers d'entraînement et de test du reranker à partir des exemples VÉRIFIÉS.

    python scripts/export_triplets.py

Entrées : finetune/relectures.jsonl (décisions de rim) + data/corpus/passages.jsonl.
Sorties (hors Git, contiennent des extraits) : data/triplets/train.jsonl et data/triplets/test.jsonl,
une ligne = {"query", "positive", "negatives": [...], "positive_id", "negative_ids", "document_id"}.
Affiche les effectifs : c'est ce chiffre qui figure dans le rapport, pas le nombre de candidats générés.
"""
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from finetune.dataset import allowed_documents, doc_of, split_of  # noqa: E402
CANDIDATES = ROOT / "data" / "triplets" / "candidats.jsonl"
PASSAGES = ROOT / "data" / "corpus" / "passages.jsonl"
REVIEWS = ROOT / "finetune" / "relectures.jsonl"          # décisions de rim (humain)
REVIEWS_IA = ROOT / "finetune" / "relectures_ia.jsonl"    # relecture par une IA : jamais comptée comme vérifiée
OUT = ROOT / "data" / "triplets"


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--passages", default=str(PASSAGES), help="fichier de passages (par défaut data/corpus/passages.jsonl)")
    ap.add_argument("--inclure-ia", action="store_true",
                    help="ajoute à l'ENTRAÎNEMENT seulement les exemples relus par l'IA et pas par rim ; le test reste 100 %% rim")
    ap.add_argument("--test-ia", action="store_true",
                    help="accepte aussi la relecture IA dans le jeu de TEST (rim l'a demandé le 1er janv. 2027 ; "
                         "limite à écrire dans le rapport)")
    args = ap.parse_args()
    passages = {}
    for line in open(args.passages, encoding="utf-8"):
        try:
            p = json.loads(line)
        except json.JSONDecodeError:  # dernière ligne en cours d'écriture
            continue
        passages[p["element_id"]] = p
    reviews = {r["id"]: r for r in map(json.loads, open(REVIEWS, encoding="utf-8"))} if REVIEWS.exists() else {}
    for r in reviews.values():
        r.setdefault("source", "rim")
    cands = {c["id"]: c for c in map(json.loads, open(CANDIDATES, encoding="utf-8"))}
    for r in reviews.values():
        r["split"] = split_of(doc_of(r["positive_id"]))
    if args.inclure_ia and REVIEWS_IA.exists():
        for r in map(json.loads, open(REVIEWS_IA, encoding="utf-8")):
            c = cands.get(r["id"])
            if c is None:
                continue
            r.setdefault("positive_id", c["positive_id"])
            r.setdefault("negative_ids", c["negative_ids"])
            r["question"] = r.get("question") or c["question"]
            r["split"] = split_of(doc_of(r["positive_id"]))
            r["source"] = "ia"
            if r["id"] in reviews:
                continue  # la décision de rim prime
            if r["split"] == "test" and not args.test_ia:
                continue  # par défaut, le jeu de test ne contient que des exemples relus par rim
            reviews[r["id"]] = r
    allowed = allowed_documents(ROOT / "corpus" / "manifest.csv")
    kept = []
    for r in reviews.values():
        if r["decision"] not in ("valide", "corrige") or doc_of(r["positive_id"]) not in allowed:
            continue
        # pas de fuite : les négatifs viennent de documents du même jeu que la question
        r["negative_ids"] = [n for n in r["negative_ids"] if doc_of(n) in allowed and n in passages
                             and split_of(doc_of(n)) == r["split"]]
        if r["negative_ids"] and r["positive_id"] in passages:
            kept.append(r)
    files = {s: open(OUT / f"{s}.jsonl", "w", encoding="utf-8") for s in ("train", "test")}
    for r in kept:
        files[r["split"]].write(json.dumps({
            "query": r["question"], "positive": passages[r["positive_id"]]["text"],
            "negatives": [passages[n]["text"] for n in r["negative_ids"]],
            "positive_id": r["positive_id"], "negative_ids": r["negative_ids"],
            "document_id": passages[r["positive_id"]]["document_id"], "relu_par": r["source"]}, ensure_ascii=False) + "\n")
    for f in files.values():
        f.close()
    import hashlib
    gel = {s: {"ids": sorted(r["id"] for r in kept if r["split"] == s),
               "sha256": hashlib.sha256((OUT / f"{s}.jsonl").read_bytes()).hexdigest(),
               "relu_par": dict(Counter(r["source"] for r in kept if r["split"] == s))} for s in ("train", "test")}
    (ROOT / "finetune" / "jeux_figes.json").write_text(json.dumps(gel, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Jeux figés (identifiants + SHA-256) : finetune/jeux_figes.json")
    print("Décisions :", dict(Counter((r["source"], r["decision"]) for r in reviews.values())))
    print("Exportés par relecteur :", dict(Counter((r["split"], r["source"]) for r in kept)),
          "(seuls ceux de rim sont « vérifiés par un humain »)")
    print("Exemples exportés :", dict(Counter(r["split"] for r in kept)),
          "; triplets (question, positif, négatif) :", sum(len(r["negative_ids"]) for r in kept))
    return 0


if __name__ == "__main__":
    sys.exit(main())
