"""Étape 2 : extrait le PDF, calcule les embeddings et range texte et tableaux dans deux tables PGVector."""
import sys
from pathlib import Path

# Python ne met que scripts/ dans le chemin d'import : on ajoute la racine du dépôt
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from collections import Counter

from maintidoc.extract import extract_nodes
from maintidoc.index import TABLES_TABLE, TEXT_TABLE, build_index, get_embed_model

pdf = Path(sys.argv[1] if len(sys.argv) > 1 else "data/attention_is_all_you_need.pdf")
nodes = extract_nodes(pdf)
print("Nœuds extraits :", dict(Counter(n.metadata["type"] for n in nodes)))

embed_model = get_embed_model()
indexes = build_index(nodes, embed_model)
print(f"Indexés dans PGVector : texte -> data_{TEXT_TABLE}, tableaux -> data_{TABLES_TABLE}")

# Test de recherche par similarité, séparément dans chaque table
for kind, q in [("text", "How many attention heads does the base model use?"),
                ("table", "BLEU score on English-to-German")]:
    print(f"\n[{kind}] Q: {q}")
    for r in indexes[kind].as_retriever(similarity_top_k=3, embed_model=embed_model).retrieve(q):
        m = r.node.metadata
        print(f"  score={r.score:.3f} page {m['page']} : {r.node.text[:90]!r}")
