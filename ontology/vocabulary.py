"""The terms: loading them, finding one by any word for it, and rendering the glossary.

`ontology/terms.toml` is the source; the Terms section of the glossary is
rendered from it, so the two cannot disagree. Standard library only, and it runs
on the host's Python as well as the container's, because the prompt hook runs
wherever Claude Code does.
"""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

ROOT = Path(__file__).resolve().parents[1]
TERMS = ROOT / "ontology" / "terms.toml"
GLOSSARY = ROOT / ".claude" / "docs" / "ubiquitous-language.md"

# Only the owner approves or rejects a term, on the admin page (`terms.py serve`).
# An agent writes "proposed".
STATUSES = ("proposed", "approved", "rejected", "retired")
# Statuses whose words are vocabulary at all: a rejected term is kept only so the
# same proposal does not quietly come back.
IN_USE = ("proposed", "approved", "retired")
BIND_KINDS = ("table", "column", "path", "symbol", "route", "value")
SCOPES = ("identifier", "route", "file", "component")

TERM_KEYS = {
    "name",
    "status",
    "definition",
    "also_called",
    "forbidden",
    "legacy",
    "distinct_from",
    "binds",
    "checked_at",
    "replaced_by",
    "approved",
    "pending",
}

BEGIN = (
    "<!-- Rendered from ontology/terms.toml by `python3 ontology/terms.py render`. "
    "Edit the terms there, not here. -->"
)
END = "<!-- End of rendered terms. -->"

# Plurals the suffix rules below get wrong.
IRREGULAR = {"theses": "thesis", "analyses": "analysis", "crises": "crisis"}


class Malformed(ValueError):
    """terms.toml does not say what this module expects. The message names the term."""


@dataclass(frozen=True)
class Forbidden:
    word: str
    scopes: tuple[str, ...]


@dataclass(frozen=True)
class Binding:
    kind: str
    ref: str


@dataclass(frozen=True)
class Distinction:
    term: str
    note: str


@dataclass(frozen=True)
class Stamp:
    """The owner's approval: the day, and the digest of the meaning approved.
    Written by the admin page when the owner approves, never by hand."""

    at: str
    digest: str


@dataclass(frozen=True)
class Term:
    name: str
    section: str
    status: str
    definition: str
    also_called: tuple[str, ...] = ()
    forbidden: tuple[Forbidden, ...] = ()
    legacy: tuple[str, ...] = ()
    distinct_from: tuple[Distinction, ...] = ()
    binds: tuple[Binding, ...] = ()
    checked_at: str | None = None
    replaced_by: str | None = None
    approved: Stamp | None = None
    pending: str | None = None  # what a term with no code yet waits for; not part of its meaning

    @property
    def settled(self) -> bool:
        """Approved vocabulary, as against a proposal or a rejected one."""
        return self.status in ("approved", "retired")

    def meaning(self) -> dict[str, object]:
        """What the owner approves: the words and what they mean. Not where the
        concept lives in code (binds, checked_at, legacy), which follows the code."""
        return {
            "name": self.name,
            "definition": self.definition,
            "also_called": list(self.also_called),
            "forbidden": [{"word": f.word, "in": list(f.scopes)} for f in self.forbidden],
            "distinct_from": [{"term": d.term, "note": d.note} for d in self.distinct_from],
        }

    @property
    def digest(self) -> str:
        """Twelve hex digits of a hash of the meaning: an edit to it is a new proposal."""
        return meaning_digest(self.meaning())

    def summary(self, limit: int = 180) -> str:
        """The definition's first sentence, plain, for a one-line mention."""
        plain = self.definition.replace("**", "")
        first = re.split(r"(?<=[.;])\s", plain, maxsplit=1)[0]
        return first if len(first) <= limit else first[: limit - 1].rstrip() + "…"


def load(path: Path = TERMS) -> list[Term]:
    return loads(path.read_text())


def loads(text: str) -> list[Term]:
    """The terms in a terms.toml's text: the file as it stands, or as it stood at a commit."""
    sections = cast(list[dict[str, Any]], tomllib.loads(text).get("section", []))
    return [
        _term(str(section["name"]), raw) for section in sections for raw in section.get("term", [])
    ]


def _term(section: str, raw: dict[str, object]) -> Term:
    name = str(raw.get("name", "?"))
    unknown = set(raw) - TERM_KEYS
    if unknown:
        raise Malformed(f"{name}: unknown keys {sorted(unknown)}")
    status = raw.get("status")
    if status not in STATUSES:
        raise Malformed(f"{name}: status is one of {', '.join(STATUSES)}, not {status!r}")
    if not raw.get("definition"):
        raise Malformed(f"{name}: no definition")
    return Term(
        name=name,
        section=section,
        status=str(status),
        definition=str(raw["definition"]).strip(),
        also_called=tuple(_strings(raw, "also_called")),
        forbidden=tuple(_forbidden(name, f) for f in _list(raw, "forbidden")),
        legacy=tuple(_strings(raw, "legacy")),
        distinct_from=tuple(
            Distinction(str(d["term"]), str(d["note"])) for d in _tables(name, raw, "distinct_from")
        ),
        binds=tuple(_binding(name, b) for b in _tables(name, raw, "binds")),
        checked_at=_optional(raw, "checked_at"),
        replaced_by=_optional(raw, "replaced_by"),
        approved=_stamp(name, raw.get("approved")),
        pending=_optional(raw, "pending"),
    )


def meaning_digest(meaning: dict[str, object]) -> str:
    return hashlib.sha256(json.dumps(meaning, sort_keys=True).encode()).hexdigest()[:12]


def _stamp(name: str, raw: object) -> Stamp | None:
    if raw is None:
        return None
    if not isinstance(raw, dict) or set(raw) != {"at", "digest"}:
        raise Malformed(f"{name}: approved is {{ at, digest }}, written by the admin page")
    raw = cast(dict[str, object], raw)
    return Stamp(str(raw["at"]), str(raw["digest"]))


def _list(raw: dict[str, object], key: str) -> list[object]:
    value = raw.get(key, [])
    if not isinstance(value, list):
        raise Malformed(f"{raw.get('name')}: {key} is a list")
    return value


def _strings(raw: dict[str, object], key: str) -> list[str]:
    return [str(v) for v in _list(raw, key)]


def _tables(name: str, raw: dict[str, object], key: str) -> list[dict[str, object]]:
    tables: list[dict[str, object]] = []
    for item in _list(raw, key):
        if not isinstance(item, dict):
            raise Malformed(f"{name}: each of {key} is a table")
        tables.append(cast(dict[str, object], item))
    return tables


def _optional(raw: dict[str, object], key: str) -> str | None:
    value = raw.get(key)
    return None if value is None else str(value)


def _forbidden(name: str, entry: object) -> Forbidden:
    if isinstance(entry, str):
        return Forbidden(entry, SCOPES)
    if isinstance(entry, dict) and "word" in entry:
        entry = cast(dict[str, object], entry)
        scopes = tuple(str(s) for s in cast(list[object], entry.get("in", list(SCOPES))))
        if not set(scopes) <= set(SCOPES):
            raise Malformed(
                f"{name}: forbidden {entry['word']!r} scopes are among {', '.join(SCOPES)}"
            )
        return Forbidden(str(entry["word"]), scopes)
    raise Malformed(f"{name}: a forbidden entry is a word or {{ word, in }}")


def _binding(name: str, entry: dict[str, object]) -> Binding:
    kind = entry.get("kind")
    if kind not in BIND_KINDS:
        raise Malformed(f"{name}: a binding's kind is one of {', '.join(BIND_KINDS)}, not {kind!r}")
    return Binding(str(kind), str(entry["ref"]))


# Words --------------------------------------------------------------------


def words(text: str) -> list[str]:
    """Lowercase words of a name or a sentence. snake_case, kebab-case,
    camelCase, paths and prose all split the same way."""
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    text = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", text)
    return re.findall(r"[a-z0-9]+", text.lower())


def forms(word: str) -> set[str]:
    """What a written word could be the plural of, itself included."""
    found = {word}
    if word in IRREGULAR:
        found.add(IRREGULAR[word])
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        found.add(word[:-1])
    if len(word) > 4 and word.endswith("es"):
        found.add(word[:-2])
    if len(word) > 4 and word.endswith("ies"):
        found.add(word[:-3] + "y")
    return found


def occurs(phrase: list[str], seen: list[str]) -> int | None:
    """Where `phrase` (a term's words, as the glossary writes them) first occurs
    in `seen` (the words someone wrote), allowing plurals. None if it does not."""
    n = len(phrase)
    for i in range(len(seen) - n + 1):
        if all(phrase[j] in forms(seen[i + j]) for j in range(n)):
            return i
    return None


@dataclass(frozen=True)
class Mention:
    term: Term
    via: str  # the word that was written, when it is not the term's own name
    forbidden: bool
    rank: tuple[int, int]
    span: tuple[int, int]  # the words it covers, start and end


def mentioned(terms: list[Term], text: str, limit: int = 8) -> list[Mention]:
    """The terms a piece of prose refers to, most specific first.

    A term's own name or an also_called word matches as words, plurals allowed.
    A forbidden word matches too, because someone who writes "the map" means the
    chart. A forbidden word written with an underscore (`as_of`) matches only
    as written, since its words are ordinary English ("as of today")."""
    seen = words(text)
    lowered = text.lower()
    quoted = {q.lower() for q in re.findall(r"`([^`]+)`", text)}
    best: dict[str, Mention] = {}

    def offer(term: Term, written: str, forbidden: bool, at: int) -> None:
        length = len(words(written))
        specificity = 3 if written.lower() in quoted else 2 if length > 1 else 1
        mention = Mention(
            term,
            "" if written == term.name else written,
            forbidden,
            (-specificity, at),
            (at, at + length),
        )
        if term.name not in best or mention.rank < best[term.name].rank:
            best[term.name] = mention

    for term in terms:
        if term.status not in IN_USE:
            continue
        for written in (term.name, *term.also_called):
            at = occurs(words(written), seen)
            if at is not None:
                offer(term, written, False, at)
        for f in term.forbidden:
            if "_" in f.word:
                m = re.search(rf"(?<![a-z0-9_]){re.escape(f.word)}(?![a-z0-9_])", lowered)
                at = None if m is None else len(words(lowered[: m.start()]))
            else:
                at = occurs(words(f.word), seen)
            if at is not None:
                offer(term, f.word, True, at)
    # "dispute resolution" means the dispute's term, not the wrapper's: a match
    # lying inside a longer one is the longer one's word.
    found = list(best.values())
    kept = [m for m in found if not any(_inside(m.span, o.span) for o in found)]
    return sorted(kept, key=lambda m: m.rank)[:limit]


def _inside(span: tuple[int, int], other: tuple[int, int]) -> bool:
    return other[0] <= span[0] and span[1] <= other[1] and other != span


def find(terms: list[Term], query: str) -> list[Term]:
    """Terms for a lookup: by name or any word for it, else by part of a name."""
    asked = words(query)

    def same(written: str) -> bool:
        phrase = words(written)
        return len(phrase) == len(asked) and occurs(phrase, asked) == 0

    exact = [
        t
        for t in terms
        if any(same(w) for w in (t.name, *t.also_called, *(f.word for f in t.forbidden)))
    ]
    return exact or [t for t in terms if query.lower() in t.name.lower()]


def distinctions(terms: list[Term], term: Term) -> list[Distinction]:
    """What `term` is told apart from, recorded on either side."""
    mine = list(term.distinct_from)
    mine += [
        Distinction(t.name, d.note) for t in terms for d in t.distinct_from if d.term == term.name
    ]
    return mine


# The glossary --------------------------------------------------------------


def rendered_terms(terms: list[Term]) -> str:
    blocks: list[str] = []
    section = None
    for term in terms:
        if term.status in ("retired", "rejected"):
            continue
        if term.section != section:
            section = term.section
            blocks.append(f"### {section}")
        mark = " *(proposed)*" if term.status == "proposed" else ""
        blocks.append(f"**{term.name}**{mark} -- {term.definition}")
    return "\n\n".join(blocks) + "\n\n"


def render_glossary(text: str, terms: list[Term]) -> str:
    """The glossary with its Terms section rendered from `terms`; the rest untouched."""
    if BEGIN not in text or END not in text:
        raise Malformed(f"{GLOSSARY.name} has lost its rendered-terms markers")
    head, rest = text.split(BEGIN, 1)
    _, tail = rest.split(END, 1)
    return f"{head}{BEGIN}\n\n{rendered_terms(terms)}{END}{tail}"


# Writing a decision back ----------------------------------------------------------


def restatus(text: str, name: str, status: str, stamp: Stamp | None) -> str:
    """terms.toml with one term's status and stamp rewritten, and nothing else
    touched: comments, order and layout stay as a person wrote them.

    Used by the admin page to record the owner's decision."""
    if status not in STATUSES:
        raise Malformed(f"{name}: status is one of {', '.join(STATUSES)}, not {status!r}")
    lines = text.splitlines(keepends=True)
    start = next(
        (i for i, line in enumerate(lines) if line.strip() == f"name = {json.dumps(name)}"),
        None,
    )
    if start is None:
        raise Malformed(f"no term named {name!r} in {TERMS.name}")
    end = next(
        (i for i in range(start + 1, len(lines)) if lines[i].startswith("[[")),
        len(lines),
    )
    block = [line for line in lines[start:end] if not line.startswith("approved = ")]
    at = next(
        (i for i, line in enumerate(block) if line.startswith("status = ")),
        None,
    )
    if at is None:
        raise Malformed(f"{name}: no status line to rewrite")
    block[at] = f"status = {json.dumps(status)}\n"
    if stamp is not None:
        block.insert(
            at + 1,
            f"approved = {{ at = {json.dumps(stamp.at)}, digest = {json.dumps(stamp.digest)} }}\n",
        )
    return "".join(lines[:start] + block + lines[end:])


# Writing a whole term ----------------------------------------------------------


def term_toml(term: Term) -> str:
    """One term as a `[[section.term]]` block, in the file's own layout."""
    out = [
        "[[section.term]]",
        f"name = {_s(term.name)}",
        f"status = {_s(term.status)}",
    ]
    if term.approved is not None:
        out.append(
            f"approved = {{ at = {_s(term.approved.at)}, digest = {_s(term.approved.digest)} }}"
        )
    definition = term.definition.strip()
    fence = "'" * 3
    if fence in definition:
        out.append(f"definition = {_s(definition)}")
    else:
        out.append(f"definition = {fence}\n{definition}\n{fence}")
    if term.also_called:
        out.append(f"also_called = [{', '.join(_s(w) for w in term.also_called)}]")
    if term.forbidden:
        entries = [
            _s(f.word)
            if f.scopes == SCOPES
            else f"{{ word = {_s(f.word)}, in = [{', '.join(_s(x) for x in f.scopes)}] }}"
            for f in term.forbidden
        ]
        out.append(f"forbidden = [{', '.join(entries)}]")
    if term.distinct_from:
        out.append("distinct_from = [")
        out += [f"  {{ term = {_s(d.term)}, note = {_s(d.note)} }}," for d in term.distinct_from]
        out.append("]")
    if term.legacy:
        out.append(f"legacy = [{', '.join(_s(w) for w in term.legacy)}]")
    if term.binds:
        out.append("binds = [")
        out += [f"  {{ kind = {_s(b.kind)}, ref = {_s(b.ref)} }}," for b in term.binds]
        out.append("]")
    for key in ("checked_at", "replaced_by", "pending"):
        value = getattr(term, key)
        if value:
            out.append(f"{key} = {_s(value)}")
    return "\n".join(out) + "\n"


def _s(value: str) -> str:
    """A TOML basic string. JSON's escapes are all valid TOML escapes."""
    return json.dumps(value, ensure_ascii=False)


def _block(lines: list[str], name: str) -> tuple[int, int]:
    """The line span of one term: its `[[section.term]]` header through the line
    before the next table header."""
    at = next(
        (i for i, line in enumerate(lines) if line.strip() == f"name = {json.dumps(name)}"),
        None,
    )
    if at is None:
        raise Malformed(f"no term named {name!r} in {TERMS.name}")
    start = next(i for i in range(at, -1, -1) if lines[i].startswith("[[section.term]]"))
    end = next(
        (i for i in range(at + 1, len(lines)) if lines[i].startswith("[[")),
        len(lines),
    )
    return start, end


def replace_term(text: str, name: str, term: Term) -> str:
    """terms.toml with one term rewritten. Comments inside that term's block are
    not kept; the rest of the file is untouched."""
    lines = text.splitlines(keepends=True)
    start, end = _block(lines, name)
    tail = "\n" if end < len(lines) else ""
    return "".join(lines[:start]) + term_toml(term) + tail + "".join(lines[end:])


def add_term(text: str, term: Term) -> str:
    """terms.toml with a term added at the end of its section, or in a new
    section at the end of the file."""
    lines = text.splitlines(keepends=True)
    header = next(
        (
            i
            for i, line in enumerate(lines)
            if line.startswith("[[section]]")
            and i + 1 < len(lines)
            and lines[i + 1].strip() == f"name = {json.dumps(term.section)}"
        ),
        None,
    )
    if header is None:
        body = "".join(lines).rstrip("\n")
        return f"{body}\n\n[[section]]\nname = {_s(term.section)}\n\n{term_toml(term)}"
    end = next(
        (i for i in range(header + 1, len(lines)) if lines[i].startswith("[[section]]")),
        len(lines),
    )
    before = "".join(lines[:end]).rstrip("\n")
    after = "".join(lines[end:])
    return f"{before}\n\n{term_toml(term)}" + (f"\n{after}" if after else "")
