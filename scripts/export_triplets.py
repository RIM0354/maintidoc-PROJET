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
PASSAGES = ROOT / "data" / "corpus" / "passages.jsonl"
REVIEWS = ROOT / "finetune" / "relectures.jsonl"
OUT = ROOT / "data" / "triplets"


def main() -> int:
    passages = {p["element_id"]: p for p in map(json.loads, open(PASSAGES, encoding="utf-8"))}
    reviews = {r["id"]: r for r in map(json.loads, open(REVIEWS, encoding="utf-8"))}
    kept = [r for r in reviews.values() if r["decision"] in ("valide", "corrige") and r["negative_ids"]]
    files = {s: open(OUT / f"{s}.jsonl", "w", encoding="utf-8") for s in ("train", "test")}
    for r in kept:
        files[r["split"]].write(json.dumps({
            "query": r["question"], "positive": passages[r["positive_id"]]["text"],
            "negatives": [passages[n]["text"] for n in r["negative_ids"]],
            "positive_id": r["positive_id"], "negative_ids": r["negative_ids"],
            "document_id": passages[r["positive_id"]]["document_id"]}, ensure_ascii=False) + "\n")
    for f in files.values():
        f.close()
    print("Décisions :", dict(Counter(r["decision"] for r in reviews.values())))
    print("Exemples vérifiés exportés :", dict(Counter(r["split"] for r in kept)),
          "; triplets (question, positif, négatif) :", sum(len(r["negative_ids"]) for r in kept))
    return 0


if __name__ == "__main__":
    sys.exit(main())
