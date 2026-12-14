# pyright: reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false, reportUnknownArgumentType=false
# pyright: reportUnknownLambdaType=false, reportMissingParameterType=false
# Justification: MagicMock's interface is untyped by design; the Any/Unknown
# warnings here originate from unittest.mock.MagicMock and the monkeypatched
# anthropic.Anthropic constructor.
"""Response-parsing robustness for AnthropicClient.

Claude wraps JSON in a ```json ... ``` fence and may append prose after
the closing fence. ask() (Sonnet) must extract the JSON payload rather
than degrading to NoEvaluation.
"""

import unittest.mock as mock

import anthropic
import pytest

from src.domain.retrieval.evaluated_answer import (
    EvaluatedAnswer,
    NoEvaluation,
    NoEvaluationReason,
)
from src.domain.retrieval.item_verdict import Accepted
from src.infra.external.anthropic_client import AnthropicClient


def _client_returning(
    text: str, monkeypatch: pytest.MonkeyPatch
) -> AnthropicClient:
    """Build an AnthropicClient whose single SDK response is `text`."""
    messages_spy = mock.MagicMock()
    messages_spy.create.return_value = mock.MagicMock(
        content=[mock.MagicMock(type="text", text=text)]
    )
    fake_sdk = mock.MagicMock()
    fake_sdk.messages = messages_spy
    monkeypatch.setattr(anthropic, "Anthropic", lambda **kwargs: fake_sdk)
    return AnthropicClient(api_key="test")


_FENCED_ASK = (
    "```json\n"
    '{"verdict": "accepted", '
    '"recommended_action": "Place in your purple curbside cart.", '
    '"confidence": "high", '
    '"citations": [{"title": "Denver Recycles", '
    '"url": "https://denvergov.org/recycling", '
    '"quote": "Aluminum cans are accepted."}]}\n'
    "```"
)


def test_ask_parses_fenced_json(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sonnet fences the answer object; ask parses an EvaluatedAnswer."""
    client = _client_returning(_FENCED_ASK, monkeypatch)

    result = client.ask(
        messages=[{"role": "user", "content": "aluminum cans in denver?"}],
        system_prompt="sys",
    )

    assert isinstance(result, EvaluatedAnswer)
    assert isinstance(result.verdict, Accepted)
    assert len(result.verdict.citations) == 1
    assert result.verdict.citations[0].url == "https://denvergov.org/recycling"


def test_ask_degrades_to_no_evaluation_on_prose_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A prose response with no JSON must degrade, not raise."""
    client = _client_returning("I cannot answer that question.", monkeypatch)

    result = client.ask(
        messages=[{"role": "user", "content": "x"}], system_prompt="sys"
    )

    assert isinstance(result, NoEvaluation)


def test_ask_degrades_to_no_evaluation_on_unclosed_fence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unclosed ```json fence has no regex match; ask must degrade."""
    client = _client_returning('```json\n{"verdict": "accepted"}', monkeypatch)

    result = client.ask(
        messages=[{"role": "user", "content": "x"}], system_prompt="sys"
    )

    assert isinstance(result, NoEvaluation)


def _fenced_ask_with_verdict(verdict: str) -> str:
    return (
        "```json\n"
        f'{{"verdict": "{verdict}", '
        '"recommended_action": "x", '
        '"confidence": "low", '
        '"citations": []}\n'
        "```"
    )


@pytest.mark.parametrize("verdict", ["not_covered", "conflicted", "banana"])
def test_ask_off_contract_verdict_degrades_to_no_evaluation(
    verdict: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The model may mint only accepted/refused. not_covered and conflicted
    are produced by retrieval/ingestion, never the model; any other verdict
    string is off-contract and degrades to VALIDATOR_REJECTED rather than
    smuggling an unknown/conflict through as an evaluated answer.
    """
    client = _client_returning(_fenced_ask_with_verdict(verdict), monkeypatch)

    result = client.ask(
        messages=[{"role": "user", "content": "x"}], system_prompt="sys"
    )

    assert isinstance(result, NoEvaluation)
    assert result.reason == NoEvaluationReason.VALIDATOR_REJECTED
