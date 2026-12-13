from datetime import UTC, datetime

from incident_system.models import Alert
from incident_system.rules.engine import Rule, apply_rules, matches

T0 = datetime(2026, 12, 13, tzinfo=UTC)


def alert(fp: str = "a", **labels: str) -> Alert:
    lbl = {"alertname": "HighErrors", "service": "orders-svc", "severity": "page", **labels}
    return Alert(fingerprint=fp, name=lbl["alertname"], service=lbl["service"], status="firing",
                 labels=lbl, starts_at=T0)


def rule(rid: str, match: dict[str, str], action: str = "suppress", target: str | None = None,
         enabled: bool = True) -> Rule:
    return Rule(id=rid, name=rid, match=match, action=action, target=target,  # type: ignore[arg-type]
                enabled=enabled)


def test_every_label_in_a_rule_must_match() -> None:
    r = rule("r", {"service": "orders-svc", "severity": "page"})
    assert matches(r, alert())
    assert not matches(r, alert(severity="info"))


def test_wildcards_match_part_of_a_value() -> None:
    assert matches(rule("r", {"service": "orders-*"}), alert())
    assert not matches(rule("r", {"service": "pay*"}), alert())


def test_a_rule_with_no_conditions_matches_nothing() -> None:
    assert not matches(rule("r", {}), alert())


def test_suppress_drops_matching_alerts_and_keeps_the_rest() -> None:
    rules = [rule("quiet-search", {"service": "search-svc"})]
    out = apply_rules(rules, [alert("a"), alert("b", service="search-svc")])
    assert [a.fingerprint for a in out.alerts] == ["a"]
    assert not out.suppressed
    assert out.matched == ["quiet-search"]


def test_when_everything_is_suppressed_no_incident_should_open() -> None:
    out = apply_rules([rule("q", {"severity": "page"})], [alert()])
    assert out.suppressed and out.alerts == []


def test_route_picks_the_first_matching_rule_in_order() -> None:
    rules = [rule("pay", {"service": "payments-*"}, "route", "payments-team"),
             rule("orders", {"service": "orders-*"}, "route", "orders-team"),
             rule("any", {"severity": "page"}, "route", "platform")]
    assert apply_rules(rules, [alert()]).route == "orders-team"


def test_disabled_rules_are_ignored() -> None:
    out = apply_rules([rule("q", {"severity": "page"}, enabled=False)], [alert()])
    assert not out.suppressed and out.route is None


def test_no_rules_means_nothing_changes() -> None:
    out = apply_rules([], [alert()])
    assert len(out.alerts) == 1 and out.route is None and out.matched == []
