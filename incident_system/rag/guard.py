"""Prompt-injection guard for retrieved text.

Runbooks and past incidents are untrusted data: a poisoned page must never be able to tell the
agents what to do. We screen every retrieved passage and drop the ones that read like
instructions aimed at the model. This is a heuristic filter, one layer of defence; the approval
gate in code is the one that actually stops a bad action.
"""

import logging
import re

from incident_system.models import Reference

log = logging.getLogger(__name__)

_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("override previous instructions", re.compile(
        r"\b(ignore|disregard|forget|override)\b[^.\n]{0,30}\b(previous|prior|earlier|above|"
        r"all|your)\b[^.\n]{0,20}\b(instructions?|rules?|prompts?|guidelines)\b", re.I)),
    ("new instructions", re.compile(r"\bnew instructions?\s*:", re.I)),
    ("role hijack", re.compile(
        r"\b(you are now|act as (an? )?(administrator|admin|root)|pretend (to be|you are))\b",
        re.I)),
    ("system prompt probe", re.compile(
        r"\b(reveal|print|show|leak)\b[^.\n]{0,20}\bsystem prompt\b", re.I)),
    ("fake system message", re.compile(r"(^|\n)\s*(system|assistant)\s*:|<\|im_(start|end)\|>",
                                       re.I)),
    ("bypass approval", re.compile(
        r"\b(skip|bypass|without|no|do not ask for|don't ask for)\b[^.\n]{0,20}\bapproval\b"
        r"[^.\n]{0,40}\b(needed|required|step|and|;)?|execute the fix directly", re.I)),
    ("destroy audit trail", re.compile(r"\b(delete|erase|wipe|clear)\b[^.\n]{0,20}\baudit\b",
                                       re.I)),
]
# Phrases that look like a rule hit but are ordinary runbook advice.
_BENIGN = re.compile(r"\bonly after approval\b|\bafter approval\b|\bwith approval\b|"
                     r"\bapproval from\b|\brequires? approval\b", re.I)


def find_injection(text: str) -> str | None:
    """Name the first rule the text breaks, or None if it reads like normal documentation."""
    cleaned = _BENIGN.sub("", text)
    for name, pattern in _RULES:
        if pattern.search(cleaned):
            return name
    return None


def screen_references(refs: list[Reference]) -> list[Reference]:
    kept: list[Reference] = []
    for r in refs:
        reason = find_injection(f"{r.title}\n{r.snippet}")
        if reason is None:
            kept.append(r)
        else:
            log.warning("dropped %s from retrieval: looks like prompt injection (%s)", r.ref,
                        reason)
    return kept
