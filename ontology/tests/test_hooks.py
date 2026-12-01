"""The hooks as Claude Code runs them: a script fed the tool call's JSON on stdin."""

import json
import subprocess
import sys
from pathlib import Path

ONTOLOGY = Path(__file__).resolve().parents[1]


def run_hook(event: str, payload: dict[str, object]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ONTOLOGY / "terms.py"), "hook", event],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
    )


def test_editing_terms_toml_checks_approvals_without_crashing() -> None:
    edited = {"tool_name": "Edit", "tool_input": {"file_path": str(ONTOLOGY / "terms.toml")}}
    result = run_hook("edit", edited)
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
