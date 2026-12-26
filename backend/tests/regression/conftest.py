"""Regression-suite collection: the live evals run only when named."""

from pathlib import Path

_LIVE_EVALS = frozenset(
    {
        "test_live_extraction_eval.py",
        "test_live_gold_match.py",
        "test_lookup_gold_eval.py",
    }
)


def pytest_ignore_collect(collection_path: Path) -> bool | None:
    """Skip the live evals and reports unless a file is named explicitly.

    pytest does not consult this hook for paths given on the command line.
    """
    if collection_path.name in _LIVE_EVALS:
        return True
    return None
