"""Point 3 : description zéro-shot par CLIP (classement des étiquettes) et description finale indexée.

Les vecteurs sont fabriqués à la main : on teste la logique de classement, sans télécharger CLIP.
"""
import numpy as np

from maintidoc.images import CLIP_LABELS, full_description, rank_labels


def test_l_etiquette_la_plus_proche_de_l_image_est_classee_premiere():
    labels = ["a diagram", "a photo", "a chart"]
    label_vecs = np.eye(3)
    image_vec = np.array([0.2, 0.9, 0.1])
    ranked = rank_labels(image_vec, label_vecs, labels, top=2)
    assert [label for label, _ in ranked] == ["a photo", "a diagram"]
    assert ranked[0][1] > 0.99   # softmax à l'échelle 100 : très tranché


def test_description_finale_combine_legende_clip_et_modele_vision():
    text = full_description("Figure 1: The Transformer", [("an architecture diagram with boxes and arrows", 0.93)],
                            "Encoder and decoder stacks with attention blocks.")
    assert text.splitlines() == ["Figure 1: The Transformer",
                                 "CLIP: an architecture diagram with boxes and arrows (93%)",
                                 "Encoder and decoder stacks with attention blocks."]


def test_sans_modele_vision_il_reste_la_description_clip():
    assert full_description("", [("a table of numbers", 0.5)], "") == "CLIP: a table of numbers (50%)"


def test_les_etiquettes_couvrent_les_cas_de_maintenance():
    assert any("control panel" in label for label in CLIP_LABELS)
    assert any("schematic" in label for label in CLIP_LABELS)


def test_indice_photo_avec_figures_proches():
    from maintidoc.images import photo_hint

    hint = photo_hint("An orange indicator light.", [(0.81, {"page": 3, "caption": "Figure 1: The Transformer"})])
    assert hint.splitlines() == [
        "[Photo jointe, description automatique : An orange indicator light.]",
        "[Figures du document les plus proches de la photo (CLIP) : p. 3 Figure 1: The Transformer (similarité 0.81)]",
    ]
    assert photo_hint("x", []) == "[Photo jointe, description automatique : x]"


# --- figures des manuels : groupe d'accès et filtre CLIP ---

FIGURES = [(0.9, {"page": 7, "image_path": "m.png", "caption": "Figure 7: Motor", "groups": ["moteurs"],
                  "document_id": "MANUEL-MOTEUR", "element_id": "MANUEL-MOTEUR:p7:image1"}),
           (0.6, {"page": 3, "image_path": "p.png", "caption": "Figure 3: Pump", "groups": ["pompes"],
                  "document_id": "MANUEL-POMPE", "element_id": "MANUEL-POMPE:p3:image1"})]


class FakeClipStore:
    """Applique comme PGVector le filtre « groups » reçu, avant de garder les plus proches."""

    def query(self, q):
        from types import SimpleNamespace

        rows = FIGURES
        if q.filters is not None:
            allowed = set(q.filters.filters[0].value)
            rows = [r for r in rows if set(r[1]["groups"]) & allowed]
        rows = rows[:q.similarity_top_k]
        return SimpleNamespace(similarities=[s for s, _ in rows], nodes=[SimpleNamespace(metadata=m) for _, m in rows])


def figures_pour(monkeypatch, groups):
    from types import SimpleNamespace

    from maintidoc import images
    from maintidoc.rag import RagPipeline

    monkeypatch.setattr(images, "get_vector_store", lambda *a: FakeClipStore())
    monkeypatch.setattr(images, "clip_embed_text", lambda q: [0.0] * images.CLIP_DIM)
    pipeline = RagPipeline.__new__(RagPipeline)
    pipeline.use_clip = True
    vide = SimpleNamespace(retrieve=lambda q: [])
    pipeline.retrievers, pipeline.indexes = {"image": vide}, {"image": SimpleNamespace(as_retriever=lambda **kw: vide)}
    return pipeline.retrieve_kind("image", "schéma de la pompe", groups=groups)


def test_figure_autorisee_trouvee_avec_document_page_et_element(monkeypatch):
    s, = figures_pour(monkeypatch, ["pompes"])
    assert (s.document_id, s.page, s.element_id) == ("MANUEL-POMPE", 3, "MANUEL-POMPE:p3:image1")


def test_figure_interdite_jamais_renvoyee(monkeypatch):
    # la figure « moteurs » est la plus proche de la question : elle ne doit pourtant pas sortir
    assert all(s.document_id != "MANUEL-MOTEUR" for s in figures_pour(monkeypatch, ["pompes"]))
    assert figures_pour(monkeypatch, []) == []
