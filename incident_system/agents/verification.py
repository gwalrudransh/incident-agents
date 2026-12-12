"""Verification Agent: after a fix, waits for the settle window and checks that the alert has
cleared and the service's error rate and latency are back under thresholds."""

import asyncio
from typing import Any

from incident_system.agents.common import error, event
from incident_system.agents.investigation import METRICS
from incident_system.graph.deps import AgentDeps
from incident_system.graph.state import IncidentState, incident_of
from incident_system.models import AgentError, IncidentStatus, VerificationResult
from incident_system.tools.prometheus import Sample

AGENT = "verification"
MAX_ERROR_RATE = 0.02
MAX_P95_S = 0.5


async def verification_node(state: IncidentState, deps: AgentDeps) -> dict[str, Any]:
    inc = incident_of(state)
    s = deps.settings
    attempt = state.get("attempts", 0) + 1
    errors: list[AgentError] = []

    async def instant(promql: str) -> list[Sample] | None:
        res = await deps.tools.run("query_instant", {"promql": promql}, incident_id=inc.id,
                                   agent=AGENT)
        if not res.ok and res.error:
            errors.append(error(deps.now(), AGENT, res.error.error_type, res.error.message))
            return None
        return res.value

    async def run_checks() -> list[dict[str, Any]]:
        names = sorted({a.name for a in inc.alerts})
        firing = await instant('ALERTS{alertname=~"' + "|".join(names) + '",alertstate="firing"}')
        err = await instant(METRICS["error_rate"][0].replace("{svc}", inc.service))
        p95 = await instant(METRICS["p95_latency"][0].replace("{svc}", inc.service))
        err_v = err[0].value if err else None
        p95_v = p95[0].value if p95 else None
        return [
            {"check": "alert cleared", "ok": firing is not None and not firing},
            {"check": f"error rate < {MAX_ERROR_RATE}", "value": err_v,
             "ok": err is not None and (err_v or 0.0) < MAX_ERROR_RATE},
            {"check": f"p95 latency < {MAX_P95_S}s", "value": p95_v,
             "ok": p95 is not None and (p95_v or 0.0) < MAX_P95_S},
        ]

    waited = 0
    checks = await run_checks() if s.verification_settle_seconds <= 0 else []
    while waited < s.verification_settle_seconds:
        step = max(1, s.verification_poll_seconds)
        await asyncio.sleep(step)
        waited += step
        errors.clear()
        checks = await run_checks()
        if all(c["ok"] for c in checks) and waited >= s.verification_settle_seconds / 2:
            break
    passed = bool(checks) and all(c["ok"] for c in checks)
    # failing only because the checks couldn't run is not evidence the fix was wrong
    inconclusive = not passed and bool(errors)
    hyps = state.get("hypotheses", [])
    pa = state.get("proposed_action")
    if not passed and not inconclusive and pa is not None:
        hyps = [h.model_copy(update={"rejected": True}) if h.id == pa.hypothesis_id else h
                for h in hyps]
    status = IncidentStatus.resolved if passed else IncidentStatus.verifying
    return {
        "verification": VerificationResult(passed=passed, checks=checks, attempt=attempt,
                                           inconclusive=inconclusive),
        "attempts": attempt,
        "hypotheses": hyps,
        "incident": inc.model_copy(update={"status": status}),
        "errors": errors,
        "timeline": [event(deps.now(), AGENT, "verification",
                           f"attempt {attempt}: "
                           f"{'passed' if passed else 'inconclusive' if inconclusive else 'failed'}"
                           " - "
                           + ", ".join(f"{c['check']}={'ok' if c['ok'] else 'FAIL'}"
                                       for c in checks))],
    }
