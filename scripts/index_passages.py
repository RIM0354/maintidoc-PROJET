"""Indexe des passages RÉELS de l'étape 2 (data/corpus/passages.jsonl) dans PGVector, avec leurs identifiants.

Chaque passage garde document_id, version, page, element_id et type ; on ajoute « groups », le groupe d'accès
de l'étape 4 tiré de la famille d'équipement (pompe -> pompes, moteur -> moteurs, pompe+moteur -> les deux).
Le fichier source est seulement lu.

    set MAINTIDOC_TABLE_PREFIX=etape4test
    python scripts/index_passages.py CHEMIN\\passages.jsonl USARMY-TM-5-813-9 IA-NeetsModule5introductionToGeneratorsAndMotors
    python scripts/index_passages.py CHEMIN\\passages.jsonl --compter      # nombre de passages par document, sans indexer
"""
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

GROUPS = {"pompe": ["pompes"], "moteur": ["moteurs"], "pompe+moteur": ["pompes", "moteurs"]}


def to_node(p: dict):
    from llama_index.core.schema import TextNode

    meta = {k: p[k] for k in ("document_id", "version", "page", "element_id", "type", "equipment_type",
                              "doc_type", "language", "access_groups") if k in p}
    meta["groups"] = GROUPS.get(p.get("equipment_type", ""), [])
    meta["source"] = p["document_id"]           # permet de réindexer un document sans doublon
    return TextNode(text=p["text"], id_=p["element_id"], metadata=meta,
                    excluded_embed_metadata_keys=list(meta), excluded_llm_metadata_keys=list(meta))


def main() -> None:
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    path, wanted = Path(sys.argv[1]), sys.argv[2:]
    rows = [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]
    if wanted == ["--compter"]:
        for doc, n in Counter(r["document_id"] for r in rows).most_common():
            print(f"{n:6d}  {doc}")
        return
    if os.getenv("MAINTIDOC_TABLE_PREFIX", "maintidoc") == "maintidoc":
        raise SystemExit("Réglez MAINTIDOC_TABLE_PREFIX (tables de test) avant d'indexer.")
    from maintidoc.index import TABLE_BY_TYPE, build_index

    chosen = [r for r in rows if r["document_id"] in wanted and r.get("type") in ("text", "table")]
    missing = set(wanted) - {r["document_id"] for r in chosen}
    if missing:
        print("absents de passages.jsonl :", sorted(missing))
    nodes = [to_node(r) for r in chosen]
    t0 = time.perf_counter()
    build_index(nodes)
    print(f"{len(nodes)} passages indexés en {time.perf_counter() - t0:.0f} s -> "
          f"data_{TABLE_BY_TYPE['text']}, data_{TABLE_BY_TYPE['table']} ;",
          dict(Counter((n.metadata["document_id"], n.metadata["type"]) for n in nodes)))


if __name__ == "__main__":
    main()
