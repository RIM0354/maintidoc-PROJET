"""Relève, dans chaque document téléchargé, les phrases qui parlent de droits d'auteur ou de licence.

Le rapport (corpus/rapport_droits.md) cite le texte exact et sa page : c'est ce qui permet de
vérifier à la main que chaque document est réutilisable, au lieu de le supposer.

    python scripts/check_rights.py
"""
import csv
import re
import sys
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parent.parent
LOCK = ROOT / "corpus" / "manifest.lock.csv"
OUT = ROOT / "data" / "corpus"
REPORT = ROOT / "corpus" / "rapport_droits.md"
KEYWORDS = re.compile(
    r"(reproduc\w*|copyright|©|droits? (d'auteur|réservés)|tous droits|all rights reserved|licen[cs]e|"
    r"creative commons|public release|public domain|domaine public|distribution is unlimited|"
    r"not subject to copyright|reprinted|with permission|avec l'autorisation|extrait)", re.I)
# Clauses fortes, cherchées dans TOUT le document (la clause WEG est dans les « Remarques », pas forcément au début)
STRONG = re.compile(r"(reproduction (totale|partielle|total)|tous droits réservés|all rights reserved|"
                    r"not subject to copyright|domaine public|public domain|creative commons|licence ouverte|"
                    r"copyright|©|reprinted|with permission|courtesy of|avec l'autorisation)", re.I)
# Fabricants dont un extrait inséré (non couvert par la licence du document) doit être signalé
THIRD_PARTY = re.compile(r"\b(KSB|Grundfos|Wilo|Leroy[- ]Somer|Nidec|ABB|Siemens|Schneider|SEW|Flowserve|Xylem)\b", re.I)


def _norm(text: str) -> str:
    """Recolle les mots coupés en fin de ligne (« repro-\nduction ») et met les espaces à plat."""
    return " ".join(re.sub(r"-\s*\n\s*", "", text).split())


def sentences_with(text: str, pattern: re.Pattern, width: int = 160) -> list[str]:
    out = []
    for m in pattern.finditer(text):
        a, b = max(0, m.start() - width), min(len(text), m.end() + width)
        out.append(" ".join(text[a:b].split()))
    return out


def main() -> int:
    rows = list(csv.DictReader(open(LOCK, encoding="utf-8")))
    lines = ["# Relevé des mentions de droits (généré par scripts/check_rights.py)", "",
             "Extraits cités tels quels, avec la page. Pages lues : les 4 premières et les 2 dernières, plus les clauses",
             "explicites (reproduction, domaine public, licence...) cherchées dans tout le document ;",
             "les noms de fabricants tiers sont cherchés dans tout le document.", ""]
    for r in rows:
        doc = pymupdf.open(OUT / r["fichier"])
        n = doc.page_count
        pages = sorted(set(list(range(min(4, n))) + list(range(max(0, n - 2), n))))
        lines += [f"## {r['doc_id']} ({n} pages)", ""]
        first = " ".join(doc[0].get_text().split())[:200]
        lines += [f"- Début de la page 1 : « {first} »"]
        found = False
        for p in pages:
            for s in sentences_with(_norm(doc[p].get_text()), KEYWORDS)[:4]:
                lines.append(f"- p. {p + 1} : « {s} »")
                found = True
        for p in range(n):
            if p in pages:
                continue
            for s in sentences_with(_norm(doc[p].get_text()), STRONG)[:2]:
                lines.append(f"- p. {p + 1} (clause) : « {s} »")
                found = True
        if not found:
            lines.append("- Aucune mention de droits trouvée dans le document.")
        third = {}
        for p in range(n):
            for m in THIRD_PARTY.finditer(doc[p].get_text()):
                third.setdefault(m.group(1).upper(), set()).add(p + 1)
        if third:
            lines.append("- Fabricants tiers cités : " + "; ".join(
                f"{k} (p. {', '.join(map(str, sorted(v)[:8]))})" for k, v in sorted(third.items())))
        lines.append("")
    REPORT.write_text("\n".join(lines), encoding="utf-8")
    print(f"Rapport écrit : {REPORT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
