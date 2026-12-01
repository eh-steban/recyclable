"""A binding to one value of a fixed list, and a term that waits for its code."""

from pathlib import Path

from conformance import bindings, holds, unbound, waiting

SOURCE = """
from enum import StrEnum

class Relationship(StrEnum):
    TRANSITS = "transits"

FROM_MEASURES = frozenset({"share_of_imports", "share_of_supply"})
"""

TERM = """
[[section]]
name = "s"

[[section.term]]
name = "Lead"
status = "approved"
definition = "a possible claim."
{extra}
"""


def fact_file(root: Path) -> Path:
    (root / "fact.py").write_text(SOURCE)
    return root / "fact.py"


def test_a_value_binding_finds_an_enum_member(tmp_path: Path) -> None:
    assert holds(fact_file(tmp_path), "Relationship.TRANSITS")
    assert not holds(fact_file(tmp_path), "Relationship.LOCATED_IN")


def test_a_value_binding_finds_a_literal_in_a_named_set(tmp_path: Path) -> None:
    assert holds(fact_file(tmp_path), "FROM_MEASURES[share_of_supply]")
    assert not holds(fact_file(tmp_path), "FROM_MEASURES[import_share]")


def test_a_value_that_is_gone_is_an_error(terms_from, tmp_path: Path) -> None:
    fact_file(tmp_path)
    (tmp_path / "backend/infra/db").mkdir(parents=True)
    (tmp_path / "backend/infra/db/tables.py").write_text("")
    (tmp_path / "backend/api/routes").mkdir(parents=True)
    (tmp_path / "frontend/src").mkdir(parents=True)
    terms = terms_from(
        TERM.format(extra='binds = [{ kind = "value", ref = "fact.py:Relationship.LOCATED_IN" }]')
    )
    [found] = bindings(terms, tmp_path)
    assert found.level == "error" and "is not a value" in found.message


def test_a_term_naming_no_code_must_say_what_it_waits_for(terms_from) -> None:
    [found] = unbound(terms_from(TERM.format(extra="")))
    assert found.level == "warning" and "pending" in found.message


def test_a_term_waiting_for_its_code_is_listed_not_warned(terms_from) -> None:
    terms = terms_from(TERM.format(extra='pending = "the discover stage"'))
    assert unbound(terms) == [] and [t.name for t in waiting(terms)] == ["Lead"]


def test_a_term_bound_at_last_is_told_to_drop_pending(terms_from) -> None:
    terms = terms_from(
        TERM.format(
            extra='pending = "the discover stage"\nbinds = [{ kind = "path", ref = "docs" }]'
        )
    )
    [found] = unbound(terms)
    assert "drop `pending`" in found.message and waiting(terms) == []


def test_pending_is_not_part_of_the_meaning_approved(terms_from) -> None:
    plain = terms_from(TERM.format(extra=""))[0]
    assert terms_from(TERM.format(extra='pending = "the discover stage"'))[0].digest == plain.digest
