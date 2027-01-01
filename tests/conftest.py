"""Réglages communs aux tests : racine du dépôt dans le chemin d'import, chemin du PDF de test."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PDF = ROOT / "data" / "attention_is_all_you_need.pdf"


@pytest.fixture(scope="session")
def nodes(tmp_path_factory):
    """Extraction du PDF de test, une seule fois pour toute la session (images dans un dossier temporaire)."""
    from maintidoc.extract import extract_nodes

    return extract_nodes(PDF, images_dir=tmp_path_factory.mktemp("images"))
