"""Report: the share of gold answers an approved rule matches (AC-04).

Run once the owner has approved the batches and exported them
(collected only when named, see conftest.py; makes no model call):

    docker compose exec app-backend python -m src.cli export-approved \\
        --out ../private/approved/knowledge-base.json
    docker compose exec app-backend pytest -s \\
        tests/regression/test_live_gold_match.py

It reads the approved rules from the approved-data file and the
`03-request-response` gold answers, and prints the share whose deciding
quote and accepted status match an approved rule. A low share is the
measurement, not a test failure.
"""

from src.application.approved_data import parse_approved_data
from src.infra.places.private_files import PRIVATE_DIR
from tests.regression.gold_match import (
    ApprovedRule,
    format_gold_match,
    match_gold,
)
from tests.regression.gold_set import load_gold_set

_APPROVED = PRIVATE_DIR / "approved" / "knowledge-base.json"


def test_the_gold_comparison_is_reported() -> None:
    if not _APPROVED.exists():
        raise RuntimeError(
            f"no approved data at {_APPROVED}: approve the batches, then"
            + " run export-approved"
        )
    data = parse_approved_data(_APPROVED.read_text(encoding="utf-8"))
    urls = {source.id: source.url for source in data.sources}
    rules = [
        ApprovedRule(
            source=urls[rule.source_document_id],
            quote=rule.source_quote,
            accepted_status=rule.accepted_status.value,
        )
        for rule in data.rules
    ]

    result = match_gold(load_gold_set(), rules)

    print(f"== gold comparison over {len(rules)} approved rules")
    print(format_gold_match(result))
    assert result.total > 0
