from incident_system.rag.chunking import chunk_markdown
from incident_system.rag.fusion import reciprocal_rank_fusion

BODY = """# Runbook: bad_deploy - roll back a bad deploy

## Symptoms
- 5xx error rate jumps right after a deploy

## Checks
1. List recent deploys.

## Fix
Roll back to the previous version.
"""


def test_chunks_split_by_section_and_keep_context() -> None:
    chunks = chunk_markdown("bad-deploy", "Runbook: bad_deploy - roll back a bad deploy", BODY)
    assert [c.heading for c in chunks] == ["Symptoms", "Checks", "Fix"]
    assert [c.id for c in chunks] == ["bad-deploy#symptoms", "bad-deploy#checks", "bad-deploy#fix"]
    assert "5xx error rate" in chunks[0].text and "List recent deploys" not in chunks[0].text
    # what gets embedded carries the runbook title, so a short section still says what it is about
    assert chunks[2].embed_text.startswith("Runbook: bad_deploy - roll back a bad deploy")


def test_body_without_sections_is_one_chunk() -> None:
    chunks = chunk_markdown("note", "A note", "Just a paragraph.")
    assert len(chunks) == 1 and chunks[0].heading == "A note"


def test_fusion_rewards_agreement_between_rankings() -> None:
    fused = reciprocal_rank_fusion([["a", "b", "c"], ["c", "a", "d"]])
    assert [i for i, _ in fused] == ["a", "c", "b", "d"]


def test_fusion_handles_one_empty_ranking() -> None:
    assert [i for i, _ in reciprocal_rank_fusion([[], ["x", "y"]])] == ["x", "y"]
    assert reciprocal_rank_fusion([]) == []
