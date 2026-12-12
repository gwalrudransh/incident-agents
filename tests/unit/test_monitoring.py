import json
from pathlib import Path
from typing import Any

import pytest

from incident_system.agents.monitoring import classify, monitoring_node, parse_alertmanager
from incident_system.llm.base import LLMTask, T
from incident_system.models import IncidentStatus, Severity
from tests.unit.fakes import FakeRepo, alert, incident, make_deps

FIXTURE = Path(__file__).parents[1] / "fixtures" / "alertmanager_grouped.json"


@pytest.mark.parametrize(("impact", "urgency", "sev"), [
    ("full", "high", Severity.SEV1), ("full", "low", Severity.SEV2),
    ("partial", "high", Severity.SEV2), ("partial", "low", Severity.SEV3),
    ("degraded", "high", Severity.SEV3), ("degraded", "low", Severity.SEV4),
    ("none", "high", Severity.SEV4),
])
def test_severity_matrix(impact: str, urgency: str, sev: Severity) -> None:
    t = classify([alert(impact=impact, urgency=urgency)], flap_count=0, llm=None)
    assert t.severity is sev


async def test_missing_labels_uses_llm() -> None:
    deps = make_deps()
    out = await monitoring_node({"incident": incident(alert())}, deps)
    inc = out["incident"]
    # mock LLM answers degraded/low with confidence 0.4 -> SEV4 bumped to SEV3
    assert inc.impact == "degraded" and inc.severity is Severity.SEV3


def test_low_llm_confidence_bumps_severity() -> None:
    from incident_system.llm.schemas import AlertClassification
    low = AlertClassification(impact="partial", urgency="low", confidence=0.3, reason="")
    assert classify([alert()], flap_count=0, llm=low).severity is Severity.SEV2
    high = AlertClassification(impact="partial", urgency="low", confidence=0.9, reason="")
    assert classify([alert()], flap_count=0, llm=high).severity is Severity.SEV3


def test_flapping_marked_false_alarm() -> None:
    t = classify([alert(impact="degraded", urgency="low")], flap_count=3, llm=None)
    assert t.is_false_alarm


def test_noisy_with_no_impact_is_false_alarm() -> None:
    t = classify([alert(impact="none", urgency="low", noisy="true")], flap_count=0, llm=None)
    assert t.is_false_alarm


def test_security_never_false_alarm() -> None:
    t = classify([alert(impact="none", urgency="low", noisy="true", category="security")],
                 flap_count=5, llm=None)
    assert not t.is_false_alarm


async def test_false_alarm_sets_status() -> None:
    deps = make_deps(repo=FakeRepo(flaps=4))
    out = await monitoring_node({"incident": incident(alert(impact="none", urgency="low"))}, deps)
    assert out["incident"].status is IncidentStatus.false_alarm


async def test_llm_failure_fails_safe_to_partial_high() -> None:
    from incident_system.llm.base import LLMError

    class Broken:
        async def complete_json(self, task: LLMTask, payload: dict[str, Any], schema: type[T],
                                *, incident_id: str = "", agent: str = "") -> T:
            raise LLMError("down", retryable=False)

    out = await monitoring_node({"incident": incident(alert())}, make_deps(llm=Broken()))
    assert out["incident"].severity is Severity.SEV2 and len(out["errors"]) == 1


def test_parse_alertmanager_grouped_payload() -> None:
    alerts = parse_alertmanager(json.loads(FIXTURE.read_text()))
    assert [a.fingerprint for a in alerts] == ["aaa111", "bbb222"]
    assert alerts[0].ends_at is None and alerts[0].service == "orders-svc"
    assert alerts[1].status == "resolved" and alerts[1].ends_at is not None
