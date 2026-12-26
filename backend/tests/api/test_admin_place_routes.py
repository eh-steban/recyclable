"""Admin drop-off routes: the owner reviews each listed place (D85)."""

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.api.deps import get_review_places
from src.application.review_places import ReviewPlaces
from src.domain.drop_off.review import PlaceReview, PlaceVerdict
from src.infra.places.place_reviews import FilePlaceReviews
from src.main import create_app
from tests.utils.places import load_example_sites

_PATH = "/admin/drop-off-places"
_NAME = "Mattress Recycler"


@pytest.fixture
def reviews(tmp_path: Path) -> FilePlaceReviews:
    path = tmp_path / "reviews.json"
    _ = path.write_text("{}", encoding="utf-8")
    return FilePlaceReviews(path)


@pytest.fixture
def client(
    reviews: FilePlaceReviews, monkeypatch: pytest.MonkeyPatch
) -> Generator[TestClient]:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://x/x")
    app = create_app(admin_enabled=True)
    app.dependency_overrides[get_review_places] = lambda: ReviewPlaces(
        load_example_sites, reviews
    )
    with TestClient(app, base_url="http://localhost") as opened:
        yield opened


def _place(body: dict[str, list[dict[str, object]]]) -> dict[str, object]:
    return next(p for p in body["places"] if p["name"] == _NAME)


def test_each_place_is_listed_with_what_its_page_says(
    client: TestClient,
) -> None:
    place = _place(client.get(_PATH).json())

    assert place["review"] is None
    assert place["changed"] is False
    takes = place["takes"]
    assert isinstance(takes, list)
    assert {
        "kind": "box spring",
        "only": [],
        "limit": "Not wet or frozen.",
        "quote": "we recycle all mattresses and box springs",
        "source_url": takes[0]["source_url"],
    } in takes


def _mark(client: TestClient) -> object:
    return _place(client.get(_PATH).json())["mark"]


def test_a_review_is_kept_with_its_note(
    client: TestClient, reviews: FilePlaceReviews
) -> None:
    body = {
        "name": _NAME,
        "mark": _mark(client),
        "verdict": "wrong",
        "note": " Closed ",
    }

    answer = client.post(f"{_PATH}/review", json=body)

    assert answer.status_code == 200
    kept = {"verdict": "wrong", "note": "Closed"}
    assert _place(answer.json())["review"] == kept
    assert reviews.all()[_NAME].note == "Closed"


def test_a_place_not_listed_is_refused(client: TestClient) -> None:
    body = {"name": "Nowhere", "mark": "x", "verdict": "right"}

    answer = client.post(f"{_PATH}/review", json=body)

    assert answer.status_code == 404
    assert answer.json() == {"error": "not_found"}


def test_a_review_of_another_reading_is_refused(
    client: TestClient, reviews: FilePlaceReviews
) -> None:
    body = {"name": _NAME, "mark": "an older reading", "verdict": "right"}

    answer = client.post(f"{_PATH}/review", json=body)

    assert answer.status_code == 409
    assert answer.json() == {"error": "place_changed"}
    assert reviews.all() == {}


def test_a_place_reviewed_before_it_changed_says_so(
    client: TestClient, reviews: FilePlaceReviews
) -> None:
    reviews.put(_NAME, PlaceReview(PlaceVerdict.WRONG, "older", "Closed"))

    place = _place(client.get(_PATH).json())

    assert place["changed"] is True
    assert place["review"] == {"verdict": "wrong", "note": "Closed"}


def test_the_routes_exist_only_on_the_admin_app() -> None:
    client = TestClient(create_app(admin_enabled=False))

    assert client.get(_PATH).status_code == 404
