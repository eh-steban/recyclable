"""Entry point for ``python -m src.cli <subcommand>``.

Supported subcommands:

- ``seed``    -- load a YAML seed dataset into Postgres
- ``verify``  -- re-parse fixtures and run acceptance queries (read-only)
- ``places``  -- add a place, optionally beneath a parent place
- ``sources`` -- register a source for ingestion
- ``ingest``  -- extract a registered source into a pending batch
- ``discover`` -- find and sort candidate sources for a place
- ``export-approved`` -- write the approved data to a file
- ``load-approved``   -- load an approved-data file
- ``export-drop-off`` -- write the reviewed drop-off list to a file
- ``load-drop-off``   -- replace a hosted copy's drop-off list
- ``aliases`` -- propose aliases on stored materials
- ``steps`` -- add a step one page states to other pages' pending rules
- ``unserved`` -- list unserved items and places by request count
"""

import importlib
import sys
from collections.abc import Callable
from typing import cast

# Loaded by name, so a run imports only its own subcommand's dependencies:
# subcommand -> (module under src.cli, its entry function).
_LAZY_SUBCOMMANDS = {
    "places": ("places", "main"),
    "sources": ("sources", "main"),
    "ingest": ("ingest", "main"),
    "discover": ("discover", "main"),
    "export-approved": ("approved_data", "export_main"),
    "load-approved": ("approved_data", "load_main"),
    "export-drop-off": ("drop_off_list", "export_main"),
    "load-drop-off": ("drop_off_list", "load_main"),
    "aliases": ("aliases", "main"),
    "steps": ("steps", "main"),
    "unserved": ("unserved", "main"),
}


def _run_lazily(subcommand: str) -> None:
    module_name, entry = _LAZY_SUBCOMMANDS[subcommand]
    module = importlib.import_module(f"src.cli.{module_name}")
    cast(Callable[[], None], getattr(module, entry))()


def main() -> None:
    if len(sys.argv) < 2:
        usage = (
            "Usage: python -m src.cli <subcommand> [options]\n"
            "\n"
            "Subcommands:\n"
            "  seed    -- load a YAML seed dataset into Postgres\n"
            "  verify  -- re-parse fixtures and run acceptance queries\n"
            "  places  -- add a place, optionally beneath a parent place\n"
            "  sources -- register a source for ingestion\n"
            "  ingest  -- extract a registered source into a pending batch\n"
            "  discover -- find and sort candidate sources for a place\n"
            "  export-approved -- write the approved data to a file\n"
            "  load-approved   -- load an approved-data file\n"
            "  export-drop-off -- write the drop-off list to a file\n"
            "  load-drop-off   -- replace a hosted copy's drop-off list\n"
            "  aliases -- propose aliases on stored materials\n"
            "  steps -- add a step one page states to other pages' rules\n"
            "  unserved -- list unserved items and places by request count\n"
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
