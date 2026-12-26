"""Live rules <-> wire mappers for the admin rule routes.

Shapes per private/specs/contracts/ingestion-report.md.
"""

from src.api.schemas.admin import (
    LiveRulesWire,
    LiveRuleWire,
    RuleCorrectionWire,
)
from src.application.change_rule import LiveRules, RuleCorrection
from src.domain.knowledge_base.rule import AcceptedStatus, Disposition


def live_rules_to_wire(live: LiveRules) -> LiveRulesWire:
    return LiveRulesWire(
        place=live.place.name,
        rules=[
            LiveRuleWire(
                id=str(r.rule.id),
                material=r.material.canonical_name,
                material_slug=r.material.slug,
                qualifier=r.rule.qualifier,
                accepted_status=r.rule.accepted_status.value,
                disposition=r.rule.disposition.value,
                quote=r.rule.source_quote,
                source_url=r.source_url,
                steps=list(r.rule.preparation_steps),
                effective_from=r.rule.effective_from,
                confidence=r.rule.confidence.value,
                extraction_id=(
                    str(r.rule.extraction_id)
                    if r.rule.extraction_id is not None
                    else None
                ),
            )
            for r in live.rules
        ],
    )


def correction_from_wire(wire: RuleCorrectionWire) -> RuleCorrection:
    return RuleCorrection(
        accepted_status=AcceptedStatus(wire.accepted_status),
        disposition=Disposition(wire.disposition),
        qualifier=wire.qualifier,
        effective_from=wire.effective_from,
        steps=tuple(wire.steps),
        stated_support=wire.stated_support,
    )
