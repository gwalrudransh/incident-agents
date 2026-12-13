"""Evaluation metrics from the spec (section 9). Pure functions over collected runs."""

import math
import re
import statistics
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any


@dataclass
class RunResult:
    scenario: str
    expected_failure_mode: str | None  # None: nothing is actually broken (false-alarm scenario)
    expected_false_alarm: bool
    raised: bool  # an incident was opened
    is_false_alarm: bool  # the Monitoring Agent classified it as a false alarm
    ranked_failure_modes: list[str]  # hypotheses by score, best first
    status: str
    action_executed: bool
    verified: bool
    fault_at: float  # all times: epoch seconds
    opened_at: float | None
    approval_requested_at: float | None
    resolved_at: float | None


def _rate(hits: int, total: int) -> float:
    return hits / total if total else math.nan


def root_cause_accuracy(runs: Sequence[RunResult]) -> tuple[float, float]:
    # a real fault that never raised an incident is a miss, not left out
    scored = [r for r in runs if r.expected_failure_mode is not None]
    top1 = sum(1 for r in scored if r.ranked_failure_modes[:1] == [r.expected_failure_mode])
    top3 = sum(1 for r in scored if r.expected_failure_mode in r.ranked_failure_modes[:3])
    return _rate(top1, len(scored)), _rate(top3, len(scored))


def resolution_success_rate(runs: Sequence[RunResult]) -> float:
    executed = [r for r in runs if r.action_executed]
    return _rate(sum(1 for r in executed if r.verified), len(executed))


def false_alarm_rate(runs: Sequence[RunResult]) -> float:
    raised = [r for r in runs if r.raised]
    missed = sum(1 for r in raised if r.expected_false_alarm and not r.is_false_alarm)
    return _rate(missed, len(raised))


def _p50(xs: list[float]) -> float:
    return statistics.median(xs) if xs else math.nan


def recovery_times(runs: Sequence[RunResult]) -> dict[str, float]:
    """MTTD: fault -> incident opened. MTTA: opened -> approval requested.
    MTTR: fault -> fix verified (resolved runs only). All p50, seconds."""
    return {
        "mttd_s": _p50([r.opened_at - r.fault_at for r in runs if r.opened_at is not None]),
        "mtta_s": _p50([r.approval_requested_at - r.opened_at for r in runs
                        if r.approval_requested_at is not None and r.opened_at is not None]),
        "mttr_s": _p50([r.resolved_at - r.fault_at for r in runs
                        if r.resolved_at is not None and r.verified]),
    }


def tool_call_success_rate(audit: Sequence[Mapping[str, Any]]) -> dict[str, float]:
    by_tool: defaultdict[str, list[bool]] = defaultdict(list)
    for a in audit:
        by_tool[str(a["tool"])].append(bool(a["ok"]))
    out = {"overall": _rate(sum(bool(a["ok"]) for a in audit), len(audit))}
    out.update({t: _rate(sum(oks), len(oks)) for t, oks in sorted(by_tool.items())})
    return out


def llm_usage(calls: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, float]]:
    by_agent: defaultdict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for c in calls:
        by_agent[str(c["agent"])].append(c)
    return {agent: {
        "calls": len(cs),
        "tokens": sum(int(c["input_tokens"]) + int(c["output_tokens"]) for c in cs),
        "cost_usd": round(sum(float(c["cost_usd"]) for c in cs), 6),
        "p50_latency_ms": _p50([float(c["latency_ms"]) for c in cs]),
    } for agent, cs in sorted(by_agent.items())}


_CHECK = re.compile(r"(\d+) of (\d+) citations point at")


def citation_scores(reports: Sequence[str]) -> dict[str, float]:
    """Read each report's own 'Citation check' line: how many of its citations resolve to
    evidence or sources retrieved for that incident."""
    found = valid = cited = grounded = 0
    for text in reports:
        m = _CHECK.search(text)
        if not m:
            continue
        v, f = int(m.group(1)), int(m.group(2))
        found, valid, cited, grounded = found + f, valid + v, cited + 1, grounded + (v == f)
    return {"citations": float(found), "valid": float(valid),
            "accuracy": _rate(valid, found),
            "reports_with_citations": _rate(cited, len(reports)),
            "fully_grounded": _rate(grounded, cited)}
