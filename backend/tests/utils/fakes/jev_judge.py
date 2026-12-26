"""A fake JevJudge: scripted answers, scripted outages, every call recorded."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import final

from src.domain.ingestion.jev import JevAnswer, JevQuestion, JevUnavailable

JEV_TEST_MODEL = "jev-1.13.0"

type Decide = Callable[[Mapping[str, str], str], JevAnswer]


def yes(_state: Mapping[str, str], _question: str) -> JevAnswer:
    return JevAnswer("yes", 0.95, {"yes": 0.95, "no": 0.05})


def no(_state: Mapping[str, str], _question: str) -> JevAnswer:
    return JevAnswer("no", 0.9, {"yes": 0.1, "no": 0.9})


@dataclass(frozen=True, slots=True)
class JevCall:
    state: Mapping[str, str]
    questions: tuple[str, ...]


@final
class FakeJevJudge:
    """Answers each question with `decide`, after `outages` failed calls,
    and fails every call made while `down` says so."""

    def __init__(
        self,
        decide: Decide = yes,
        *,
        outages: int = 0,
        down: Callable[[], bool] = lambda: False,
        failure: JevUnavailable | None = None,
    ) -> None:
        self._decide = decide
        self._outages = outages
        self._down = down
        self._failure = failure or JevUnavailable(
            "cannot reach Jev", transient=True
        )
        self.calls: list[JevCall] = []
        self.failed_calls = 0

    @property
    def model(self) -> str:
        return JEV_TEST_MODEL

    def ask(
        self, state: Mapping[str, str], questions: Mapping[str, JevQuestion]
    ) -> Mapping[str, JevAnswer]:
        if self.failed_calls < self._outages or self._down():
            self.failed_calls += 1
            raise self._failure
        self.calls.append(JevCall(dict(state), tuple(questions)))
        return {key: self._decide(state, key) for key in questions}
