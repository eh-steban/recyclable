"""The Colorado gold eval set: types, loader, and checks.

The case files' shape is the plan's "Gold case-file shape"
(private/plans/implementation/03-request-response.md, Reference data).
The loader raises GoldSetError on a structural fault it cannot represent
(an unknown source URL, a duplicate id, a wrong field); every other fault
loads as-is so a check can report it by question id.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import cast

import yaml

from src.domain.quote_normalize import normalize
from src.infra.places.private_files import PRIVATE_DIR

CASES_DIR = PRIVATE_DIR / "eval" / "cases"
GOLD_QUESTIONS_FILE = CASES_DIR / "colorado-gold.yaml"
GOLD_SOURCES_FILE = CASES_DIR / "colorado-gold-sources.yaml"

# AC-11: questions, not distinct items.
MIN_QUESTIONS = 50

CASE_TYPES = frozenset(
    {
        "accepted",
        "rejected",
        "conditional",
        "qualifier",
        "state_vs_local",
        "category_to_item",
        "unknown_item",
        "uncovered_qualifier",
        "outside_colorado",
    }
)
# Statuses no layer decides: the layers contradict, or the city is silent (D50).
UNDECIDED_STATUSES = frozenset({"conflicted", "not_confirmed"})
GOLD_STATUSES = UNDECIDED_STATUSES | {"accepted", "rejected", "conditional"}
LAYER_STATUSES = frozenset({"accepted", "rejected", "conditional"})
LAYERS = frozenset({"state", "local", "provider"})
DATE_LABELS = frozenset({"effective", "verified_on"})
POLARITIES = frozenset({"do", "do_not"})

# The gold set's own dispositions (D31), each with the stem the scorer
# looks for in an answer's action text.
DISPOSITION_STEMS: Mapping[str, str] = {
    "recycling": "recycl",
    "compost": "compost",
    "trash": "trash",
    "drop-off": "drop",
    "hazardous waste": "hazard",
    "donation": "donat",
}


class GoldSetError(ValueError):
    """A gold case file the loader cannot represent."""


@dataclass(frozen=True)
class GoldSource:
    url: str
    title: str
    checked_on: date
    locator: str | None
    text: str


@dataclass(frozen=True)
class PreparationStep:
    quote: str
    source: str
    key_terms: tuple[str, ...]
    polarity: str | None


@dataclass(frozen=True)
class GoldAction:
    disposition: str
    preparation: tuple[PreparationStep, ...]


@dataclass(frozen=True)
class GoldLayer:
    layer: str
    quote: str
    source: str
    date_label: str | None
    date: date | None
    status: str | None


@dataclass(frozen=True)
class GoldAnswer:
    accepted_status: str
    deciding_layer: str | None
    layers: tuple[GoldLayer, ...]
    action: GoldAction | None


@dataclass(frozen=True)
class GoldQuestion:
    id: str
    case_type: str
    verified: bool
    query: str
    location: str
    material: str | None
    qualifier: str | None
    provider: str | None
    answer: GoldAnswer | None
    refusal: bool


@dataclass(frozen=True)
class GoldSet:
    questions: tuple[GoldQuestion, ...]
    sources: tuple[GoldSource, ...]

    def source(self, url: str) -> GoldSource | None:
        return next((s for s in self.sources if s.url == url), None)


# -- loader ------------------------------------------------------------------


def _read_list(path: Path, key: str) -> list[object]:
    with path.open(encoding="utf-8") as fh:
        raw = cast(object, yaml.safe_load(fh))
    if not isinstance(raw, dict):
        raise GoldSetError(f"{path.name}: expected a mapping with '{key}'")
    items = cast(dict[str, object], raw).get(key)
    if not isinstance(items, list):
        raise GoldSetError(f"{path.name}: '{key}' must be a list")
    return cast(list[object], items)


def _mapping(value: object, where: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise GoldSetError(f"{where}: expected a mapping")
    return cast(dict[str, object], value)


def _str(raw: dict[str, object], key: str, where: str) -> str | None:
    value = raw.get(key)
    if value is None or isinstance(value, str):
        return value
    raise GoldSetError(f"{where}: '{key}' must be a string")


def _required_str(raw: dict[str, object], key: str, where: str) -> str:
    value = _str(raw, key, where)
    if value is None:
        raise GoldSetError(f"{where}: '{key}' is required")
    return value


def _date(raw: dict[str, object], key: str, where: str) -> date | None:
    value = raw.get(key)
    if value is None or isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError as exc:
            raise GoldSetError(f"{where}: '{key}' is not a date") from exc
    raise GoldSetError(f"{where}: '{key}' is not a date")


def _bool(raw: dict[str, object], key: str, where: str) -> bool:
    value = raw.get(key, False)
    if not isinstance(value, bool):
        raise GoldSetError(f"{where}: '{key}' must be true or false")
    return value


def _source_url(raw: dict[str, object], where: str, urls: set[str]) -> str:
    url = _str(raw, "source", where) or ""
    if url not in urls:
        raise GoldSetError(f"{where}: source {url!r} is not a listed source")
    return url


def _parse_source(value: object) -> GoldSource:
    raw = _mapping(value, "source")
    url = _required_str(raw, "url", "source")
    checked_on = _date(raw, "checked_on", url)
    if checked_on is None:
        raise GoldSetError(f"{url}: 'checked_on' is required")
    return GoldSource(
        url=url,
        title=_str(raw, "title", url) or "",
        checked_on=checked_on,
        locator=_str(raw, "locator", url),
        text=_required_str(raw, "text", url),
    )


def _parse_layer(value: object, where: str, urls: set[str]) -> GoldLayer:
    raw = _mapping(value, where)
    return GoldLayer(
        layer=_str(raw, "layer", where) or "",
        quote=_str(raw, "quote", where) or "",
        source=_source_url(raw, where, urls),
        date_label=_str(raw, "date_label", where),
        date=_date(raw, "date", where),
        status=_str(raw, "status", where),
    )


def _parse_step(value: object, where: str, urls: set[str]) -> PreparationStep:
    raw = _mapping(value, where)
    terms: object = raw.get("key_terms") or []
    if not isinstance(terms, list):
        raise GoldSetError(f"{where}: 'key_terms' must be a list")
    key_terms = cast(list[object], terms)
    if not all(isinstance(t, str) for t in key_terms):
        raise GoldSetError(f"{where}: every key term must be a string")
    return PreparationStep(
        quote=_str(raw, "quote", where) or "",
        source=_source_url(raw, where, urls),
        key_terms=tuple(cast(list[str], key_terms)),
        polarity=_str(raw, "polarity", where),
    )


def _list(raw: dict[str, object], key: str, where: str) -> list[object]:
    value: object = raw.get(key) or []
    if not isinstance(value, list):
        raise GoldSetError(f"{where}: '{key}' must be a list")
    return cast(list[object], value)


def _parse_action(value: object, where: str, urls: set[str]) -> GoldAction:
    raw = _mapping(value, f"{where}: action")
    steps = _list(raw, "preparation", where)
    return GoldAction(
        disposition=_str(raw, "disposition", where) or "",
        preparation=tuple(_parse_step(s, where, urls) for s in steps),
    )


def _parse_answer(value: object, where: str, urls: set[str]) -> GoldAnswer:
    raw = _mapping(value, f"{where}: answer")
    action = raw.get("action")
    return GoldAnswer(
        accepted_status=_str(raw, "accepted_status", where) or "",
        deciding_layer=_str(raw, "deciding_layer", where),
        layers=tuple(
            _parse_layer(layer, where, urls)
            for layer in _list(raw, "layers", where)
        ),
        action=None if action is None else _parse_action(action, where, urls),
    )


def _parse_question(value: object, urls: set[str]) -> GoldQuestion:
    raw = _mapping(value, "question")
    question_id = _required_str(raw, "id", "question")
    where = f"question {question_id}"
    if "item" in raw:
        raise GoldSetError(f"{where}: use 'query', not 'item'")
    case_type = _required_str(raw, "case_type", where)
    if case_type not in CASE_TYPES:
        raise GoldSetError(f"{where}: unknown case_type {case_type!r}")
    answer = raw.get("answer")
    return GoldQuestion(
        id=question_id,
        case_type=case_type,
        verified=_bool(raw, "verified", where),
        query=_required_str(raw, "query", where),
        location=_required_str(raw, "location", where),
        material=_str(raw, "material", where),
        qualifier=_str(raw, "qualifier", where),
        provider=_str(raw, "provider", where),
        answer=None if answer is None else _parse_answer(answer, where, urls),
        refusal=_bool(raw, "refusal", where),
    )


def load_gold_set(
    questions_path: Path = GOLD_QUESTIONS_FILE,
    sources_path: Path = GOLD_SOURCES_FILE,
) -> GoldSet:
    sources = tuple(
        _parse_source(s) for s in _read_list(sources_path, "sources")
    )
    urls = {s.url for s in sources}
    questions: list[GoldQuestion] = []
    seen: set[str] = set()
    for value in _read_list(questions_path, "questions"):
        question = _parse_question(value, urls)
        if question.id in seen:
            raise GoldSetError(f"question id {question.id} appears twice")
        seen.add(question.id)
        questions.append(question)
    return GoldSet(questions=tuple(questions), sources=sources)


# -- checks ------------------------------------------------------------------


def check_question_count(gold_set: GoldSet) -> list[str]:
    count = len(gold_set.questions)
    if count < MIN_QUESTIONS:
        return [f"the set holds {count} questions; needs {MIN_QUESTIONS}"]
    return []


def check_answer_or_refusal(gold_set: GoldSet) -> list[str]:
    return [
        f"{q.id}: needs exactly one of a gold answer or a gold refusal"
        for q in gold_set.questions
        if (q.answer is not None) == q.refusal
    ]


def _layer_violations(
    qid: str, layer: GoldLayer, conflicted: bool
) -> list[str]:
    where = f"{qid}: layer {layer.layer or '?'}"
    violations: list[str] = []
    if layer.layer not in LAYERS:
        violations.append(f"{where}: unknown layer")
    if not layer.quote.strip():
        violations.append(f"{where}: no quote")
    if not layer.source:
        violations.append(f"{where}: no source")
    if layer.date_label not in DATE_LABELS:
        violations.append(f"{where}: no dated label")
    if layer.date is None:
        violations.append(f"{where}: no date")
    if conflicted and layer.status not in LAYER_STATUSES:
        violations.append(f"{where}: conflicted layer states no status")
    return violations


def _action_violations(qid: str, action: GoldAction) -> list[str]:
    violations: list[str] = []
    if action.disposition not in DISPOSITION_STEMS:
        violations.append(f"{qid}: unknown disposition {action.disposition!r}")
    for n, step in enumerate(action.preparation, start=1):
        if not step.quote.strip():
            violations.append(f"{qid}: preparation step {n} has no quote")
        if not step.source:
            violations.append(f"{qid}: preparation step {n} has no source")
        if not any(t.strip() for t in step.key_terms):
            violations.append(f"{qid}: preparation step {n} has no key term")
        if step.polarity not in POLARITIES:
            violations.append(
                f"{qid}: preparation step {n} has no polarity"
                + f" (do or do_not), got {step.polarity!r}"
            )
    return violations


def _answer_violations(qid: str, answer: GoldAnswer) -> list[str]:
    violations: list[str] = []
    status = answer.accepted_status
    undecided = status in UNDECIDED_STATUSES
    if status not in GOLD_STATUSES:
        violations.append(f"{qid}: no valid accepted status")
    if not answer.layers:
        violations.append(f"{qid}: lists no layer")
    if undecided:
        if answer.deciding_layer is not None:
            violations.append(f"{qid}: {status}, yet has a deciding layer")
        if answer.action is not None:
            violations.append(f"{qid}: a {status} answer has an action")
    elif answer.deciding_layer not in {layer.layer for layer in answer.layers}:
        violations.append(
            f"{qid}: deciding layer {answer.deciding_layer!r}"
            + " is not one of its layers"
        )
    for layer in answer.layers:
        violations.extend(_layer_violations(qid, layer, status == "conflicted"))
    if answer.action is not None and not undecided:
        violations.extend(_action_violations(qid, answer.action))
    return violations


def check_gold_answers(gold_set: GoldSet) -> list[str]:
    return [
        violation
        for q in gold_set.questions
        if q.answer is not None
        for violation in _answer_violations(q.id, q.answer)
    ]


def check_verified_on_dates(gold_set: GoldSet) -> list[str]:
    violations: list[str] = []
    for q in gold_set.questions:
        if q.answer is None:
            continue
        for layer in q.answer.layers:
            source = gold_set.source(layer.source)
            if (
                layer.date_label == "verified_on"
                and source is not None
                and layer.date != source.checked_on
            ):
                violations.append(
                    f"{q.id}: verified_on {layer.date} differs from"
                    + f" {layer.source} checked_on {source.checked_on}"
                )
    return violations


def _quoted(q: GoldQuestion) -> list[tuple[str, str]]:
    if q.answer is None:
        return []
    pairs = [(layer.quote, layer.source) for layer in q.answer.layers]
    if q.answer.action is not None:
        pairs.extend((s.quote, s.source) for s in q.answer.action.preparation)
    return pairs


def check_quotes_in_sources(gold_set: GoldSet) -> list[str]:
    violations: list[str] = []
    for q in gold_set.questions:
        for quote, url in _quoted(q):
            source = gold_set.source(url)
            if source is None or normalize(quote) not in normalize(source.text):
                violations.append(
                    f"{q.id}: quote {quote[:60]!r} is not in {url}"
                )
    return violations


def check_case_types_present(gold_set: GoldSet) -> list[str]:
    present = {q.case_type for q in gold_set.questions}
    return [
        f"no question of case type {case_type}"
        for case_type in sorted(CASE_TYPES - present)
    ]


def check_verified(gold_set: GoldSet) -> list[str]:
    return [
        f"{q.id}: not verified by the owner"
        for q in gold_set.questions
        if not q.verified
    ]


def check_query_and_material(gold_set: GoldSet) -> list[str]:
    violations: list[str] = []
    for q in gold_set.questions:
        if not q.query.strip():
            violations.append(f"{q.id}: empty query")
        if q.material is None and not q.refusal:
            violations.append(f"{q.id}: no material on a gold answer")
        if q.material is not None and not q.material.strip():
            violations.append(f"{q.id}: empty material")
        if q.qualifier is not None and not q.qualifier.strip():
            violations.append(f"{q.id}: empty qualifier")
    return violations
