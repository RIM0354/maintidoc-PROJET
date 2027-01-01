"""Étape 2 : découpe tout le corpus (corpus/manifest.lock.csv) en passages texte et tableaux.

Chaque passage garde les métadonnées du cahier des charges V2 : document_id, version, page,
element_id, type d'équipement (famille) et groupes d'accès. Sortie : data/corpus/passages.jsonl
(pas dans Git : ce sont des extraits des documents ; le dépôt ne garde que les element_id).

    python scripts/build_passages.py
"""
import csv
import os
import shutil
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


PER_DOC = CORPUS / "passages_par_doc"  # un fichier par document : reprise possible après un arrêt
MIN_FREE_GB = 3.0  # en dessous, on s'arrête proprement (les images des manuels prennent de la place)


def _free_gb() -> float:
    return shutil.disk_usage(CORPUS).free / 1e9


def _seed_from_existing() -> None:
    """Reprise : répartit un ancien passages.jsonl par document, sauf le dernier (peut-être incomplet)."""
    if any(PER_DOC.glob("*.jsonl")) or not OUT.exists():
        return
    by_doc, order = {}, []
    for line in open(OUT, encoding="utf-8"):
        try:
            p = json.loads(line)
        except json.JSONDecodeError:
            continue
        if p["document_id"] not in by_doc:
            order.append(p["document_id"])
        by_doc.setdefault(p["document_id"], []).append(line if line.endswith("\n") else line + "\n")
    for d in order[:-1]:
        (PER_DOC / f"{d}.jsonl").write_text("".join(by_doc[d]), encoding="utf-8")
        print("repris de l'ancien fichier :", d, len(by_doc[d]))


def main() -> int:
    manifest = {r["doc_id"]: r for r in csv.DictReader(open(ROOT / "corpus" / "manifest.csv", encoding="utf-8"))}
    lock = list(csv.DictReader(open(ROOT / "corpus" / "manifest.lock.csv", encoding="utf-8")))
    PER_DOC.mkdir(parents=True, exist_ok=True)
    _seed_from_existing()
    counts, stopped = Counter(), None
    for row in lock:
        doc_id = row["doc_id"]
        if doc_id not in manifest:  # retiré du corpus (voir corpus/exclus.csv)
            print("ignoré (retiré du corpus) :", doc_id)
            continue
        done = PER_DOC / f"{doc_id}.jsonl"
        if done.exists():
            continue
        if _free_gb() < MIN_FREE_GB:
            stopped = f"arrêt propre : moins de {MIN_FREE_GB} Go libres avant {doc_id}"
            break
        m = manifest[doc_id]
        meta = {"document_id": doc_id, "version": row["sha256"][:12], "equipment_type": m["famille"],
                "doc_type": m["type_doc"], "language": m["langue"], "licence": m["licence"],
                "access_groups": ACCESS.get(m["type_doc"], ACCESS["default"])}
        nodes = extract_nodes(CORPUS / row["fichier"], images_dir=CORPUS / "images", doc_meta=meta)
        tmp = done.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            for node in nodes:
                md = node.metadata
                counts[(doc_id, md["type"])] += 1
                if md["type"] == "image" or len(node.text.split()) < MIN_WORDS:
                    continue
                f.write(json.dumps({**{k: md[k] for k in ("element_id", "document_id", "version", "page", "type",
                                                         "equipment_type", "doc_type", "language", "access_groups")},
                                    "text": node.text}, ensure_ascii=False) + "\n")
        os.replace(tmp, done)  # le fichier d'un document n'apparaît qu'une fois complet
        print("fait :", doc_id, f"({_free_gb():.1f} Go libres)", flush=True)
    # Assemblage : passages.jsonl est remplacé d'un coup, jamais laissé à moitié écrit
    n_out, per_doc = 0, Counter()
    tmp = OUT.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        for row in lock:
            part = PER_DOC / f"{row['doc_id']}.jsonl"
            if row["doc_id"] in manifest and part.exists():
                for line in open(part, encoding="utf-8"):
                    f.write(line)
                    n_out += 1
                    per_doc[row["doc_id"]] += 1
    os.replace(tmp, OUT)
    per_type = Counter()
    for (_, t), c in counts.items():
        per_type[t] += c
    print(f"éléments extraits cette fois : {dict(per_type)} ; passages au total : {n_out} -> {OUT}")
    print("passages par document :", dict(per_doc))
    missing = [r["doc_id"] for r in lock if r["doc_id"] in manifest and not per_doc[r["doc_id"]]]
    if missing:
        print("documents sans passage :", missing)
    if stopped:
        print(stopped)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
