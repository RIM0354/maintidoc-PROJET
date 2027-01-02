"""Réglages communs aux tests : racine du dépôt dans le chemin d'import, chemin du PDF de test."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PDF = ROOT / "data" / "attention_is_all_you_need.pdf"
# Le PDF n'est pas dans Git : le télécharger depuis https://arxiv.org/pdf/1706.03762 (voir README).


@pytest.fixture(scope="session")
def nodes(tmp_path_factory):
    """Extraction du PDF de test, une seule fois pour toute la session (images dans un dossier temporaire)."""
    if not PDF.exists():
        pytest.skip("PDF de test absent : télécharger https://arxiv.org/pdf/1706.03762 dans data/attention_is_all_you_need.pdf")
    from maintidoc.extract import extract_nodes

    return extract_nodes(PDF, images_dir=tmp_path_factory.mktemp("images"))
