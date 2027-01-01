"""Outils du jeu d'adaptation du reranker : recherche BM25, négatifs difficiles, découpage par document.

Méthode (inspirée d'InPars, Abonizio et al. 2023) :
1. un LLM écrit une question à partir d'un passage (le passage est donc la bonne réponse) ;
2. filtre automatique : BM25 doit retrouver ce passage dans ses 20 premiers résultats, sinon la
   question est trop vague ou hors sujet ;
3. négatifs difficiles : passages très bien classés par BM25 mais qui ne sont PAS le bon
   (même vocabulaire, autre information), en évitant la même page du même document ;
4. relecture humaine (scripts/review_triplets.py) : seuls les exemples validés par rim comptent
   comme « vérifiés » ;
5. découpage PAR DOCUMENT : aucun document du test n'apparaît dans l'entraînement (pas de fuite).
"""
import csv
import hashlib
import math
import re
from collections import Counter, defaultdict

TOKEN = re.compile(r"\w+", re.UNICODE)
STOP = set("""le la les un une des du de d l et ou à au aux en dans sur pour par avec sans ce cette ces est sont
être a ont il elle on ne pas plus que qui quoi quel quelle quels quelles comment pourquoi the of and to in is
for on with by be are this that it as or an at from""".split())


def tokenize(text: str) -> list[str]:
    return [t for t in TOKEN.findall(text.lower()) if t not in STOP and len(t) > 1]


class BM25:
    """BM25 Okapi minimal (k1 = 1,5 ; b = 0,75), sans dépendance externe."""

    def __init__(self, docs: list[str], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.tokens = [tokenize(d) for d in docs]
        self.lengths = [len(t) for t in self.tokens]
        self.avg = sum(self.lengths) / max(1, len(self.lengths))
        self.tf = [Counter(t) for t in self.tokens]
        df = Counter(w for t in self.tokens for w in set(t))
        n = len(docs)
        self.idf = {w: math.log(1 + (n - c + 0.5) / (c + 0.5)) for w, c in df.items()}
        self.index = defaultdict(list)
        for i, tf in enumerate(self.tf):
            for w in tf:
                self.index[w].append(i)

    def search(self, query: str, top_k: int = 20) -> list[tuple[int, float]]:
        scores = defaultdict(float)
        for w in set(tokenize(query)):
            idf = self.idf.get(w)
            if idf is None:
                continue
            for i in self.index[w]:
                f = self.tf[i][w]
                scores[i] += idf * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * self.lengths[i] / self.avg))
        return sorted(scores.items(), key=lambda x: x[1], reverse=True)[:top_k]


def hard_negatives(bm25: BM25, passages: list[dict], query: str, positive_idx: int, n: int = 3,
                   skip_top: int = 0) -> list[int]:
    """Passages bien classés pour la question, mais différents du bon (et pas sur la même page du même document)."""
    pos = passages[positive_idx]
    out = []
    for i, _ in bm25.search(query, top_k=50)[skip_top:]:
        p = passages[i]
        if i == positive_idx or (p["document_id"] == pos["document_id"] and p["page"] == pos["page"]):
            continue
        if p["text"].strip() == pos["text"].strip():
            continue
        out.append(i)
        if len(out) == n:
            break
    return out


GROUP_ALIASES = {"WEG-W60-13503932": "WEG-W60"}  # deux éditions du même manuel : même groupe


def group_of(document_id: str) -> str:
    """Documents qui parlent du même équipement : le dossier technique et ses dossiers questions
    (EDU-POMPE-TLS-DTR, -E2A, -E2B), ou deux éditions d'un manuel. Ils vont ensemble en train ou en test."""
    if document_id in GROUP_ALIASES:
        return GROUP_ALIASES[document_id]
    g = re.sub(r"-(DTR-ANC|DTR|E2A|E2B)$", "", document_id)
    return "WEG-W60" if g == "WEG-W60-2022" else g


def split_documents(doc_ids_by_family: dict[str, list[str]], test_share: float = 0.2) -> dict[str, str]:
    """Découpage par groupe d'équipement, famille par famille : au moins un groupe de test par famille
    (s'il y en a au moins deux), l'ordre étant fixé par hachage pour être reproductible."""
    split = {}
    for docs in doc_ids_by_family.values():
        groups = sorted({group_of(d) for d in docs}, key=lambda g: hashlib.sha256(g.encode()).hexdigest())
        k = max(1, round(test_share * len(groups))) if len(groups) > 1 else 0
        test_groups = set(groups[:k])
        for d in docs:
            split[d] = "test" if group_of(d) in test_groups else "train"
    return split


def allowed_documents(manifest_path) -> set[str]:
    """Documents du corpus actuel (corpus/manifest.csv). Un document retiré du manifeste
    (règle de droits de rim : libre partout) disparaît aussi des passages, des questions et des triplets."""
    with open(manifest_path, encoding="utf-8") as f:
        return {r["doc_id"] for r in csv.DictReader(f)}


def doc_of(element_id: str) -> str:
    """element_id = '<document_id>:p<page>:<type><i>' -> document_id."""
    return element_id.split(":p", 1)[0]


# Jeu de test fixé par document (pas de fuite : aucun passage d'un document de test n'est vu à
# l'entraînement). 6 documents sur 30 (environ 20 %), choisis AVANT la génération du grand jeu
# (1er janvier 2027, 21:15) pour couvrir les deux familles : pompes et hydraulique (TM 5-813-9,
# Unwin), moteurs et électricité (Behrend, Kapp, Electric motor drive), fiabilité (TM 5-698-1).
# Les 2 premiers étaient déjà le test du petit essai du soir.
TEST_DOCUMENTS = {"USARMY-TM-5-813-9", "USARMY-TM-5-698-1", "IA-treatiseonhydrau00unwirich",
                  "IA-inductionmotorot00behrrich", "IA-alternatecurrent00kapprich", "IA-electricmotordri00newyrich"}


def split_of(document_id: str) -> str:
    return "test" if document_id in TEST_DOCUMENTS else "train"
