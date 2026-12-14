"""In-memory fake for AnthropicClient.

Implements the LLM port the real adapter serves -- ``RetrievalLLM.ask``
(Sonnet user path) -- so the full ``/ask`` pipeline runs offline and
deterministically, with no network and no cost.

A test configures what the model "answers"; the assertions belong on what
the pipeline *does* with that answer (grounding, audit, wire mapping), not
on the canned answer itself. ``ask_result`` accepts either a fixed value
or a callable, so a test can compute the answer from the call arguments
(e.g. cite a URL drawn from the prompt context to be grounded by
construction).
"""

from collections.abc import Callable
from typing import override

from src.domain.retrieval.evaluated_answer import EvaluatedAnswer, NoEvaluation
from src.domain.retrieval.retrieval_llm import LLMMessage, RetrievalLLM

AskResult = EvaluatedAnswer | NoEvaluation
AskHandler = Callable[[list[LLMMessage], str], AskResult]


class FakeAnthropicClient(RetrievalLLM):
    """Configurable stand-in for AnthropicClient.

    Declares the Protocol it stands in for so the type checker flags any
    signature drift between this fake and the real port -- the FastAPI
    dependency override that installs it is not itself type-checked.

    Records every call so a test can assert what the pipeline sent (and,
    for the out-of-jurisdiction path, that the model was never called).
    """

    def __init__(self, ask_result: AskResult | AskHandler) -> None:
        self._ask_result: AskResult | AskHandler = ask_result
        self.ask_calls: list[tuple[list[LLMMessage], str]] = []

    @override
    def ask(self, messages: list[LLMMessage], system_prompt: str) -> AskResult:
        self.ask_calls.append((messages, system_prompt))
        if callable(self._ask_result):
            return self._ask_result(messages, system_prompt)
        return self._ask_result
