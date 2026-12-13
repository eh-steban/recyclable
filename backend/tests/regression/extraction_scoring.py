"""Scores an extraction output against the extraction eval set.

Matching and field rules are the plan's "Rule matching in the scorer"
(private/plans/implementation/03-ingestion.md, Reference data). Alias
results are reported beside the bar and never change it. The calibration
report (Task 3.5) sets Jev's threshold and the anchoring cut-off from an
eval run's Jev reads and anchor similarities.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from src.domain.ingestion.jev import JevRead
from src.domain.quote_normalize import normalize
from tests.regression.extraction_set import (
    EvalSource,
    ExpectedAlias,
    ExpectedRule,
    ExtractionSet,
    RuleKey,
    rule_key,
)

# D6's bar.
MAX_INVENTED_RULES = 0
MIN_ANCHORED_SHARE = 1.0
MIN_FOUND_SHARE = 0.85
MIN_FIELDS_RIGHT_SHARE = 0.9

# Task 3.5: the thresholds tried, 0.50 to 0.99, and the cut-offs tried.
THRESHOLDS = tuple(round(0.5 + n / 100, 2) for n in range(50))
ANCHOR_CUT_OFFS = tuple(round(n / 100, 2) for n in range(101))


@dataclass(frozen=True)
class ExtractedRule:
    """One rule an extraction run produced; dispositions use D5's words."""

    source: str
    material: str
    quote: str | None
    accepted_status: str | None
    disposition: str | None
    preparation: tuple[str, ...]
    effective_from: date | None
    qualifier: str | None = None


@dataclass(frozen=True)
class ExtractedAlias:
    source: str
    alias: str
    material: str
    children: tuple[str, ...] = ()


@dataclass(frozen=True)
class Share:
    count: int
    total: int

    @property
    def value(self) -> float | None:
        return self.count / self.total if self.total else None

    def reaches(self, threshold: float) -> bool:
        value = self.value
        return value is not None and value >= threshold


@dataclass(frozen=True)
class ExtractionReport:
    invented: tuple[ExtractedRule, ...]
    missed_ids: tuple[str, ...]
    unanchored: tuple[ExtractedRule, ...]
    anchored: Share
    found: Share
    fields_right: Share
    wrong_fields: tuple[str, ...]
    aliases_found_ids: tuple[str, ...]
    aliases_missed_ids: tuple[str, ...]
    preparation_scored: bool = True

    @property
    def clears_bar(self) -> bool:
        return (
            len(self.invented) <= MAX_INVENTED_RULES
            and self.anchored.reaches(MIN_ANCHORED_SHARE)
            and self.found.reaches(MIN_FOUND_SHARE)
            and self.fields_right.reaches(MIN_FIELDS_RIGHT_SHARE)
        )


def _folded(value: str | None) -> str | None:
    return None if value is None else value.strip().casefold()


type _Fit = tuple[int, int, int]


type _Text = tuple[bool, str]
type _Canonical = tuple[
    str,
    str,
    _Text,
    _Text,
    _Text,
    _Text,
    tuple[str, ...],
    _Text,
    str,
    _Text,
    _Text,
    tuple[str, ...],
]


def _sortable(value: str | None) -> _Text:
    return value is not None, value or ""


def _canonical(rule: ExtractedRule) -> _Canonical:
    """An order over output rules that ignores their order in the output."""
    return (
        rule.source,
        rule.material.strip().casefold(),
        _sortable(_folded(rule.qualifier)),
        _sortable(None if rule.quote is None else normalize(rule.quote)),
        _sortable(rule.accepted_status),
        _sortable(rule.disposition),
        tuple(normalize(step) for step in rule.preparation),
        _sortable(
            None
            if rule.effective_from is None
            else rule.effective_from.isoformat()
        ),
        rule.material,
        _sortable(rule.qualifier),
        _sortable(rule.quote),
        rule.preparation,
    )


def _quotes_overlap(expected: ExpectedRule, rule: ExtractedRule) -> bool:
    if expected.quote is None or rule.quote is None:
        return False
    ours, theirs = normalize(expected.quote), normalize(rule.quote)
    return bool(ours and theirs) and (ours in theirs or theirs in ours)


def _fit(expected: ExpectedRule, rule: ExtractedRule) -> _Fit:
    """Pairs made, then fields right, then quotes overlapping."""
    fields_right = 3 - len(_wrong_fields(expected, rule))
    return 1, fields_right, int(_quotes_overlap(expected, rule))


def _assign(
    candidates: Sequence[ExpectedRule], rules: Sequence[ExtractedRule]
) -> tuple[int | None, ...]:
    """Each rule's candidate index, or None, maximizing the summed fit.

    Searches every assignment, keyed by the set of candidates used; a
    group shares one source and material, so it holds only a few rules.
    """
    start: tuple[_Fit, tuple[int | None, ...]] = ((0, 0, 0), ())
    best = {0: start}
    for rule in rules:
        step: dict[int, tuple[_Fit, tuple[int | None, ...]]] = {}
        for used, (total, picks) in best.items():
            options: list[tuple[int, _Fit, tuple[int | None, ...]]] = [
                (used, total, (*picks, None))
            ]
            for index, candidate in enumerate(candidates):
                if used & (1 << index):
                    continue
                fit = _fit(candidate, rule)
                score = (
                    total[0] + fit[0],
                    total[1] + fit[1],
                    total[2] + fit[2],
                )
                options.append((used | (1 << index), score, (*picks, index)))
            for key, score, chosen in options:
                if key not in step or score > step[key][0]:
                    step[key] = (score, chosen)
        best = step
    return max(best.values(), key=lambda entry: entry[0])[1]


def _match_rules(
    expected: Sequence[ExpectedRule], output: Sequence[ExtractedRule]
) -> tuple[list[tuple[ExpectedRule, ExtractedRule]], list[ExtractedRule]]:
    """Pair rules per source, material and qualifier, most fields right.

    Pairs come back in the eval set's order and output rules are searched
    in canonical order, so equal-scoring pairings resolve the same way
    whatever the order of the output.
    """
    groups: dict[RuleKey, list[int]] = {}
    for index, rule in enumerate(expected):
        key = rule_key(rule.source, rule.material, rule.qualifier)
        groups.setdefault(key, []).append(index)
    outputs: dict[RuleKey, list[int]] = {}
    ranked = sorted(range(len(output)), key=lambda i: _canonical(output[i]))
    for index in ranked:
        rule = output[index]
        key = rule_key(rule.source, rule.material, rule.qualifier)
        outputs.setdefault(key, []).append(index)

    partner: dict[int, int] = {}
    for key, rule_indices in outputs.items():
        candidates = groups.get(key, [])
        picks = _assign(
            [expected[i] for i in candidates],
            [output[i] for i in rule_indices],
        )
        for rule_index, pick in zip(rule_indices, picks, strict=True):
            if pick is not None:
                partner[candidates[pick]] = rule_index
    pairs = [
        (expected[i], output[partner[i]])
        for i in range(len(expected))
        if i in partner
    ]
    matched = set(partner.values())
    invented = [output[i] for i in ranked if i not in matched]
    return pairs, invented


def is_anchored(rule: ExtractedRule, source: EvalSource | None) -> bool:
    """TR-01: the quote must lie in its own source after `normalize`."""
    if source is None or rule.quote is None:
        return False
    quote = normalize(rule.quote)
    return bool(quote) and quote in normalize(source.text)


def _preparation_right(expected: ExpectedRule, rule: ExtractedRule) -> bool:
    if len(expected.preparation) != len(rule.preparation):
        return False
    steps = [normalize(step) for step in rule.preparation]
    return all(
        any(normalize(quote) in step for step in steps)
        for quote in expected.preparation
    )


def _wrong_fields(
    expected: ExpectedRule,
    rule: ExtractedRule,
    *,
    score_preparation: bool = True,
) -> list[str]:
    checks = [
        ("accepted status", expected.accepted_status == rule.accepted_status),
        ("disposition", expected.disposition == rule.disposition),
    ]
    if score_preparation:
        checks.append(("preparation steps", _preparation_right(expected, rule)))
    return [f"{expected.id}: {name}" for name, right in checks if not right]


def _alias_found(expected: ExpectedAlias, output: ExtractedAlias) -> bool:
    same = (
        expected.source == output.source
        and _folded(expected.alias) == _folded(output.alias)
        and _folded(expected.material) == _folded(output.material)
    )
    if expected.case_type != "alias_parent":
        return same
    children = {_folded(child) for child in expected.children}
    return same and children == {_folded(child) for child in output.children}


def score_extraction(
    extraction_set: ExtractionSet,
    rules: Sequence[ExtractedRule],
    aliases: Sequence[ExtractedAlias] = (),
    *,
    score_preparation: bool = True,
) -> ExtractionReport:
    """Scores an output; `score_preparation=False` leaves steps out of
    fields right, for model output whose steps are reworded until
    anchoring (Story 3) finds their passages.
    """
    pairs, invented = _match_rules(extraction_set.rules, rules)
    matched_ids = {expected.id for expected, _ in pairs}
    unanchored = tuple(
        rule
        for rule in sorted(rules, key=_canonical)
        if not is_anchored(rule, extraction_set.source(rule.source))
    )
    wrong = tuple(
        field
        for expected, rule in pairs
        for field in _wrong_fields(
            expected, rule, score_preparation=score_preparation
        )
    )
    fields_per_pair = 3 if score_preparation else 2
    found_aliases = {
        expected.id
        for expected in extraction_set.aliases
        if any(_alias_found(expected, output) for output in aliases)
    }
    return ExtractionReport(
        invented=tuple(invented),
        missed_ids=tuple(
            e.id for e in extraction_set.rules if e.id not in matched_ids
        ),
        unanchored=unanchored,
        anchored=Share(len(rules) - len(unanchored), len(rules)),
        found=Share(len(pairs), len(extraction_set.rules)),
        fields_right=Share(
            fields_per_pair * len(pairs) - len(wrong),
            fields_per_pair * len(pairs),
        ),
        wrong_fields=wrong,
        aliases_found_ids=tuple(
            a.id for a in extraction_set.aliases if a.id in found_aliases
        ),
        aliases_missed_ids=tuple(
            a.id for a in extraction_set.aliases if a.id not in found_aliases
        ),
        preparation_scored=score_preparation,
    )


# -- report ------------------------------------------------------------------


def _listed(items: Sequence[str]) -> str:
    return ", ".join(items) if items else "none"


def _named(rule: ExtractedRule) -> str:
    if _folded(rule.qualifier):
        return f"{rule.material}, {rule.qualifier} ({rule.source})"
    return f"{rule.material} ({rule.source})"


def _rules(rules: Sequence[ExtractedRule]) -> str:
    return _listed([_named(rule) for rule in rules])


def _share(name: str, share: Share, threshold: float) -> str:
    value = share.value
    shown = "n/a" if value is None else f"{value:.0%}"
    return (
        f"{name}: {shown} ({share.count}/{share.total}),"
        + f" needs {threshold:.0%}"
    )


def format_report(report: ExtractionReport) -> str:
    aliases_found = len(report.aliases_found_ids)
    aliases_missed = len(report.aliases_missed_ids)
    unscored = (
        []
        if report.preparation_scored
        else ["Preparation steps: unscored until anchoring (Story 3)"]
    )
    return "\n".join(
        [
            f"Invented rules: {len(report.invented)}"
            + f" (needs {MAX_INVENTED_RULES}): {_rules(report.invented)}",
            f"Missed rules: {_listed(report.missed_ids)}",
            _share("Found", report.found, MIN_FOUND_SHARE),
            _share("Anchored", report.anchored, MIN_ANCHORED_SHARE),
            f"Unanchored: {_rules(report.unanchored)}",
            _share("Fields right", report.fields_right, MIN_FIELDS_RIGHT_SHARE),
            f"Wrong fields: {_listed(report.wrong_fields)}",
            *unscored,
            f"Aliases (beside the bar): {aliases_found} found,"
            + f" {aliases_missed} missed: {_listed(report.aliases_missed_ids)}",
            f"Bar: {'PASS' if report.clears_bar else 'FAIL'}",
        ]
    )


# -- reference runs ----------------------------------------------------------


def _render_rule(expected: ExpectedRule) -> ExtractedRule:
    if expected.material is None:
        raise ValueError(f"rule {expected.id}: no material to render")
    return ExtractedRule(
        source=expected.source,
        material=expected.material,
        quote=expected.quote,
        accepted_status=expected.accepted_status,
        disposition=expected.disposition,
        preparation=expected.preparation,
        effective_from=expected.effective_from,
        qualifier=expected.qualifier,
    )


def render_expected_output(
    extraction_set: ExtractionSet,
) -> tuple[list[ExtractedRule], list[ExtractedAlias]]:
    """The eval set's own expected rules and aliases, as an output."""
    rules = [_render_rule(rule) for rule in extraction_set.rules]
    aliases = [
        ExtractedAlias(
            source=alias.source,
            alias=alias.alias or "",
            material=alias.material or "",
            children=alias.children,
        )
        for alias in extraction_set.aliases
    ]
    return rules, aliases


# -- calibration -------------------------------------------------------------


@dataclass(frozen=True)
class JudgedRule:
    """An output rule, its best passage's similarity, and Jev's read.

    `read` is None for a rule that did not anchor, which Jev never reads.
    """

    rule: ExtractedRule
    anchor_ratio: float
    read: JevRead | None


@dataclass(frozen=True)
class Calibration:
    threshold: float | None
    agreement: Share
    table_agreement: Share
    anchor_min_ratio: float | None
    lowest_expected_ratio: float | None
    highest_invented_ratio: float | None


def _agreement(
    judged: Sequence[tuple[JevRead, bool]], threshold: float
) -> Share:
    """Rules where Jev rejecting matches the owner's "not right"."""
    agreed = sum(read.rejects(threshold) != right for read, right in judged)
    return Share(agreed, len(judged))


def _cut_off(
    expected: Sequence[float], invented: Sequence[float]
) -> float | None:
    """The lowest cut-off every expected rule meets and no invented one."""
    if not expected:
        return None
    lowest = min(expected)
    highest = max(invented, default=-1.0)
    return next((r for r in ANCHOR_CUT_OFFS if highest < r <= lowest), None)


def calibrate(
    extraction_set: ExtractionSet, judged: Sequence[JudgedRule]
) -> Calibration:
    """AC-46: Jev's threshold and the anchoring cut-off from one run.

    The owner's judgment of a rule is "right" when it matches an expected
    rule with every field right. Ties go to the lowest threshold.
    """
    pairs, _ = _match_rules(extraction_set.rules, [j.rule for j in judged])
    partner = {id(rule): expected for expected, rule in pairs}

    def right(entry: JudgedRule) -> bool:
        expected = partner.get(id(entry.rule))
        return expected is not None and not _wrong_fields(expected, entry.rule)

    def is_table(entry: JudgedRule) -> bool:
        expected = partner.get(id(entry.rule))
        return expected is not None and "state_table" in expected.case_types

    read = [(j, j.read) for j in judged if j.read is not None]
    owner = [(r, right(j)) for j, r in read]
    table = [(r, right(j)) for j, r in read if is_table(j)]
    threshold = (
        max(
            THRESHOLDS,
            key=lambda t: (_agreement(owner, t).count, -t),
        )
        if owner
        else None
    )
    expected = [j.anchor_ratio for j in judged if id(j.rule) in partner]
    invented = [j.anchor_ratio for j in judged if id(j.rule) not in partner]
    at = threshold if threshold is not None else THRESHOLDS[0]
    return Calibration(
        threshold=threshold,
        agreement=_agreement(owner, at),
        table_agreement=_agreement(table, at),
        anchor_min_ratio=_cut_off(expected, invented),
        lowest_expected_ratio=min(expected, default=None),
        highest_invented_ratio=max(invented, default=None),
    )


def _ratio(value: float | None) -> str:
    return "none" if value is None else f"{value:.2f}"


def _agreed(share: Share) -> str:
    value = share.value
    shown = "n/a" if value is None else f"{value:.0%}"
    return f"{shown} ({share.count}/{share.total})"


def format_calibration(calibration: Calibration) -> str:
    agreement = calibration.agreement
    return "\n".join(
        [
            f"Jev threshold: {_ratio(calibration.threshold)}"
            + f" (agrees on {agreement.count}/{agreement.total} rules)",
            f"Jev on table cases: {_agreed(calibration.table_agreement)}",
            f"Anchor cut-off: {_ratio(calibration.anchor_min_ratio)}"
            + f" (lowest expected {_ratio(calibration.lowest_expected_ratio)},"
            + " highest invented"
            + f" {_ratio(calibration.highest_invented_ratio)})",
        ]
    )
