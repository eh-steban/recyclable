"""The extraction eval set: types, loader, and checks.

The case files' shape is the plan's "Eval case-file shape"
(private/plans/implementation/03-ingestion.md, Reference data). The
loader raises ExtractionSetError on a structural fault it cannot
represent (an unknown source URL, a duplicate id, an unknown case type,
a wrong field type); every other fault loads as-is so a check can report
it by case id.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import cast

import yaml

from src.domain.quote_normalize import normalize
from src.infra.places.private_files import PRIVATE_DIR

CASES_DIR = PRIVATE_DIR / "eval" / "cases"
EXTRACTION_CASES_FILE = CASES_DIR / "extraction-eval.yaml"
EXTRACTION_SOURCES_FILE = CASES_DIR / "extraction-eval-sources.yaml"

# AC-09: Denver's accepted-items page, Denver's FAQ, and the state list.
REQUIRED_SOURCES = (
    "https://www.denvergov.org/My-Property/Recycle-Compost-Trash/Recycle/"
    + "Accepted-for-Recycling",
    "https://www.denvergov.org/My-Property/Recycle-Compost-Trash/Recycle/"
    + "Recycling-Service",
    "https://circularactionalliance.org/wp-content/uploads/2026/11/"
    + "CAA-Colorado-Amended-Program-Plan-FINAL-SUBMITTAL.pdf",
)

RULE_CASE_TYPES = frozenset({"rule", "state_table"})
ALIAS_CASE_TYPES = frozenset(
    {"alias_state_category", "alias_denver_line", "alias_parent"}
)
CASE_TYPES = RULE_CASE_TYPES | ALIAS_CASE_TYPES
ACCEPTED_STATUSES = frozenset({"accepted", "rejected", "conditional"})
# D5's six words plus D42's `unknown`; the code's `Disposition` names differ.
DISPOSITIONS = frozenset(
    {
        "recycling",
        "compost",
        "trash",
        "drop-off",
        "hazardous waste",
        "donation",
        "unknown",
    }
)


class ExtractionSetError(ValueError):
    """An extraction eval case file the loader cannot represent."""


@dataclass(frozen=True)
class EvalSource:
    url: str
    title: str
    checked_on: date
    layer: str
    pages: str | None
    text: str


@dataclass(frozen=True)
class ExpectedRule:
    id: str
    source: str
    case_types: tuple[str, ...]
    verified: bool
    material: str | None
    quote: str | None
    accepted_status: str | None
    disposition: str | None
    preparation: tuple[str, ...]
    effective_from: date | None
    qualifier: str | None = None


@dataclass(frozen=True)
class ExpectedAlias:
    id: str
    source: str
    case_type: str
    verified: bool
    alias: str | None
    material: str | None
    children: tuple[str, ...]


@dataclass(frozen=True)
class ExpectedCatchAll:
    id: str
    source: str
    quote: str | None
    verified: bool


@dataclass(frozen=True)
class ExtractionSet:
    rules: tuple[ExpectedRule, ...]
    aliases: tuple[ExpectedAlias, ...]
    catch_alls: tuple[ExpectedCatchAll, ...]
    sources: tuple[EvalSource, ...]

    def source(self, url: str) -> EvalSource | None:
        return next((s for s in self.sources if s.url == url), None)


# -- loader ------------------------------------------------------------------


def _read_mapping(path: Path) -> dict[str, object]:
    with path.open(encoding="utf-8") as fh:
        raw = cast(object, yaml.safe_load(fh))
    if not isinstance(raw, dict):
        raise ExtractionSetError(f"{path.name}: expected a mapping")
    return cast(dict[str, object], raw)


def _list(raw: dict[str, object], key: str, where: str) -> list[object]:
    value: object = raw.get(key) or []
    if not isinstance(value, list):
        raise ExtractionSetError(f"{where}: '{key}' must be a list")
    return cast(list[object], value)


def _mapping(value: object, where: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ExtractionSetError(f"{where}: expected a mapping")
    return cast(dict[str, object], value)


def _str(raw: dict[str, object], key: str, where: str) -> str | None:
    value = raw.get(key)
    if value is None or isinstance(value, str):
        return value
    raise ExtractionSetError(f"{where}: '{key}' must be a string")


def _required_str(raw: dict[str, object], key: str, where: str) -> str:
    value = _str(raw, key, where)
    if value is None:
        raise ExtractionSetError(f"{where}: '{key}' is required")
    return value


def _strings(raw: dict[str, object], key: str, where: str) -> tuple[str, ...]:
    items = _list(raw, key, where)
    if not all(isinstance(item, str) for item in items):
        raise ExtractionSetError(f"{where}: every '{key}' entry must be text")
    return tuple(cast(list[str], items))


def _date(raw: dict[str, object], key: str, where: str) -> date | None:
    value = raw.get(key)
    if value is None or isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError as exc:
            raise ExtractionSetError(f"{where}: '{key}' is not a date") from exc
    raise ExtractionSetError(f"{where}: '{key}' is not a date")


def _bool(raw: dict[str, object], key: str, where: str) -> bool:
    value = raw.get(key, False)
    if not isinstance(value, bool):
        raise ExtractionSetError(f"{where}: '{key}' must be true or false")
    return value


def _source_url(raw: dict[str, object], where: str, urls: set[str]) -> str:
    url = _str(raw, "source", where) or ""
    if url not in urls:
        raise ExtractionSetError(
            f"{where}: source {url!r} is not a listed source"
        )
    return url


def _parse_source(value: object) -> EvalSource:
    raw = _mapping(value, "source")
    url = _required_str(raw, "url", "source")
    checked_on = _date(raw, "checked_on", url)
    if checked_on is None:
        raise ExtractionSetError(f"{url}: 'checked_on' is required")
    return EvalSource(
        url=url,
        title=_str(raw, "title", url) or "",
        checked_on=checked_on,
        layer=_str(raw, "layer", url) or "",
        pages=_str(raw, "pages", url),
        text=_required_str(raw, "text", url),
    )


def _parse_step(value: object, where: str) -> str:
    return _str(_mapping(value, where), "quote", where) or ""


def _parse_rule(value: object, urls: set[str]) -> ExpectedRule:
    raw = _mapping(value, "rule")
    rule_id = _required_str(raw, "id", "rule")
    where = f"rule {rule_id}"
    case_types = _strings(raw, "case_types", where)
    if not case_types:
        raise ExtractionSetError(f"{where}: lists no case type")
    unknown = sorted(set(case_types) - RULE_CASE_TYPES)
    if unknown:
        raise ExtractionSetError(f"{where}: unknown case_types {unknown}")
    return ExpectedRule(
        id=rule_id,
        source=_source_url(raw, where, urls),
        case_types=case_types,
        verified=_bool(raw, "verified", where),
        material=_str(raw, "material", where),
        quote=_str(raw, "quote", where),
        accepted_status=_str(raw, "accepted_status", where),
        disposition=_str(raw, "disposition", where),
        preparation=tuple(
            _parse_step(step, where)
            for step in _list(raw, "preparation", where)
        ),
        effective_from=_date(raw, "effective_from", where),
        qualifier=_str(raw, "qualifier", where),
    )


def _parse_alias(value: object, urls: set[str]) -> ExpectedAlias:
    raw = _mapping(value, "alias")
    alias_id = _required_str(raw, "id", "alias")
    where = f"alias {alias_id}"
    case_type = _required_str(raw, "case_type", where)
    if case_type not in ALIAS_CASE_TYPES:
        raise ExtractionSetError(f"{where}: unknown case_type {case_type!r}")
    return ExpectedAlias(
        id=alias_id,
        source=_source_url(raw, where, urls),
        case_type=case_type,
        verified=_bool(raw, "verified", where),
        alias=_str(raw, "alias", where),
        material=_str(raw, "material", where),
        children=_strings(raw, "children", where),
    )


def _parse_catch_all(
    value: object, number: int, urls: set[str]
) -> ExpectedCatchAll:
    raw = _mapping(value, f"catch-all {number}")
    catch_all_id = _str(raw, "id", f"catch-all {number}") or (
        f"catch-all {number}"
    )
    where = f"catch-all {catch_all_id}"
    return ExpectedCatchAll(
        id=catch_all_id,
        source=_source_url(raw, where, urls),
        quote=_str(raw, "quote", where),
        verified=_bool(raw, "verified", where),
    )


def load_extraction_set(
    cases_path: Path = EXTRACTION_CASES_FILE,
    sources_path: Path = EXTRACTION_SOURCES_FILE,
) -> ExtractionSet:
    raw_sources = _read_mapping(sources_path)
    sources = tuple(
        _parse_source(s)
        for s in _list(raw_sources, "sources", sources_path.name)
    )
    urls = {s.url for s in sources}
    raw = _read_mapping(cases_path)
    where = cases_path.name
    rules = tuple(_parse_rule(r, urls) for r in _list(raw, "rules", where))
    aliases = tuple(_parse_alias(a, urls) for a in _list(raw, "aliases", where))
    catch_alls = tuple(
        _parse_catch_all(c, n, urls)
        for n, c in enumerate(_list(raw, "catch_alls", where), start=1)
    )
    seen: set[str] = set()
    for case_id in (
        [r.id for r in rules]
        + [a.id for a in aliases]
        + [c.id for c in catch_alls]
    ):
        if case_id in seen:
            raise ExtractionSetError(f"case id {case_id} appears twice")
        seen.add(case_id)
    return ExtractionSet(
        rules=rules, aliases=aliases, catch_alls=catch_alls, sources=sources
    )


# -- checks ------------------------------------------------------------------


def check_sources_have_rules(extraction_set: ExtractionSet) -> list[str]:
    covered = {rule.source for rule in extraction_set.rules}
    return [
        f"source {url} has no expected rule"
        for url in REQUIRED_SOURCES
        if url not in covered
    ]


def _blank(value: str | None) -> bool:
    return value is None or not value.strip()


def _rule_violations(rule: ExpectedRule) -> list[str]:
    violations: list[str] = []
    if _blank(rule.material):
        violations.append(f"{rule.id}: no material")
    if _blank(rule.quote):
        violations.append(f"{rule.id}: no quote")
    if rule.accepted_status not in ACCEPTED_STATUSES:
        violations.append(
            f"{rule.id}: no valid accepted status, got"
            + f" {rule.accepted_status!r}"
        )
    if rule.disposition not in DISPOSITIONS:
        violations.append(
            f"{rule.id}: unknown disposition {rule.disposition!r}"
        )
    violations.extend(
        f"{rule.id}: preparation step {n} has no quote"
        for n, step in enumerate(rule.preparation, start=1)
        if _blank(step)
    )
    return violations


def check_rule_fields(extraction_set: ExtractionSet) -> list[str]:
    return [
        violation
        for rule in extraction_set.rules
        for violation in _rule_violations(rule)
    ]


def _alias_violations(alias: ExpectedAlias) -> list[str]:
    violations: list[str] = []
    if _blank(alias.alias):
        violations.append(f"{alias.id}: no alias text")
    if _blank(alias.material):
        violations.append(f"{alias.id}: no material")
    is_parent = alias.case_type == "alias_parent"
    if is_parent and not any(child.strip() for child in alias.children):
        violations.append(f"{alias.id}: a parent alias lists no children")
    if not is_parent and alias.children:
        violations.append(f"{alias.id}: only a parent alias lists children")
    return violations


def check_alias_fields(extraction_set: ExtractionSet) -> list[str]:
    return [
        violation
        for alias in extraction_set.aliases
        for violation in _alias_violations(alias)
    ]


def check_catch_all_fields(extraction_set: ExtractionSet) -> list[str]:
    return [
        f"{catch_all.id}: no quote"
        for catch_all in extraction_set.catch_alls
        if _blank(catch_all.quote)
    ]


def _quoted(
    extraction_set: ExtractionSet,
) -> Iterator[tuple[str, str, str]]:
    for rule in extraction_set.rules:
        yield rule.id, rule.quote or "", rule.source
        for step in rule.preparation:
            yield rule.id, step, rule.source
    for catch_all in extraction_set.catch_alls:
        yield catch_all.id, catch_all.quote or "", catch_all.source


def check_quotes_in_sources(extraction_set: ExtractionSet) -> list[str]:
    violations: list[str] = []
    for case_id, quote, url in _quoted(extraction_set):
        source = extraction_set.source(url)
        if _blank(quote):
            continue
        if source is None or normalize(quote) not in normalize(source.text):
            violations.append(
                f"{case_id}: quote {quote[:60]!r} is not in {url}"
            )
    return violations


def check_case_types_present(extraction_set: ExtractionSet) -> list[str]:
    present = {
        case_type
        for rule in extraction_set.rules
        for case_type in rule.case_types
    } | {alias.case_type for alias in extraction_set.aliases}
    return [
        f"no case of case type {case_type}"
        for case_type in sorted(CASE_TYPES - present)
    ]


type RuleKey = tuple[str, str | None, str | None]


def _folded(value: str | None) -> str | None:
    return None if value is None else value.strip().casefold()


def rule_key(
    source: str, material: str | None, qualifier: str | None
) -> RuleKey:
    """D43: a qualifier is part of what makes a rule; blank counts as none."""
    return source, _folded(material), _folded(qualifier) or None


def check_rule_keys_unique(extraction_set: ExtractionSet) -> list[str]:
    groups: dict[RuleKey, list[ExpectedRule]] = {}
    for rule in extraction_set.rules:
        key = rule_key(rule.source, rule.material, rule.qualifier)
        groups.setdefault(key, []).append(rule)
    violations: list[str] = []
    for (source, _, qualifier), rules in groups.items():
        if len(rules) < 2:
            continue
        ids = ", ".join(sorted(rule.id for rule in rules))
        qualified = (
            "no qualifier" if qualifier is None else f"qualifier {qualifier!r}"
        )
        violations.append(
            f"{ids}: share material {rules[0].material!r} with {qualified}"
            + f" in {source}"
        )
    return violations


def check_verified(extraction_set: ExtractionSet) -> list[str]:
    cases = (
        [(r.id, r.verified) for r in extraction_set.rules]
        + [(a.id, a.verified) for a in extraction_set.aliases]
        + [(c.id, c.verified) for c in extraction_set.catch_alls]
    )
    return [
        f"{case_id}: not verified by the owner"
        for case_id, verified in cases
        if not verified
    ]
