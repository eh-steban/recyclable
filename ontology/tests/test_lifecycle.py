"""Proposed, approved, rejected: only the owner approves; a proposal is not yet the vocabulary."""

from pathlib import Path

import pytest

from conformance import approvals, forbidden_names, uncovered
from terms import prompt_context
from vocabulary import (
    Malformed,
    Stamp,
    Term,
    mentioned,
    rendered_terms,
    restatus,
)

CHART = """
[[section]]
name = "The app"

[[section.term]]
name = "Chart"
status = "{status}"
{stamp}
definition = "the view for tracking."
forbidden = [{{ word = "map", in = ["file"] }}]
"""


def chart(terms_from, status: str = "approved", stamp: str = "") -> list[Term]:
    return terms_from(CHART.format(status=status, stamp=stamp))


def stamped(terms_from, digest: str | None = None) -> list[Term]:
    """Chart, approved, with a stamp for its own meaning unless another digest is given."""
    digest = digest or chart(terms_from, "proposed")[0].digest
    return chart(
        terms_from,
        stamp=f'approved = {{ at = "2026-11-14", digest = "{digest}" }}',
    )


# The stamp ---------------------------------------------------------------------


def test_an_approved_term_without_the_owners_stamp_is_an_error(
    terms_from,
) -> None:
    [found] = approvals(chart(terms_from))
    assert found.level == "error" and "without a stamp" in found.message


def test_an_approved_term_whose_stamp_matches_its_meaning_passes(
    terms_from,
) -> None:
    assert approvals(stamped(terms_from)) == []


def test_editing_an_approved_meaning_is_an_error_until_it_is_proposed_again(
    terms_from,
) -> None:
    [found] = approvals(stamped(terms_from, digest="0123456789ab"))
    assert found.level == "error" and 'status = "proposed"' in found.message


def test_a_proposed_revision_keeps_its_old_stamp_without_error(
    terms_from,
) -> None:
    terms = chart(
        terms_from,
        "proposed",
        'approved = { at = "2026-11-14", digest = "0123456789ab" }',
    )
    assert approvals(terms) == []


def test_binds_are_not_part_of_the_meaning_approved(terms_from) -> None:
    plain = chart(terms_from, "proposed")[0]
    bound = terms_from(
        CHART.format(status="proposed", stamp="")
        + 'binds = [{ kind = "path", ref = "frontend" }]\n'
    )[0]
    assert plain.digest == bound.digest


def test_a_stamp_is_at_and_digest_only(terms_from) -> None:
    with pytest.raises(Malformed):
        chart(terms_from, stamp='approved = { at = "2026-11-14" }')


# A proposal is not yet the vocabulary ------------------------------------------


def test_a_proposed_terms_forbidden_word_is_a_warning(terms_from, tmp_path: Path) -> None:
    (tmp_path / "map.py").write_text("")
    [found] = forbidden_names(chart(terms_from, "proposed"), ["map.py"], tmp_path)
    assert found.level == "warning" and "proposed term Chart" in found.message


def test_an_approved_terms_forbidden_word_is_an_error(terms_from, tmp_path: Path) -> None:
    (tmp_path / "map.py").write_text("")
    [found] = forbidden_names(stamped(terms_from), ["map.py"], tmp_path)
    assert found.level == "error"


def test_a_module_covered_only_by_a_proposal_is_named_as_such(terms_from, tmp_path: Path) -> None:
    (tmp_path / "backend/src/domain/chart").mkdir(parents=True)
    (tmp_path / "backend/api/routes").mkdir(parents=True)
    (tmp_path / "frontend/src").mkdir(parents=True)
    [found] = uncovered(chart(terms_from, "proposed"), tmp_path)
    assert "covered only by the proposed term Chart" in found.message


def test_the_prompt_hook_says_a_term_is_only_proposed(terms_from) -> None:
    terms = chart(terms_from, "proposed")
    assert "Chart (proposed, not yet approved)" in prompt_context(
        terms, mentioned(terms, "the chart")
    )


def test_a_rejected_term_is_neither_rendered_nor_mentioned(terms_from) -> None:
    terms = chart(terms_from, "rejected")
    assert "Chart" not in rendered_terms(terms)
    assert mentioned(terms, "the chart") == []


# Writing a decision back -------------------------------------------------------


def test_restatus_rewrites_one_terms_status_and_stamp_and_nothing_else() -> None:
    text = (
        CHART.format(status="proposed", stamp="# kept as written")
        + '\n[[section.term]]\nname = "Deck"\nstatus = "proposed"\n'
    )
    written = restatus(text, "Chart", "approved", Stamp("2026-11-15", "abc"))
    assert (
        'status = "approved"\napproved = { at = "2026-11-15", digest = "abc" }\n# kept as written'
        in written
    )
    assert written.endswith('name = "Deck"\nstatus = "proposed"\n')


def test_restatus_replaces_an_old_stamp_rather_than_adding_one() -> None:
    text = CHART.format(
        status="approved",
        stamp='approved = { at = "2026-11-14", digest = "old" }',
    )
    written = restatus(text, "Chart", "approved", Stamp("2026-11-15", "new"))
    assert written.count("approved = {") == 1 and '"new"' in written


def test_restatus_refuses_a_term_that_is_not_there() -> None:
    with pytest.raises(Malformed):
        restatus(CHART.format(status="proposed", stamp=""), "Deck", "approved", None)
