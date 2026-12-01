"""The owner's admin page: its writes to terms.toml, and its HTTP guards."""

import http.client
import json
import subprocess
import threading
from http import HTTPStatus
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

import admin
from vocabulary import BEGIN, END, loads

TERMS = """
[[section]]
name = "Knowledge base"

[[section.term]]
name = "Material"
status = "proposed"
definition = '''
a kind of thing a person wants to get rid of.
'''
binds = [
  { kind = "table", ref = "materials" },
]
"""

GLOSSARY = f"# Terms\n\n{BEGIN}\n{END}\n"


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A git repository holding a terms.toml and a glossary, wired into admin."""
    (tmp_path / "ontology").mkdir()
    terms = tmp_path / "ontology" / "terms.toml"
    terms.write_text(TERMS)
    glossary = tmp_path / "glossary.md"
    glossary.write_text(GLOSSARY)
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=/dev/null"]
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run([*git, "add", "-A"], cwd=tmp_path, check=True)
    subprocess.run([*git, "commit", "-qm", "terms"], cwd=tmp_path, check=True)
    monkeypatch.setattr(admin, "ROOT", tmp_path)
    monkeypatch.setattr(admin, "TERMS", terms)
    monkeypatch.setattr(admin, "GLOSSARY", glossary)
    return tmp_path


def term(repo: Path, name: str):
    return next(t for t in loads((repo / "ontology" / "terms.toml").read_text()) if t.name == name)


def current(repo: Path) -> str:
    return admin.version((repo / "ontology" / "terms.toml").read_text())


def commit(repo: Path) -> None:
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=/dev/null"]
    subprocess.run([*git, "commit", "-qam", "approve"], cwd=repo, check=True)


def form(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "name": "Material",
        "section": "Knowledge base",
        "definition": "a kind of thing a person wants to get rid of.",
        "binds": [{"kind": "table", "ref": "materials"}],
    }
    return {**base, **overrides}


def test_approve_writes_a_stamp_for_the_current_meaning(repo: Path) -> None:
    admin.decide("Material", {"version": current(repo), "decision": "approve"})
    t = term(repo, "Material")
    assert t.status == "approved" and t.approved is not None
    assert t.approved.digest == t.digest


def test_approve_renders_the_glossary(repo: Path) -> None:
    admin.decide("Material", {"version": current(repo), "decision": "approve"})
    assert "**Material** --" in (repo / "glossary.md").read_text()


def test_rejecting_a_proposal_marks_it_rejected_without_a_stamp(repo: Path) -> None:
    admin.decide("Material", {"version": current(repo), "decision": "reject"})
    t = term(repo, "Material")
    assert t.status == "rejected" and t.approved is None


def test_editing_an_approved_meaning_makes_a_revision(repo: Path) -> None:
    admin.decide("Material", {"version": current(repo), "decision": "approve"})
    stamp = term(repo, "Material").approved
    admin.edit(
        "Material", {"version": current(repo), "term": form(definition="a thing to recycle.")}
    )
    t = term(repo, "Material")
    assert t.status == "proposed" and t.approved == stamp and t.definition == "a thing to recycle."


def test_editing_only_bindings_keeps_an_approved_term_approved(repo: Path) -> None:
    admin.decide("Material", {"version": current(repo), "decision": "approve"})
    binds = [{"kind": "table", "ref": "materials"}, {"kind": "path", "ref": "backend"}]
    admin.edit("Material", {"version": current(repo), "term": form(binds=binds)})
    assert term(repo, "Material").status == "approved"


def test_rejecting_a_revision_restores_the_approved_meaning_from_git(repo: Path) -> None:
    admin.decide("Material", {"version": current(repo), "decision": "approve"})
    commit(repo)
    admin.edit("Material", {"version": current(repo), "term": form(definition="a revision.")})
    listed = next(t for t in admin.listing()["terms"] if t["name"] == "Material")
    meaning = listed["approved_meaning"]
    assert listed["revision"] and isinstance(meaning, dict)
    assert "get rid of" in meaning["definition"]
    admin.decide("Material", {"version": current(repo), "decision": "reject"})
    t = term(repo, "Material")
    assert t.status == "approved" and "get rid of" in t.definition and t.approved is not None
    assert t.approved.digest == t.digest


def test_a_new_term_is_a_proposal(repo: Path) -> None:
    new = form(name="Rule", definition="what a jurisdiction says about a material.")
    admin.create({"version": current(repo), "term": new})
    assert term(repo, "Rule").status == "proposed"


def test_a_duplicate_name_is_refused(repo: Path) -> None:
    with pytest.raises(admin.Refused) as refused:
        admin.create({"version": current(repo), "term": form()})
    assert refused.value.status == HTTPStatus.CONFLICT


def test_a_stale_version_is_refused_and_nothing_is_written(repo: Path) -> None:
    before = (repo / "ontology" / "terms.toml").read_text()
    with pytest.raises(admin.Refused) as refused:
        admin.decide("Material", {"version": "stale", "decision": "approve"})
    assert refused.value.status == HTTPStatus.CONFLICT
    assert (repo / "ontology" / "terms.toml").read_text() == before


def test_an_invalid_binding_kind_is_refused(repo: Path) -> None:
    with pytest.raises(admin.Refused):
        admin.edit(
            "Material", {"version": current(repo), "term": form(binds=[{"kind": "x", "ref": "y"}])}
        )


# HTTP ------------------------------------------------------------------------


@pytest.fixture
def server(repo: Path):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), admin.Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


def request(
    port: int, method: str, path: str, body: object = None, headers: dict[str, str] | None = None
):
    conn = http.client.HTTPConnection("127.0.0.1", port)
    payload = None if body is None else json.dumps(body)
    sent = {"Content-Type": "application/json", **(headers or {})}
    conn.request(method, path, body=payload, headers=sent)
    response = conn.getresponse()
    return response.status, response.read()


def test_the_page_and_the_listing_are_served(server: int) -> None:
    status, page = request(server, "GET", "/")
    assert status == 200 and b"<html" in page.lower()
    status, listing = request(server, "GET", "/api/terms")
    assert status == 200 and json.loads(listing)["terms"][0]["name"] == "Material"


def test_a_foreign_host_is_refused(server: int) -> None:
    status, _ = request(server, "GET", "/api/terms", headers={"Host": "attacker.example"})
    assert status == 403


def test_a_cross_origin_write_is_refused(server: int, repo: Path) -> None:
    body = {"version": current(repo), "decision": "approve"}
    status, _ = request(
        server, "POST", "/api/terms/Material/decision", body, {"Origin": "https://evil.example"}
    )
    assert status == 403 and term(repo, "Material").status == "proposed"


def test_a_write_that_is_not_json_is_refused(server: int, repo: Path) -> None:
    status, _ = request(
        server, "POST", "/api/terms/Material/decision", {}, {"Content-Type": "text/plain"}
    )
    assert status == 415


def test_a_same_origin_approve_is_written(server: int, repo: Path) -> None:
    body = {"version": current(repo), "decision": "approve"}
    origin = {"Origin": f"http://127.0.0.1:{server}"}
    status, _ = request(server, "POST", "/api/terms/Material/decision", body, origin)
    assert status == 200 and term(repo, "Material").status == "approved"
