"""Tests d'intégration. Lancement : `pytest -m integration` (après `docker compose up -d`).

- Rangement dans PGVector (base seule) : des embeddings factices suffisent, aucun modèle n'est téléchargé.
- Bout en bout (BGE + CLIP + Qwen via Ollama) : demandent le PDF déjà indexé
  (`python scripts/index_pdf.py` puis `python scripts/index_images.py`) et Ollama lancé.
Chaque groupe est ignoré si ce dont il a besoin n'est pas là.
"""
import os
import socket
from urllib.parse import urlparse

import pytest
from llama_index.core import MockEmbedding

from maintidoc import index as idx


def _port_ouvert(host, port):
    try:
        socket.create_connection((host, port), timeout=1).close()
        return True
    except OSError:
        return False


_db = urlparse(idx.DATABASE_URL)
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not _port_ouvert(_db.hostname, _db.port or 5432), reason="PostgreSQL/PGVector absent"),
]
needs_ollama = pytest.mark.skipif(not _port_ouvert("localhost", 11434), reason="Ollama absent")
needs_models = pytest.mark.skipif(os.getenv("MAINTIDOC_SKIP_MODELS") == "1", reason="modèles BGE/CLIP non disponibles")


# ---------- Rangement dans PGVector (tables de test séparées, nettoyées à la fin) ----------

@pytest.fixture
def tables_de_test(monkeypatch):
    names = {"text": "test_text", "table": "test_tables", "image_description": "test_image_desc"}
    monkeypatch.setattr(idx, "TABLE_BY_TYPE", names)
    yield names
    for name in names.values():
        idx.get_vector_store(name).clear()


def _count(table, **meta):
    from llama_index.core.vector_stores.types import VectorStoreQuery
    res = idx.get_vector_store(table).query(VectorStoreQuery(query_embedding=[0.1] * idx.EMBED_DIM,
                                                             similarity_top_k=1000))
    return sum(all(n.metadata.get(k) == v for k, v in meta.items()) for n in res.nodes)


def test_texte_et_tableaux_vont_dans_deux_tables_separees(nodes, tables_de_test):
    fake = MockEmbedding(embed_dim=idx.EMBED_DIM)
    idx.build_index(nodes, fake)
    n_text = sum(n.metadata["type"] == "text" for n in nodes)
    assert _count("test_text") == n_text
    assert _count("test_tables") == 3
    assert _count("test_tables", type="text") == 0 and _count("test_text", type="table") == 0


def test_reindexer_le_meme_pdf_ne_cree_pas_de_doublons(nodes, tables_de_test):
    fake = MockEmbedding(embed_dim=idx.EMBED_DIM)
    idx.build_index(nodes, fake)
    idx.build_index(nodes, fake)
    assert _count("test_tables") == 3


# ---------- Bout en bout sur le vrai index ----------

@pytest.fixture(scope="module")
def pipeline():
    from maintidoc.rag import RagPipeline

    return RagPipeline()


@needs_models
def test_recherche_texte_retrouve_le_passage_sur_les_tetes(pipeline):
    sources = pipeline.retrieve_kind("text", "How many attention heads does the base Transformer use?")
    assert any(s.page == 5 and "h = 8" in s.text for s in sources)


@needs_models
def test_recherche_tableaux_retrouve_le_tableau_bleu(pipeline):
    sources = pipeline.retrieve_kind("table", "BLEU score of the big Transformer on English-to-German")
    assert sources[0].page == 8 and sources[0].type == "table"


@needs_models
def test_recherche_clip_trouve_la_figure_d_architecture():
    from maintidoc.images import search_images

    hits = search_images("architecture diagram of the Transformer")
    assert hits and all(m["page"] in (3, 4) for _, m in hits)
    assert all(m.get("description") for _, m in hits)


@needs_models
@needs_ollama
def test_reponse_rag_contient_8_et_une_citation(pipeline):
    answer = pipeline.answer("How many attention heads does the base Transformer use?")
    assert "8" in answer.text and answer.cited()


# ---------- Filtrage par groupe d'accès (étape 4) : vraie requête PGVector, embeddings factices ----------

def test_filtre_par_groupe_dans_pgvector(monkeypatch):
    """Un utilisateur « pompes » ne récupère jamais un passage « moteurs » : filtre appliqué DANS la requête SQL."""
    import importlib.util
    from pathlib import Path

    from llama_index.core import StorageContext, VectorStoreIndex

    from maintidoc.rag import group_filter

    spec = importlib.util.spec_from_file_location("ip", Path(__file__).resolve().parents[1] / "scripts" / "index_passages.py")
    ip = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ip)
    rows = [{"document_id": "DEMO-P", "version": "v", "page": 3, "element_id": "DEMO-P_p3_t1", "type": "text",
             "equipment_type": "pompe", "text": "cavitation pompe aspiration"},
            {"document_id": "DEMO-M", "version": "v", "page": 7, "element_id": "DEMO-M_p7_t1", "type": "text",
             "equipment_type": "moteur", "text": "roulements moteur échauffement"},
            {"document_id": "DEMO-PM", "version": "v", "page": 9, "element_id": "DEMO-PM_p9_t1", "type": "text",
             "equipment_type": "pompe+moteur", "text": "maintenance générale"}]
    store = idx.get_vector_store("test_groupes")
    try:
        fake = MockEmbedding(embed_dim=idx.EMBED_DIM)
        index = VectorStoreIndex([ip.to_node(r) for r in rows], embed_model=fake,
                                 storage_context=StorageContext.from_defaults(vector_store=store))
        def docs(groups):
            r = index.as_retriever(similarity_top_k=10, filters=group_filter(groups)).retrieve("x")
            return {n.node.metadata["document_id"] for n in r}
        assert docs(["pompes"]) == {"DEMO-P", "DEMO-PM"}
        assert docs(["moteurs"]) == {"DEMO-M", "DEMO-PM"}
        assert docs([]) == set()                                  # sans groupe : rien
        assert docs(["pompes'; DROP TABLE x;--"]) == set()       # valeur rejetée, pas d'injection SQL
    finally:
        store.clear()
