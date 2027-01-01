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
