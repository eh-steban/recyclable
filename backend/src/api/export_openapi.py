"""OpenAPI spec export entry point.

Usage (from backend/):
    uv run python -m src.api.export_openapi > openapi.json

Prints the OpenAPI 3.x specification (as JSON) to stdout.
Consumed by Phase 7 frontend codegen:
    cd frontend && npm run codegen:api

The spec is derived from the FastAPI app's route metadata and Pydantic
models; do not hand-edit the emitted JSON. To change the spec, update
the Pydantic schemas in src/api/schemas/ and re-run this script.
"""

import json
import os
import sys


def main() -> None:
    """Dump the OpenAPI spec to stdout."""
    if not os.environ.get("DATABASE_URL"):
        os.environ["DATABASE_URL"] = (
            "postgresql+psycopg://export:placeholder@localhost/export"
        )

    os.environ["WEB_API_ENABLED"] = "true"

    from src.main import app  # noqa: PLC0415 -- must import after env patch

    spec = app.openapi()
    json.dump(spec, sys.stdout, indent=2)
    _ = sys.stdout.write("\n")


if __name__ == "__main__":
    main()
