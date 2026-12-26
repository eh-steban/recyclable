# Recyclable Backend

Python research worker for the Recycling Law Assistant. Handles asynchronous
source ingestion, rule extraction, and eval runs. Calls Claude Opus for the
agentic research loop. Not on the user request path.

## Quick Start

See the repo-root `docker-compose.yaml` to run the full local stack. For
one-off CLI commands:

```bash
# Load the approved data (what a fresh worktree starts with)
# (the file is in private/approved/; copy it to backend/approved/ first)
python -m src.cli load-approved --file approved/knowledge-base.json

# Export the approved data after an approval on the admin page
python -m src.cli export-approved --out approved/knowledge-base.json

# Seed and verify the synthetic test dataset
python -m src.cli seed --dataset verify-fixture
python -m src.cli verify --dataset verify-fixture

# Run migrations
alembic upgrade head
alembic downgrade base
```

## Environment

| Variable | Description |
| --- | --- |
| `DATABASE_URL` | Postgres connection string |
| `ANTHROPIC_API_KEY` | Anthropic API key (ingestion only) |
| `WEB_API_ENABLED` | `true` serves the frontend's routes and `/docs` |
| `HOSTED_COPY` | Set by `bin/publish-rules` only |
| `CONTACT_URL` | The contact form the front page links to |
| `LOG_LEVEL` | Log level |

## Approved data and seed datasets

Denver's rules come from ingestion: the owner approves a batch on the admin
page, and `export-approved` writes what approval wrote to
`approved/knowledge-base.json`, which is gitignored, kept in `private/` and
never edited by hand. `load-approved` reads it into a fresh database and
only inserts, so it never writes over approved data (D39). The hosted copy
uses `--replace` instead; [HOSTING.md](HOSTING.md) covers the launch.

Seed datasets under `backend/seeds/<dataset>/` are synthetic test data:
`test-fixture` and `verify-fixture` (a synthetic place on the
`denver-co-us` slug).

## What This Is

Experiment `01-grounded-retrieval`, Step 1. Establishes the 7-table
knowledge-base schema and a seed/verify CLI. See
`private/product/experiments/01-grounded-retrieval/kata.md` for the full
experiment context and
`private/specs/01-data-spine.md` for the acceptance criteria.
