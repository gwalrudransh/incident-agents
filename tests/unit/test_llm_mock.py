from datetime import UTC, datetime

from incident_system.llm.mock import MockLLM
from incident_system.llm.schemas import HypothesesOut
from incident_system.llm.usage import InMemoryLLMSink

NOW = datetime(2026, 12, 12, tzinfo=UTC).isoformat()


def _ev(i: str, kind: str, service: str, summary: str) -> dict[str, object]:
    return {"id": i, "kind": kind, "service": service, "summary": summary, "first_seen": NOW,
            "count": 5, "ref": i, "confidence": 0.8}


async def test_mock_bad_deploy_hypothesis() -> None:
    llm = MockLLM(InMemoryLLMSink())
    payload = {
        "incident": {"service": "orders-svc"},
        "evidence": [
            _ev("e1", "change_event", "orders-svc", "deploy version 1.3"),
            _ev("e2", "log_anomaly", "orders-svc", "500 NullReference in price calc v1.3"),
        ],
        "references": [],
        "rejected": [],
    }
    out = await llm.complete_json("generate_hypotheses", payload, HypothesesOut)
    top = max(out.hypotheses, key=lambda h: h.confidence)
    assert top.failure_mode == "bad_deploy"
    assert set(top.evidence_ids) == {"e1", "e2"}


async def test_mock_unknown_pattern_low_confidence() -> None:
    llm = MockLLM(InMemoryLLMSink())
    payload = {
        "incident": {"service": "shop-api"},
        "evidence": [_ev("e1", "log_anomaly", "shop-api", "strange thing happened")],
        "references": [],
        "rejected": [],
    }
    out = await llm.complete_json("generate_hypotheses", payload, HypothesesOut)
    assert len(out.hypotheses) == 1
    assert out.hypotheses[0].confidence < 0.4


async def test_mock_skips_rejected_failure_modes() -> None:
    llm = MockLLM(InMemoryLLMSink())
    payload = {
        "incident": {"service": "orders-svc"},
        "evidence": [
            _ev("e1", "log_anomaly", "orders-svc", "db pool timeout acquiring connection")
        ],
        "references": [],
        "rejected": ["db_pool_exhaustion"],
    }
    out = await llm.complete_json("generate_hypotheses", payload, HypothesesOut)
    assert all(h.failure_mode != "db_pool_exhaustion" for h in out.hypotheses)


async def test_mock_records_zero_cost_call() -> None:
    sink = InMemoryLLMSink()
    llm = MockLLM(sink)
    await llm.complete_json("generate_hypotheses", {"evidence": [], "references": [],
                            "rejected": [], "incident": {"service": "x"}}, HypothesesOut,
                            incident_id="inc-1", agent="diagnosis")
    assert len(sink.calls) == 1
    call = sink.calls[0]
    assert call.cost_usd == 0 and call.incident_id == "inc-1" and call.agent == "diagnosis"
    assert call.input_tokens > 0
