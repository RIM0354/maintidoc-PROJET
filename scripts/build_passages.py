"""Étape 2 : découpe tout le corpus (corpus/manifest.lock.csv) en passages texte et tableaux.

Chaque passage garde les métadonnées du cahier des charges V2 : document_id, version, page,
element_id, type d'équipement (famille) et groupes d'accès. Sortie : data/corpus/passages.jsonl
(pas dans Git : ce sont des extraits des documents ; le dépôt ne garde que les element_id).

    python scripts/build_passages.py
"""
import csv
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from maintidoc.extract import extract_nodes  # noqa: E402

CORPUS = ROOT / "data" / "corpus"
OUT = CORPUS / "passages.jsonl"
MIN_WORDS = 25  # en dessous : en-têtes, numéros de page, sommaires vides
# Groupes d'accès fictifs (V2 §9) : les sujets d'examen sont réservés aux formateurs
ACCESS = {"dossier_questions": ["formateurs"], "default": ["techniciens", "formateurs"]}


def main() -> int:
    manifest = {r["doc_id"]: r for r in csv.DictReader(open(ROOT / "corpus" / "manifest.csv", encoding="utf-8"))}
    lock = list(csv.DictReader(open(ROOT / "corpus" / "manifest.lock.csv", encoding="utf-8")))
    counts, n_out = Counter(), 0
    with open(OUT, "w", encoding="utf-8") as f:
        for row in lock:
            if row["doc_id"] not in manifest:  # retiré du corpus (voir corpus/exclus.csv)
                print("ignoré (retiré du corpus) :", row["doc_id"])
                continue
            m = manifest[row["doc_id"]]
            meta = {"document_id": row["doc_id"], "version": row["sha256"][:12], "equipment_type": m["famille"],
                    "doc_type": m["type_doc"], "language": m["langue"], "licence": m["licence"],
                    "access_groups": ACCESS.get(m["type_doc"], ACCESS["default"])}
            nodes = extract_nodes(CORPUS / row["fichier"], images_dir=CORPUS / "images", doc_meta=meta)
            for node in nodes:
                md = node.metadata
                counts[(row["doc_id"], md["type"])] += 1
                if md["type"] == "image" or len(node.text.split()) < MIN_WORDS:
                    continue
                f.write(json.dumps({**{k: md[k] for k in ("element_id", "document_id", "version", "page", "type",
                                                         "equipment_type", "doc_type", "language", "access_groups")},
                                    "text": node.text}, ensure_ascii=False) + "\n")
                n_out += 1
    per_type = Counter()
    for (_, t), c in counts.items():
        per_type[t] += c
    print(f"{len(lock)} documents, éléments extraits : {dict(per_type)} ; passages gardés : {n_out} -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
