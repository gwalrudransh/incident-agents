import math

from eval.metrics import (
    RunResult,
    false_alarm_rate,
    llm_usage,
    recovery_times,
    resolution_success_rate,
    root_cause_accuracy,
    tool_call_success_rate,
)


def run(scenario: str, expected: str | None, ranked: list[str], *, fa_expected: bool = False,
        fa: bool = False, executed: bool = True, verified: bool = True,
        times: tuple[float | None, float | None, float | None] = (30, 60, 150)) -> RunResult:
    opened, approval, resolved = times
    return RunResult(scenario=scenario, expected_failure_mode=expected,
                     expected_false_alarm=fa_expected, raised=True, is_false_alarm=fa,
                     ranked_failure_modes=ranked, status="resolved" if verified else "escalated",
                     action_executed=executed, verified=verified, fault_at=0.0,
                     opened_at=opened, approval_requested_at=approval, resolved_at=resolved)


RUNS = [
    run("bad_deploy", "bad_deploy", ["bad_deploy", "unknown"]),
    run("db_pool", "db_pool_exhaustion", ["bad_deploy", "db_pool_exhaustion"], verified=False,
        times=(40, 80, None)),
    run("slow_upstream", "slow_upstream", ["memory_leak", "unknown", "bad_deploy",
                                           "slow_upstream"], executed=False, verified=False,
        times=(20, None, None)),
    run("flapping", None, [], fa_expected=True, fa=False, executed=False, verified=False,
        times=(10, None, None)),
]


def test_root_cause_accuracy_top1_and_top3() -> None:
    # 3 scored runs (flapping has no cause): top-1 hit 1/3, top-3 hit 2/3
    top1, top3 = root_cause_accuracy(RUNS)
    assert math.isclose(top1, 1 / 3) and math.isclose(top3, 2 / 3)


def test_resolution_success_rate_counts_only_executed_fixes() -> None:
    assert resolution_success_rate(RUNS) == 0.5


def test_false_alarm_rate() -> None:
    # flapping raised and not recognised as a false alarm: 1 of 4 incidents raised
    assert false_alarm_rate(RUNS) == 0.25
    recognised = [*RUNS[:3], run("flapping", None, [], fa_expected=True, fa=True,
                                 executed=False, verified=False)]
    assert false_alarm_rate(recognised) == 0.0


def test_recovery_times_are_p50_seconds() -> None:
    t = recovery_times(RUNS)
    assert t == {"mttd_s": 25.0, "mtta_s": 35.0, "mttr_s": 150.0}


def test_recovery_times_empty_is_nan() -> None:
    assert math.isnan(recovery_times([])["mttr_s"])


def test_tool_call_success_rate_overall_and_per_tool() -> None:
    audit = [{"tool": "query_logs", "ok": True}, {"tool": "query_logs", "ok": False},
             {"tool": "query_range", "ok": True}, {"tool": "query_range", "ok": True}]
    assert tool_call_success_rate(audit) == {"overall": 0.75, "query_logs": 0.5,
                                             "query_range": 1.0}


def test_llm_usage_per_agent() -> None:
    calls = [
        {"agent": "diagnosis", "input_tokens": 100, "output_tokens": 50, "cost_usd": 0.01,
         "latency_ms": 900.0},
        {"agent": "diagnosis", "input_tokens": 200, "output_tokens": 50, "cost_usd": 0.02,
         "latency_ms": 1100.0},
        {"agent": "monitoring", "input_tokens": 10, "output_tokens": 5, "cost_usd": 0.001,
         "latency_ms": 300.0},
    ]
    u = llm_usage(calls)
    assert u["diagnosis"] == {"calls": 2, "tokens": 400, "cost_usd": 0.03,
                              "p50_latency_ms": 1000.0}
    assert u["monitoring"]["calls"] == 1


def test_undetected_fault_counts_as_root_cause_miss() -> None:
    missed = run("memory_leak", "memory_leak", [], executed=False, verified=False,
                 times=(None, None, None))
    missed.raised = False
    top1, top3 = root_cause_accuracy([run("bad_deploy", "bad_deploy", ["bad_deploy"]), missed])
    assert top1 == 0.5 and top3 == 0.5


def test_citation_scores_read_the_check_section() -> None:
    from eval.metrics import citation_scores
    ok = ("## Citation check\n2 of 2 citations point at evidence or sources retrieved for this "
          "incident.\n")
    bad = ("## Citation check\n1 of 3 citations point at evidence or sources retrieved for this "
           "incident.\n- Unverified: [ev-9]\n- Unverified: [x.md#y]\n")
    none = "## Citation check\nThe report cites no sources.\n"
    s = citation_scores([ok, bad, none, "no section at all"])
    assert s["citations"] == 5 and s["valid"] == 3
    assert math.isclose(s["accuracy"], 3 / 5)
    assert math.isclose(s["reports_with_citations"], 2 / 4)
    assert math.isclose(s["fully_grounded"], 1 / 2)  # of the reports that cite, all valid


def test_citation_scores_with_no_reports_is_nan() -> None:
    from eval.metrics import citation_scores
    assert math.isnan(citation_scores([])["accuracy"])
