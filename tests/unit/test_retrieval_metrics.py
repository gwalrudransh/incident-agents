import math

from eval.retrieval_metrics import dedupe_in_order, retrieval_metrics


def test_dedupe_keeps_first_position_of_each_runbook() -> None:
    assert dedupe_in_order(["a#x", "b#y", "a#z", "c#q"]) == ["a", "b", "c"]


def test_hit_rates_and_mrr() -> None:
    # ranks of the expected runbook: 1st, 3rd, missing
    ranked = [["a", "b"], ["x", "y", "b"], ["x", "y", "z"]]
    expected = ["a", "b", "q"]
    m = retrieval_metrics(ranked, expected)
    assert math.isclose(m["hit@1"], 1 / 3)
    assert math.isclose(m["hit@3"], 2 / 3)
    assert math.isclose(m["mrr"], (1 + 1 / 3 + 0) / 3)


def test_empty_results_score_zero() -> None:
    m = retrieval_metrics([[]], ["a"])
    assert m == {"hit@1": 0.0, "hit@3": 0.0, "mrr": 0.0}
