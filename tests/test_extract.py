"""Point 2 : extraction du texte, des tableaux et des images du PDF (sans base ni modèle)."""
from collections import Counter
from pathlib import Path

from maintidoc.extract import _captions


def test_les_trois_types_de_contenu_sont_extraits(nodes):
    counts = Counter(n.metadata["type"] for n in nodes)
    assert counts["text"] > 10
    assert counts["table"] == 3   # pages 6, 8 et 9 (l'article en a 4 : limite connue de find_tables)
    assert counts["image"] == 3   # 1 image page 3, 2 images page 4


def test_chaque_noeud_porte_ses_metadonnees(nodes):
    for n in nodes:
        assert n.metadata["source"] == "attention_is_all_you_need.pdf"
        assert 1 <= n.metadata["page"] <= 11
        assert n.text.strip()


def test_les_images_sont_sauvegardees_sur_disque(nodes):
    images = [n for n in nodes if n.metadata["type"] == "image"]
    assert sorted(n.metadata["page"] for n in images) == [3, 4, 4]
    for n in images:
        assert Path(n.metadata["image_path"]).is_file()


def test_la_figure_1_est_rattachee_a_la_page_3(nodes):
    fig1 = [n for n in nodes if n.metadata["type"] == "image" and n.metadata["caption"].startswith("Figure 1")]
    assert len(fig1) == 1 and fig1[0].metadata["page"] == 3


def test_les_tableaux_sont_en_markdown_avec_leur_legende(nodes):
    tables = [n for n in nodes if n.metadata["type"] == "table"]
    assert all("|" in n.text for n in tables)
    assert any(n.metadata["caption"].startswith("Table 2") for n in tables)   # scores BLEU, page 8


def test_legende_detectee_seulement_en_debut_de_ligne():
    texte = "Figure 1: The Transformer\nvoir la Figure 2 plus bas\nFigure 2: Attention"
    assert _captions(texte, "Figure") == ["Figure 1: The Transformer", "Figure 2: Attention"]
