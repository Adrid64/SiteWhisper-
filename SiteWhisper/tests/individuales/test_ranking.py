"""Reciprocal Rank Fusion: unión de varias listas ordenadas en una sola."""

from app.utils.ranking import reciprocal_rank_fusion


def fuse(*rankings, limit=10):
    """Fusiona las listas con Reciprocal Rank Fusion, usando el propio elemento como clave."""
    return reciprocal_rank_fusion(rankings, key=lambda item: item, limit=limit)


def test_item_in_both_lists_beats_the_top_of_only_one():
    """Un resultado que aparece en las dos listas supera al primero de una sola."""
    assert fuse(["a", "b"], ["c", "b"])[0] == "b"


def test_duplicates_appear_once():
    """Cada resultado aparece una sola vez, aunque esté en varias listas."""
    assert sorted(fuse(["a", "b"], ["b", "a"])) == ["a", "b"]


def test_ties_keep_the_order_of_appearance():
    """Con la misma puntuación, queda antes el que apareció primero."""
    assert fuse(["a"], ["b"]) == ["a", "b"]


def test_result_is_limited():
    """Se devuelven como mucho ``limit`` resultados."""
    assert fuse(["a", "b", "c"], ["d", "e"], limit=3) == ["a", "d", "b"]


def test_empty_list_keeps_the_other_order():
    """Si una búsqueda no encuentra nada, se conserva el orden de la otra."""
    assert fuse(["a", "b", "c"], []) == ["a", "b", "c"]
