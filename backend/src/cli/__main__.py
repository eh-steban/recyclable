"""Entry point for ``python -m src.cli <subcommand>``.

Supported subcommands:

- ``seed``    -- load a YAML seed dataset into Postgres
- ``verify``  -- re-parse fixtures and run acceptance queries (read-only)
- ``sources`` -- register a source for ingestion
- ``ingest``  -- extract a registered source into a pending batch
"""

import importlib
import sys
from collections.abc import Callable
from typing import cast

# Loaded by name, so a run imports only its own subcommand's dependencies.
_LAZY_SUBCOMMANDS = frozenset({"sources", "ingest"})


def _run_lazily(subcommand: str) -> None:
    module = importlib.import_module(f"src.cli.{subcommand}")
    cast(Callable[[], None], module.main)()


def main() -> None:
    if len(sys.argv) < 2:
        usage = (
            "Usage: python -m src.cli <subcommand> [options]\n"
            "\n"
            "Subcommands:\n"
            "  seed    -- load a YAML seed dataset into Postgres\n"
            "  verify  -- re-parse fixtures and run acceptance queries\n"
            "  sources -- register a source for ingestion\n"
            "  ingest  -- extract a registered source into a pending batch\n"
        )
        print(usage, file=sys.stderr)
        sys.exit(1)

    subcommand = sys.argv[1]
    # Shift argv so the subcommand module sees a clean argument list.
    sys.argv = [f"src.cli.{subcommand}", *sys.argv[2:]]

    if subcommand == "seed":
        from src.cli.seed import main as seed_main  # noqa: PLC0415

        seed_main()
    elif subcommand == "verify":
        from src.cli.verify import main as verify_main  # noqa: PLC0415

        verify_main()
    elif subcommand in _LAZY_SUBCOMMANDS:
        _run_lazily(subcommand)
    else:
        print(f"Unknown subcommand: '{subcommand}'", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
