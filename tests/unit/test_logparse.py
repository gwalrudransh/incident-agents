from datetime import timedelta

from incident_system.agents.logparse import cluster, new_or_spiking, normalise
from tests.unit.fakes import ALERT_AT
from tests.unit.telemetry_fakes import line


def test_normalise_strips_ids() -> None:
    msg = ('order 123 failed for user 9f1c2d3e-aaaa-bbbb-cccc-1234567890ab from 10.0.0.7 '
           'in 12.5ms token "abc def" id 0xdeadbeef')
    assert normalise(msg) == (
        "order <n> failed for user <uuid> from <ip> in <n>ms token <str> id <hex>"
    )


def test_cluster_counts() -> None:
    lines = [line(ALERT_AT + timedelta(seconds=i), "s", "error", f"boom {i}") for i in range(5)]
    lines.append(line(ALERT_AT, "s", "info", "ok"))
    cl = {c.template: c for c in cluster(lines)}
    assert cl["boom <n>"].count == 5 and cl["boom <n>"].first_seen == ALERT_AT


def test_new_template_detected() -> None:
    base = cluster([line(ALERT_AT, "s", "error", "old error 1")])
    cur = cluster([line(ALERT_AT, "s", "error", "old error 2"),
                   line(ALERT_AT, "s", "error", "brand new failure 7")])
    found = new_or_spiking(cur, base)
    assert [c.template for c in found] == ["brand new failure <n>"]


def test_spike_detected_and_info_ignored() -> None:
    base = cluster([line(ALERT_AT, "s", "warning", "slow 1")])
    cur = cluster([line(ALERT_AT, "s", "warning", f"slow {i}") for i in range(5)]
                  + [line(ALERT_AT, "s", "info", f"new info {i}") for i in range(5)])
    found = new_or_spiking(cur, base, ratio=3.0)
    assert [c.template for c in found] == ["slow <n>"]
