# Recyclable

Recycling Law Assistant -- a grounded, source-cited recycling Q&A product.
Two services, one Postgres knowledge base owned by the backend:

- **`backend/`** -- Python service with two surfaces:
  - **FastAPI HTTP API** powering the frontend. Synchronous. Owns the
    Sonnet user path: retrieval, prompt composition, validator, response.
  - **Async ingestion worker.** Source fetch, extraction, conflict
    detection, eval runs. Uses Claude **Opus** for the agentic research
    loop.

  Owns the Postgres schema via SQLAlchemy + Alembic. Schema knowledge
  lives only here.

- **`frontend/`** -- Next.js App Router presentation layer. SEO-crawlable
  jurisdiction/material pages (SSG) and the interactive `/ask` UI. Calls
  the backend HTTP API for all data and LLM operations. Holds no schema
  knowledge and makes no direct database connections. Consumes a TypeScript
  client generated from the backend's OpenAPI spec.

The service boundary is the HTTP API. Schema changes happen on the
backend; the frontend re-generates its TS client and picks up new types.
This is the only way schema knowledge flows between services.

## Writing style

- Markdown style follows `.claude/rules/markdown-style.md` (adapted from
  Google's styleguide). Soft cap of 80 columns enforced via
  `.markdownlint.json`; semantic wraps only -- no orphan lines.

## Quick reference

```bash
# Full local stack (api + worker + frontend + Postgres)
docker compose up

# Backend FastAPI dev server (localhost:8000); without WEB_API_ENABLED it
# serves MCP alone, and the frontend and codegen get 404s
cd backend && WEB_API_ENABLED=true uv run uvicorn src.main:app --reload

# Backend ingestion worker (one-off CLI job)
cd backend && python -m src.cli ingest --source <url>

# Put the locally approved rules on the hosted server (backend/HOSTING.md)
bin/publish-rules

# Frontend dev (localhost:3000; expects backend at BACKEND_URL)
cd frontend && npm run dev

# Regenerate the frontend's TS API client from the backend's OpenAPI
cd frontend && npm run codegen:api

# Eval suite
cd backend && pytest tests/evals

# Invariant rules (sgconfig.yml; rule ids name the invariant they enforce)
uv run --project backend ast-grep scan

# Dead code (knip, unref) and suppressions, held to .ratchets.json
bin/check-dead-code

# Changes that lower the bar: suppressions, skips, stubs, loosened ratchets
floor-guard --base origin/main

# Vocabulary: the owner's admin page, and does the code agree with the terms?
python3 ontology/terms.py serve
python3 ontology/terms.py check
```

## Project structure

```text
recyclable/
├── backend/               # Python -- FastAPI HTTP API + ingestion worker
│   ├── src/api/           # FastAPI routes (/ask, /jurisdictions, ...)
│   ├── src/worker/        # Async ingestion (Opus agentic loop)
│   ├── src/domain/        # DDD domain layer (pure)
│   ├── src/infra/db/      # SQLAlchemy + repositories
│   └── migrations/        # Alembic
├── frontend/              # Next.js App Router -- SSG pages, /ask UI, BFF proxies
│   ├── app/               # Routes (server components fetch via lib/api)
│   └── lib/api/           # Generated TS client + thin wrappers
├── docker-compose.yaml    # Local prod-shape: api + worker + frontend + Postgres
├── .devcontainer/         # Devcontainer spec (editor-agnostic; enter via ./bin/dev)
└── private/               # Strategy, experiments, specs (gitignored)
```

## Key principles

- **Grounded answers only:** every definitive claim cites a source. The
  assistant says "I cannot verify this" rather than guess.
- **Postgres is the product asset:** structured rules drive both SEO pages
  and assistant answers. No separate hand-written content layer.
- **Backend owns the data:** the schema lives in SQLAlchemy and Alembic.
  The frontend reaches the schema only through the FastAPI HTTP contract.
  No second copy of schema knowledge in TypeScript -- TS types are
  generated from the OpenAPI spec.
- **Sonnet on the user path, Opus on the research path:** keep the
  user-facing loop low-latency and deterministic; reserve agentic reasoning
  for offline ingestion where mistakes can be reviewed. Sonnet runs in
  the FastAPI HTTP service; Opus runs in the worker.
- **DDD for the backend; strategic DDD across both services:** the
  backend uses full DDD layering (domain / application / infra / api),
  with a pure domain layer that has no framework dependencies. The HTTP
  API and the ingestion worker both depend inward on the same domain.
  The frontend applies strategic DDD -- bounded contexts, Ubiquitous
  Language, translation at boundaries -- per
  `.claude/docs/ddd/principles-hub.md`. Tactical patterns (Aggregates,
  Repositories, etc.) are backend-only by default.
- **Rules and answers stay private:** this repository is public. Exported
  rules live in `private/approved/`, test answers and model outputs in
  `private/eval/`, the drop-off list in `private/places/`; never commit
  them here. Tests that read them are skipped where `private/` is absent.
- **Fail fast:** detect errors at boundaries (HTTP request, ingestion
  source, LLM response), refuse to answer on missing evidence.

## Standards and rules

Path-scoped rules live under `.claude/rules/` -- service rules
(backend, frontend, llm, infra), plus `architecture.md`, `contracts.md`,
`data-model.md`, and a few others. Each declares a `paths:` frontmatter
glob and auto-loads only when an agent reads a matching file.

Cross-cutting reference and process docs live under `.claude/docs/` so
they do not auto-load on every file: the DDD shards (`docs/ddd/`, hub
`principles-hub.md`), `tdd.md`, `validation.md`, `refactoring.md`,
`formatting.md`, and the cross-service `error-handling.md` /
`observability.md`. Agents open these on demand by name; see any agent
file's "Loading rules on demand" section for the mechanism.

Git standards live separately at `.claude/docs/infra/git.md`.
Worktrees: use `scripts/wt` (it branches the `private/` submodule to
match) -- see that file's `### Worktrees and the private submodule`.

## Workflow

Product Kata-driven development.

### Key locations

- Product strategy: `private/product/strategy/`
- Active experiments: `private/product/experiments/` (find
  `Status: active-experiment`)
- Feature specs: `private/specs/`
- Invariants: `private/invariants.md` -- non-negotiable system truths;
  cite IDs in plans, reviews, and audits when a change touches one
- Machine-switch state: `private/CONTEXT.md` (read at session start only)

### Planning layout

`/plan-feature` and the `plan-loop` workflow read this section.

- **Specs:** `private/specs/<NN>-<name>.md`, numbered with the experiment.
  Owner decisions sit beside each spec in `<NN>-<name>.decisions.md`.
  Questions no decision settles yet go under its `## Open questions`,
  never in the spec; the list is emptied before the implementation plan.
  A change to shipped behavior gets a delta spec,
  `<NN>-<name>.delta-<change>.md`.
- **Plans:** `private/plans/implementation/`, `discovery/`, `spikes/`, and
  `fixes/`. An implementation plan takes its spec's name.
- **Templates:** `private/templates/plans/` (`spec.md`,
  `implementation.md`, `fix.md`, `discovery.md`, `spike.md`). There is no
  design document: architecture choices are owner decisions.
- **Story guides:** `.claude/docs/user-story-breakdown/principles-hub.md`.
- **Invariants:** `private/invariants.md`.
- **Contracts:** `private/specs/contracts/`.

### Ubiquitous language

`ontology/terms.toml` gives each domain concept one name, bound to the code
that implements it; `.claude/docs/ubiquitous-language.md` is rendered from
it. Name things in code by these terms; `python3 ontology/terms.py lookup
<word>` prints an entry. Agents propose a term by adding it with
`status = "proposed"`. Only the owner approves, rejects, or retires one, on
the admin page (`python3 ontology/terms.py serve`). Hooks add the terms a
prompt mentions to context and flag forbidden names in each edited file.

### Shared file ownership

See `.claude/rules/doc-ownership.md` for the canonical table of which agent
owns which docs/dirs. Do not duplicate ownership rules here -- point at that
file.

### Honesty and stop conditions (all agents)

- **Verify, don't invent.** If a symbol, file, or API is not found via
  Read/Grep, stop and ask. Do not fabricate it.
- **Stop after 3 failed attempts on the same root error.** Surface the
  output, your hypothesis, and what you tried.
- **Don't fix unrelated breakage to make CI green.** Pause and report.
- **Don't soften findings under pushback.** Hold the evidence unless the
  pushback contains new evidence.
- **Type-checks passing is not "it works."** State what you actually
  ran (tests, UI in browser, query) vs. what you inferred.
- **Empty findings are valid output.** Don't pad to look thorough.
- **Cite `file:line` for every code reference.** Findings, review
  items, bug reports, and summaries that point at code give the
  concrete `path:line` (or `path:start-end`), not a prose location.
  When relaying a subagent's findings, carry its `file:line` through;
  fetch one if the subagent omitted it. The owner follows along in an
  editor and needs jumpable coordinates.

### Delivery process

Feature work runs through the user-level skills and workflows:

1. `/plan-feature` -- the owner interview (intent, then decisions), then
   `plan-loop` writes the spec (`spec-writer`) and audits it
   (`spec-checker`) until clean. The owner signs it off.
2. `plan-loop` with `kind: implementation` writes the plan the same way.
   The owner approves it.
3. `build-and-qa` once per story, with the story's developer agent from
   the plan's Scope table. It implements, then reviews and fixes until
   clean: `code-reviewer`, `test-auditor`, and `adversarial-reviewer`;
   `refactorer` once when the plan asks; `comment-reviewer` last, against
   the final diff. Every pass runs the story validation and the floor
   guard. It never commits.
4. The main session commits each story once `build-and-qa` returns CLEAN.
   No owner review between stories.
5. Before the pull request, on the whole branch: `acceptance-checks` with
   the app running from the worktree, the floor guard and dead-code checks
   against the merge base, a draft PR description, and one owner review.

A workflow that stops with `STALLED`, `LIMIT`, `NEEDS_OWNER`, or `BLOCKED`
goes to `/qa-escalate`.

### Review gates outside the workflows

For a change made by hand rather than through `build-and-qa`, run the same
reviewers against the final diff, in the same order -- `comment-reviewer`
last, against the state you commit. Fix issues before reporting done.
Quick-fixes (typos, config changes, one-line edits) self-review only. For
specs and katas, use `spec-checker`.

### Context budgets

Full budget reference:
`.claude/skills/context-audit/references/context-budgets.md`

- Clear at 30%: Quality degrades noticeably past 30% context utilization
- MCP servers: maximum 3 active simultaneously
