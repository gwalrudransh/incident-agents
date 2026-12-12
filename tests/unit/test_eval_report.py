from eval.metrics import RunResult
from eval.run_eval import report


def test_report_accepts_api_trace_items() -> None:
    run = RunResult(scenario="bad_deploy", expected_failure_mode="bad_deploy",
                    expected_false_alarm=False, raised=True, is_false_alarm=False,
                    ranked_failure_modes=["bad_deploy"], status="resolved",
                    action_executed=True, verified=True, fault_at=0.0, opened_at=60.0,
                    approval_requested_at=61.0, resolved_at=120.0)
    trace = [
        {"kind": "tool", "at": "t", "agent": "investigation", "name": "query_logs", "ok": True,
         "latency_ms": 5.0, "detail": {"args": {}, "error_type": None}},
        {"kind": "tool", "at": "t", "agent": "investigation", "name": "query_logs", "ok": False,
         "latency_ms": 5.0, "detail": {"args": {}, "error_type": "Timeout"}},
        {"kind": "llm", "at": "t", "agent": "diagnosis", "name": "generate_hypotheses",
         "ok": True, "latency_ms": 1.0,
         "detail": {"model": "mock", "input_tokens": 10, "output_tokens": 5, "cost_usd": 0.0}},
    ]
    extra = {"severity_ok": True, "action_ok": True, "trace": trace}
    md = report([run], [extra], "mock")
    assert "| Tool-call success rate | 50% |" in md
    assert "| query_logs | 50% |" in md
