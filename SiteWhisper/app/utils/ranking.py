"""Combinación de varias listas de resultados ordenadas por relevancia."""

from typing import Callable, Hashable, Sequence, TypeVar

T = TypeVar("T")

# Constante de Reciprocal Rank Fusion: reduce el peso de las primeras posiciones
# para que un resultado que aparece en varias listas gane a uno que solo encabeza una
RRF_K = 60


def reciprocal_rank_fusion(
    rankings: Sequence[Sequence[T]],
    key: Callable[[T], Hashable],
    limit: int,
    k: int = RRF_K,
) -> list[T]:
    """
    Une varias listas ordenadas en una sola con Reciprocal Rank Fusion.

    Cada elemento suma ``1 / (k + posición)`` por cada lista en la que aparece. Solo cuentan
    las posiciones, no las puntuaciones originales, así que se pueden combinar búsquedas con
    escalas distintas (distancia de vectores y BM25).

    Args:
        rankings (Sequence[Sequence[T]]): Listas ordenadas.
        key (Callable[[T], Hashable]): Función que identifica un mismo elemento en las
            distintas listas.
        limit (int): Número máximo de elementos.
        k (int): Constante de RRF.

    Returns:
        list[T]: Elementos sin repetir, del más al menos relevante; con la misma puntuación,
            queda antes el que apareció primero.
    """
    scores: dict[Hashable, float] = {}
    items: dict[Hashable, T] = {}
    for ranking in rankings:
        for position, item in enumerate(ranking, start=1):
            item_key = key(item)
            scores[item_key] = scores.get(item_key, 0.0) + 1 / (k + position)
            items.setdefault(item_key, item)

    ordered = sorted(items, key=lambda item_key: scores[item_key], reverse=True)
    return [items[item_key] for item_key in ordered[:limit]]
