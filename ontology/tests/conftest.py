"""The ontology's modules are run as scripts from ontology/; pytest.ini puts it on the path."""

import os
from pathlib import Path

import pytest

from vocabulary import Term, load


@pytest.fixture(autouse=True)
def isolated_git(monkeypatch: pytest.MonkeyPatch) -> None:
    """Drop GIT_* variables a git hook exports, so a test's git calls stay in its own repo.

    Under pre-commit, GIT_INDEX_FILE points at the real repository's index; a test
    that runs `git commit` in tmp_path would otherwise commit to the real branch.
    """
    for name in [n for n in os.environ if n.startswith("GIT_")]:
        monkeypatch.delenv(name)


@pytest.fixture
def terms_from(tmp_path: Path):
    """Terms loaded from a TOML snippet, so a test states exactly the ontology it needs."""

    def make(toml: str) -> list[Term]:
        path = tmp_path / "terms.toml"
        path.write_text(toml)
        return load(path)

    return make
