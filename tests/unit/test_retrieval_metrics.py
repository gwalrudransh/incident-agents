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


def test_context_precision_and_recall_at_k() -> None:
    from eval.retrieval_metrics import context_metrics
    # chunk refs the agent would see (top 3), and the runbook that should be there
    seen = [["a#1", "a#2", "b#1"], ["x#1", "y#1", "z#1"], ["q#1", "q#2", "q#3"]]
    m = context_metrics(seen, ["a", "b", "q"], k=3)
    assert math.isclose(m["precision@3"], (2 / 3 + 0 + 1) / 3)
    assert math.isclose(m["recall@3"], 2 / 3)


def test_context_metrics_only_look_at_the_first_k() -> None:
    from eval.retrieval_metrics import context_metrics
    m = context_metrics([["x#1", "x#2", "a#1"]], ["a"], k=2)
    assert m == {"precision@2": 0.0, "recall@2": 0.0}
