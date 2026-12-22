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
)

# D6's bar.
MAX_INVENTED_RULES = 0
MIN_ANCHORED_SHARE = 1.0
MIN_FOUND_SHARE = 0.85
MIN_FIELDS_RIGHT_SHARE = 0.9

# The thresholds tried, 0.75 to 1.00 (owner, 2026-12-21: lower is too
# unsure to count as a check), and the anchoring cut-offs tried.
THRESHOLDS = tuple(round(0.75 + n / 100, 2) for n in range(26))
ANCHOR_CUT_OFFS = tuple(round(n / 100, 2) for n in range(101))

# Material, qualifier, accepted status, disposition, preparation steps.
_FIELDS_SCORED = 5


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
    # Matched rules expected to have steps whose steps are right (D57).
    steps_right: Share = Share(0, 0)

    @property
    def clears_bar(self) -> bool:
        return (
            len(self.invented) <= MAX_INVENTED_RULES
            and self.anchored.reaches(MIN_ANCHORED_SHARE)
            and self.found.reaches(MIN_FOUND_SHARE)
            and self.fields_right.reaches(MIN_FIELDS_RIGHT_SHARE)
            and (
                not self.steps_right.total
                or self.steps_right.reaches(MIN_FIELDS_RIGHT_SHARE)
            )
        )


def _folded(value: str | None) -> str | None:
    return None if value is None else value.strip().casefold()


def _field_text(value: str | None) -> str | None:
    """A material or qualifier as scored: normalized, case-folded, blank
    counted as none."""
    return (normalize(value).casefold() or None) if value is not None else None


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


def _normalized_quote(quote: str | None) -> str:
    return "" if quote is None else normalize(quote)


def _overlap(
    expected: ExpectedRule, ours: str, rule: ExtractedRule, theirs: str
) -> int:
    """D47: the shorter quote's length when one quote contains the other."""
    if expected.source != rule.source or not ours or not theirs:
        return 0
    return (
        min(len(ours), len(theirs)) if ours in theirs or theirs in ours else 0
    )


def _max_weight_assignment(weights: Sequence[Sequence[int]]) -> list[int]:
    """Each row's column in a square matrix, maximizing the summed weight.

    The Hungarian method on the negated weights, with integer potentials.
    """
    size = len(weights)
    row_potential = [0] * (size + 1)
    column_potential = [0] * (size + 1)
    row_of = [0] * (size + 1)
    previous = [0] * (size + 1)
    for row in range(1, size + 1):
        row_of[0] = row
        column = 0
        slack: list[int | None] = [None] * (size + 1)
        visited = [False] * (size + 1)
        while row_of[column]:
            visited[column] = True
            current_row = row_of[column]
            delta: int | None = None
            next_column = 0
            for other in range(1, size + 1):
                if visited[other]:
                    continue
                reduced = (
                    -weights[current_row - 1][other - 1]
                    - row_potential[current_row]
                    - column_potential[other]
                )
                held = slack[other]
                if held is None or reduced < held:
                    slack[other] = held = reduced
                    previous[other] = column
                if delta is None or held < delta:
                    delta, next_column = held, other
            step = 0 if delta is None else delta
            for other in range(size + 1):
                held = slack[other]
                if visited[other]:
                    row_potential[row_of[other]] += step
                    column_potential[other] -= step
                elif held is not None:
                    slack[other] = held - step
            column = next_column
        while column:
            prior = previous[column]
            row_of[column] = row_of[prior]
            column = prior
    assignment = [0] * size
    for column in range(1, size + 1):
        assignment[row_of[column] - 1] = column - 1
    return assignment


def _components(
    edges: dict[tuple[int, int], int], expected_count: int
) -> list[tuple[list[int], list[int]]]:
    """Groups of expected and output rules that some overlap links."""
    links: dict[int, set[int]] = {}
    for e, o in edges:
        links.setdefault(e, set()).add(expected_count + o)
        links.setdefault(expected_count + o, set()).add(e)
    seen: set[int] = set()
    groups: list[tuple[list[int], list[int]]] = []
    for start in sorted(links):
        if start in seen:
            continue
        found: set[int] = set()
        frontier = [start]
        while frontier:
            node = frontier.pop()
            if node in found:
                continue
            found.add(node)
            frontier.extend(links[node] - found)
        seen |= found
        groups.append(
            (
                sorted(n for n in found if n < expected_count),
                sorted(
                    n - expected_count for n in found if n >= expected_count
                ),
            )
        )
    return groups


def _pair_group(
    expected_ids: list[int],
    output_ids: list[int],
    edges: dict[tuple[int, int], int],
    fields: dict[tuple[int, int], int],
) -> list[tuple[int, int]]:
    """The most pairs, then the most fields right, then the longest overlap.

    The three are packed into one integer weight per pair, each scale
    larger than the most the lower measures can sum to in the group.
    """
    most_pairs = min(len(expected_ids), len(output_ids))
    longest = max(
        edges.get((e, o), 0) for e in expected_ids for o in output_ids
    )
    field_scale = most_pairs * longest + 1
    pair_scale = most_pairs * (_FIELDS_SCORED * field_scale + longest) + 1
    size = max(len(expected_ids), len(output_ids))
    weights = [[0] * size for _ in range(size)]
    for row, e in enumerate(expected_ids):
        for column, o in enumerate(output_ids):
            overlap = edges.get((e, o), 0)
            if overlap:
                weights[row][column] = (
                    pair_scale + fields[e, o] * field_scale + overlap
                )
    assignment = _max_weight_assignment(weights)
    return [
        (expected_ids[row], output_ids[column])
        for row, column in enumerate(assignment)
        if row < len(expected_ids)
        and column < len(output_ids)
        and weights[row][column]
    ]


def _match_rules(
    expected: Sequence[ExpectedRule], output: Sequence[ExtractedRule]
) -> tuple[list[tuple[ExpectedRule, ExtractedRule]], list[ExtractedRule]]:
    """D47: pair rules whose quotes overlap within one source.

    Pairs come back in the eval set's order and output rules are searched
    in canonical order, so equal-scoring pairings resolve the same way
    whatever the order of the output.
    """
    ranked = sorted(output, key=_canonical)
    ours = [_normalized_quote(rule.quote) for rule in expected]
    theirs = [_normalized_quote(rule.quote) for rule in ranked]
    edges: dict[tuple[int, int], int] = {}
    fields: dict[tuple[int, int], int] = {}
    for e, expected_rule in enumerate(expected):
        for o, rule in enumerate(ranked):
            overlap = _overlap(expected_rule, ours[e], rule, theirs[o])
            if overlap:
                edges[e, o] = overlap
                fields[e, o] = _FIELDS_SCORED - len(
                    _wrong_fields(expected_rule, rule)
                )
    partner: dict[int, int] = {}
    for expected_ids, output_ids in _components(edges, len(expected)):
        for e, o in _pair_group(expected_ids, output_ids, edges, fields):
            partner[e] = o
    pairs = [
        (expected[e], ranked[partner[e]])
        for e in range(len(expected))
        if e in partner
    ]
    matched = set(partner.values())
    invented = [rule for o, rule in enumerate(ranked) if o not in matched]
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
    steps = [normalize(step).casefold() for step in rule.preparation]
    return all(
        any(normalize(quote).casefold().rstrip(".") in step for step in steps)
        for quote in expected.preparation
    )


def _wrong_fields(
    expected: ExpectedRule,
    rule: ExtractedRule,
    *,
    score_preparation: bool = True,
) -> list[str]:
    checks = [
        (
            "material",
            _field_text(expected.material) == _field_text(rule.material),
        ),
        (
            "qualifier",
            _field_text(expected.qualifier) == _field_text(rule.qualifier),
        ),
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
    with_steps = [
        (expected, rule)
        for expected, rule in pairs
        if score_preparation and expected.preparation
    ]
    fields_per_pair = (
        _FIELDS_SCORED if score_preparation else _FIELDS_SCORED - 1
    )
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
        steps_right=Share(
            sum(_preparation_right(e, r) for e, r in with_steps),
            len(with_steps),
        ),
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
            *(
                [
                    _share(
                        "Steps right",
                        report.steps_right,
                        MIN_FIELDS_RIGHT_SHARE,
                    )
                ]
                if report.steps_right.total
                else unscored
            ),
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
