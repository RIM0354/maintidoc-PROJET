"""Fusion de plusieurs listes de résultats par Reciprocal Rank Fusion (RRF).

Chaque recherche (texte BGE, tableaux, descriptions d'images, CLIP texte->image...) renvoie sa propre
liste classée, avec des scores qui ne sont pas comparables entre eux (cosinus BGE ≠ cosinus CLIP).
RRF ne regarde que le RANG : score(d) = somme sur les listes de 1 / (k + rang(d)).
Un élément bien classé dans plusieurs listes remonte ; k = 60 est la valeur de l'article d'origine
(Cormack, Clarke et Büttcher, SIGIR 2009), qui limite le poids des toutes premières places.
"""
from collections.abc import Callable, Hashable, Iterable, Sequence
from typing import TypeVar

T = TypeVar("T")
RRF_K = 60


def rrf(rankings: Iterable[Sequence[T]], k: int = RRF_K, key: Callable[[T], Hashable] = lambda x: x,
        top_n: int | None = None) -> list[tuple[T, float]]:
    """Fusionne des listes classées (meilleur en premier). Renvoie (élément, score RRF), score décroissant.

    key identifie un même élément présent dans plusieurs listes (ex. son element_id) ; on garde
    le premier objet rencontré pour cet identifiant.
    """
    scores: dict[Hashable, float] = {}
    first: dict[Hashable, T] = {}
    for ranking in rankings:
        seen = set()
        for rank, item in enumerate(ranking, start=1):
            kid = key(item)
            if kid in seen:  # doublon dans une même liste : seul le meilleur rang compte
                continue
            seen.add(kid)
            first.setdefault(kid, item)
            scores[kid] = scores.get(kid, 0.0) + 1.0 / (k + rank)
    fused = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    if top_n is not None:
        fused = fused[:top_n]
    return [(first[kid], score) for kid, score in fused]
