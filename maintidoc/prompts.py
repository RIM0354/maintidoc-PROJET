"""Prompts versionnés (dossier prompts/, un fichier YAML par prompt et par version : cahier des charges V2, §7)."""
from functools import lru_cache
from pathlib import Path

import yaml

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
USED = ("answer_v2", "visual_analysis_v1", "evidence_check_v1", "ticket_draft_v1")


@lru_cache(maxsize=None)
def load_prompt(name: str) -> dict:
    data = yaml.safe_load((PROMPTS_DIR / f"{name}.yaml").read_text(encoding="utf-8"))
    if data.get("version") != name:
        raise ValueError(f"prompts/{name}.yaml : le champ version doit valoir « {name} »")
    return data
