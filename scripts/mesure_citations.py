"""Mesure réelle de la règle « pas de réponse sans citation » (relance puis refus) sur plusieurs essais.

    set MAINTIDOC_TABLE_PREFIX=etape4test
    python scripts/mesure_citations.py 3        # 3 essais par question
Résultat dans %TEMP%/mesure_citations.json ; rien n'est estimé à la main.
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from maintidoc.rag import RagPipeline  # noqa: E402

QUESTIONS = ["How many attention heads does the base Transformer use?",
             "What BLEU score does the big Transformer reach on English-to-German?",
             "What is the dimension d_model of the base model?"]

if os.getenv("MAINTIDOC_TABLE_PREFIX", "maintidoc") == "maintidoc":
    raise SystemExit("Réglez MAINTIDOC_TABLE_PREFIX (tables de test).")
trials = int(sys.argv[1]) if len(sys.argv) > 1 else 3
pipeline = RagPipeline()
rows = []
for q in QUESTIONS:
    for k in range(trials):
        t0 = time.perf_counter()
        a = pipeline.answer(q)
        rows.append({"question": q, "essai": k + 1, "secondes": round(time.perf_counter() - t0, 1),
                     "generations": a.attempts, "refus": a.refused, "citations": [s.ref for s in a.cited()],
                     "pages": [s.page for s in a.cited()], "reponse": a.text[:200]})
        print(json.dumps(rows[-1], ensure_ascii=False), flush=True)
n = len(rows)
summary = {"reponses": n, "citees_du_premier_coup": sum(r["generations"] == 1 and bool(r["citations"]) for r in rows),
           "citees_apres_relance": sum(r["generations"] == 2 and bool(r["citations"]) for r in rows),
           "refus": sum(r["refus"] for r in rows),
           "abstentions_sans_citation": sum(not r["refus"] and not r["citations"] for r in rows)}
print(json.dumps(summary, ensure_ascii=False))
out = Path(tempfile.gettempdir()) / "mesure_citations.json"
out.write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
print("Rapport :", out)
