"""Check that every source an incident report cites was actually retrieved for that incident."""

import re
from dataclasses import dataclass

# [ev-3], [runbooks/db-pool-exhaustion.md#symptoms], [incident:inc-1a2b]
_CITATION = re.compile(
    r"\[(ev-\d+|[\w./-]+\.(?:md|txt|html|pdf)#[\w-]+|incident:[\w-]+)\]")


@dataclass(frozen=True)
class CitationCheck:
    found: list[str]
    valid: list[str]
    invalid: list[str]

    @property
    def accuracy(self) -> float:
        """Share of citations that point at something real; text with no citations scores 1."""
        return len(self.valid) / len(self.found) if self.found else 1.0


def check_citations(text: str, allowed: set[str]) -> CitationCheck:
    found = list(dict.fromkeys(_CITATION.findall(text)))
    return CitationCheck(found=found, valid=[c for c in found if c in allowed],
                         invalid=[c for c in found if c not in allowed])


def flag_unverified(text: str, invalid: list[str]) -> str:
    bad = set(invalid)
    return _CITATION.sub(lambda m: f"[unverified: {m.group(1)}]" if m.group(1) in bad
                         else m.group(0), text)
