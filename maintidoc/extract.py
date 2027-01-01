"""Extraction du PDF en nœuds LlamaIndex : texte, tableaux et images.

PyMuPDF lit le PDF ; LlamaIndex fournit les objets (TextNode) et le découpage
en passages (SentenceSplitter) utilisés ensuite pour l'indexation.
"""
import re
from pathlib import Path

import pymupdf
from llama_index.core.node_parser import SentenceSplitter
from llama_index.core.schema import TextNode

IMAGES_DIR = Path("data/images")
CAPTION_RE = r"^{kind}\s+(\d+)\s*[:\-–].*"
MIN_IMAGE_SIDE = 80  # px : en dessous, c'est un logo ou une icône (fréquent dans les manuels constructeurs)
MAX_PAGE_COVER = 0.8  # une image qui couvre plus de 80 % de la page est le scan de la page entière (livres anciens) :
                      # son texte est déjà dans la couche OCR, la garder remplirait le disque (~2 Mo par page)


def _captions(page_text: str, kind: str) -> list[str]:
    return [m.group(0).strip() for m in re.finditer(CAPTION_RE.format(kind=re.escape(kind)), page_text, re.M)]


def _captions_any(page_text: str, kinds: tuple[str, ...]) -> list[str]:
    """Légendes en anglais ou en français : « Figure 3: », « Fig. 3 : », « Tableau 2 : »..."""
    found = []
    for kind in kinds:
        found += _captions(page_text, kind)
    return found


def extract_nodes(pdf_path: Path, images_dir: Path = IMAGES_DIR, doc_meta: dict | None = None) -> list[TextNode]:
    """Découpe un PDF en nœuds texte / tableau / image.

    doc_meta (cahier des charges V2, §4) : document_id, version, equipment_type, access_groups...
    Chaque nœud reçoit en plus un element_id unique « document:pPAGE:typeN », cité dans les réponses.
    """
    doc = pymupdf.open(pdf_path)
    source = pdf_path.name
    legacy_names = doc_meta is None  # PDF de test de la partie 1 : noms d'images inchangés (page03_img1.png)
    doc_meta = {"document_id": pdf_path.stem, **(doc_meta or {})}
    splitter = SentenceSplitter(chunk_size=512, chunk_overlap=64)
    images_dir.mkdir(parents=True, exist_ok=True)
    prefix = doc_meta["document_id"]
    nodes: list[TextNode] = []

    def element_id(n: int, kind: str, i: int) -> str:
        return f"{prefix}:p{n}:{kind}{i}"

    for page in doc:
        n = page.number + 1
        page_text = page.get_text()
        base = {**doc_meta, "source": source, "page": n}

        # 1) Texte : découpé en passages de ~512 tokens
        for i, chunk in enumerate(splitter.split_text(page_text), start=1):
            nodes.append(TextNode(text=chunk, metadata={**base, "type": "text",
                                                        "element_id": element_id(n, "text", i)}))

        # 2) Tableaux : convertis en Markdown, un nœud par tableau
        captions = _captions_any(page_text, ("Table", "Tableau"))
        # Livres scannés : la détection de tableaux sur une image OCR coûte ~2 s par page et ne trouve
        # presque rien de fiable ; on la saute (le texte OCR des tableaux reste dans les passages texte).
        scanned = doc_meta.get("doc_type") == "ouvrage_ancien"
        for i, table in enumerate([] if scanned else page.find_tables().tables):
            caption = captions[i] if i < len(captions) else ""
            nodes.append(TextNode(
                text=f"{caption}\n{table.to_markdown()}".strip(),
                metadata={**base, "type": "table", "caption": caption, "element_id": element_id(n, "table", i + 1)},
            ))

        # 3) Images : sauvegardées sur disque, indexées via leur légende
        captions = _captions_any(page_text, ("Figure", "Fig."))
        kept = 0
        page_area = abs(page.rect)
        for info in page.get_images(full=True):
            rects = page.get_image_rects(info[0])
            if rects and page_area and max(abs(r & page.rect) for r in rects) / page_area > MAX_PAGE_COVER:
                continue
            pix = pymupdf.Pixmap(doc, info[0])
            if min(pix.width, pix.height) < MIN_IMAGE_SIDE:
                continue
            if pix.n - pix.alpha >= 4:  # CMYK -> RGB
                pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
            kept += 1
            name = f"page{n:02d}_img{kept}.png" if legacy_names else f"{prefix}_p{n:03d}_img{kept}.png"
            path = images_dir / name
            pix.save(path)
            caption = captions[kept - 1] if kept - 1 < len(captions) else ""
            nodes.append(TextNode(
                text=caption or f"Image de la page {n}",
                metadata={**base, "type": "image", "image_path": str(path), "caption": caption,
                          "element_id": element_id(n, "image", kept)},
            ))
    return nodes
