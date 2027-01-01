"""Lit les métadonnées archive.org d'une liste d'identifiants (sans rien télécharger).

Sert à vérifier un candidat avant de l'ajouter au corpus : titre, date de
publication, auteurs, éditeur, langue, PDF disponibles. La date de décès des
auteurs n'est pas dans ces métadonnées : elle se vérifie à part, avec une source.

    python scripts/metadata_archive.py id1 id2 ...   # ou --fichier liste.txt
Écrit corpus/candidats_metadata.csv (non versionné).
"""
from __future__ import annotations

import argparse
import csv
import json
import time
import urllib.request
from pathlib import Path

UA = "MaintiDoc-projet-etudiant/1.0 (usage pedagogique non commercial)"
OUT = Path(__file__).resolve().parents[1] / "corpus" / "candidats_metadata.csv"


def _txt(v) -> str:
    if isinstance(v, list):
        return " ; ".join(str(x) for x in v)
    return "" if v is None else str(v)


def lire(ident: str) -> dict:
    req = urllib.request.Request(f"https://archive.org/metadata/{ident}", headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = json.load(r)
    m = data.get("metadata", {})
    pdfs = [f["name"] for f in data.get("files", []) if f.get("name", "").lower().endswith(".pdf")]
    return {
        "identifier": ident,
        "title": _txt(m.get("title")),
        "date": _txt(m.get("date") or m.get("year")),
        "creator": _txt(m.get("creator")),
        "publisher": _txt(m.get("publisher")),
        "language": _txt(m.get("language")),
        "rights": _txt(m.get("possible-copyright-status") or m.get("rights") or m.get("licenseurl")),
        "contributor": _txt(m.get("contributor")),
        "pages": _txt(m.get("imagecount")),
        "pdfs": " ; ".join(pdfs[:3]),
    }


def chercher(q: str, n: int = 15) -> list[str]:
    import urllib.parse
    url = "https://archive.org/advancedsearch.php?" + urllib.parse.urlencode(
        {"q": f"({q}) AND mediatype:texts", "fl[]": "identifier", "rows": n, "output": "json"})
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        docs = json.load(r)["response"]["docs"]
    time.sleep(1)
    return [d["identifier"] for d in docs]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--fichier")
    ap.add_argument("--chercher", action="append", default=[],
                    help="requête advancedsearch, ex. 'creator:(Kapp, Gisbert)'")
    a = ap.parse_args()
    ids = list(a.ids)
    for q in a.chercher:
        ids += chercher(q)
    if a.fichier:
        ids += [l.strip() for l in Path(a.fichier).read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#")]
    rows = []
    for i in ids:
        try:
            rows.append(lire(i))
        except Exception as e:  # noqa: BLE001
            rows.append({"identifier": i, "title": f"ERREUR {e}"})
        time.sleep(1)
    OUT.parent.mkdir(exist_ok=True)
    cols = ["identifier", "title", "date", "creator", "publisher", "language", "rights", "contributor", "pages", "pdfs"]
    with OUT.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    for r in rows:
        print(" | ".join(r.get(c, "") for c in cols))
    print(f"Écrit : {OUT}")


if __name__ == "__main__":
    main()
