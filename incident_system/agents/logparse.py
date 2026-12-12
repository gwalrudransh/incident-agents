"""Deterministic log reduction: normalise messages into templates, cluster, and find templates
that are new or spiking compared with a baseline window."""

import re
from datetime import datetime

from pydantic import BaseModel

from incident_system.tools.loki import LogLine

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r'"[^"]*"|\'[^\']*\''), "<str>"),
    (re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I),
     "<uuid>"),
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b"), "<ip>"),
    (re.compile(r"\b0x[0-9a-f]+\b", re.I), "<hex>"),
    (re.compile(r"(?<![\w.])\d+(?:\.\d+)?"), "<n>"),
]
_SEVERE = {"warning", "warn", "error", "critical", "fatal"}


class LogCluster(BaseModel):
    template: str
    service: str
    level: str
    count: int
    first_seen: datetime
    sample: str


def normalise(message: str) -> str:
    out = message
    for pattern, repl in _PATTERNS:
        out = pattern.sub(repl, out)
    return " ".join(out.split())


def cluster(lines: list[LogLine]) -> list[LogCluster]:
    groups: dict[tuple[str, str, str], LogCluster] = {}
    for ln in lines:
        key = (ln.service, ln.level, normalise(ln.message))
        c = groups.get(key)
        if c is None:
            groups[key] = LogCluster(template=key[2], service=ln.service, level=ln.level, count=1,
                                     first_seen=ln.ts, sample=ln.message[:300])
        else:
            c.count += 1
            c.first_seen = min(c.first_seen, ln.ts)
    return sorted(groups.values(), key=lambda c: c.first_seen)


def new_or_spiking(
    current: list[LogCluster], baseline: list[LogCluster], ratio: float = 3.0
) -> list[LogCluster]:
    base = {(c.service, c.template): c.count for c in baseline}
    out: list[LogCluster] = []
    for c in current:
        if c.level not in _SEVERE:
            continue
        before = base.get((c.service, c.template))
        if before is None or c.count >= ratio * before:
            out.append(c)
    return out
