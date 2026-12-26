"""Which US city or state a location names, so demand from outside Colorado
is counted without keeping a street or a person's name (D105, D109)."""

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Final, Self

_STATES: Final = {
    "alabama": "AL",
    "alaska": "AK",
    "arizona": "AZ",
    "arkansas": "AR",
    "california": "CA",
    "colorado": "CO",
    "connecticut": "CT",
    "delaware": "DE",
    "district of columbia": "DC",
    "florida": "FL",
    "georgia": "GA",
    "hawaii": "HI",
    "idaho": "ID",
    "illinois": "IL",
    "indiana": "IN",
    "iowa": "IA",
    "kansas": "KS",
    "kentucky": "KY",
    "louisiana": "LA",
    "maine": "ME",
    "maryland": "MD",
    "massachusetts": "MA",
    "michigan": "MI",
    "minnesota": "MN",
    "mississippi": "MS",
    "missouri": "MO",
    "montana": "MT",
    "nebraska": "NE",
    "nevada": "NV",
    "new hampshire": "NH",
    "new jersey": "NJ",
    "new mexico": "NM",
    "new york": "NY",
    "north carolina": "NC",
    "north dakota": "ND",
    "ohio": "OH",
    "oklahoma": "OK",
    "oregon": "OR",
    "pennsylvania": "PA",
    "puerto rico": "PR",
    "rhode island": "RI",
    "south carolina": "SC",
    "south dakota": "SD",
    "tennessee": "TN",
    "texas": "TX",
    "utah": "UT",
    "vermont": "VT",
    "virginia": "VA",
    "washington": "WA",
    "west virginia": "WV",
    "wisconsin": "WI",
    "wyoming": "WY",
}
_ZIP: Final = re.compile(r"\b\d{5}(-\d{4})?$")
_CODES: Final = frozenset(_STATES.values())
_COUNTRY: Final = frozenset(
    {"america", "united states", "united states of america", "us", "usa"}
)
_SHORT: Final = {"saint": "st", "fort": "ft", "mount": "mt"}


@dataclass(frozen=True, slots=True)
class UsPlaces:
    """Each place's own spelling, by state code and by its plain words."""

    _by_state: Mapping[str, Mapping[str, str]]

    @classmethod
    def of(cls, rows: Iterable[tuple[str, str]]) -> Self:
        by_state: dict[str, dict[str, str]] = defaultdict(dict)
        for state, name in rows:
            by_state[state][_plain(name)] = name
        return cls(dict(by_state))

    def find(self, location: str) -> str | None:
        """ "Austin, TX", "Austin" when no state is given, "TX" when the rest
        names no city there, or None."""
        parts = [part.strip() for part in location.split(",")]
        if len(parts) > 1 and _plain(parts[-1]) in _COUNTRY:
            _ = parts.pop()
        parts[-1] = _ZIP.sub("", parts[-1]).strip()
        if len(parts) > 1 and not parts[-1]:
            _ = parts.pop()
        *before, last = parts
        state = _state(last, alone=not before)
        if state is not None:
            city = self._city(state, before[-1]) if before else None
            return state if city is None else f"{city}, {state}"
        words = last.split()
        for cut in range(1, len(words)):
            state = _state(" ".join(words[cut:]), alone=False)
            city = state and self._city(state, " ".join(words[:cut]))
            if city:
                return f"{city}, {state}"
        return next(
            (
                names[_plain(last)]
                for names in self._by_state.values()
                if _plain(last) in names
            ),
            None,
        )

    def _city(self, state: str, name: str) -> str | None:
        return self._by_state.get(state, {}).get(_plain(name))


def _state(text: str, *, alone: bool) -> str | None:
    """A code by itself counts only in capitals: "me" and "in" are words."""
    text = text.replace(".", "").strip()
    code = text if alone else text.upper()
    return code if code in _CODES else _STATES.get(_plain(text))


def _plain(name: str) -> str:
    words = name.casefold().replace(".", "").split()
    return " ".join(_SHORT.get(word, word) for word in words)
