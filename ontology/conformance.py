"""Whether the code agrees with the terms.

Errors fail `check`: terms that contradict each other, a binding that no longer
resolves, a forbidden word naming something in code, a glossary not rendered
from the current terms, a term marked approved without a stamp for its
current meaning. Warnings are for a person to read: a bound file changed since its
term was checked, a class that shares a term's name without being bound to it,
a route segment that no term covers, and anything a proposed term would forbid
or cover, since a proposal is not yet the vocabulary.
"""

from __future__ import annotations

import ast
import bisect
import re
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from vocabulary import (
    GLOSSARY,
    IN_USE,
    ROOT,
    Binding,
    Malformed,
    Term,
    occurs,
    render_glossary,
    words,
)

# Recyclable's layout: SQLAlchemy models (one class per table), FastAPI routers,
# the DDD domain packages, and the Next.js App Router, whose routes are folders.
TABLES = "backend/src/infra/db/models"
API_ROUTES = "backend/src/api/routes"
DOMAIN = "backend/src/domain"
APP = "frontend/app"
CODE = (".py", ".ts", ".tsx")

# Names decided elsewhere: the generated client echoes the backend's, applied
# migrations are history and never edited, and the ontology names the forbidden
# words on purpose.
NOT_SCANNED = ("ontology/", "backend/migrations/", "frontend/lib/api/types.ts")

# Route segments that are plumbing rather than concepts.
PLUMBING = {"api", "health"}

IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
ROUTE = re.compile(r"/[\w{}:/.-]+")
API_ROUTE = re.compile(r'@router\.(get|post|put|patch|delete)\(\s*"([^"]*)"')
ROUTER_PREFIX = re.compile(r'APIRouter\(\s*prefix\s*=\s*"([^"]*)"')
# A component is a PascalCase name a .tsx file declares. A PascalCase name it
# only uses may be the language's own (`Map`, `ReadonlyMap`).
COMPONENT = re.compile(r"\b(?:function|const|class)\s+([A-Z][A-Za-z0-9]*)")

# One TypeScript token at a time: comments are dropped, strings and words kept.
# An apostrophe after a letter is JSX prose ("ship's log"), not a string.
TS_TOKEN = re.compile(
    r"""(?P<comment>//[^\n]*|/\*.*?\*/)
      | (?P<string>"(?:\\.|[^"\\\n])*"|(?<![A-Za-z])'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`)
      | (?P<word>[A-Za-z_$][\w$]*)""",
    re.S | re.X,
)


@dataclass(frozen=True)
class Finding:
    level: str  # "error" | "warning"
    where: str
    message: str

    def __str__(self) -> str:
        return f"{self.level}: {self.where}: {self.message}"


def error(where: str, message: str) -> Finding:
    return Finding("error", where, message)


def warning(where: str, message: str) -> Finding:
    return Finding("warning", where, message)


def check(terms: list[Term], root: Path = ROOT) -> list[Finding]:
    found = [
        *integrity(terms),
        *bindings(terms, root),
        *glossary_current(terms, root),
        *uncovered(terms, root),
    ]
    found += unbound(terms)
    found += approvals(terms)
    return found + tracked(terms, root)


def tracked(terms: list[Term], root: Path) -> list[Finding]:
    """The checks that read the repository through git: forbidden names in the
    tracked files, staleness, homonyms. If git cannot read the repository, that
    is one error saying so, never a pass that checked nothing."""
    try:
        files = scanned_files(root)
    except GitUnreadable as e:
        return [
            error(
                ".",
                "git could not read the repository, so forbidden names, staleness and homonyms "
                f"were not checked: {e}",
            )
        ]
    return [
        *forbidden_names(terms, files, root),
        *stale(terms, root),
        *homonyms(terms, files, root),
    ]


class GitUnreadable(Exception):
    """git could not run here, or could not read the repository; the message is git's own reason."""


def _git(root: Path, *args: str) -> str:
    try:
        return subprocess.run(
            ["git", *args], cwd=root, capture_output=True, text=True, check=True
        ).stdout
    except OSError as e:
        raise GitUnreadable(str(e)) from e
    except subprocess.CalledProcessError as e:
        reason = (e.stderr or "").strip().splitlines()
        raise GitUnreadable(reason[-1] if reason else f"git exited with {e.returncode}") from e


# The terms among themselves ---------------------------------------------------


def integrity(terms: list[Term]) -> list[Finding]:
    """One word per concept: no term defined twice, no word owned by two terms,
    no term forbidding another's name, no reference to a term that is not here."""
    found: list[Finding] = []
    owner: dict[tuple[str, ...], Term] = {}
    terms = [t for t in terms if t.status in IN_USE]
    for term in terms:
        for written in (term.name, *term.also_called):
            key = tuple(words(written))
            if key in owner and owner[key] is not term:
                found.append(
                    error(
                        term.name,
                        f"{written!r} is already a word for {owner[key].name}",
                    )
                )
            owner.setdefault(key, term)
    names = {tuple(words(t.name)) for t in terms}
    for term in terms:
        for d in term.distinct_from:
            if tuple(words(d.term)) not in names:
                found.append(error(term.name, f"distinct_from names no term: {d.term!r}"))
        if term.replaced_by and tuple(words(term.replaced_by)) not in names:
            found.append(
                error(
                    term.name,
                    f"replaced_by names no term: {term.replaced_by!r}",
                )
            )
        for f in term.forbidden:
            other = owner.get(tuple(words(f.word)))
            if other is not None:
                found.append(
                    error(
                        term.name,
                        f"forbids {f.word!r}, which is a word for {other.name}",
                    )
                )
    return found


# Approvals --------------------------------------------------------------------


def approvals(terms: list[Term]) -> list[Finding]:
    """Only the owner approves, on the admin page (`terms.py serve`), which writes
    a stamp for the meaning approved. A term marked approved carries a stamp for
    the meaning it has now. An edit to an approved meaning goes back to proposed
    and keeps its stamp, which marks it a revision of what was approved."""
    found: list[Finding] = []
    for term in terms:
        stamp = term.approved
        if term.status == "approved" and stamp is None:
            found.append(
                error(
                    term.name,
                    "marked approved without a stamp: only the owner approves, on the admin page, "
                    'so write status = "proposed"',
                )
            )
        elif term.status == "approved" and stamp is not None and stamp.digest != term.digest:
            found.append(
                error(
                    term.name,
                    f"its meaning changed since it was approved ({stamp.digest}): write status = "
                    '"proposed" so the owner sees the change',
                )
            )
    return found


# Terms waiting for their code ---------------------------------------------------


def unbound(terms: list[Term]) -> list[Finding]:
    """A term either names code or says what it waits for, so a term agreed before
    its code is built is not forgotten (decision 8: a term is proposed when its
    code is built; one approved earlier carries `pending` until it is)."""
    found: list[Finding] = []
    for term in terms:
        if term.status not in ("approved", "proposed"):
            continue
        if not term.binds and not term.pending:
            found.append(
                warning(
                    term.name,
                    "names nothing in code: bind it, or say in `pending` what it waits for",
                )
            )
        elif term.binds and term.pending:
            found.append(warning(term.name, "is bound now: drop `pending`"))
    return found


def waiting(terms: list[Term]) -> list[Term]:
    """Terms agreed before their code exists, with what each waits for."""
    return [t for t in terms if t.status in ("approved", "proposed") and t.pending and not t.binds]


# Bindings ---------------------------------------------------------------------


def bindings(terms: list[Term], root: Path) -> list[Finding]:
    tables = schema(root)
    routes = {f"{method} {path}".strip() for method, path, _ in route_paths(root)}
    found: list[Finding] = []
    for term in terms:
        for b in term.binds:
            problem = _unresolved(b, root, tables, routes)
            if problem:
                found.append(error(term.name, f"{b.kind} {b.ref!r} {problem}"))
    return found


def _unresolved(
    b: Binding, root: Path, tables: dict[str, set[str]], routes: set[str]
) -> str | None:
    if b.kind == "table":
        return None if b.ref in tables else f"is not a table in the models under {TABLES}"
    if b.kind == "column":
        table, _, column = b.ref.partition(".")
        return (
            None
            if column in tables.get(table, set())
            else f"is not a column in the models under {TABLES}"
        )
    if b.kind == "path":
        return None if (root / b.ref).exists() else "does not exist"
    if b.kind == "symbol":
        path, _, name = b.ref.partition(":")
        if not (root / path).is_file():
            return f"is in {path}, which does not exist"
        return None if defines(root / path, name) else f"is not defined at the top of {path}"
    if b.kind == "value":
        path, _, value = b.ref.partition(":")
        if not (root / path).is_file():
            return f"is in {path}, which does not exist"
        return None if holds(root / path, value) else f"is not a value in {path}"
    return None if b.ref in routes else "is not a route in the API or the app"


def schema(root: Path) -> dict[str, set[str]]:
    """Every table the SQLAlchemy models declare, and its columns: each model's
    `__tablename__`, and its mapped attributes (or the name a mapped_column gives)."""
    tables: dict[str, set[str]] = {}
    for file in sorted((root / TABLES).glob("*.py")):
        for node in ast.walk(ast.parse(file.read_text())):
            if not isinstance(node, ast.ClassDef):
                continue
            table, columns = None, set()
            for item in node.body:
                target = item.target if isinstance(item, ast.AnnAssign) else None
                if not isinstance(target, ast.Name):
                    continue
                if target.id == "__tablename__" and isinstance(item.value, ast.Constant):
                    table = str(item.value.value)
                elif isinstance(item.value, ast.Call) and _called(item.value) in {
                    "mapped_column",
                    "Column",
                }:
                    columns.add(_first_string(item.value) or target.id)
                elif "Mapped" in ast.unparse(item.annotation) and item.value is None:
                    columns.add(target.id)
            if table:
                tables[table] = columns
    return tables


def _called(call: ast.Call) -> str:
    func = call.func
    return (
        func.id
        if isinstance(func, ast.Name)
        else func.attr
        if isinstance(func, ast.Attribute)
        else ""
    )


def _first_string(call: ast.Call) -> str:
    first = call.args[0] if call.args else None
    return first.value if isinstance(first, ast.Constant) and isinstance(first.value, str) else ""


def defines(path: Path, name: str) -> bool:
    """Whether `name` is defined at the top level of a Python or TypeScript file."""
    source = path.read_text()
    if path.suffix != ".py":
        return (
            re.search(
                rf"\b(?:function|class|const|let|type|interface|enum)\s+{re.escape(name)}\b",
                source,
            )
            is not None
        )
    for node in ast.parse(source).body:
        if (
            isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
            and node.name == name
        ):
            return True
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == name for t in node.targets
        ):
            return True
        if (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == name
        ):
            return True
    return False


def holds(path: Path, value: str) -> bool:
    """Whether a Python file holds one value of a fixed list: `Enum.MEMBER`, a
    member of a class defined at the top, or `NAME[literal]`, a string in a set,
    tuple, list or dict's keys assigned at the top."""
    tree = ast.parse(path.read_text())
    if "[" in value and value.endswith("]"):
        name, _, literal = value[:-1].partition("[")
        for node in tree.body:
            target = (
                node.targets[0]
                if isinstance(node, ast.Assign) and len(node.targets) == 1
                else node.target
                if isinstance(node, ast.AnnAssign)
                else None
            )
            if isinstance(target, ast.Name) and target.id == name and node.value is not None:
                return literal in {
                    c.value
                    for c in ast.walk(node.value)
                    if isinstance(c, ast.Constant) and isinstance(c.value, str)
                }
        return False
    owner, _, member = value.partition(".")
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == owner:
            return any(
                isinstance(n, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == member for t in n.targets)
                for n in node.body
            )
    return False


def route_paths(root: Path) -> list[tuple[str, str, str]]:
    """(method, path, where) for each API route, and ("", path, where) for each app route."""
    found: list[tuple[str, str, str]] = []
    for file in sorted((root / API_ROUTES).glob("*.py")):
        source = file.read_text()
        prefix = ROUTER_PREFIX.search(source)
        for m in API_ROUTE.finditer(source):
            path = (prefix.group(1) if prefix else "") + m.group(2)
            found.append(
                (
                    m.group(1).upper(),
                    path,
                    _where(root, file, source, m.start()),
                )
            )
    # The App Router's routes are folders: app/a/[b]/page.tsx serves /a/[b].
    # Route groups, (name), are not part of the path.
    for file in sorted((root / APP).rglob("page.tsx")):
        parts = file.relative_to(root / APP).parts[:-1]
        path = "/" + "/".join(p for p in parts if not p.startswith("("))
        found.append(("", path, f"{file.relative_to(root).as_posix()}:1"))
    return found


def _where(root: Path, file: Path, source: str, offset: int) -> str:
    return f"{file.relative_to(root).as_posix()}:{source.count(chr(10), 0, offset) + 1}"


# Forbidden words ----------------------------------------------------------------


@dataclass(frozen=True)
class Name:
    text: str
    scope: str  # one of vocabulary.SCOPES
    path: str
    line: int


def scanned_files(root: Path) -> list[str]:
    """The tracked code files. Raises GitUnreadable rather than returning none."""
    return [p for p in _git(root, "ls-files", "-z").split("\0") if is_scanned(p)]


def is_scanned(relative: str) -> bool:
    return relative.endswith(CODE) and not relative.startswith(NOT_SCANNED)


def forbidden_names(terms: list[Term], files: Iterable[str], root: Path) -> list[Finding]:
    rules = [
        (t, f, words(f.word))
        for t in terms
        if t.status in ("approved", "proposed")
        for f in t.forbidden
    ]
    found: list[Finding] = []
    for relative in files:
        path = root / relative
        if not path.is_file():
            continue
        for name in names_in(path, relative):
            named = words(name.text)
            for term, f, phrase in rules:
                if (
                    name.scope in f.scopes
                    and occurs(phrase, named) is not None
                    and not _legacy(term, name)
                ):
                    where = f"{name.path}:{name.line}"
                    if term.status == "proposed":
                        found.append(
                            warning(
                                where,
                                f"{name.text!r} uses {f.word!r}, which the proposed term "
                                f"{term.name} would forbid",
                            )
                        )
                    else:
                        found.append(
                            error(
                                where,
                                f"{name.text!r} uses {f.word!r}; the term is {term.name}",
                            )
                        )
    return found


def _legacy(term: Term, name: Name) -> bool:
    """A legacy entry is a name anywhere, a whole file, or one name in one file (path:name)."""
    return bool({name.text, name.path, f"{name.path}:{name.text}"} & set(term.legacy))


def names_in(path: Path, relative: str) -> list[Name]:
    """What a file names: itself, and the identifiers and routes in its code. One
    Name per distinct text and scope, at its first line."""
    stem = path.name.split(".")[0]
    names = [Name(stem, "file", relative, 1)]
    if path.suffix == ".tsx" and stem[:1].isupper():
        names.append(Name(stem, "component", relative, 1))
    source = path.read_text()
    names += (
        _python_names(source, relative)
        if path.suffix == ".py"
        else _typescript_names(source, relative)
    )
    seen: set[tuple[str, str]] = set()
    unique: list[Name] = []
    for n in names:
        if (n.text, n.scope) not in seen:
            seen.add((n.text, n.scope))
            unique.append(n)
    return unique


def _string_name(value: str, relative: str, line: int) -> Name | None:
    if IDENTIFIER.fullmatch(value):
        return Name(value, "identifier", relative, line)
    if ROUTE.fullmatch(value):
        return Name(value, "route", relative, line)
    return None


def _python_names(source: str, relative: str) -> list[Name]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    found: list[Name] = []
    for node in ast.walk(tree):
        line = getattr(node, "lineno", 0)
        text: str | None = None
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            text = node.name
        elif isinstance(node, ast.arg):
            text = node.arg
        elif isinstance(node, ast.Name):
            text = node.id
        elif isinstance(node, ast.Attribute):
            text = node.attr
        elif isinstance(node, ast.keyword):
            text = node.arg
        elif isinstance(node, ast.alias):
            text = node.asname or node.name
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            name = _string_name(node.value, relative, line)
            if name:
                found.append(name)
        if text:
            found.append(Name(text, "identifier", relative, line))
    return found


def _typescript_names(source: str, relative: str) -> list[Name]:
    starts = [0] + [i + 1 for i, c in enumerate(source) if c == "\n"]
    found: list[Name] = []
    for m in TS_TOKEN.finditer(source):
        line = bisect.bisect_right(starts, m.start())
        if m.group("string"):
            name = _string_name(m.group("string")[1:-1], relative, line)
            if name:
                found.append(name)
        elif m.group("word"):
            found.append(Name(m.group("word"), "identifier", relative, line))
    if relative.endswith(".tsx"):
        for m in COMPONENT.finditer(source):
            found.append(
                Name(
                    m.group(1),
                    "component",
                    relative,
                    bisect.bisect_right(starts, m.start()),
                )
            )
    return found


# The glossary -------------------------------------------------------------------


def glossary_current(terms: list[Term], root: Path) -> list[Finding]:
    relative = GLOSSARY.relative_to(ROOT).as_posix()
    text = (root / relative).read_text()
    try:
        expected = render_glossary(text, terms)
    except Malformed as e:
        return [error(relative, str(e))]
    if expected == text:
        return []
    return [
        error(
            relative,
            "its Terms section is not rendered from the current terms: run `python3 "
            "ontology/terms.py render`",
        )
    ]


# Warnings -----------------------------------------------------------------------


def stale(terms: list[Term], root: Path) -> list[Finding]:
    """Bound files that changed after their term was last checked against them.

    Schema and route bindings are left out: tables.py and the route files change
    with every table and route, so every term bound to them would always be stale."""
    found: list[Finding] = []
    for term in terms:
        paths = sorted({p for b in term.binds if (p := _file_of(b))})
        if not term.checked_at or not paths:
            continue
        try:
            _git(root, "cat-file", "-e", f"{term.checked_at}^{{commit}}")
        except GitUnreadable:
            # git can read the repository (tracked() asked first), so the commit
            # is not in it: squashed or rebased away, or never pushed.
            found.append(
                error(
                    term.name,
                    f"checked_at {term.checked_at[:12]} is not a commit in this repository",
                )
            )
            continue
        changed = _git(
            root,
            "diff",
            "--name-only",
            f"{term.checked_at}..HEAD",
            "--",
            *paths,
        ).split()
        for path in changed:
            found.append(
                warning(
                    path,
                    f"changed since {term.name} was checked at {term.checked_at[:7]}: read the "
                    "definition against it, then move checked_at",
                )
            )
    return found


def _file_of(b: Binding) -> str | None:
    if b.kind == "path":
        return b.ref
    if b.kind in ("symbol", "value"):
        return b.ref.partition(":")[0]
    return None


def homonyms(terms: list[Term], files: Iterable[str], root: Path) -> list[Finding]:
    """Classes named like a term but not bound to it. Either it is the same
    concept and should be bound, or it is a second meaning for the word."""
    by_class = {
        "".join(w.capitalize() for w in words(t.name)): t
        for t in terms
        if t.status in ("approved", "proposed")
    }
    bound = {b.ref for t in terms for b in t.binds if b.kind == "symbol"}
    found: list[Finding] = []
    for relative in files:
        if not relative.endswith(".py") or "/tests/" in f"/{relative}":
            continue
        try:
            tree = ast.parse((root / relative).read_text())
        except (OSError, SyntaxError):
            continue
        for node in tree.body:
            term = by_class.get(node.name) if isinstance(node, ast.ClassDef) else None
            if term and isinstance(node, ast.ClassDef) and f"{relative}:{node.name}" not in bound:
                found.append(
                    warning(
                        f"{relative}:{node.lineno}",
                        f"class {node.name} shares its name with the term {term.name} but is not "
                        "bound to it: bind it, or rename it if it means something else",
                    )
                )
    return found


def uncovered(terms: list[Term], root: Path) -> list[Finding]:
    """Domain modules and route segments that are not a term. A new module is a
    new term first, and a path segment is a term, except a POST's last one, which
    is the act it is named for (approve, rule). One covered only by a proposed
    term is named too: the proposal may yet be rejected."""
    known = [
        (t, words(w))
        for t in terms
        if t.status in ("approved", "proposed")
        for w in (t.name, *t.also_called)
    ]

    def covering(name: str) -> Term | None:
        """The term the name is, an approved one before a proposed one; None if none."""
        seen = words(name)
        matches = [t for t, k in known if len(k) == len(seen) and occurs(k, seen) == 0]
        return next(
            (t for t in matches if t.status == "approved"),
            matches[0] if matches else None,
        )

    def is_term(name: str) -> bool:
        term = covering(name)
        return term is not None and term.status == "approved"

    def not_term(name: str, what: str) -> str:
        term = covering(name)
        return (
            f"{what} is covered only by the proposed term {term.name}"
            if term
            else f"{what} is not a term"
        )

    found = [
        warning(
            module.relative_to(root).as_posix(),
            not_term(module.name, f"domain module {module.name!r}"),
        )
        for module in sorted((root / DOMAIN).iterdir())
        if module.is_dir()
        and module.name not in {"shared", "__pycache__"}
        and not is_term(module.name)
    ]
    first_seen: dict[str, str] = {}
    for method, path, where in route_paths(root):
        parts = [p for p in path.split("/") if p]
        if method == "POST" and len(parts) > 1:
            parts = parts[:-1]
        for segment in parts:
            if segment.startswith(("{", ":", "[")) or segment in PLUMBING or segment in first_seen:
                continue
            if not is_term(segment):
                first_seen[segment] = where
    return found + [
        warning(where, not_term(segment, f"route segment {segment!r}"))
        for segment, where in first_seen.items()
    ]
