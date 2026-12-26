"""Disagreeing rules on one layer (D43, D58, D68).

Rules disagree when their accepted status or disposition differ; a
difference in preparation steps alone is not detected (D58).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from src.domain.knowledge_base.rule import AcceptedStatus, Rule
from src.domain.knowledge_base.source import SourceDocument, SourceId
from src.domain.retrieval.layered_answer import Action, action_of

# The safer step comes first: it decides a layer whose rules differ in
# status (D58).
SAFER_STEP_ORDER: tuple[AcceptedStatus, ...] = (
    AcceptedStatus.REJECTED,
    AcceptedStatus.CONDITIONAL,
    AcceptedStatus.ACCEPTED,
)


@dataclass(frozen=True, slots=True)
class LayerResolution:
    """`action` is None when the rules left at the deciding status are
    options (D68), or when the deciding rule's disposition is unknown."""

    status: AcceptedStatus
    action: Action | None
    tiebreak_followed: bool
    options: bool


def resolve_layer(
    rules: Sequence[Rule], sources: Mapping[SourceId, SourceDocument]
) -> LayerResolution:
    """Resolve one layer's stated rules (none of status `unknown`).

    Raises ValueError on no rules, or on a rule of status `unknown`.
    """
    if not rules:
        raise ValueError("a layer is resolved from at least one rule")
    if any(r.accepted_status not in SAFER_STEP_ORDER for r in rules):
        raise ValueError("a rule of unknown status states no status")
    status = min((r.accepted_status for r in rules), key=SAFER_STEP_ORDER.index)
    # Newest effective_from first, an undated rule last, as find_for picks.
    newest_first = sorted(
        (r for r in rules if r.accepted_status is status),
        key=lambda r: r.effective_from.toordinal() if r.effective_from else 0,
        reverse=True,
    )
    options = len({r.disposition for r in newest_first}) > 1
    return LayerResolution(
        status=status,
        action=None if options else action_of(newest_first[0], sources),
        tiebreak_followed=len({r.accepted_status for r in rules}) > 1,
        options=options,
    )
