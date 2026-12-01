from pathlib import Path

from conformance import check, forbidden_names, integrity, tracked
from vocabulary import load

TERMS = """
[[section]]
name = "s"

[[section.term]]
name = "Chart"
status = "approved"
definition = "the view for tracking."
forbidden = [{ word = "map", in = ["route", "file", "component"] }]

[[section.term]]
name = "Period"
status = "approved"
definition = "the span a statement is true of."
forbidden = ["as_of"]
legacy = ["old.py:as_of", "keep_as_of"]
"""


def write(root: Path, relative: str, source: str) -> str:
    (root / relative).parent.mkdir(parents=True, exist_ok=True)
    (root / relative).write_text(source)
    return relative


def flagged(terms, root: Path, relative: str) -> list[str]:
    return [f.message.split(" uses ")[0] for f in forbidden_names(terms, [relative], root)]


def test_a_forbidden_word_in_a_python_name_or_column_is_an_error(
    terms_from, tmp_path: Path
) -> None:
    source = 'def read_as_of(row):\n    return row["as_of"]\n'
    assert flagged(terms_from(TERMS), tmp_path, write(tmp_path, "new.py", source)) == [
        "'read_as_of'",
        "'as_of'",
    ]


def test_a_legacy_name_is_kept_where_it_is_recorded(terms_from, tmp_path: Path) -> None:
    terms = terms_from(TERMS)
    assert (
        flagged(
            terms,
            tmp_path,
            write(tmp_path, "old.py", "as_of = 1\nkeep_as_of = 2\n"),
        )
        == []
    )
    assert flagged(terms, tmp_path, write(tmp_path, "other.py", "as_of = 1\n")) == ["'as_of'"]


def test_a_scoped_word_is_allowed_outside_its_scopes(terms_from, tmp_path: Path) -> None:
    source = (
        "const seen: ReadonlyMap<string, number> = new Map()\n"
        "const names = rows.map((r) => r.name)\n"
    )
    assert flagged(terms_from(TERMS), tmp_path, write(tmp_path, "src/lanes.ts", source)) == []


def test_a_component_route_or_file_named_for_the_word_is_an_error(
    terms_from, tmp_path: Path
) -> None:
    source = 'export function WorldMap() {\n  return <Route path="/map/places" />\n}\n'
    found = flagged(terms_from(TERMS), tmp_path, write(tmp_path, "src/MapView.tsx", source))
    assert found == ["'MapView'", "'MapView'", "'/map/places'", "'WorldMap'"]


def test_comments_and_prose_apostrophes_are_not_names(terms_from, tmp_path: Path) -> None:
    source = "// the map\nexport function Log() {\n  return <h2>Captain's map</h2>\n}\n"
    assert flagged(terms_from(TERMS), tmp_path, write(tmp_path, "src/Log.tsx", source)) == []


def test_a_term_forbidding_another_terms_word_contradicts_it(
    terms_from,
) -> None:
    terms = terms_from(TERMS.replace('forbidden = ["as_of"]', 'forbidden = ["chart"]'))
    assert [f.message for f in integrity(terms)] == ["forbids 'chart', which is a word for Chart"]


def test_a_word_belongs_to_one_term(terms_from) -> None:
    terms = terms_from(TERMS.replace('name = "Period"', 'name = "Period"\nalso_called = ["chart"]'))
    assert [f.message for f in integrity(terms)] == ["'chart' is already a word for Chart"]


def test_the_code_agrees_with_the_terms() -> None:
    """The real ontology against the real repository: every binding resolves, no
    forbidden word names anything, and the glossary is rendered from the terms."""
    errors = [str(f) for f in check(load()) if f.level == "error"]
    assert errors == []


def test_a_repository_git_cannot_read_is_one_error_not_a_pass(terms_from, tmp_path: Path) -> None:
    """Outside any repository there is nothing to scan; the check must say so
    rather than pass, and must not blame each term's checked_at."""
    terms = terms_from(
        TERMS.replace(
            'legacy = ["old.py:as_of", "keep_as_of"]',
            'legacy = []\nchecked_at = "b4651a5"\nbinds = [{ kind = "path", ref = "x.py" }]',
        )
    )
    write(tmp_path, "new.py", "as_of = 1\n")
    found = tracked(terms, tmp_path)
    assert len(found) == 1 and found[0].level == "error"
    assert found[0].message.startswith("git could not read the repository")
