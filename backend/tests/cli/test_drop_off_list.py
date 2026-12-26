"""Publishing the reviewed drop-off list to a hosted copy (D112)."""

import json
import traceback
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from sqlalchemy import Engine, create_engine, delete, func, select
from sqlalchemy.orm import Session

from src.api import deps
from src.api.sign_in.setup import build_sign_in
from src.cli import drop_off_list as cli
from src.config import Settings, settings
from src.domain.drop_off.review import PlaceReview, PlaceVerdict, as_reviewed
from src.domain.drop_off.site import SiteDirectory
from src.infra.db.models import DropOffListORM
from src.infra.db.repos.drop_off_list_repo import (
    DropOffListMissingError,
    DropOffListUnreadableError,
    PgDropOffListRepo,
)
from src.infra.places.census_places import PlacesFileError, load_places
from src.infra.places.site_directory_json import from_json, to_json
from tests.utils.places import EXAMPLE_SITES, load_example_sites

# Were a refusal to fail, this is no database to write to.
_NO_DATABASE = create_engine("postgresql+psycopg://nobody@127.0.0.1:1/none")


@pytest.fixture
def hosted(
    db_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Engine]:
    monkeypatch.setattr(settings, "hosted_copy", True)
    monkeypatch.setattr(settings, "admin_enabled", False)
    yield db_engine
    with Session(db_engine) as session, session.begin():
        _ = session.execute(delete(DropOffListORM))


def _exported(monkeypatch: pytest.MonkeyPatch, out: Path) -> str:
    """The example list with its first place marked wrong, as exported."""
    wrong = load_example_sites().sites[0].name
    reviews = {wrong: PlaceReview(PlaceVerdict.WRONG, "mark", "closed down")}
    monkeypatch.setattr(
        cli,
        "load_reviewed_sites",
        lambda: as_reviewed(load_example_sites(), reviews),
    )
    cli.export_main(["--out", str(out)])
    return wrong


def test_an_export_reads_back_as_the_same_list() -> None:
    listed = replace(load_example_sites(), reviewed=True)

    assert from_json(json.loads(json.dumps(to_json(listed)))) == listed


def test_an_export_holds_no_place_marked_wrong_and_no_note(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    out = tmp_path / "list.json"

    wrong = _exported(monkeypatch, out)

    text = out.read_text(encoding="utf-8")
    assert wrong not in text
    assert "closed down" not in text


@pytest.mark.integration
def test_a_published_list_is_what_the_next_question_reads(
    hosted: Engine, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(deps, "DROP_OFF_SITES", tmp_path / "absent.yaml")
    monkeypatch.setattr(deps, "get_engine", lambda: hosted)
    sites = deps.drop_off_sites()
    with pytest.raises(DropOffListMissingError):
        _ = sites()
    out = tmp_path / "list.json"
    wrong = _exported(monkeypatch, out)

    cli.load_main(["--file", str(out)], engine=hosted)

    names = {site.name for site in load_example_sites().sites}
    assert {site.name for site in sites().sites} == names - {wrong}


def test_the_owners_server_answers_from_the_reviewed_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reviewed = replace(load_example_sites(), reviewed=True)
    monkeypatch.setattr(deps, "DROP_OFF_SITES", EXAMPLE_SITES)
    monkeypatch.setattr(deps, "load_reviewed_sites", lambda: reviewed)

    assert deps.drop_off_sites()() == reviewed


@pytest.mark.integration
def test_loading_again_replaces_the_list(hosted: Engine) -> None:
    listed = load_example_sites()
    with Session(hosted) as session, session.begin():
        repo = PgDropOffListRepo(session)
        repo.replace(replace(listed, sites=listed.sites[:1]))
        repo.replace(listed)
        assert repo.get() == listed
        rows = select(func.count()).select_from(DropOffListORM)
        assert session.scalar(rows) == 1


@pytest.mark.integration
def test_a_list_of_another_form_is_refused_without_quoting_it(
    hosted: Engine,
) -> None:
    content = {**to_json(load_example_sites()), "kinds": "Secret Yard"}
    with Session(hosted) as session, session.begin():
        session.add(DropOffListORM(id=1, content=content))
        session.flush()

        with pytest.raises(DropOffListUnreadableError) as refused:
            _ = PgDropOffListRepo(session).get()

    logged = "".join(traceback.format_exception(refused.value))
    assert "Secret Yard" not in logged


@pytest.mark.integration
def test_a_dry_run_writes_nothing(
    hosted: Engine, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    out = tmp_path / "list.json"
    _ = _exported(monkeypatch, out)

    cli.load_main(["--file", str(out), "--dry-run"], engine=hosted)

    with Session(hosted) as session, pytest.raises(DropOffListMissingError):
        _ = PgDropOffListRepo(session).get()


def test_a_bad_list_does_not_stop_a_server_without_sign_in() -> None:
    def bad() -> Callable[[], SiteDirectory]:
        raise PlacesFileError("bad list")

    assert (
        build_sign_in(
            Settings.model_validate(
                dict.fromkeys(
                    ("public_url", "google_client_id")
                    + ("google_client_secret", "sign_in_key"),
                    "",
                )
            ),
            mcp_path="/mcp",
            sites=bad,
            zip_points=dict,
            places=load_places,
        )
        is None
    )


@pytest.mark.parametrize(
    ("hosted_copy", "admin_enabled"), [(False, False), (True, True)]
)
def test_only_a_hosted_copys_list_is_replaced(
    hosted_copy: bool,
    admin_enabled: bool,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(settings, "hosted_copy", hosted_copy)
    monkeypatch.setattr(settings, "admin_enabled", admin_enabled)
    out = tmp_path / "list.json"
    _ = _exported(monkeypatch, out)

    with pytest.raises(SystemExit):
        cli.load_main(["--file", str(out)], engine=_NO_DATABASE)

    assert "not a hosted copy" in capsys.readouterr().err


@pytest.mark.parametrize(
    "content",
    ["", "{}", '{"kinds": [], "sites": [], "pickups": []}'],
)
def test_an_unreadable_or_empty_list_is_refused(
    content: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(settings, "hosted_copy", True)
    monkeypatch.setattr(settings, "admin_enabled", False)
    path = tmp_path / "list.json"
    _ = path.write_text(content, encoding="utf-8")

    with pytest.raises(SystemExit):
        cli.load_main(["--file", str(path)], engine=_NO_DATABASE)
