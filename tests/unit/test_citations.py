from incident_system.rag.citations import check_citations, flag_unverified

ALLOWED = {"ev-1", "ev-2", "runbooks/bad-deploy.md#fix", "incident:inc-7"}


def test_finds_evidence_runbook_and_incident_citations() -> None:
    text = ("Errors began with the deploy [ev-1], matching the runbook "
            "[runbooks/bad-deploy.md#fix] and an earlier case [incident:inc-7].")
    c = check_citations(text, ALLOWED)
    assert c.found == ["ev-1", "runbooks/bad-deploy.md#fix", "incident:inc-7"]
    assert c.invalid == [] and c.accuracy == 1.0


def test_flags_ids_that_were_never_retrieved() -> None:
    c = check_citations("Cause [ev-1] and also [ev-99] and [runbooks/made-up.md#x].", ALLOWED)
    assert c.valid == ["ev-1"]
    assert c.invalid == ["ev-99", "runbooks/made-up.md#x"]
    assert c.accuracy == 1 / 3


def test_text_without_citations_is_not_penalised() -> None:
    c = check_citations("Nothing cited here.", ALLOWED)
    assert c.found == [] and c.accuracy == 1.0


def test_ordinary_brackets_are_not_citations() -> None:
    assert check_citations("array[0] and [see below] and [1]", ALLOWED).found == []


def test_repeated_citation_counts_once() -> None:
    assert check_citations("[ev-1] then [ev-1] again", ALLOWED).found == ["ev-1"]


def test_unverified_citations_are_marked_in_the_text() -> None:
    out = flag_unverified("Cause [ev-1] and [ev-99].", ["ev-99"])
    assert out == "Cause [ev-1] and [unverified: ev-99]."
