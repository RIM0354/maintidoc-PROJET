"""Tests de bout en bout sur le vrai PDF : PGVector + BGE + Qwen via Ollama.

Ils demandent `docker compose up -d`, Ollama lancé avec qwen2.5:3b, et le PDF déjà indexé
(`python scripts/index_pdf.py`). Sinon ils sont ignorés. Lancement : `pytest -m integration`.
"""
import socket
from urllib.parse import urlparse

import pytest

from maintidoc.index import DATABASE_URL


def _port_ouvert(host, port):
    try:
        socket.create_connection((host, port), timeout=1).close()
        return True
    except OSError:
        return False


_db = urlparse(DATABASE_URL)
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not _port_ouvert(_db.hostname, _db.port or 5432), reason="PostgreSQL/PGVector absent"),
]
needs_ollama = pytest.mark.skipif(not _port_ouvert("localhost", 11434), reason="Ollama absent")


@pytest.fixture(scope="module")
def pipeline():
    from maintidoc.rag import RagPipeline

    return RagPipeline()


def test_recherche_retrouve_le_passage_sur_les_tetes(pipeline):
    sources = pipeline.retrieve("How many attention heads does the base Transformer use?")
    assert any(s.page == 5 and "h = 8" in s.text for s in sources)


def test_recherche_retrouve_le_tableau_bleu(pipeline):
    sources = pipeline.retrieve("BLEU score of the big Transformer on English-to-German")
    assert any(s.page == 8 for s in sources)


def test_recherche_clip_trouve_une_image():
    from maintidoc.images import search_images

    hits = search_images("architecture diagram of the Transformer")
    assert hits and all(m["page"] in (3, 4) for _, m in hits)


@needs_ollama
def test_reponse_rag_contient_8_et_une_citation(pipeline):
    answer = pipeline.answer("How many attention heads does the base Transformer use?")
    assert "8" in answer.text and "[" in answer.text
