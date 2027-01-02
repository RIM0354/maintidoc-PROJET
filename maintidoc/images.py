"""Traitement des images : embeddings CLIP + descriptions textuelles indexables.

Pour chaque image du PDF :
1. CLIP calcule un vecteur image (table maintidoc_images) : une question en texte retrouve l'image.
2. CLIP donne aussi une première description « zéro-shot » : il compare l'image à une liste
   d'étiquettes (schéma d'architecture, tableau, photo de panneau...) et garde les plus proches.
   CLIP ne sait pas écrire de phrase, il ne fait que choisir parmi des étiquettes.
3. Le modèle vision d'Ollama (Qwen2.5-VL) écrit une description en phrases.
La description finale (légende + étiquettes CLIP + phrases) est vectorisée avec BGE
(table maintidoc_image_desc), ce qui rend l'image interrogeable comme un texte.
"""
import os
from functools import lru_cache

import ollama
from llama_index.core import StorageContext, VectorStoreIndex
from llama_index.core.schema import TextNode
from llama_index.core.vector_stores.types import VectorStoreQuery
from PIL import Image

from maintidoc.index import IMAGE_DESC_TABLE, TABLE_PREFIX, delete_source, get_embed_model, get_vector_store

CLIP_MODEL = "clip-ViT-B-32"  # open source, image et texte dans le même espace (512 dim)
CLIP_DIM = 512
CLIP_TABLE = f"{TABLE_PREFIX}_images"  # table "data_maintidoc_images" par défaut
VISION_MODEL = os.getenv("VISION_MODEL", "qwen2.5vl:3b")  # modèle vision servi par Ollama
DESCRIBE_PROMPT = (
    "Describe this technical figure or photo in 2-4 sentences: the components, "
    "labels, arrows, indicator lights or values that are visible."
)
# Étiquettes candidates pour la description zéro-shot par CLIP (documents techniques / maintenance)
CLIP_LABELS = [
    "an architecture diagram with boxes and arrows",
    "a flowchart of a process",
    "a table of numbers",
    "a line chart or plot",
    "a heatmap or attention visualization",
    "a photo of a machine or industrial equipment",
    "a photo of a control panel with indicator lights",
    "an electrical wiring schematic",
    "a mechanical technical drawing",
    "a page of text",
]


@lru_cache(maxsize=1)
def _clip():
    from sentence_transformers import SentenceTransformer  # import tardif : torch est lourd

    return SentenceTransformer(CLIP_MODEL)


def clip_embed_image(path: str) -> list[float]:
    return _clip().encode(Image.open(path).convert("RGB"), normalize_embeddings=True).tolist()


def clip_embed_text(text: str) -> list[float]:
    return _clip().encode(text, normalize_embeddings=True).tolist()


def rank_labels(image_vec, label_vecs, labels: list[str], top: int = 2) -> list[tuple[str, float]]:
    """Classement zéro-shot : similarité cosinus image/étiquette, puis softmax (échelle 100 comme CLIP)."""
    import numpy as np

    logits = 100 * np.asarray(label_vecs) @ np.asarray(image_vec)
    probs = np.exp(logits - logits.max())
    probs /= probs.sum()
    best = probs.argsort()[::-1][:top]
    return [(labels[i], round(float(probs[i]), 3)) for i in best]


def clip_labels(path: str, top: int = 2) -> list[tuple[str, float]]:
    label_vecs = _clip().encode([f"a picture of {label}" for label in CLIP_LABELS], normalize_embeddings=True)
    return rank_labels(clip_embed_image(path), label_vecs, CLIP_LABELS, top)


def describe_image(path: str) -> str:
    """Description en phrases par le modèle vision (Ollama)."""
    resp = ollama.chat(
        model=VISION_MODEL,
        messages=[{"role": "user", "content": DESCRIBE_PROMPT, "images": [path]}],
    )
    return resp["message"]["content"].strip()


def full_description(caption: str, labels: list[tuple[str, float]], vlm_text: str) -> str:
    clip_part = "CLIP: " + ", ".join(f"{label} ({p:.0%})" for label, p in labels)
    return "\n".join(part for part in (caption, clip_part, vlm_text) if part)


def index_images(image_nodes: list[TextNode], embed_model=None) -> None:
    """Pour chaque image : vecteur CLIP (table images) + description (table des descriptions)."""
    clip_store, desc_store = get_vector_store(CLIP_TABLE, CLIP_DIM), get_vector_store(IMAGE_DESC_TABLE)
    for source in {n.metadata["source"] for n in image_nodes}:
        delete_source(clip_store, source)
        delete_source(desc_store, source)

    clip_nodes, desc_nodes = [], []
    for node in image_nodes:
        path = node.metadata["image_path"]
        labels = clip_labels(path)
        try:
            vlm_text = describe_image(path)
        except Exception as e:  # modèle vision absent : on garde au moins la description CLIP
            print(f"Modèle vision indisponible pour {path} ({e}) : description CLIP seule.")
            vlm_text = ""
        description = full_description(node.metadata.get("caption", ""), labels, vlm_text)
        meta = {**node.metadata, "description": description, "clip_labels": [label for label, _ in labels]}
        clip_nodes.append(TextNode(text=node.text, metadata=meta, embedding=clip_embed_image(path)))
        desc_nodes.append(TextNode(text=description, metadata={**meta, "type": "image_description"}))
    clip_store.add(clip_nodes)
    VectorStoreIndex(desc_nodes, storage_context=StorageContext.from_defaults(vector_store=desc_store),
                     embed_model=embed_model or get_embed_model())


def search_images(query: str, top_k: int = 3, groups=None) -> list[tuple[float, dict]]:
    """Recherche d'images par texte via CLIP : renvoie (score, métadonnées) du plus proche au moins proche.
    groups : groupes d'accès de l'utilisateur, filtrés par PGVector AVANT la recherche (None = pas de filtre)."""
    from maintidoc.rag import group_filter  # import tardif : évite un import croisé

    result = get_vector_store(CLIP_TABLE, CLIP_DIM).query(
        VectorStoreQuery(query_embedding=clip_embed_text(query), similarity_top_k=top_k,
                         filters=None if groups is None else group_filter(groups))
    )
    return list(zip(result.similarities or [], [n.metadata for n in result.nodes]))


def search_similar_images(path: str, top_k: int = 2) -> list[tuple[float, dict]]:
    """Recherche image -> image via CLIP : figures du document qui ressemblent à une photo jointe."""
    result = get_vector_store(CLIP_TABLE, CLIP_DIM).query(
        VectorStoreQuery(query_embedding=clip_embed_image(path), similarity_top_k=top_k)
    )
    return list(zip(result.similarities or [], [n.metadata for n in result.nodes]))


def photo_hint(description: str, similar: list[tuple[float, dict]]) -> str:
    """Texte ajouté à la question quand une photo est jointe : description + figures proches (CLIP)."""
    hint = f"[Photo jointe, description automatique : {description}]"
    if similar:
        figures = "; ".join(f"p. {m['page']} {m.get('caption') or 'image'} (similarité {score:.2f})"
                            for score, m in similar)
        hint += f"\n[Figures du document les plus proches de la photo (CLIP) : {figures}]"
    return hint
