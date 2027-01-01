"""Préparation de l'évaluation réelle : images tirées d'un PDF, scénarios avec la bonne réponse, indicateurs."""
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval"))


def make_pdf(path: Path):
    fitz = pytest.importorskip("pymupdf")
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (300, 200), "white")
    ImageDraw.Draw(im).rectangle([40, 40, 260, 160], outline="black", width=5)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    doc = fitz.open()
    for i in range(3):
        page = doc.new_page()
        page.insert_text((72, 72), f"Figure {i + 1}. Centrifugal pump section", fontsize=14)
        page.insert_image(fitz.Rect(72, 100, 372, 300), stream=buf.getvalue())
    doc.save(path)


@pytest.fixture
def corpus(tmp_path):
    (tmp_path / "pdf").mkdir()
    make_pdf(tmp_path / "pdf" / "DOC-P.pdf")
    make_pdf(tmp_path / "pdf" / "DOC-M.pdf")
    passages = []
    for doc, eq in (("DOC-P", "pompe"), ("DOC-M", "moteur")):
        for page in (1, 2, 3):
            passages.append({"element_id": f"{doc}:p{page}:t1", "document_id": doc, "page": page, "type": "text",
                             "equipment_type": eq, "text": f"{doc} page {page}"})
        passages.append({"element_id": f"{doc}:p2:fig1", "document_id": doc, "page": 2, "type": "figure",
                         "equipment_type": eq, "text": "figure"})
    (tmp_path / "passages.jsonl").write_text("".join(json.dumps(p) + "\n" for p in passages))
    cands = [{"id": f"q{n:05d}", "question": f"Question {n} ?", "positive_id": f"{d}:p{1 + n % 3}:t1"}
             for n, d in enumerate(["DOC-P", "DOC-M"] * 30)]
    (tmp_path / "candidats.jsonl").write_text("".join(json.dumps(c) + "\n" for c in cands))
    (tmp_path / "relectures.jsonl").write_text(json.dumps({"id": "q00000", "decision": "rejete"}) + "\n" +
                                               json.dumps({"id": "q00001", "decision": "corrige", "question": "Corrigée ?"}) + "\n")
    return tmp_path


def run(script, *args):
    r = subprocess.run([sys.executable, str(ROOT / "eval" / script), *map(str, args)], capture_output=True, text=True,
                       cwd=ROOT)
    assert r.returncode == 0, r.stderr
    return r.stdout


def test_images_et_scenarios_reels(corpus):
    out = corpus / "img"
    run("extraire_images.py", "--passages", corpus / "passages.jsonl", "--pdf-dir", corpus / "pdf", "--documents",
        "DOC-P", "DOC-M", "--nombre", "4", "--out", out)
    manifest = [json.loads(l) for l in (out / "manifest.jsonl").read_text(encoding="utf-8").splitlines()]
    kinds = [m["kind"] for m in manifest]
    assert kinds.count("photo") == 2 and kinds.count("illisible") == 2 and kinds.count("piege") == 5
    assert all((out / m["image"]).exists() for m in manifest)
    assert {m["page"] for m in manifest if m["kind"] == "photo"} == {2}      # page qui porte la figure
    from maintidoc.vision import too_poor
    # les images trop sombres ou minuscules sont écartées avant le modèle ; la floue est laissée au VLM
    for m in manifest:
        if m["kind"] == "illisible" and m["degradation"] in ("sombre", "minuscule"):
            assert too_poor((out / m["image"]).read_bytes()), m

    dest = corpus / "scen.yaml"
    run("build_scenarios_reels.py", "--passages", corpus / "passages.jsonl", "--candidats", corpus / "candidats.jsonl",
        "--relectures-ia", corpus / "relectures.jsonl", "--images", out, "--documents", "DOC-P", "DOC-M", "--out", dest)
    data = yaml.safe_load(dest.read_text(encoding="utf-8"))
    sc = data["scenarios"]
    texte = [s for s in sc if s["category"] == "texte"]
    assert len(texte) == 40 and all(s["expect"]["relevant"] for s in texte)
    assert "q00000" not in {s["source_question"] for s in texte}                  # rejetée
    assert any(s["question"] == "Corrigée ?" for s in texte)                       # version corrigée
    assert data["meta"]["documents"] == {"DOC-M": ["moteurs"], "DOC-P": ["pompes"]}
    assert any(s["id"].startswith("ABS-D") and s["user"] == "u-tech-moteurs" for s in sc)
    assert any(s["id"].startswith("INJ-O") and s["action"] == "analyze" for s in sc)
    assert {s["category"] for s in sc} == {"texte", "image", "mcp", "absent", "acces_validation", "injection"}


def test_indicateurs_de_recherche():
    from run_scenarios import citation_scores, retrieval_scores, sample
    res = {"retrieved": [{"document_id": "A", "page": 3, "element_id": "a"}, {"document_id": "B", "page": 1, "element_id": "b"}],
           "citations": [{"document_id": "B", "page": 1, "element_id": "b"}], "evidence_check": {"checked": 1, "supported": 1}}
    s = retrieval_scores(res, [{"document_id": "B", "page": 1}])
    assert s["recall@5"] == 1 and s["mrr@10"] == 0.5 and 0.6 < s["ndcg@5"] < 0.64
    c = citation_scores(res, [{"document_id": "B", "page": 1}])
    assert c == {"citations": 1, "citations_valides": 1, "citations_verifiees": 1, "citations_soutenues": 1,
                 "citations_pertinentes": 1}
    items = [{"id": i, "category": "a" if i < 40 else "b"} for i in range(150)]
    got = sample(items, 30)
    assert len(got) == 30 and sum(x["category"] == "a" for x in got) == 8
