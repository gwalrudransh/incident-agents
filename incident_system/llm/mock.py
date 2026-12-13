"""Deterministic, rule-based stand-in for Claude so the whole system runs without an API key.
Each task reads the same payload the real prompt would get."""

import json
import time
from datetime import UTC, datetime
from typing import Any

from incident_system.llm.base import LLMTask, T
from incident_system.llm.usage import LLMCall, LLMCallSink

# failure_mode -> (keywords in evidence summaries, default component, confidence, mechanism)
_RULES: list[tuple[str, tuple[str, ...], str | None, float, str]] = [
    ("db_pool_exhaustion", ("pool",), "orders-svc", 0.8,
     "Connection pool too small for load; requests wait for a connection and time out."),
    ("slow_upstream", ("upstream",), "payments-svc", 0.75,
     "Upstream payment provider latency causes request timeouts."),
    ("memory_leak", ("memory", "oom"), "payments-svc", 0.8,
     "Memory grows without bound until the process is killed and restarts."),
]


def _hypotheses(payload: dict[str, Any]) -> dict[str, Any]:
    evidence: list[dict[str, Any]] = payload.get("evidence", [])
    rejected = set(payload.get("rejected", []))
    out: list[dict[str, Any]] = []
    deploys = {e["service"] for e in evidence
               if e["kind"] == "change_event" and "deploy" in e["summary"].lower()}
    for svc in sorted(deploys):
        cited = [e["id"] for e in evidence if e["service"] == svc]
        if len(cited) > 1 and "bad_deploy" not in rejected:
            out.append({"component": svc, "failure_mode": "bad_deploy",
                        "mechanism": f"A recent deploy of {svc} introduced errors.",
                        "evidence_ids": cited, "confidence": 0.85})
    for mode, words, component, conf, mechanism in _RULES:
        cited = [e["id"] for e in evidence if any(w in e["summary"].lower() for w in words)]
        if cited and mode not in rejected:
            svc = component or evidence[0]["service"]
            out.append({"component": svc, "failure_mode": mode, "mechanism": mechanism,
                        "evidence_ids": cited, "confidence": conf})
    if not out and evidence:
        out.append({"component": payload.get("incident", {}).get("service", "unknown"),
                    "failure_mode": "unknown", "mechanism": "No known pattern matched.",
                    "evidence_ids": [evidence[0]["id"]], "confidence": 0.3})
    return {"hypotheses": out}


def _classify(payload: dict[str, Any]) -> dict[str, Any]:
    return {"impact": "degraded", "urgency": "low", "confidence": 0.4,
            "reason": "Mock classifier: no impact/urgency labels, assumed degraded/low."}


def _remediation(payload: dict[str, Any]) -> dict[str, Any]:
    action = payload.get("action", {})
    target = action.get("target", "the service")
    return {"expected_effect": f"Error rate and latency on {target} return to normal.",
            "blast_radius": f"Only {target}; brief restart of its instances.",
            "rollback_plan": "Revert the change through the same control API."}


def _report(payload: dict[str, Any]) -> dict[str, Any]:
    cause = payload.get("root_cause") or "an undetermined cause"
    svc = payload.get("service", "the service")
    cite = next((c for c in payload.get("citable", []) if str(c).startswith("ev-")), None)
    return {"summary": f"{svc} was affected by {cause}." + (f" [{cite}]" if cite else ""),
            "follow_ups": ["Add a regression test or alert for this failure mode.",
                           "Review the runbook and update it with this incident."]}


def _summary(payload: dict[str, Any]) -> dict[str, Any]:
    return {"summary": str(payload.get("template", ""))[:200]}


_HANDLERS = {
    "generate_hypotheses": _hypotheses,
    "classify_alert": _classify,
    "plan_remediation": _remediation,
    "write_report": _report,
    "summarise_logs": _summary,
}


class MockLLM:
    model = "mock"

    def __init__(self, sink: LLMCallSink) -> None:
        self._sink = sink

    async def complete_json(
        self,
        task: LLMTask,
        payload: dict[str, Any],
        schema: type[T],
        *,
        incident_id: str = "",
        agent: str = "",
    ) -> T:
        started = time.perf_counter()
        raw = _HANDLERS[task](payload)
        result = schema.model_validate(raw)
        await self._sink.record(LLMCall(
            incident_id=incident_id, agent=agent, task=task, model=self.model,
            input_tokens=max(1, len(json.dumps(payload, default=str)) // 4),
            output_tokens=max(1, len(json.dumps(raw)) // 4), cost_usd=0.0,
            latency_ms=(time.perf_counter() - started) * 1000, ok=True, at=datetime.now(UTC),
        ))
        return result
