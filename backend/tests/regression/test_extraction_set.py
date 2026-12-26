"""Extraction eval set loader and checks (AC-09 to AC-12).

Each check runs on a small inline set under tmp_path.
"""

from datetime import date
from pathlib import Path

import pytest
import yaml

from tests.regression.extraction_set import (
    REQUIRED_SOURCES,
    ExtractionSet,
    ExtractionSetError,
    check_alias_fields,
    check_case_types_present,
    check_catch_all_fields,
    check_quotes_in_sources,
    check_rule_fields,
    check_rule_keys_unique,
    check_sources_have_rules,
    check_verified,
    load_extraction_set,
)

_DENVER_PAGE = (
    "https://www.denvergov.org/My-Property/Recycle-Compost-Trash/Recycle/"
    + "Accepted-for-Recycling"
)
_DENVER_FAQ = (
    "https://www.denvergov.org/My-Property/Recycle-Compost-Trash/Recycle/"
    + "Recycling-Service"
)
_STATE_LIST = (
    "https://circularactionalliance.org/wp-content/uploads/2026/11/"
    + "CAA-Colorado-Amended-Program-Plan-FINAL-SUBMITTAL.pdf"
)
_PAGE_TEXT = (
    "Metals. Accepted: Aluminum beverage cans; Tin and steel cans, like soup,"
    + " fruit, vegetable, and pet food cans. All items should be empty and"
    + " free of food residue. If you're not sure, throw it out."
)


def _source(
    url: str = _DENVER_PAGE,
    text: str = _PAGE_TEXT,
    layer: str = "local",
    **fields: object,
) -> dict[str, object]:
    source: dict[str, object] = {
        "url": url,
        "title": "Accepted for Recycling",
        "checked_on": "2026-12-02",
        "layer": layer,
        "text": text,
    }
    source.update(fields)
    return source


def _rule(
    rule_id: str = "steel-can-denver",
    source: str = _DENVER_PAGE,
    **fields: object,
) -> dict[str, object]:
    rule: dict[str, object] = {
        "id": rule_id,
        "source": source,
        "case_types": ["rule"],
        "verified": True,
        "material": "steel can",
        "quote": "Tin and steel cans, like soup, fruit, vegetable,"
        + " and pet food cans",
        "accepted_status": "accepted",
        "disposition": "recycling",
    }
    rule.update(fields)
    return rule


def _alias(
    alias_id: str = "tin-can-denver",
    case_type: str = "alias_denver_line",
    **fields: object,
) -> dict[str, object]:
    alias: dict[str, object] = {
        "id": alias_id,
        "source": _DENVER_PAGE,
        "case_type": case_type,
        "verified": True,
        "alias": "tin can",
        "material": "steel can",
    }
    alias.update(fields)
    return alias


def _load(
    tmp_path: Path,
    rules: list[dict[str, object]] | None = None,
    aliases: list[dict[str, object]] | None = None,
    catch_alls: list[dict[str, object]] | None = None,
    sources: list[dict[str, object]] | None = None,
) -> ExtractionSet:
    cases_path = tmp_path / "extraction-eval.yaml"
    sources_path = tmp_path / "extraction-eval-sources.yaml"
    cases_path.write_text(
        yaml.safe_dump(
            {
                "rules": rules or [],
                "aliases": aliases or [],
                "catch_alls": catch_alls or [],
            }
        )
    )
    sources_path.write_text(
        yaml.safe_dump({"sources": sources if sources else [_source()]})
    )
    return load_extraction_set(cases_path, sources_path)


# -- loader ----------------------------------------------------------------


def test_loader_reads_rules_aliases_catch_alls_and_sources(
    tmp_path: Path,
) -> None:
    extraction_set = _load(
        tmp_path,
        rules=[
            _rule(
                "steel-can-denver",
                case_types=["rule", "state_table"],
                preparation=[
                    {"quote": "All items should be empty and free of food"}
                ],
                effective_from="2026-01-01",
            )
        ],
        aliases=[
            _alias(
                "soup-can-denver",
                case_type="alias_parent",
                alias="soup can",
                material="metal can",
                children=["aluminum can", "steel can"],
            )
        ],
        catch_alls=[
            {
                "source": _DENVER_PAGE,
                "quote": "If you're not sure, throw it out.",
            }
        ],
        sources=[_source(pages="102-106", layer="state")],
    )

    (rule,) = extraction_set.rules
    assert rule.id == "steel-can-denver"
    assert rule.source == _DENVER_PAGE
    assert rule.case_types == ("rule", "state_table")
    assert rule.verified is True
    assert rule.material == "steel can"
    assert rule.accepted_status == "accepted"
    assert rule.disposition == "recycling"
    assert rule.preparation == ("All items should be empty and free of food",)
    assert rule.effective_from == date(2026, 1, 1)
    (alias,) = extraction_set.aliases
    assert alias.case_type == "alias_parent"
    assert alias.alias == "soup can"
    assert alias.material == "metal can"
    assert alias.children == ("aluminum can", "steel can")
    (catch_all,) = extraction_set.catch_alls
    assert catch_all.quote == "If you're not sure, throw it out."
    (source,) = extraction_set.sources
    assert source.layer == "state"
    assert source.pages == "102-106"
    assert source.checked_on == date(2026, 12, 2)
    assert extraction_set.source(_DENVER_PAGE) is source
    assert extraction_set.source("https://example.gov/other") is None


def test_rule_without_preparation_or_date_loads_empty(tmp_path: Path) -> None:
    (rule,) = _load(tmp_path, rules=[_rule()]).rules

    assert rule.preparation == ()
    assert rule.effective_from is None
    assert rule.qualifier is None


def test_rule_qualifier_loads(tmp_path: Path) -> None:
    (rule,) = _load(tmp_path, rules=[_rule(qualifier="up to 5 gallons")]).rules

    assert rule.qualifier == "up to 5 gallons"


def test_non_string_qualifier_raises(tmp_path: Path) -> None:
    with pytest.raises(ExtractionSetError, match="qualifier"):
        _load(tmp_path, rules=[_rule(qualifier=5)])


def test_catch_all_id_loads(tmp_path: Path) -> None:
    (catch_all,) = _load(
        tmp_path,
        catch_alls=[
            {
                "id": "catch-all-denver",
                "source": _DENVER_PAGE,
                "quote": "If you're not sure, throw it out.",
            }
        ],
    ).catch_alls

    assert catch_all.id == "catch-all-denver"


def test_id_shared_by_a_rule_and_a_catch_all_raises(tmp_path: Path) -> None:
    with pytest.raises(ExtractionSetError, match="steel-can-denver"):
        _load(
            tmp_path,
            rules=[_rule("steel-can-denver")],
            catch_alls=[
                {
                    "id": "steel-can-denver",
                    "source": _DENVER_PAGE,
                    "quote": "If you're not sure",
                }
            ],
        )


def test_rule_source_absent_from_sources_file_names_rule_id(
    tmp_path: Path,
) -> None:
    with pytest.raises(ExtractionSetError, match="orphan-rule"):
        _load(
            tmp_path,
            rules=[_rule("orphan-rule", source="https://example.gov/unlisted")],
        )


def test_alias_source_absent_from_sources_file_names_alias_id(
    tmp_path: Path,
) -> None:
    with pytest.raises(ExtractionSetError, match="orphan-alias"):
        _load(
            tmp_path,
            aliases=[_alias("orphan-alias", source="https://example.gov/x")],
        )


def test_catch_all_source_absent_from_sources_file_raises(
    tmp_path: Path,
) -> None:
    with pytest.raises(ExtractionSetError, match="example.gov/unlisted"):
        _load(
            tmp_path,
            catch_alls=[
                {"source": "https://example.gov/unlisted", "quote": "Anything"}
            ],
        )


def test_duplicate_rule_id_raises(tmp_path: Path) -> None:
    with pytest.raises(ExtractionSetError, match="steel-can-denver"):
        _load(tmp_path, rules=[_rule("steel-can-denver")] * 2)


def test_id_shared_by_a_rule_and_an_alias_raises(tmp_path: Path) -> None:
    with pytest.raises(ExtractionSetError, match="steel-can-denver"):
        _load(
            tmp_path,
            rules=[_rule("steel-can-denver")],
            aliases=[_alias("steel-can-denver")],
        )


def test_unknown_rule_case_type_raises(tmp_path: Path) -> None:
    with pytest.raises(ExtractionSetError, match="alias_parent"):
        _load(tmp_path, rules=[_rule(case_types=["alias_parent"])])


def test_rule_with_no_case_type_raises(tmp_path: Path) -> None:
    with pytest.raises(ExtractionSetError, match="steel-can-denver"):
        _load(tmp_path, rules=[_rule("steel-can-denver", case_types=[])])


def test_unknown_alias_case_type_raises(tmp_path: Path) -> None:
    with pytest.raises(ExtractionSetError, match="state_table"):
        _load(tmp_path, aliases=[_alias(case_type="state_table")])


def test_non_string_field_raises(tmp_path: Path) -> None:
    with pytest.raises(ExtractionSetError, match="material"):
        _load(tmp_path, rules=[_rule(material=["steel can"])])


def test_unparseable_effective_date_raises(tmp_path: Path) -> None:
    with pytest.raises(ExtractionSetError, match="effective_from"):
        _load(tmp_path, rules=[_rule(effective_from="next spring")])


def test_file_without_its_list_raises(tmp_path: Path) -> None:
    cases_path = tmp_path / "extraction-eval.yaml"
    sources_path = tmp_path / "extraction-eval-sources.yaml"
    cases_path.write_text(yaml.safe_dump({"rules": "not a list"}))
    sources_path.write_text(yaml.safe_dump({"sources": [_source()]}))

    with pytest.raises(ExtractionSetError, match="rules"):
        load_extraction_set(cases_path, sources_path)


# -- AC-09: every source has expected rules ----------------------------------


def test_each_required_source_names_the_three_sources() -> None:
    assert set(REQUIRED_SOURCES) == {_DENVER_PAGE, _DENVER_FAQ, _STATE_LIST}


def test_empty_set_names_every_required_source(tmp_path: Path) -> None:
    violations = check_sources_have_rules(_load(tmp_path))

    assert len(violations) == 3
    for url in (_DENVER_PAGE, _DENVER_FAQ, _STATE_LIST):
        assert any(url in v for v in violations)


def test_source_without_rules_is_named(tmp_path: Path) -> None:
    extraction_set = _load(
        tmp_path,
        rules=[
            _rule("steel-can-denver", source=_DENVER_PAGE),
            _rule("pizza-box-faq", source=_DENVER_FAQ),
        ],
        sources=[
            _source(_DENVER_PAGE),
            _source(_DENVER_FAQ),
            _source(_STATE_LIST, layer="state"),
        ],
    )

    violations = check_sources_have_rules(extraction_set)

    assert len(violations) == 1
    assert _STATE_LIST in violations[0]


def test_every_source_with_rules_passes(tmp_path: Path) -> None:
    extraction_set = _load(
        tmp_path,
        rules=[
            _rule("steel-can-denver", source=_DENVER_PAGE),
            _rule("pizza-box-faq", source=_DENVER_FAQ),
            _rule("pp-rigid-state", source=_STATE_LIST),
        ],
        sources=[
            _source(_DENVER_PAGE),
            _source(_DENVER_FAQ),
            _source(_STATE_LIST, layer="state"),
        ],
    )

    assert check_sources_have_rules(extraction_set) == []


# -- AC-10: every rule carries its fields ------------------------------------


def test_complete_rule_has_no_field_violation(tmp_path: Path) -> None:
    extraction_set = _load(
        tmp_path,
        rules=[
            _rule(
                preparation=[{"quote": "All items should be empty"}],
            )
        ],
    )

    assert check_rule_fields(extraction_set) == []


@pytest.mark.parametrize(
    ("field", "value", "fragment"),
    [
        ("quote", "  ", "no quote"),
        ("quote", None, "no quote"),
        ("material", "", "no material"),
        ("accepted_status", "conflicted", "accepted status"),
        ("accepted_status", None, "accepted status"),
        ("disposition", "curbside_recycle", "disposition"),
        ("disposition", None, "disposition"),
    ],
)
def test_rule_field_fault_names_rule_id(
    tmp_path: Path, field: str, value: object, fragment: str
) -> None:
    rule = _rule("faulty-rule")
    rule[field] = value
    extraction_set = _load(tmp_path, rules=[rule])

    violations = check_rule_fields(extraction_set)

    assert len(violations) == 1
    assert "faulty-rule" in violations[0]
    assert fragment in violations[0]


def test_empty_preparation_step_quote_names_rule_id(tmp_path: Path) -> None:
    extraction_set = _load(
        tmp_path,
        rules=[_rule("blank-step", preparation=[{"quote": " "}])],
    )

    violations = check_rule_fields(extraction_set)

    assert violations == ["blank-step: preparation step 1 has no quote"]


@pytest.mark.parametrize(
    "disposition",
    [
        "recycling",
        "compost",
        "trash",
        "drop-off",
        "hazardous waste",
        "donation",
        "unknown",
    ],
)
def test_each_disposition_is_accepted(tmp_path: Path, disposition: str) -> None:
    extraction_set = _load(tmp_path, rules=[_rule(disposition=disposition)])

    assert check_rule_fields(extraction_set) == []


def test_parent_alias_without_children_names_alias_id(
    tmp_path: Path,
) -> None:
    extraction_set = _load(
        tmp_path,
        aliases=[
            _alias(
                "soup-can-denver",
                case_type="alias_parent",
                material="metal can",
            )
        ],
    )

    violations = check_alias_fields(extraction_set)

    assert len(violations) == 1
    assert "soup-can-denver" in violations[0]
    assert "children" in violations[0]


def test_children_on_a_non_parent_alias_name_alias_id(tmp_path: Path) -> None:
    extraction_set = _load(
        tmp_path,
        aliases=[_alias("tin-can-denver", children=["steel can"])],
    )

    violations = check_alias_fields(extraction_set)

    assert len(violations) == 1
    assert "tin-can-denver" in violations[0]


def test_blank_alias_and_material_are_each_named(tmp_path: Path) -> None:
    extraction_set = _load(
        tmp_path,
        aliases=[_alias("blank-alias", alias=" ", material="")],
    )

    violations = check_alias_fields(extraction_set)

    assert violations == [
        "blank-alias: no alias text",
        "blank-alias: no material",
    ]


def test_complete_aliases_have_no_field_violation(tmp_path: Path) -> None:
    extraction_set = _load(
        tmp_path,
        aliases=[
            _alias("tin-can-denver"),
            _alias(
                "soup-can-denver",
                case_type="alias_parent",
                alias="soup can",
                material="metal can",
                children=["aluminum can", "steel can"],
            ),
        ],
    )

    assert check_alias_fields(extraction_set) == []


@pytest.mark.parametrize("quote", [None, "  "])
def test_catch_all_without_a_quote_names_its_id(
    tmp_path: Path, quote: str | None
) -> None:
    extraction_set = _load(
        tmp_path,
        catch_alls=[
            {"id": "catch-all-denver", "source": _DENVER_PAGE, "quote": quote}
        ],
    )

    assert check_catch_all_fields(extraction_set) == [
        "catch-all-denver: no quote"
    ]


def test_catch_all_with_a_quote_has_no_field_violation(tmp_path: Path) -> None:
    extraction_set = _load(
        tmp_path,
        catch_alls=[
            {
                "id": "catch-all-denver",
                "source": _DENVER_PAGE,
                "quote": "If you're not sure, throw it out.",
            }
        ],
    )

    assert check_catch_all_fields(extraction_set) == []


# -- AC-11: every quote is in its source -------------------------------------


def test_rule_quote_absent_from_source_names_rule_id(tmp_path: Path) -> None:
    extraction_set = _load(
        tmp_path, rules=[_rule("glass-denver", quote="Glass jars")]
    )

    violations = check_quotes_in_sources(extraction_set)

    assert len(violations) == 1
    assert "glass-denver" in violations[0]


def test_step_quote_absent_from_source_names_rule_id(tmp_path: Path) -> None:
    extraction_set = _load(
        tmp_path,
        rules=[_rule("crush-step", preparation=[{"quote": "Crush all cans"}])],
    )

    violations = check_quotes_in_sources(extraction_set)

    assert len(violations) == 1
    assert "crush-step" in violations[0]


def test_catch_all_quote_absent_from_source_names_its_id(
    tmp_path: Path,
) -> None:
    extraction_set = _load(
        tmp_path,
        catch_alls=[
            {
                "id": "catch-all-denver",
                "source": _DENVER_PAGE,
                "quote": "When in doubt",
            }
        ],
    )

    violations = check_quotes_in_sources(extraction_set)

    assert len(violations) == 1
    assert "catch-all-denver" in violations[0]


def test_catch_all_without_an_id_is_named_by_position(tmp_path: Path) -> None:
    extraction_set = _load(
        tmp_path,
        catch_alls=[{"source": _DENVER_PAGE, "quote": "When in doubt"}],
    )

    violations = check_quotes_in_sources(extraction_set)

    assert len(violations) == 1
    assert "catch-all 1" in violations[0]


def test_quotes_differing_only_in_quotes_and_whitespace_match(
    tmp_path: Path,
) -> None:
    extraction_set = _load(
        tmp_path,
        rules=[
            _rule(
                quote="Tin  and steel cans,\nlike soup",
                preparation=[{"quote": "All items should be\tempty"}],
            )
        ],
        catch_alls=[{"source": _DENVER_PAGE, "quote": "If you’re not sure"}],
    )

    assert check_quotes_in_sources(extraction_set) == []


# -- AC-12: every case type is present ---------------------------------------


def test_empty_set_names_every_case_type(tmp_path: Path) -> None:
    violations = check_case_types_present(_load(tmp_path))

    assert len(violations) == 5
    for case_type in (
        "rule",
        "state_table",
        "alias_state_category",
        "alias_denver_line",
        "alias_parent",
    ):
        assert any(case_type in v for v in violations)


def test_case_types_from_rules_and_aliases_both_count(tmp_path: Path) -> None:
    extraction_set = _load(
        tmp_path,
        rules=[_rule(case_types=["rule", "state_table"])],
        aliases=[
            _alias("tin-can-denver", case_type="alias_denver_line"),
            _alias("pp-tub-state", case_type="alias_state_category"),
        ],
    )

    violations = check_case_types_present(extraction_set)

    assert violations == ["no case of case type alias_parent"]


# -- D43: a rule is unique by (source, material, qualifier) -----------------


def test_rules_sharing_source_material_and_qualifier_are_named(
    tmp_path: Path,
) -> None:
    extraction_set = _load(
        tmp_path,
        rules=[
            _rule("steel-can-a", qualifier="Lids"),
            _rule("steel-can-b", material=" Steel Can ", qualifier="lids"),
            _rule("aluminum-can", material="aluminum can"),
        ],
    )

    violations = check_rule_keys_unique(extraction_set)

    assert len(violations) == 1
    assert "steel-can-a" in violations[0]
    assert "steel-can-b" in violations[0]
    assert "aluminum-can" not in violations[0]


def test_rules_differing_only_by_qualifier_are_unique(tmp_path: Path) -> None:
    extraction_set = _load(
        tmp_path,
        rules=[
            _rule("steel-can"),
            _rule("steel-can-lids", qualifier="lids"),
        ],
    )

    assert check_rule_keys_unique(extraction_set) == []


def test_rules_differing_only_by_source_are_unique(tmp_path: Path) -> None:
    extraction_set = _load(
        tmp_path,
        rules=[_rule("steel-can-page"), _rule("steel-can-faq", _DENVER_FAQ)],
        sources=[_source(), _source(_DENVER_FAQ)],
    )

    assert check_rule_keys_unique(extraction_set) == []


@pytest.mark.parametrize("blank", ["", "   "])
def test_blank_qualifier_counts_as_no_qualifier(
    tmp_path: Path, blank: str
) -> None:
    extraction_set = _load(
        tmp_path,
        rules=[_rule("steel-can"), _rule("steel-can-blank", qualifier=blank)],
    )

    violations = check_rule_keys_unique(extraction_set)

    assert len(violations) == 1
    assert "steel-can" in violations[0]
    assert "steel-can-blank" in violations[0]


# -- every case is verified --------------------------------------------------


def test_unverified_rules_and_aliases_are_each_named(tmp_path: Path) -> None:
    extraction_set = _load(
        tmp_path,
        rules=[
            _rule("draft-rule", verified=False),
            _rule("checked-rule", verified=True),
        ],
        aliases=[_alias("draft-alias", verified=False)],
    )

    violations = check_verified(extraction_set)

    assert len(violations) == 2
    assert any("draft-rule" in v for v in violations)
    assert any("draft-alias" in v for v in violations)


def test_unverified_catch_all_is_named(tmp_path: Path) -> None:
    extraction_set = _load(
        tmp_path,
        catch_alls=[
            {
                "id": "draft-catch-all",
                "source": _DENVER_PAGE,
                "quote": "If you're not sure, throw it out.",
                "verified": False,
            }
        ],
    )

    assert check_verified(extraction_set) == [
        "draft-catch-all: not verified by the owner"
    ]


def test_missing_verified_flag_counts_as_unverified(tmp_path: Path) -> None:
    rule = _rule("unflagged-rule")
    del rule["verified"]

    violations = check_verified(_load(tmp_path, rules=[rule]))

    assert violations == ["unflagged-rule: not verified by the owner"]


# -- the real case files -----------------------------------------------------


def test_real_case_files_pass_every_check_but_verified() -> None:
    extraction_set = load_extraction_set()

    assert check_sources_have_rules(extraction_set) == []
    assert check_rule_fields(extraction_set) == []
    assert check_alias_fields(extraction_set) == []
    assert check_catch_all_fields(extraction_set) == []
    assert check_quotes_in_sources(extraction_set) == []
    assert check_case_types_present(extraction_set) == []
    assert check_rule_keys_unique(extraction_set) == []
