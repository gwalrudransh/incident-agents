from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from incident_system.models import Evidence, Hypothesis

NOW = datetime(2026, 12, 12, tzinfo=UTC)


def _evidence() -> Evidence:
    return Evidence(
        id="e1", kind="log_anomaly", service="orders-svc", summary="500s", first_seen=NOW,
        count=10, ref="loki:1", confidence=0.9,
    )


def test_evidence_is_frozen() -> None:
    ev = _evidence()
    with pytest.raises(ValidationError):
        ev.summary = "changed"  # type: ignore[misc]


def test_hypothesis_requires_evidence_ids_nonempty() -> None:
    with pytest.raises(ValidationError):
        Hypothesis(
            id="h1", component="orders-svc", failure_mode="bad_deploy", mechanism="m",
            evidence_ids=[], contradicting_ids=[], llm_confidence=0.5,
        )
