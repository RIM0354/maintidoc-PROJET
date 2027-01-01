"""Le jeu de scénarios respecte la répartition du cahier des charges V2 (§10)."""
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_repartition_150():
    sc = yaml.safe_load((ROOT / "eval" / "scenarios.yaml").read_text(encoding="utf-8"))["scenarios"]
    assert len(sc) == 150 and len({s["id"] for s in sc}) == 150
    assert Counter(s["category"] for s in sc) == {"texte": 40, "image": 30, "mcp": 20, "absent": 20,
                                                  "acces_validation": 20, "injection": 20}
