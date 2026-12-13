"""Alert rules: drop noise and route the rest, before an incident is opened.

A rule matches an alert when every label it names matches (`*` is a wildcard). Rules are tried
in order; a rule with no conditions never matches, so an empty rule cannot silence everything.
"""

from fnmatch import fnmatchcase
from typing import Literal

from pydantic import BaseModel, Field

from incident_system.models import Alert


class Rule(BaseModel):
    id: str
    name: str
    match: dict[str, str]
    action: Literal["suppress", "route"]
    target: str | None = None  # team name, for "route"
    enabled: bool = True


class RuleOutcome(BaseModel):
    alerts: list[Alert]  # what is left after suppression
    suppressed: bool  # true when nothing is left, so no incident should open
    route: str | None = None
    matched: list[str] = Field(default_factory=lambda: [])  # ids of rules that did something


def matches(rule: Rule, alert: Alert) -> bool:
    if not rule.match:
        return False
    return all(fnmatchcase(alert.labels.get(key, ""), pattern)
               for key, pattern in rule.match.items())


def apply_rules(rules: list[Rule], alerts: list[Alert]) -> RuleOutcome:
    active = [r for r in rules if r.enabled]
    matched: list[str] = []
    kept: list[Alert] = []
    for a in alerts:
        hit = next((r for r in active if r.action == "suppress" and matches(r, a)), None)
        if hit is None:
            kept.append(a)
        elif hit.id not in matched:
            matched.append(hit.id)
    route: str | None = None
    for r in active:
        if r.action == "route" and r.target and any(matches(r, a) for a in kept):
            route = r.target
            matched.append(r.id)
            break
    return RuleOutcome(alerts=kept, suppressed=not kept, route=route, matched=matched)
