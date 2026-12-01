#!/usr/bin/env python3
"""The ontology's command line, and the hooks Claude Code runs.

    python3 ontology/terms.py lookup <word>...  the full entry for each term
    python3 ontology/terms.py check [--quiet]   does the code agree with the terms?
    python3 ontology/terms.py render            rewrite the glossary's Terms section
    python3 ontology/terms.py serve [--port N]  the owner's admin page, on 127.0.0.1
    python3 ontology/terms.py hook prompt       UserPromptSubmit: the terms a prompt mentions
    python3 ontology/terms.py hook edit         PostToolUse: forbidden words in the written file

Standard library only (Python 3.11 or later, for tomllib), so it runs on the host
as well as in the container.

Only the owner approves or rejects a term, on the admin page (`serve`), which
writes the stamp. An agent proposes terms by editing terms.toml.
"""

from __future__ import annotations

import argparse
import json
import sys
import tomllib
from pathlib import Path

from conformance import approvals, check, forbidden_names, glossary_current, is_scanned, waiting
from vocabulary import (
    GLOSSARY,
    ROOT,
    SCOPES,
    TERMS,
    Malformed,
    Mention,
    Term,
    distinctions,
    find,
    load,
    mentioned,
    render_glossary,
)

# The prompt hook's whole output is added to the model's context on every
# prompt, so a mention is one line and there are few of them.
MENTIONS = 8


def lookup(queries: list[str]) -> int:
    terms = load()
    status = 0
    for query in queries:
        matched = find(terms, query)
        if not matched:
            print(f"No term for {query!r}. `check` lists route segments that have none.\n")
            status = 1
        for term in matched:
            print(describe(terms, term), end="\n\n")
    return status


def describe(terms: list[Term], term: Term) -> str:
    lines = [
        f"{term.name} -- {term.status}, under {term.section}",
        "",
        term.definition,
    ]
    if term.replaced_by:
        lines.append(f"\nRetired: use {term.replaced_by}.")
    if term.also_called:
        lines.append(f"\nAlso called: {', '.join(term.also_called)}")
    if term.forbidden:
        lines.append(
            "Never in code: " + ", ".join(_forbidden(f.word, f.scopes) for f in term.forbidden)
        )
    if term.legacy:
        lines.append(f"Legacy names, until renamed: {', '.join(term.legacy)}")
    if term.pending:
        lines.append(f"Waits for its code: {term.pending}")
    for d in distinctions(terms, term):
        lines.append(f"Not {d.term}: {d.note}")
    if term.binds:
        lines.append("\nIn code:")
        lines += [f"  {b.kind:<7} {b.ref}" for b in term.binds]
        if term.checked_at:
            lines.append(f"  checked at {term.checked_at[:7]}")
    return "\n".join(lines)


def _forbidden(word: str, scopes: tuple[str, ...]) -> str:
    return f'"{word}"' if scopes == SCOPES else f'"{word}" (as a {" or ".join(scopes)})'


def run_check(quiet: bool) -> int:
    terms = load()
    findings = check(terms)
    errors = [f for f in findings if f.level == "error"]
    for f in findings:
        if f.level == "error" or not quiet:
            print(f)
    for t in waiting(terms):  # every run, so a term agreed ahead of its code is never forgotten
        print(f"waiting: {t.name} ({t.status}) waits for {t.pending}")
    print(f"{len(errors)} errors, {len(findings) - len(errors)} warnings")
    return 1 if errors else 0


def render() -> int:
    text = GLOSSARY.read_text()
    rendered = render_glossary(text, load())
    if rendered == text:
        print(f"{GLOSSARY.relative_to(ROOT)} is already current")
    else:
        GLOSSARY.write_text(rendered)
        print(f"rendered {GLOSSARY.relative_to(ROOT)}")
    return 0


# Hooks ----------------------------------------------------------------------------


def hook_prompt() -> int:
    """Add the terms a prompt mentions to the model's context. Never fails: a hook
    must not stand between a person and their prompt."""
    try:
        prompt = str(json.load(sys.stdin).get("prompt", ""))
        terms = load()
        mentions = mentioned(terms, prompt, limit=MENTIONS)
    except Exception:
        return 0
    if mentions:
        print(prompt_context(terms, mentions))
    return 0


def prompt_context(terms: list[Term], mentions: list[Mention]) -> str:
    lines = [
        '<ontology_context note="Terms from ontology/terms.toml that this prompt mentions. '
        "Name things in code by these terms; `python3 ontology/terms.py lookup <term>` prints the "
        'full entry.">'
    ]
    for m in mentions:
        t = m.term
        line = f"- {t.name}: {t.summary()}"
        if t.status == "proposed":
            line = f"- {t.name} (proposed, not yet approved): {t.summary()}"
        if t.status == "retired":
            line = f"- {t.name} is retired; use {t.replaced_by}."
        if m.forbidden:
            line += f' ["{m.via}" never names it in code.]'
        elif m.via:
            line += f' [written as "{m.via}".]'
        if t.binds:
            line += (
                " Code: "
                + ", ".join(b.ref for b in t.binds[:3])
                + ("…" if len(t.binds) > 3 else "")
                + "."
            )
        for d in distinctions(terms, t)[:1]:
            line += f" Not {d.term}: {d.note}."
        lines.append(line)
    lines.append("</ontology_context>")
    return "\n".join(lines)


def hook_edit() -> int:
    """After an edit, tell the model what in that file disagrees with the terms.
    Exit 2 puts stderr in front of it; anything unexpected stays silent."""
    try:
        payload = json.load(sys.stdin)
        written = Path(str(payload.get("tool_input", {}).get("file_path", ""))).resolve()
        relative = written.relative_to(ROOT).as_posix()
    except Exception:
        return 0
    terms_file = TERMS.relative_to(ROOT).as_posix()
    glossary = GLOSSARY.relative_to(ROOT).as_posix()
    try:
        terms = load()
    except (Malformed, tomllib.TOMLDecodeError) as e:
        if relative == terms_file:
            print(f"{terms_file} no longer loads: {e}", file=sys.stderr)
            return 2
        return 0
    if relative == glossary:
        problems = [str(f) for f in glossary_current(terms, ROOT)]
        if problems:
            problems.append(
                f"The Terms section is rendered from {terms_file}: edit the term there, then run "
                "`python3 ontology/terms.py render`."
            )
    elif relative == terms_file:
        problems = [str(f) for f in approvals(terms)]
        problems += [
            f"{terms_file} changed: run `python3 ontology/terms.py render`."
            for _ in glossary_current(terms, ROOT)
        ]
    elif is_scanned(relative):
        found = forbidden_names(terms, [relative], ROOT)
        problems = [str(f) for f in found if f.level == "error"]
        if problems:
            problems.append(
                "Rename to the term, or, if the name predates it, add it to the term's legacy "
                "list in ontology/terms.toml."
            )
        else:
            # Only proposals: worth knowing, not a rule yet, so nothing is blocked.
            advice = [str(f) for f in found]
            if advice:
                print(
                    json.dumps(
                        {
                            "hookSpecificOutput": {
                                "hookEventName": "PostToolUse",
                                "additionalContext": "\n".join(
                                    [
                                        *advice,
                                        "Proposed terms are not yet the vocabulary; prefer their "
                                        "words if they are approved.",
                                    ]
                                ),
                            }
                        }
                    )
                )
            return 0
    else:
        return 0
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 2
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="The ontology's command line, and the hooks Claude Code runs."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("lookup").add_argument("words", nargs="+")
    commands.add_parser("check").add_argument("--quiet", action="store_true", help="errors only")
    commands.add_parser("render")
    commands.add_parser("serve").add_argument("--port", type=int, default=None)
    commands.add_parser("hook").add_argument("event", choices=["prompt", "edit"])
    args = parser.parse_args()
    if args.command == "lookup":
        return lookup(args.words)
    if args.command == "check":
        return run_check(args.quiet)
    if args.command == "render":
        return render()
    if args.command == "serve":
        import admin

        return admin.serve(args.port or 8765, fixed=args.port is not None)
    return hook_prompt() if args.event == "prompt" else hook_edit()


if __name__ == "__main__":
    sys.exit(main())
