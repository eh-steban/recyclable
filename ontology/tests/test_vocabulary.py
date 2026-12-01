import pytest

from vocabulary import Malformed, find, mentioned, occurs, rendered_terms, words

TERMS = """
[[section]]
name = "The app"

[[section.term]]
name = "Chart"
status = "approved"
definition = "the view for tracking."
forbidden = [{ word = "map", in = ["route", "file", "component"] }]

[[section.term]]
name = "Period"
status = "approved"
definition = "the span a statement is true of. Never as_of."
forbidden = ["as_of"]

[[section.term]]
name = "Observation"
status = "approved"
definition = "what was said or published."
also_called = ["news event"]

[[section.term]]
name = "Resolution"
status = "approved"
definition = "following a wrapper to its destination."

[[section.term]]
name = "Dispute resolution"
status = "proposed"
definition = "what a ruling on a dispute does with its readings."

[[section.term]]
name = "Lead"
status = "proposed"
definition = "a possible claim."

[[section.term]]
name = "Import share"
status = "retired"
definition = "the old name for a share of supply."
replaced_by = "Share of supply"
"""


def test_every_naming_style_splits_into_the_same_words() -> None:
    assert words("email_digest_queue") == ["email", "digest", "queue"]
    assert words("WorldChart") == ["world", "chart"]
    assert words("periodVerified") == ["period", "verified"]
    assert words("/chart/places/:slug") == ["chart", "places", "slug"]
    assert words("HTMLPage") == ["html", "page"]


def test_a_plural_is_found_by_its_term() -> None:
    assert occurs(["claim"], words("two claims")) == 1
    assert occurs(["thesis"], words("the theses")) == 1
    assert occurs(["query"], words("queries")) == 0
    assert occurs(["news", "event"], words("old news events")) == 1
    assert occurs(["claim"], words("a clam")) is None


def test_an_unknown_key_is_refused_by_name(terms_from) -> None:
    with pytest.raises(Malformed, match="Chart: unknown keys \\['aliases'\\]"):
        terms_from(
            '[[section]]\nname = "s"\n[[section.term]]\nname = "Chart"\nstatus = '
            '"approved"\ndefinition = "d"\naliases = ["map"]\n'
        )


def test_a_status_outside_the_lifecycle_is_refused(terms_from) -> None:
    with pytest.raises(Malformed, match="status"):
        terms_from(
            '[[section]]\nname = "s"\n[[section.term]]\nname = "Chart"\nstatus = '
            '"accepted"\ndefinition = "d"\n'
        )


def test_a_forbidden_word_in_prose_points_to_its_term(terms_from) -> None:
    [mention] = mentioned(terms_from(TERMS), "the map view is slow")
    assert (mention.term.name, mention.via, mention.forbidden) == (
        "Chart",
        "map",
        True,
    )


def test_an_underscored_forbidden_word_is_found_only_as_written(
    terms_from,
) -> None:
    terms = terms_from(TERMS)
    assert mentioned(terms, "as of today it works") == []
    assert [m.term.name for m in mentioned(terms, "rename the as_of column")] == ["Period"]


def test_a_quoted_or_longer_mention_ranks_first(terms_from) -> None:
    found = mentioned(terms_from(TERMS), "a chart of each news event's `period`")
    assert [m.term.name for m in found] == ["Period", "Observation", "Chart"]


def test_a_term_is_looked_up_by_any_word_for_it(terms_from) -> None:
    terms = terms_from(TERMS)
    assert [t.name for t in find(terms, "news events")] == ["Observation"]
    assert [t.name for t in find(terms, "as_of")] == ["Period"]
    assert [t.name for t in find(terms, "obser")] == ["Observation"]


def test_the_glossary_marks_a_proposed_term_and_leaves_out_a_retired_one(
    terms_from,
) -> None:
    rendered = rendered_terms(terms_from(TERMS))
    assert rendered.startswith("### The app\n\n**Chart** -- the view for tracking.\n\n")
    assert "**Lead** *(proposed)* -- a possible claim." in rendered
    assert "Import share" not in rendered


def test_a_word_inside_a_longer_term_is_the_longer_terms(terms_from) -> None:
    terms = terms_from(TERMS)
    assert [m.term.name for m in mentioned(terms, "the dispute resolution was prefer")] == [
        "Dispute resolution"
    ]
    assert [m.term.name for m in mentioned(terms, "resolution of the wrapper failed")] == [
        "Resolution"
    ]
