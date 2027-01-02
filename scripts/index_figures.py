"""Indexe les FIGURES des vrais manuels (étape 2) dans PGVector, avec leur groupe d'accès.

Chaque figure garde document_id, version, page, element_id et « groups » (même règle que scripts/index_passages.py).
Deux vecteurs par figure : image (CLIP) et description (légende + étiquettes CLIP + Qwen2.5-VL). Décrire une figure
prend du temps sur processeur : --max limite leur nombre. Les PDF sont seulement lus.

    export MAINTIDOC_TABLE_PREFIX=corpus          # même préfixe que pour les passages
    python scripts/index_figures.py USARMY-TM-5-813-9 USARMY-TM-5-692-2 --max 20
"""
import argparse
import csv
import os
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

from index_passages import GROUPS  # noqa: E402


def figure_nodes(pdf: Path, doc_id: str, manifest: dict, version: str, images_dir: Path) -> list:
    """Nœuds image d'un manuel, avec les groupes d'accès tirés de sa famille d'équipement."""
    from maintidoc.extract import extract_nodes

    meta = {"document_id": doc_id, "version": version, "equipment_type": manifest["famille"],
            "doc_type": manifest["type_doc"], "language": manifest["langue"],
            "groups": GROUPS.get(manifest["famille"], [])}
    nodes = [n for n in extract_nodes(pdf, images_dir=images_dir, doc_meta=meta) if n.metadata["type"] == "image"]
    for n in nodes:
        n.metadata["source"] = doc_id             # permet de réindexer un document sans doublon
    return nodes


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("documents", nargs="+")
    ap.add_argument("--max", type=int, default=20, help="nombre de figures par document (défaut : 20)")
    ap.add_argument("--corpus", type=Path, default=ROOT / "data" / "corpus", help="dossier des PDF")
    args = ap.parse_args()
    if os.getenv("MAINTIDOC_TABLE_PREFIX", "maintidoc") == "maintidoc":
        raise SystemExit("Réglez MAINTIDOC_TABLE_PREFIX (même préfixe que pour les passages) avant d'indexer.")
    manifest = {r["doc_id"]: r for r in csv.DictReader(open(ROOT / "corpus" / "manifest.csv", encoding="utf-8"))}
    lock = {r["doc_id"]: r for r in csv.DictReader(open(ROOT / "corpus" / "manifest.lock.csv", encoding="utf-8"))}
    unknown = [d for d in args.documents if d not in manifest or d not in lock]
    if unknown:
        raise SystemExit(f"absents du corpus : {unknown}")
    nodes = []
    for doc in args.documents:
        found = figure_nodes(args.corpus / lock[doc]["fichier"], doc, manifest[doc], lock[doc]["sha256"][:12],
                             args.corpus / "images")
        print(f"{doc} : {len(found)} figures trouvées, {min(len(found), args.max)} indexées")
        nodes += found[:args.max]
    if not nodes:
        raise SystemExit("Aucune figure intégrée dans ces documents (pages scannées entières).")
    from maintidoc.images import index_images

    index_images(nodes)
    print("figures par groupe :", dict(Counter(g for n in nodes for g in n.metadata["groups"])))


if __name__ == "__main__":
    main()
