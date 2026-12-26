"""Map a drop-off answer to the `find_drop_off` wire models."""

from src.api.schemas.drop_off import (
    DropOffWire,
    EvidenceWire,
    PickupWire,
    SiteWire,
)
from src.application.find_drop_off import DropOffAnswer
from src.domain.drop_off.site import Acceptance


def drop_off_to_wire(answer: DropOffAnswer) -> DropOffWire:
    return DropOffWire(
        item_kind=answer.kind,
        reviewed=answer.reviewed,
        home_pickups=[
            PickupWire(
                name=offer.pickup.name,
                place=offer.pickup.place,
                who=f"Only for addresses in {offer.pickup.place}.",
                evidence=_evidence(offer.acceptance),
                limit=offer.acceptance.limit,
            )
            for offer in answer.pickups
        ],
        places=[
            SiteWire(
                name=near.site.name,
                address=near.site.address,
                straight_line_miles=round(near.miles, 1),
                evidence=_evidence(near.acceptance),
                limit=near.acceptance.limit,
                who=near.site.who,
                fee=near.site.fee,
                hours=near.site.hours,
                phone=near.site.phone,
            )
            for near in answer.sites
        ],
    )


def _evidence(acceptance: Acceptance) -> EvidenceWire:
    evidence = acceptance.evidence
    return EvidenceWire(
        quote=evidence.quote, source=evidence.source, read_on=evidence.read_on
    )
