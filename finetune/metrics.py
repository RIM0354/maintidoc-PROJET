"""Métriques de recherche demandées par le cahier des charges V2 (§5 et §10), pertinence binaire.

- Recall@5 : la bonne réponse est-elle dans les 5 premiers résultats ? (1 ou 0, moyenné)
- MRR@10   : 1 / rang de la première bonne réponse dans les 10 premiers (0 si absente)
- nDCG@5   : récompense une bonne réponse d'autant plus qu'elle est haut placée,
             normalisée par le meilleur classement possible (1 = parfait)
"""
import math
from collections.abc import Sequence


def recall_at(ranked: Sequence[str], relevant: set[str], k: int = 5) -> float:
    return len(set(ranked[:k]) & relevant) / len(relevant) if relevant else 0.0


def mrr_at(ranked: Sequence[str], relevant: set[str], k: int = 10) -> float:
    for i, doc in enumerate(ranked[:k], start=1):
        if doc in relevant:
            return 1.0 / i
    return 0.0


def ndcg_at(ranked: Sequence[str], relevant: set[str], k: int = 5) -> float:
    dcg = sum(1.0 / math.log2(i + 1) for i, doc in enumerate(ranked[:k], start=1) if doc in relevant)
    ideal = sum(1.0 / math.log2(i + 1) for i in range(1, min(k, len(relevant)) + 1))
    return dcg / ideal if ideal else 0.0


def evaluate(runs: dict[str, list[str]], qrels: dict[str, set[str]]) -> dict[str, float]:
    """runs : question -> classement ; qrels : question -> éléments pertinents. Moyennes sur les questions."""
    qs = [q for q in qrels if q in runs]
    if not qs:
        return {"recall@5": 0.0, "mrr@10": 0.0, "ndcg@5": 0.0, "n": 0}
    return {"recall@5": sum(recall_at(runs[q], qrels[q]) for q in qs) / len(qs),
            "mrr@10": sum(mrr_at(runs[q], qrels[q]) for q in qs) / len(qs),
            "ndcg@5": sum(ndcg_at(runs[q], qrels[q]) for q in qs) / len(qs),
            "n": len(qs)}


def paired_randomization_test(a: list[float], b: list[float], trials: int = 10000, seed: int = 0) -> float:
    """p-valeur (bilatérale) d'un test de randomisation apparié : la différence moyenne a-b est-elle due au hasard ?"""
    import random

    rnd = random.Random(seed)
    diffs = [x - y for x, y in zip(a, b)]
    observed = abs(sum(diffs))
    hits = sum(abs(sum(d if rnd.random() < 0.5 else -d for d in diffs)) >= observed - 1e-12 for _ in range(trials))
    return (hits + 1) / (trials + 1)
