"""Exporting the approved data, and loading it into an empty database.

A fixture batch is approved over one hand-seeded rule and beside one
hand-seeded alias, then exported, the tables truncated, and the file
loaded. The current rules, their extraction records, materials, approved
aliases and catch-all come back; the hand-seeded rule and alias do not
(TR-15, D39). Loading again changes nothing (TR-16). A file holding a
rule without its extraction record or source loads nothing (TR-17,
INV-DATA-001).
"""

import dataclasses
import json
import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from src.application.review_batch import ReviewBatch
from src.cli import approved_data as cli
from src.config import settings
from src.domain.ingestion.proposals import (
    AliasProposal,
    AliasProposalState,
    BatchProposals,
    CatchAllProposal,
    IngestionBatch,
    IngestionBatchId,
    RuleProposal,
    RuleProposalState,
)
from src.domain.ingestion.registered_source import (
    RegisteredSource,
    SourceLayer,
)
from src.domain.knowledge_base.jurisdiction import JurisdictionType
from src.domain.knowledge_base.material import (
    MaterialAlias,
    MaterialCategory,
)
from src.domain.knowledge_base.rule import (
    AcceptedStatus,
    Disposition,
    Rule,
    StepSource,
)
from src.infra.db.repos.catch_all_repo import PgCatchAllRepo
from src.infra.db.repos.ingestion_repo import PgIngestionRepo
from src.infra.db.repos.jurisdiction_repo import PgJurisdictionRepo
from src.infra.db.repos.material_repo import PgMaterialRepo
from src.infra.db.repos.rule_repo import PgRuleRepo
from src.infra.db.repos.source_document_repo import PgSourceDocumentRepo
from tests.utils.builders.knowledge_base import (
    make_jurisdiction,
    make_material,
    make_rule,
    make_source_document,
)

_TEXT = """Aluminum beverage cans
Plastic buckets up to 5 gallons
Plastic buckets over 5 gallons
"""
_PAGE = "https://www.denvergov.org/accepted-for-recycling"
_AT = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)
_CATCH_ALL = "If an item is not listed, do not put it in the recycling."
_TABLES = (
    "jurisdictions",
    "source_documents",
    "registered_sources",
    "ingestion_batches",
    "rule_proposals",
    "alias_proposals",
    "catch_all_proposals",
    "materials",
    "rules",
    "material_aliases",
    "catch_all_lines",
)


def _counts(engine: Engine) -> dict[str, int]:
    with engine.connect() as conn:
        return {
            table: cast(
                int,
                conn.execute(text(f"SELECT count(*) FROM {table}")).scalar(),
            )
            for table in _TABLES
        }


def _updated_at(engine: Engine) -> list[datetime]:
    with engine.connect() as conn:
        return list(
            conn.execute(
                text("SELECT updated_at FROM jurisdictions ORDER BY id")
            ).scalars()
        )


def _current_rules(engine: Engine) -> list[Rule]:
    with Session(engine) as session:
        return sorted(
            PgRuleRepo(session).find_current(), key=lambda r: str(r.id)
        )


def _aliases(engine: Engine) -> set[tuple[str, uuid.UUID | None]]:
    with Session(engine) as session:
        repo = PgMaterialRepo(session)
        return {
            (alias.alias, alias.proposal_id)
            for material in repo.all_materials()
            for alias in repo.find_aliases_for(material.id)
        }


@dataclass(frozen=True, slots=True)
class _HandSeeded:
    seeded_rule: Rule
    hand_rule: Rule
    registered: RegisteredSource


def _seed_by_hand(session: Session) -> _HandSeeded:
    """Denver with two hand-seeded rules and one hand-seeded alias."""
    denver = make_jurisdiction()
    PgJurisdictionRepo(session).save(denver)
    document = make_source_document(
        jurisdiction_id=denver.id, url=_PAGE, source_text=_TEXT + _CATCH_ALL
    )
    PgSourceDocumentRepo(session).save(document)
    materials = PgMaterialRepo(session)
    aluminum = make_material(
        slug="aluminum-cans",
        canonical_name="Aluminum beverage can",
        category=MaterialCategory.METAL,
    )
    steel = make_material(
        slug="tin-steel-cans",
        canonical_name="Tin or steel can",
        category=MaterialCategory.METAL,
    )
    materials.save(aluminum)
    materials.save(steel)
    materials.save_alias(MaterialAlias(steel.id, "soup can"))
    rules = PgRuleRepo(session)
    seeded_rule = make_rule(
        jurisdiction_id=denver.id,
        material_id=aluminum.id,
        source_document_id=document.id,
        source_quote="Aluminum cans",
    )
    hand_rule = make_rule(
        jurisdiction_id=denver.id,
        material_id=steel.id,
        source_document_id=document.id,
        source_quote="Tin and steel cans",
    )
    rules.save(seeded_rule)
    rules.save(hand_rule)
    ingestion = PgIngestionRepo(session)
    registered = RegisteredSource(
        id=ingestion.next_registered_source_id(),
        url=_PAGE,
        jurisdiction_id=denver.id,
        layer=SourceLayer.LOCAL,
        region="Colorado",
        drop_off=True,
        in_columns=True,
    )
    ingestion.save_registered_source(registered)
    return _HandSeeded(seeded_rule, hand_rule, registered)


@dataclass(frozen=True, slots=True)
class _Approved:
    """What the fixture approval wrote, for the round trip to compare."""

    hand: _HandSeeded
    replacement: RuleProposal
    soda: AliasProposal
    batch: IngestionBatch


def _approve(session: Session, hand: _HandSeeded) -> _Approved:
    """Approve a batch replacing the aluminum rule, with one alias and
    the catch-all."""
    ingestion = PgIngestionRepo(session)
    replacement = RuleProposal(
        material="aluminum can",
        material_slug="aluminum-cans",
        source_wording="Aluminum beverage cans",
        stated_support="aluminum cans are taken",
        accepted_status=AcceptedStatus.ACCEPTED,
        disposition=Disposition.CURBSIDE_RECYCLE,
        quote="Aluminum beverage cans",
        replaces_rule_id=hand.seeded_rule.id,
    )
    soda = AliasProposal("aluminum can", "soda can", "a soda can")
    batch = IngestionBatch.start_from_source(
        id=ingestion.next_batch_id(),
        registered_source_id=hand.registered.id,
        model_id="claude-opus-5-5",
        prompt_version="extract_rules_v2",
        started_at=_AT,
    ).finish(
        BatchProposals(
            rules=(replacement,),
            aliases=(soda,),
            catch_alls=(CatchAllProposal("unlisted", quote=_CATCH_ALL),),
        ),
        _AT,
    )
    ingestion.save_batch(batch)
    approved = ReviewBatch(
        ingestion_repo=ingestion,
        source_repo=PgSourceDocumentRepo(session),
        material_repo=PgMaterialRepo(session),
        rule_repo=PgRuleRepo(session),
        catch_all_repo=PgCatchAllRepo(session),
    ).approve(batch.id)
    return _Approved(hand, replacement, soda, approved)


@pytest.fixture()
def approved(db_engine: Engine, clean_db: None) -> _Approved:
    _ = clean_db
    with Session(db_engine) as session, session.begin():
        return _approve(session, _seed_by_hand(session))


def _export(engine: Engine, out: Path) -> dict[str, object]:
    cli.export_approved(engine, out)
    return cast(dict[str, object], json.loads(out.read_text()))


@pytest.mark.integration
def test_the_export_holds_only_rules_and_aliases_approval_wrote(
    approved: _Approved, db_engine: Engine, tmp_path: Path
) -> None:
    exported = _export(db_engine, tmp_path / "kb.json")

    rules = cast(list[dict[str, object]], exported["rules"])
    aliases = cast(list[dict[str, object]], exported["aliases"])
    assert [r["extraction_id"] for r in rules] == [str(approved.replacement.id)]
    assert [a["alias"] for a in aliases] == ["soda can"]


@pytest.mark.integration
def test_a_load_into_an_empty_database_restores_the_approved_data(
    approved: _Approved,
    db_engine: Engine,
    tmp_path: Path,
    truncate_all: Callable[[], None],
) -> None:
    out = tmp_path / "kb.json"
    cli.export_approved(db_engine, out)
    before = _current_rules(db_engine)
    truncate_all()

    cli.load_approved(db_engine, out)

    loaded = _current_rules(db_engine)
    assert [r.id for r in loaded] == [
        r.id for r in before if r.extraction_id is not None
    ]
    [rule] = loaded
    assert rule.extraction_id == approved.replacement.id
    assert _aliases(db_engine) == {("soda can", approved.soda.id)}
    with Session(db_engine) as session:
        aluminum = PgMaterialRepo(session).find_by_slug("aluminum-cans")
        assert aluminum is not None
        assert aluminum.canonical_name == "aluminum can"
        assert PgMaterialRepo(session).find_by_slug("tin-steel-cans") is None
        assert (
            PgRuleRepo(session).find_by_id(approved.hand.hand_rule.id) is None
        )
        line = PgCatchAllRepo(session).find_for_source(rule.source_document_id)
        assert line is not None
        assert line.quote == _CATCH_ALL
        batch = PgIngestionRepo(session).find_batch(approved.batch.id)
        assert batch is not None
        assert [r.id for r in batch.rules] == [approved.replacement.id]
        source = PgIngestionRepo(session).find_registered_source_by_url(_PAGE)
        assert source is not None
        assert source.drop_off
    assert source.in_columns


@pytest.mark.integration
def test_a_turned_down_replacement_of_a_current_rule_still_loads(
    approved: _Approved,
    db_engine: Engine,
    tmp_path: Path,
    truncate_all: Callable[[], None],
) -> None:
    current = _current_rules(db_engine)
    [rule] = [r for r in current if r.extraction_id is not None]
    pop = AliasProposal(
        "aluminum can", "pop can", "a pop can", AliasProposalState.APPROVED
    )
    later = IngestionBatch.start_from_source(
        id=IngestionBatchId(uuid.uuid4()),
        registered_source_id=approved.hand.registered.id,
        model_id="claude-opus-5-5",
        prompt_version="extract_rules_v2",
        started_at=_AT,
    ).finish(
        BatchProposals(
            rules=(
                dataclasses.replace(
                    approved.replacement,
                    id=uuid.uuid4(),
                    state=RuleProposalState.REJECTED,
                    replaces_rule_id=rule.id,
                ),
            ),
            aliases=(pop,),
        ),
        _AT,
    )
    with Session(db_engine) as session, session.begin():
        PgIngestionRepo(session).save_batch(later)
        PgMaterialRepo(session).save_alias(
            MaterialAlias(rule.material_id, "pop can", proposal_id=pop.id)
        )
    out = tmp_path / "kb.json"
    cli.export_approved(db_engine, out)
    truncate_all()

    cli.load_approved(db_engine, out)

    assert [r.id for r in _current_rules(db_engine)] == [rule.id]
    assert ("pop can", pop.id) in _aliases(db_engine)


@pytest.mark.integration
def test_loading_over_the_data_it_came_from_changes_nothing(
    approved: _Approved, db_engine: Engine, tmp_path: Path
) -> None:
    out = tmp_path / "kb.json"
    cli.export_approved(db_engine, out)
    counts = _counts(db_engine)
    updated = _updated_at(db_engine)

    cli.load_approved(db_engine, out)
    cli.load_approved(db_engine, out)

    assert _counts(db_engine) == counts
    assert _updated_at(db_engine) == updated


@pytest.mark.integration
def test_loading_twice_into_an_empty_database_changes_nothing_the_second_time(
    approved: _Approved,
    db_engine: Engine,
    tmp_path: Path,
    truncate_all: Callable[[], None],
) -> None:
    out = tmp_path / "kb.json"
    cli.export_approved(db_engine, out)
    truncate_all()
    cli.load_approved(db_engine, out)
    counts = _counts(db_engine)
    updated = _updated_at(db_engine)

    cli.load_approved(db_engine, out)

    assert _counts(db_engine) == counts
    assert _updated_at(db_engine) == updated


def _broken(out: Path, change: Callable[[dict[str, object]], None]) -> Path:
    data = cast(dict[str, object], json.loads(out.read_text()))
    change(data)
    broken = out.with_name("broken.json")
    _ = broken.write_text(json.dumps(data))
    return broken


def _drop_extraction(data: dict[str, object]) -> None:
    [rule] = cast(list[dict[str, object]], data["rules"])
    rule["extraction_id"] = None


def _drop_sources(data: dict[str, object]) -> None:
    data["sources"] = []


@pytest.mark.integration
@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (_drop_extraction, "extraction record"),
        (_drop_sources, "source"),
    ],
)
def test_a_file_with_a_rule_missing_its_record_or_source_loads_nothing(
    approved: _Approved,
    db_engine: Engine,
    tmp_path: Path,
    truncate_all: Callable[[], None],
    change: Callable[[dict[str, object]], None],
    reason: str,
) -> None:
    out = tmp_path / "kb.json"
    cli.export_approved(db_engine, out)
    broken = _broken(out, change)
    truncate_all()

    with pytest.raises(cli.ApprovedDataError, match=reason):
        cli.load_approved(db_engine, broken)

    assert set(_counts(db_engine).values()) == {0}


@pytest.mark.integration
def test_the_load_command_exits_1_on_a_refused_file(
    approved: _Approved,
    db_engine: Engine,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    out = tmp_path / "kb.json"
    cli.export_approved(db_engine, out)
    broken = _broken(out, _drop_extraction)

    with pytest.raises(SystemExit) as exited:
        cli.load_main(["--file", str(broken)], engine=db_engine)

    assert exited.value.code == 1
    assert "extraction record" in capsys.readouterr().err


def test_the_load_command_with_no_file_warns_and_loads_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    missing = tmp_path / "approved" / "knowledge-base.json"

    def _must_not_load(engine: Engine, path: Path) -> object:
        raise AssertionError(f"loaded {path} with {engine}")

    monkeypatch.setattr(cli, "load_approved", _must_not_load)

    with caplog.at_level(logging.WARNING, logger=cli.__name__):
        cli.load_main(["--file", str(missing)])

    [warning] = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert str(missing) in warning.getMessage()
    assert "empty" in warning.getMessage()


@pytest.mark.integration
def test_the_load_command_exits_1_on_a_file_that_is_not_approved_data(
    db_engine: Engine,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    broken = tmp_path / "kb.json"
    _ = broken.write_text("not json", encoding="utf-8")

    with pytest.raises(SystemExit) as exited:
        cli.load_main(["--file", str(broken)], engine=db_engine)

    assert exited.value.code == 1
    assert "not an approved-data file" in capsys.readouterr().err


def _bucket_line(qualifier: str) -> RuleProposal:
    wording = f"Plastic buckets {qualifier}"
    return RuleProposal(
        material="plastic bucket",
        qualifier=qualifier,
        source_wording=wording,
        stated_support=wording,
        accepted_status=AcceptedStatus.ACCEPTED,
        disposition=Disposition.CURBSIDE_RECYCLE,
        quote=wording,
    )


@pytest.mark.integration
def test_lines_told_apart_by_qualifier_come_back_from_the_file(
    db_engine: Engine,
    clean_db: None,
    tmp_path: Path,
    truncate_all: Callable[[], None],
) -> None:
    _ = clean_db
    lines = (_bucket_line("up to 5 gallons"), _bucket_line("over 5 gallons"))
    with Session(db_engine) as session, session.begin():
        hand = _seed_by_hand(session)
        ingestion = PgIngestionRepo(session)
        batch = IngestionBatch.start_from_source(
            id=ingestion.next_batch_id(),
            registered_source_id=hand.registered.id,
            model_id="claude-opus-5-5",
            prompt_version="extract_rules_v2",
            started_at=_AT,
        ).finish(BatchProposals(rules=lines), _AT)
        ingestion.save_batch(batch)
        _ = ReviewBatch(
            ingestion_repo=ingestion,
            source_repo=PgSourceDocumentRepo(session),
            material_repo=PgMaterialRepo(session),
            rule_repo=PgRuleRepo(session),
            catch_all_repo=PgCatchAllRepo(session),
        ).approve(batch.id)
    out = tmp_path / "kb.json"
    cli.export_approved(db_engine, out)
    truncate_all()

    _ = cli.load_approved(db_engine, out)

    assert {
        (r.qualifier, r.extraction_id) for r in _current_rules(db_engine)
    } == {(line.qualifier, line.id) for line in lines}


@pytest.mark.integration
def test_a_place_s_parent_comes_back_from_the_file(
    approved: _Approved,
    db_engine: Engine,
    tmp_path: Path,
    truncate_all: Callable[[], None],
) -> None:
    """Denver's rules alone bring Colorado, Denver's parent, into the file."""
    _ = approved
    with Session(db_engine) as session, session.begin():
        places = PgJurisdictionRepo(session)
        colorado = make_jurisdiction(
            slug="colorado-us", name="Colorado", type=JurisdictionType.STATE
        )
        places.save(colorado)
        denver = places.find_by_slug("denver-co-us")
        assert denver is not None
        places.save(dataclasses.replace(denver, parent_id=colorado.id))
    out = tmp_path / "kb.json"
    cli.export_approved(db_engine, out)
    truncate_all()

    _ = cli.load_approved(db_engine, out)

    with Session(db_engine) as session:
        layers = PgJurisdictionRepo(session).find_layers("denver-co-us")
    assert [(p.slug, p.id) for p in layers] == [
        ("denver-co-us", denver.id),
        ("colorado-us", colorado.id),
    ]


@pytest.mark.integration
def test_a_place_s_help_link_comes_back_from_the_file(
    approved: _Approved,
    db_engine: Engine,
    tmp_path: Path,
    truncate_all: Callable[[], None],
) -> None:
    _ = approved
    with Session(db_engine) as session, session.begin():
        places = PgJurisdictionRepo(session)
        denver = places.find_by_slug("denver-co-us")
        assert denver is not None
        places.save(
            dataclasses.replace(denver, help_url="https://denvergov.org/311")
        )
    out = tmp_path / "kb.json"
    cli.export_approved(db_engine, out)
    truncate_all()

    _ = cli.load_approved(db_engine, out)

    with Session(db_engine) as session:
        loaded = PgJurisdictionRepo(session).find_by_slug("denver-co-us")
    assert loaded is not None
    assert loaded.help_url == "https://denvergov.org/311"


def _marks(engine: Engine) -> dict[str, bool]:
    with Session(engine) as session:
        repo = PgMaterialRepo(session)
        return {
            alias.alias: alias.analogy
            for material in repo.all_materials()
            for alias in repo.find_aliases_for(material.id)
        }


@pytest.mark.integration
def test_an_alias_s_analogy_mark_comes_back_from_the_file(
    approved: _Approved,
    db_engine: Engine,
    tmp_path: Path,
    truncate_all: Callable[[], None],
) -> None:
    with Session(db_engine) as session, session.begin():
        materials = PgMaterialRepo(session)
        aluminum = materials.find_by_slug("aluminum-cans")
        assert aluminum is not None
        materials.save_alias(
            MaterialAlias(
                aluminum.id,
                "soda can",
                proposal_id=approved.soda.id,
                analogy=True,
            )
        )
    out = tmp_path / "kb.json"
    exported = _export(db_engine, out)
    truncate_all()

    _ = cli.load_approved(db_engine, out)

    aliases = cast(list[dict[str, object]], exported["aliases"])
    assert [a["analogy"] for a in aliases] == [True]
    assert _marks(db_engine) == {"soda can": True}


@pytest.mark.integration
def test_an_alias_row_without_a_mark_loads_unmarked(
    approved: _Approved,
    db_engine: Engine,
    tmp_path: Path,
    truncate_all: Callable[[], None],
) -> None:
    _ = approved
    out = tmp_path / "kb.json"
    exported = _export(db_engine, out)
    for row in cast(list[dict[str, object]], exported["aliases"]):
        _ = row.pop("analogy", None)
    _ = out.write_text(json.dumps(exported))
    truncate_all()

    _ = cli.load_approved(db_engine, out)

    assert _marks(db_engine) == {"soda can": False}


@pytest.mark.integration
def test_a_borrowed_step_s_page_comes_back_from_the_file(
    approved: _Approved,
    db_engine: Engine,
    tmp_path: Path,
    truncate_all: Callable[[], None],
) -> None:
    out = tmp_path / "kb.json"
    with Session(db_engine) as session, session.begin():
        rules = PgRuleRepo(session)
        [rule] = [r for r in rules.find_current() if r.extraction_id]
        assert rule.extraction_id == approved.replacement.id
        faq = make_source_document(
            jurisdiction_id=rule.jurisdiction_id,
            url="https://www.denvergov.org/faq",
        )
        PgSourceDocumentRepo(session).save(faq)
        borrowed = StepSource("Empty it.", faq.id)
        rules.save(
            dataclasses.replace(
                rule,
                preparation_steps=("Empty it.",),
                step_sources=(borrowed,),
            )
        )
    cli.export_approved(db_engine, out)
    truncate_all()

    cli.load_approved(db_engine, out)

    [loaded] = _current_rules(db_engine)
    assert loaded.step_sources == (borrowed,)
    with Session(db_engine) as session:
        assert PgSourceDocumentRepo(session).find_by_id(faq.id) is not None


def _hosted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "hosted_copy", True)
    monkeypatch.setattr(settings, "admin_enabled", False)


@pytest.mark.integration
def test_a_replacing_load_drops_what_the_file_no_longer_holds(
    approved: _Approved,
    db_engine: Engine,
    tmp_path: Path,
    truncate_all: Callable[[], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _hosted(monkeypatch)
    first, second = tmp_path / "first.json", tmp_path / "second.json"
    cli.export_approved(db_engine, first)
    data = cast(dict[str, object], json.loads(first.read_text()))
    [soda] = cast(list[dict[str, object]], data["aliases"])
    data["aliases"] = []
    _ = second.write_text(json.dumps(data))
    truncate_all()
    cli.load_main(["--file", str(first), "--replace"], engine=db_engine)
    assert _aliases(db_engine) == {(soda["alias"], approved.soda.id)}
    with Session(db_engine) as session, session.begin():
        _ = session.execute(
            text(
                "insert into unserved_requests (item, reason, requested_at)"
                + " values ('sofa', 'unknown_item', now())"
            )
        )

    cli.load_main(["--file", str(second), "--replace"], engine=db_engine)

    assert _aliases(db_engine) == set()
    [rule] = _current_rules(db_engine)
    assert rule.extraction_id == approved.replacement.id
    with Session(db_engine) as session:
        logged = session.execute(text("select item from unserved_requests"))
        assert logged.scalars().all() == ["sofa"]


@pytest.mark.integration
def test_a_refused_file_leaves_the_replaced_data_in_place(
    approved: _Approved,
    db_engine: Engine,
    tmp_path: Path,
    truncate_all: Callable[[], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _ = approved
    _hosted(monkeypatch)
    out = tmp_path / "kb.json"
    cli.export_approved(db_engine, out)
    truncate_all()
    cli.load_main(["--file", str(out), "--replace"], engine=db_engine)
    before = _counts(db_engine)

    with pytest.raises(SystemExit):
        cli.load_main(
            ["--file", str(_broken(out, _drop_sources)), "--replace"],
            engine=db_engine,
        )

    assert _counts(db_engine) == before


@pytest.mark.integration
def test_a_file_with_no_rules_never_replaces_the_data(
    approved: _Approved,
    db_engine: Engine,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _ = approved
    _hosted(monkeypatch)
    out = tmp_path / "kb.json"
    cli.export_approved(db_engine, out)
    before = _counts(db_engine)
    empty = _broken(out, lambda data: data.update(rules=[]))

    with pytest.raises(SystemExit):
        cli.load_main(["--file", str(empty), "--replace"], engine=db_engine)

    assert "no rules" in capsys.readouterr().err
    assert _counts(db_engine) == before


def test_a_replacing_load_with_no_file_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit):
        cli.load_main(["--file", str(tmp_path / "none.json"), "--replace"])

    assert "no approved-data file" in capsys.readouterr().err


@pytest.mark.integration
def test_a_replacing_load_is_refused_where_the_admin_pages_are_on(
    approved: _Approved,
    db_engine: Engine,
    tmp_path: Path,
    truncate_all: Callable[[], None],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _ = approved
    out = tmp_path / "kb.json"
    cli.export_approved(db_engine, out)
    truncate_all()
    _ = cli.load_approved(db_engine, out)
    before = _counts(db_engine)
    _hosted(monkeypatch)
    monkeypatch.setattr(settings, "admin_enabled", True)

    with pytest.raises(SystemExit):
        cli.load_main(["--file", str(out), "--replace"], engine=db_engine)

    assert "ADMIN_ENABLED" in capsys.readouterr().err
    assert _counts(db_engine) == before


@pytest.mark.integration
def test_a_replacing_load_is_refused_where_rules_were_reviewed(
    approved: _Approved,
    db_engine: Engine,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _ = approved
    _hosted(monkeypatch)
    out = tmp_path / "kb.json"
    cli.export_approved(db_engine, out)
    before = _counts(db_engine)

    with pytest.raises(SystemExit):
        cli.load_main(["--file", str(out), "--replace"], engine=db_engine)

    assert "reviewed" in capsys.readouterr().err
    assert _counts(db_engine) == before


@pytest.mark.integration
def test_a_replacing_load_needs_the_database_marked_as_a_copy(
    approved: _Approved,
    db_engine: Engine,
    tmp_path: Path,
    truncate_all: Callable[[], None],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _ = approved
    out = tmp_path / "kb.json"
    cli.export_approved(db_engine, out)
    truncate_all()
    _ = cli.load_approved(db_engine, out)
    before = _counts(db_engine)
    _hosted(monkeypatch)
    monkeypatch.setattr(settings, "hosted_copy", False)

    with pytest.raises(SystemExit):
        cli.load_main(["--file", str(out), "--replace"], engine=db_engine)

    assert "HOSTED_COPY" in capsys.readouterr().err
    assert _counts(db_engine) == before


@pytest.mark.integration
def test_a_replacing_load_is_refused_where_a_rule_was_retired(
    approved: _Approved,
    db_engine: Engine,
    tmp_path: Path,
    truncate_all: Callable[[], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _ = approved
    _hosted(monkeypatch)
    out = tmp_path / "kb.json"
    cli.export_approved(db_engine, out)
    truncate_all()
    _ = cli.load_approved(db_engine, out)
    with Session(db_engine) as session, session.begin():
        _ = session.execute(text("update rules set retired_at = now()"))
    before = _counts(db_engine)

    with pytest.raises(SystemExit):
        cli.load_main(["--file", str(out), "--replace"], engine=db_engine)

    assert _counts(db_engine) == before


@pytest.mark.integration
def test_a_dry_run_counts_what_would_change_and_writes_nothing(
    approved: _Approved,
    db_engine: Engine,
    tmp_path: Path,
    truncate_all: Callable[[], None],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _ = approved
    _hosted(monkeypatch)
    out = tmp_path / "kb.json"
    cli.export_approved(db_engine, out)
    truncate_all()
    before = _counts(db_engine)

    cli.load_main(
        ["--file", str(out), "--replace", "--dry-run"], engine=db_engine
    )

    said = capsys.readouterr().out
    assert "0 rules stored, 1 in the file" in said
    assert "Would load" in said
    assert _counts(db_engine) == before


@pytest.mark.integration
def test_a_replacing_load_is_refused_where_a_batch_waits_for_review(
    approved: _Approved,
    db_engine: Engine,
    tmp_path: Path,
    truncate_all: Callable[[], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _ = approved
    _hosted(monkeypatch)
    out = tmp_path / "kb.json"
    cli.export_approved(db_engine, out)
    truncate_all()
    _ = cli.load_approved(db_engine, out)
    with Session(db_engine) as session, session.begin():
        _ = session.execute(
            text("update ingestion_batches set state = 'pending'")
        )
    before = _counts(db_engine)

    with pytest.raises(SystemExit):
        cli.load_main(["--file", str(out), "--replace"], engine=db_engine)

    assert _counts(db_engine) == before
