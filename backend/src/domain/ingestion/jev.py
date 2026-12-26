"""JevJudge port: a state and multiple-choice questions in, typed answers out.

Jev (TypeSafe's System One model) cannot write a string, so the worst a
hostile passage can do is skew a probability (D2).
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Final, Protocol

from src.domain.exceptions import DomainError

# D10: Jev counts as unsure below this until the eval calibrates it.
JEV_THRESHOLD: Final = 0.8
YES: Final = "yes"
NO: Final = "no"


class JevUnavailable(DomainError):
    """Jev could not answer: no key, no network, or a refused request.

    `transient` marks a failure worth waiting out (the network or the
    service), not one that will recur (a revoked key, a malformed reply).
    """

    transient: bool

    def __init__(self, message: str, *, transient: bool = False) -> None:
        super().__init__(message)
        self.transient = transient


@dataclass(frozen=True, slots=True)
class JevQuestion:
    task: str
    # option -> what it means, in words Jev reads
    options: Mapping[str, str]
    guidance: str | None = None

    def __post_init__(self) -> None:
        if len(self.options) < 2:
            raise ValueError("a choice offers at least two options")


@dataclass(frozen=True, slots=True)
class JevAnswer:
    """The option Jev chose, its probability, and how it rated the rest."""

    choice: str
    probability: float
    distribution: Mapping[str, float] = field(default_factory=dict[str, float])

    def __post_init__(self) -> None:
        if not 0.0 <= self.probability <= 1.0:
            raise ValueError(
                f"a probability runs 0 to 1, not {self.probability}"
            )

    def rejects(self, threshold: float) -> bool:
        """Only a sure yes passes; a choice outside the options does not."""
        return self.choice != YES or self.probability < threshold


@dataclass(frozen=True, slots=True)
class JevRead:
    """Jev's answer to each question asked about one proposal."""

    model: str
    answers: Mapping[str, JevAnswer]

    def rejects(self, threshold: float) -> bool:
        return any(a.rejects(threshold) for a in self.answers.values())


class JevJudge(Protocol):
    @property
    def model(self) -> str:
        """The pinned model id every read carries."""
        ...

    def ask(
        self, state: Mapping[str, str], questions: Mapping[str, JevQuestion]
    ) -> Mapping[str, JevAnswer]:
        """Answer every question about one state, in one call.

        Raises JevUnavailable; its `transient` flag says whether to wait.
        """
        ...
