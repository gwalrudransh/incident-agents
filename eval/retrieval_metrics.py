"""How well search finds the right runbook: hit@1, hit@3 and mean reciprocal rank."""

from collections.abc import Sequence


def dedupe_in_order(chunk_ids: Sequence[str]) -> list[str]:
    """Chunk ids look like 'runbooks/x.md#section'; rank runbooks by their best chunk."""
    seen: dict[str, None] = {}
    for c in chunk_ids:
        seen.setdefault(c.split("#", 1)[0], None)
    return list(seen)


def retrieval_metrics(ranked: Sequence[Sequence[str]], expected: Sequence[str]) -> dict[str, float]:
    n = len(expected)
    hit1 = hit3 = rr = 0.0
    for got, want in zip(ranked, expected, strict=True):
        if want in got:
            pos = list(got).index(want) + 1
            hit1 += pos == 1
            hit3 += pos <= 3
            rr += 1.0 / pos
    return {"hit@1": hit1 / n, "hit@3": hit3 / n, "mrr": rr / n}


def context_metrics(seen: Sequence[Sequence[str]], expected: Sequence[str],
                    k: int = 3) -> dict[str, float]:
    """What the agent actually reads: the first k chunks returned for each query.

    precision@k is the share of those chunks that come from the right runbook; recall@k is the
    share of queries where at least one of them does. Each query has one right runbook.
    """
    n = len(expected)
    precision = recall = 0.0
    for chunks, want in zip(seen, expected, strict=True):
        top = [c.split("#", 1)[0] for c in chunks[:k]]
        right = sum(1 for r in top if r == want)
        precision += right / k
        recall += right > 0
    return {f"precision@{k}": precision / n, f"recall@{k}": recall / n}
