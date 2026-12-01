"""The owner's admin page for the terms: list, edit, add, approve, and reject.

    python3 ontology/terms.py serve [--port 8765]

Serves one page and a small JSON API on 127.0.0.1 only, and edits
ontology/terms.toml in place; you review and commit the change like any other.
Standard library only, so it runs on the host without the app's stack.

Only the owner approves. An agent proposes terms by editing terms.toml with
status = "proposed"; this page is where a proposal becomes vocabulary.

Every write sends the version (a hash) of terms.toml it was made against, and
is refused if the file changed since, so an agent's edit is never overwritten.
Writes must be JSON from this page's own origin, so another website open in the
same browser cannot drive it.
"""

from __future__ import annotations

import contextlib
import dataclasses
import datetime
import hashlib
import json
import subprocess
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, TypedDict, cast
from urllib.parse import unquote

from conformance import check
from vocabulary import (
    GLOSSARY,
    ROOT,
    TERMS,
    Malformed,
    Stamp,
    Term,
    _term,
    add_term,
    load,
    loads,
    render_glossary,
    replace_term,
    restatus,
)

PAGE = Path(__file__).with_name("admin.html")
DECISIONS = ("approve", "reject", "retire", "reopen")


class Refused(Exception):
    """A request the page should show as a message, with its HTTP status."""

    def __init__(self, status: HTTPStatus, message: str) -> None:
        super().__init__(message)
        self.status = status


# Reading -----------------------------------------------------------------------


def version(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def as_json(term: Term, approved_meaning: dict[str, object] | None) -> dict[str, object]:
    revision = (
        term.status == "proposed"
        and term.approved is not None
        and term.approved.digest != term.digest
    )
    return {
        "name": term.name,
        "section": term.section,
        "status": term.status,
        "definition": term.definition,
        "also_called": list(term.also_called),
        "forbidden": [{"word": f.word, "in": list(f.scopes)} for f in term.forbidden],
        "legacy": list(term.legacy),
        "distinct_from": [{"term": d.term, "note": d.note} for d in term.distinct_from],
        "binds": [{"kind": b.kind, "ref": b.ref} for b in term.binds],
        "pending": term.pending or "",
        "replaced_by": term.replaced_by or "",
        "approved": None
        if term.approved is None
        else {"at": term.approved.at, "digest": term.approved.digest},
        "digest": term.digest,
        "revision": revision,
        "approved_meaning": approved_meaning if revision else None,
    }


def approved_version(name: str, digest: str) -> Term | None:
    """The term as it read when this digest was approved, from git history.
    None when no commit holds it (it was approved and edited before a commit)."""
    relative = TERMS.relative_to(ROOT).as_posix()
    try:
        shas = subprocess.run(
            ["git", "log", "--format=%H", "-n", "200", "--", relative],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()
    except (OSError, subprocess.CalledProcessError):
        return None
    for sha in shas:
        shown = subprocess.run(
            ["git", "show", f"{sha}:{relative}"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        if shown.returncode != 0:
            continue
        try:
            terms = loads(shown.stdout)
        except Exception:
            continue
        found = next((t for t in terms if t.name == name and t.digest == digest), None)
        if found is not None:
            return found
    return None


class Listing(TypedDict):
    """What the page loads: the file's version, its sections, and every term."""

    version: str
    sections: list[str]
    terms: list[dict[str, object]]


def listing() -> Listing:
    text = TERMS.read_text()
    terms = loads(text)
    out = []
    for t in terms:
        meaning = None
        if t.status == "proposed" and t.approved is not None and t.approved.digest != t.digest:
            old = approved_version(t.name, t.approved.digest)
            meaning = None if old is None else old.meaning()
        out.append(as_json(t, meaning))
    sections = list(dict.fromkeys(t.section for t in terms))
    return {"version": version(text), "sections": sections, "terms": out}


def findings() -> dict[str, object]:
    found = check(load())
    return {"findings": [{"level": f.level, "where": f.where, "message": f.message} for f in found]}


# Writing -----------------------------------------------------------------------


def _current(expected: object) -> str:
    text = TERMS.read_text()
    if expected != version(text):
        raise Refused(
            HTTPStatus.CONFLICT,
            "terms.toml changed since this page loaded it; reload and try again",
        )
    return text


def _from_form(form: dict[str, Any], keep: Term | None) -> Term:
    """A Term from the page's form, validated by the same rules as the file."""
    name = str(form.get("name", "")).strip()
    section = str(form.get("section", "")).strip()
    if not name or not section:
        raise Refused(HTTPStatus.BAD_REQUEST, "a term needs a name and a section")
    raw: dict[str, object] = {
        "name": name,
        "status": keep.status if keep else "proposed",
        "definition": str(form.get("definition", "")).strip(),
        "also_called": [str(w).strip() for w in form.get("also_called", []) if str(w).strip()],
        "forbidden": [
            {"word": str(f["word"]).strip(), "in": list(f.get("in") or [])}
            for f in form.get("forbidden", [])
            if str(f.get("word", "")).strip()
        ],
        "legacy": [str(w).strip() for w in form.get("legacy", []) if str(w).strip()],
        "distinct_from": [
            {
                "term": str(d["term"]).strip(),
                "note": str(d.get("note", "")).strip(),
            }
            for d in form.get("distinct_from", [])
            if str(d.get("term", "")).strip()
        ],
        "binds": [
            {
                "kind": str(b["kind"]).strip(),
                "ref": str(b.get("ref", "")).strip(),
            }
            for b in form.get("binds", [])
            if str(b.get("ref", "")).strip()
        ],
    }
    for key in ("pending", "replaced_by"):
        value = str(form.get(key, "")).strip()
        if value:
            raw[key] = value
    if keep is not None:
        if keep.approved is not None:
            raw["approved"] = {
                "at": keep.approved.at,
                "digest": keep.approved.digest,
            }
        if keep.checked_at:
            raw["checked_at"] = keep.checked_at
    try:
        return _term(section, raw)
    except (Malformed, KeyError) as e:
        raise Refused(HTTPStatus.BAD_REQUEST, str(e)) from e


def _save(text: str) -> None:
    loads(text)  # never write a file the tool cannot read back
    TERMS.write_text(text)
    if GLOSSARY.exists():
        # `terms.py check` reports a glossary that lost its markers.
        with contextlib.suppress(Malformed):
            GLOSSARY.write_text(render_glossary(GLOSSARY.read_text(), loads(text)))


def create(body: dict[str, Any]) -> Listing:
    text = _current(body.get("version"))
    term = _from_form(cast(dict[str, Any], body.get("term", {})), None)
    if any(t.name == term.name for t in loads(text)):
        raise Refused(HTTPStatus.CONFLICT, f"a term named {term.name!r} already exists")
    _save(add_term(text, term))
    return listing()


def edit(name: str, body: dict[str, Any]) -> Listing:
    text = _current(body.get("version"))
    old = next((t for t in loads(text) if t.name == name), None)
    if old is None:
        raise Refused(HTTPStatus.NOT_FOUND, f"no term named {name!r}")
    new = _from_form(cast(dict[str, Any], body.get("term", {})), old)
    # Editing an approved meaning makes a revision: proposed again, stamp kept.
    if old.status == "approved" and new.digest != old.digest:
        new = dataclasses.replace(new, status="proposed")
    _save(replace_term(text, name, new))
    return listing()


def decide(name: str, body: dict[str, Any]) -> Listing:
    decision = body.get("decision")
    if decision not in DECISIONS:
        raise Refused(HTTPStatus.BAD_REQUEST, f"decision is one of {', '.join(DECISIONS)}")
    text = _current(body.get("version"))
    term = next((t for t in loads(text) if t.name == name), None)
    if term is None:
        raise Refused(HTTPStatus.NOT_FOUND, f"no term named {name!r}")
    today = datetime.date.today().isoformat()
    revision = (
        term.status == "proposed"
        and term.approved is not None
        and term.approved.digest != term.digest
    )
    if decision == "approve":
        text = restatus(text, name, "approved", Stamp(today, term.digest))
    elif decision == "reject" and revision:
        assert term.approved is not None
        old = approved_version(name, term.approved.digest)
        if old is None:
            raise Refused(
                HTTPStatus.CONFLICT,
                "the approved wording is not in git history, so it cannot be restored here; edit "
                "the term back by hand",
            )
        restored = dataclasses.replace(
            term,
            status="approved",
            definition=old.definition,
            also_called=old.also_called,
            forbidden=old.forbidden,
            distinct_from=old.distinct_from,
            name=old.name,
        )
        text = replace_term(text, name, restored)
    elif decision == "reject":
        text = restatus(text, name, "rejected", None)
    elif decision == "retire":
        replaced_by = str(body.get("replaced_by", "")).strip() or None
        text = replace_term(
            text,
            name,
            dataclasses.replace(term, status="retired", replaced_by=replaced_by),
        )
    else:  # reopen: a rejected or retired term goes back to being a proposal
        text = restatus(text, name, "proposed", term.approved)
    _save(text)
    return listing()


# HTTP ----------------------------------------------------------------------------


class Handler(BaseHTTPRequestHandler):
    server_version = "ontology-admin"

    def log_message(self, format: str, *args: object) -> None:  # quiet by default
        pass

    def _host_ok(self) -> bool:
        """Only requests addressed to this machine by name: refuses a page that
        reached us through a rebinding DNS name."""
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        return host in ("127.0.0.1", "localhost")

    def _send(self, status: HTTPStatus, body: bytes, kind: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: HTTPStatus, payload: object) -> None:
        self._send(status, json.dumps(payload).encode(), "application/json")

    def do_GET(self) -> None:
        if not self._host_ok():
            return self._json(HTTPStatus.FORBIDDEN, {"error": "unexpected Host"})
        try:
            if self.path == "/":
                return self._send(HTTPStatus.OK, PAGE.read_bytes(), "text/html; charset=utf-8")
            if self.path == "/api/terms":
                return self._json(HTTPStatus.OK, listing())
            if self.path == "/api/check":
                return self._json(HTTPStatus.OK, findings())
            self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})
        except (Malformed, OSError) as e:
            self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(e)})

    def do_POST(self) -> None:
        if not self._host_ok():
            return self._json(HTTPStatus.FORBIDDEN, {"error": "unexpected Host"})
        origin = self.headers.get("Origin")
        if origin is not None and origin.split("://", 1)[-1].rsplit(":", 1)[0] not in (
            "127.0.0.1",
            "localhost",
        ):
            return self._json(HTTPStatus.FORBIDDEN, {"error": "cross-origin write refused"})
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self._json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"error": "send JSON"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = cast(dict[str, Any], json.loads(self.rfile.read(length) or b"{}"))
            parts = [unquote(p) for p in self.path.split("/") if p]
            if parts == ["api", "terms"]:
                return self._json(HTTPStatus.OK, create(body))
            if len(parts) == 3 and parts[:2] == ["api", "terms"]:
                return self._json(HTTPStatus.OK, edit(parts[2], body))
            if len(parts) == 4 and parts[:2] == ["api", "terms"] and parts[3] == "decision":
                return self._json(HTTPStatus.OK, decide(parts[2], body))
            self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})
        except Refused as e:
            self._json(e.status, {"error": str(e)})
        except (ValueError, Malformed) as e:
            self._json(HTTPStatus.BAD_REQUEST, {"error": str(e)})


def serve(port: int, fixed: bool = False) -> int:
    """Serve on `port`, or, unless it was asked for explicitly, the next free one."""
    for candidate in [port] if fixed else range(port, port + 20):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", candidate), Handler)
            break
        except OSError:
            continue
    else:
        print(f"no free port from {port}", file=sys.stderr)
        return 1
    print(f"Ontology admin: http://127.0.0.1:{candidate}  (Ctrl+C to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
