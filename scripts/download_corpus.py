"""Télécharge le corpus de maintenance (corpus/manifest.csv) depuis les sites officiels.

Les fichiers ne sont PAS versionnés dans Git (data/corpus/ est ignoré) : le dépôt garde seulement
la liste des sources, leur licence et l'empreinte SHA-256 de chaque fichier. C'est l'option la plus
prudente : chacun retélécharge les documents à la source, qui reste citée.

    python scripts/download_corpus.py            # télécharge ce qui manque
    python scripts/download_corpus.py --verifier # recalcule les empreintes et les compare au verrou

Les .doc/.docx d'éduscol sont convertis en PDF (LibreOffice, ou Word via docx2pdf) pour garder
des numéros de page, nécessaires aux citations.
"""
import argparse
import csv
import hashlib
import shutil
import subprocess
import sys
import time
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "corpus" / "manifest.csv"
LOCK = ROOT / "corpus" / "manifest.lock.csv"
OUT = ROOT / "data" / "corpus"
UA = "MaintiDoc-projet-etudiant/1.0 (usage pedagogique non commercial)"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def resolve_archive(url: str) -> str:
    """https://archive.org/download/<id> -> adresse du PDF de l'item (API de métadonnées d'Internet Archive)."""
    import json

    ident = url.rstrip("/").split("/")[-1]
    req = urllib.request.Request(f"https://archive.org/metadata/{ident}", headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as resp:
        files = json.load(resp).get("files", [])
    pdfs = [f for f in files if f.get("name", "").lower().endswith(".pdf")]
    if not pdfs:
        raise RuntimeError("aucun PDF dans l'item archive.org")
    # le PDF avec couche texte (OCR) en priorité
    pdfs.sort(key=lambda f: (f.get("format") != "Text PDF", int(f.get("size") or 0)))
    return f"https://archive.org/download/{ident}/{urllib.request.quote(pdfs[0]['name'])}"


def download(url: str, dest: Path) -> None:
    if url.startswith("https://archive.org/download/") and not url.lower().endswith(".pdf"):
        url = resolve_archive(url)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=120) as resp, open(dest, "wb") as f:
        shutil.copyfileobj(resp, f)


def to_pdf(src: Path) -> Path | None:
    """Convertit un .doc/.docx en PDF. Renvoie None si aucun convertisseur n'est disponible."""
    pdf = src.with_suffix(".pdf")
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    for candidate in (r"C:\Program Files\LibreOffice\program\soffice.exe",
                      r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"):
        if not soffice and Path(candidate).exists():
            soffice = candidate
    if soffice:
        subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", str(src.parent), str(src)],
                       check=True, capture_output=True, timeout=300)
    else:
        try:
            from docx2pdf import convert  # utilise Microsoft Word (Windows)
        except ImportError:
            return None
        if src.suffix.lower() != ".docx":
            return None
        convert(str(src), str(pdf))
    return pdf if pdf.exists() else None


def page_count(pdf: Path) -> int | None:
    try:
        import pymupdf
        return pymupdf.open(pdf).page_count
    except Exception:
        return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--verifier", action="store_true", help="compare les fichiers au verrou SHA-256")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    rows = list(csv.DictReader(open(MANIFEST, encoding="utf-8")))
    lock = {r["doc_id"]: r for r in csv.DictReader(open(LOCK, encoding="utf-8"))} if LOCK.exists() else {}

    if args.verifier:
        bad = [r["doc_id"] for r in rows if r["doc_id"] in lock
               and sha256(OUT / lock[r["doc_id"]]["fichier"]) != lock[r["doc_id"]]["sha256"]]
        print("Empreintes conformes." if not bad else f"Fichiers modifiés : {bad}")
        return 1 if bad else 0

    result, errors = [], []
    for r in rows:
        src = OUT / f"{r['doc_id']}.{r['format']}"
        try:
            if not src.exists():
                print(f"Téléchargement {r['doc_id']} ...")
                download(r["url"], src)
                time.sleep(2)  # on reste poli avec les serveurs
            pdf = src if r["format"] == "pdf" else (src.with_suffix(".pdf") if src.with_suffix(".pdf").exists()
                                                  else to_pdf(src))
            if pdf is None:
                errors.append(f"{r['doc_id']} : pas de convertisseur .{r['format']} -> PDF (installer LibreOffice)")
                continue
            result.append({"doc_id": r["doc_id"], "fichier": pdf.name, "sha256": sha256(pdf),
                           "octets": pdf.stat().st_size, "pages": page_count(pdf),
                           "telecharge_le": lock.get(r["doc_id"], {}).get("telecharge_le") or date.today().isoformat()})
        except Exception as e:  # on continue : un lien cassé ne doit pas bloquer le reste
            errors.append(f"{r['doc_id']} : {e}")

    with open(LOCK, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["doc_id", "fichier", "sha256", "octets", "pages", "telecharge_le"])
        w.writeheader()
        w.writerows(result)
    print(f"{len(result)}/{len(rows)} documents prêts dans {OUT}")
    for e in errors:
        print("ERREUR", e)
    return 0


if __name__ == "__main__":
    sys.exit(main())
