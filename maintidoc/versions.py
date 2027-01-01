"""Versions liées à chaque exécution (cahier des charges V2, §7 : modèle, prompt, reranker, index)."""
import os

from maintidoc.prompts import USED, load_prompt


def run_versions() -> dict:
    return {
        "llm": os.getenv("LLM_MODEL", "qwen2.5:3b"),
        "vision": os.getenv("VISION_MODEL", "qwen2.5vl:3b"),
        "embeddings": "BAAI/bge-small-en-v1.5",
        "index": os.getenv("MAINTIDOC_TABLE_PREFIX", "maintidoc"),
        "reranker": os.getenv("MAINTIDOC_RERANKER", "aucun"),
        "workflow": os.getenv("MAINTIDOC_WORKFLOW", "fake"),
        "prompts": [load_prompt(n)["version"] for n in USED],
    }
