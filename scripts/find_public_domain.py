"""Recherche de candidats LIBRES DE DROITS sur Internet Archive (pompes et moteurs électriques).

Deux pistes, toutes deux vérifiables :
1. manuels techniques du gouvernement américain (US Army TM, Navy NAVEDTRA...) : œuvres fédérales,
   non protégées (17 U.S.C. § 105) ; la clause est ensuite relue dans le document ;
2. ouvrages publiés avant 1930 : domaine public aux États-Unis ; on note aussi la date de décès de
   l'auteur quand elle est connue (domaine public au Maroc et en France : 70 ans après le décès).

Ne télécharge rien : écrit corpus/candidats_domaine_public.csv à relire avant d'ajouter au manifeste.

    python scripts/find_public_domain.py
"""
import csv
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "corpus" / "candidats_domaine_public.csv"
UA = "MaintiDoc-projet-etudiant/1.0 (usage pedagogique non commercial)"
QUERIES = {
    "us_gov_pompe": 'mediatype:texts AND (title:("TM 5-4320" OR "TM 10-4320" OR "TM 9-4320") OR '
                    '(title:(pump) AND title:("technical manual" OR "field manual" OR NAVEDTRA OR NAVSHIPS)))',
    "us_gov_moteur": 'mediatype:texts AND (title:(motor OR motors OR generator) AND '
                     'title:("technical manual" OR NAVEDTRA OR NEETS OR "training manual" OR "TM 5-" OR "TM 11-"))',
    "ancien_pompe": 'mediatype:texts AND title:(pump OR pumps OR pumping OR pompes) AND date:[1850-01-01 TO 1929-12-31]',
    "ancien_moteur": 'mediatype:texts AND title:("electric motor" OR "electric motors" OR "moteurs électriques" OR '
                     '"dynamo" OR "induction motor") AND date:[1880-01-01 TO 1929-12-31]',
}
FIELDS = ["identifier", "title", "date", "creator", "publisher", "licenseurl", "rights", "possible-copyright-status",
          "language", "imagecount"]


def search(q: str, rows: int = 150) -> list[dict]:
    params = [("q", q), ("rows", rows), ("output", "json"), ("sort[]", "downloads desc")] + [("fl[]", f) for f in FIELDS]
    url = "https://archive.org/advancedsearch.php?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=60) as r:
        return json.load(r)["response"]["docs"]


def main() -> int:
    seen, rows = set(), []
    for piste, q in QUERIES.items():
        for d in search(q):
            if d["identifier"] in seen:
                continue
            seen.add(d["identifier"])
            flat = {k: (" | ".join(v) if isinstance(v, list) else v) for k, v in d.items()}
            rows.append({"piste": piste, **{f: flat.get(f, "") for f in FIELDS},
                         "pdf": f"https://archive.org/download/{d['identifier']}",
                         "page": f"https://archive.org/details/{d['identifier']}"})
        time.sleep(1)
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["piste", *FIELDS, "pdf", "page"])
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} candidats -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
