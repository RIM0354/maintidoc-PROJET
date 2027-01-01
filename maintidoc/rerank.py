"""Reranking : un cross-encoder relit chaque couple (question, passage) et le note.

Différence avec la recherche vectorielle (bi-encodeur) : BGE encode la question et le passage
SÉPARÉMENT puis compare deux vecteurs ; le cross-encoder lit les deux textes ENSEMBLE, ce qui est
plus précis mais trop lent pour tout le corpus. On l'applique donc aux ~20-30 candidats issus de la fusion RRF.

Trois réglages comparés à l'étape 2 (cahier des charges V2, §5) :
    sans reranker          -> ordre RRF
    reranker d'origine     -> RERANKER_MODEL (BAAI/bge-reranker-v2-m3, multilingue)
    reranker adapté        -> même modèle fine-tuné sur nos triplets (RERANKER_MODEL=chemin du dossier)
"""
import os
from collections.abc import Callable, Sequence
from functools import lru_cache
from typing import TypeVar

T = TypeVar("T")
RERANKER_MODEL = os.getenv("RERANKER_MODEL", "BAAI/bge-reranker-v2-m3")
RERANKER_MAX_LENGTH = 512


@lru_cache(maxsize=2)
def load_cross_encoder(name: str = RERANKER_MODEL):
    from sentence_transformers import CrossEncoder  # import tardif : torch est lourd

    return CrossEncoder(name, max_length=RERANKER_MAX_LENGTH)


class Reranker:
    def __init__(self, model=None, name: str = RERANKER_MODEL):
        self.name = name
        self.model = model  # chargé à la première utilisation (ou doublure dans les tests)

    def score(self, question: str, passages: Sequence[str]) -> list[float]:
        if not passages:
            return []
        self.model = self.model or load_cross_encoder(self.name)
        return [float(s) for s in self.model.predict([(question, p) for p in passages])]

    def rerank(self, question: str, items: Sequence[T], text: Callable[[T], str], top_n: int | None = None
               ) -> list[tuple[T, float]]:
        """Reclasse items selon le score du cross-encoder (meilleur en premier)."""
        scores = self.score(question, [text(it) for it in items])
        ranked = sorted(zip(items, scores), key=lambda x: x[1], reverse=True)
        return ranked[:top_n] if top_n is not None else ranked
