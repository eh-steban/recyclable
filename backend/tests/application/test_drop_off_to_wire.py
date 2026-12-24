"""The drop-off answer on the wire: every fact in its own field (DO-6)."""

from datetime import date

from src.application.find_drop_off import DropOffAnswer
from src.application.mappers.drop_off_to_wire import drop_off_to_wire
from src.domain.drop_off.site import (
    Acceptance,
    DropOffSite,
    Evidence,
    NearbySite,
    Point,
)


def test_a_sites_facts_each_reach_the_person() -> None:
    evidence = Evidence("Old couches", "https://dump.test", date(2026, 12, 23))
    accepts = Acceptance("furniture", evidence, limit="No beds.")
    site = DropOffSite(
        name="Dump",
        address="1 Main St",
        point=Point(39.7, -105.0),
        accepts=(accepts,),
        phone="303-555-0100",
        who="Anyone",
        fee="$5",
        hours="Mon 9-5",
    )
    answer = DropOffAnswer(
        "furniture", (NearbySite(site, accepts, 2.345),), (), reviewed=False
    )

    [place] = drop_off_to_wire(answer).model_dump(mode="json")["places"]

    assert place == {
        "name": "Dump",
        "address": "1 Main St",
        "straight_line_miles": 2.3,
        "evidence": {
            "quote": "Old couches",
            "source": "https://dump.test",
            "read_on": "2026-12-23",
        },
        "limit": "No beds.",
        "who": "Anyone",
        "fee": "$5",
        "hours": "Mon 9-5",
        "phone": "303-555-0100",
    }
