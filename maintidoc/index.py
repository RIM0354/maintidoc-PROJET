"""Embeddings open source (BGE) + stockage dans PGVector via LlamaIndex.

Comme sur le schéma de l'activité, la base vectorielle garde des jeux séparés :
    maintidoc_text         passages de texte          (BGE, 384 dim.)
    maintidoc_tables       tableaux en Markdown       (BGE, 384 dim.)
    maintidoc_images       images                     (CLIP, 512 dim.)   -> maintidoc/images.py
    maintidoc_image_desc   descriptions des images    (BGE, 384 dim.)   -> maintidoc/images.py
LlamaIndex préfixe chaque nom par "data_" (ex. table SQL data_maintidoc_text).
"""
import os
from urllib.parse import urlparse

from llama_index.core import StorageContext, VectorStoreIndex
from llama_index.core.base.embeddings.base import BaseEmbedding
from llama_index.core.vector_stores.types import MetadataFilter, MetadataFilters
from llama_index.vector_stores.postgres import PGVectorStore

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://maintidoc:maintidoc@localhost:5432/maintidoc")
EMBED_MODEL = "BAAI/bge-small-en-v1.5"  # open source, 384 dimensions, tourne sur CPU
EMBED_DIM = 384

# Préfixe des tables : MAINTIDOC_TABLE_PREFIX=etape4test range tout dans des tables de test séparées,
# sans toucher aux données déjà indexées (défaut : maintidoc, tables habituelles).
TABLE_PREFIX = os.getenv("MAINTIDOC_TABLE_PREFIX", "maintidoc")
TEXT_TABLE = f"{TABLE_PREFIX}_text"
TABLES_TABLE = f"{TABLE_PREFIX}_tables"
IMAGE_DESC_TABLE = f"{TABLE_PREFIX}_image_desc"
# type de nœud -> table PGVector où il est rangé (les images CLIP ont leur propre table, cf. images.py)
TABLE_BY_TYPE = {"text": TEXT_TABLE, "table": TABLES_TABLE, "image_description": IMAGE_DESC_TABLE}


def get_embed_model() -> BaseEmbedding:
    # import tardif : sentence-transformers/torch sont lourds, les tests peuvent s'en passer
    from llama_index.embeddings.huggingface import HuggingFaceEmbedding

    return HuggingFaceEmbedding(model_name=EMBED_MODEL)


def get_vector_store(table_name: str = TEXT_TABLE, embed_dim: int = EMBED_DIM) -> PGVectorStore:
    u = urlparse(DATABASE_URL)
    return PGVectorStore.from_params(
        host=u.hostname, port=u.port or 5432, user=u.username, password=u.password,
        database=u.path.lstrip("/"), table_name=table_name, embed_dim=embed_dim,
    )


def delete_source(store: PGVectorStore, source: str) -> None:
    """Supprime les nœuds d'un PDF déjà indexé : réindexer le même fichier ne crée pas de doublons."""
    store.delete_nodes(filters=MetadataFilters(filters=[MetadataFilter(key="source", value=source)]))


def build_index(nodes, embed_model: BaseEmbedding | None = None) -> dict[str, VectorStoreIndex]:
    """Range les nœuds texte et tableau chacun dans sa table PGVector. Renvoie un index par type."""
    embed_model = embed_model or get_embed_model()
    indexes = {}
    for kind in ("text", "table"):
        subset = [n for n in nodes if n.metadata["type"] == kind]
        store = get_vector_store(TABLE_BY_TYPE[kind])
        for source in {n.metadata["source"] for n in subset}:
            delete_source(store, source)
        storage = StorageContext.from_defaults(vector_store=store)
        indexes[kind] = VectorStoreIndex(subset, storage_context=storage, embed_model=embed_model)
    return indexes


def load_index(kind: str, embed_model: BaseEmbedding | None = None) -> VectorStoreIndex:
    """Index LlamaIndex branché sur la table PGVector d'un type ("text", "table", "image_description")."""
    return VectorStoreIndex.from_vector_store(get_vector_store(TABLE_BY_TYPE[kind]),
                                              embed_model=embed_model or get_embed_model())
