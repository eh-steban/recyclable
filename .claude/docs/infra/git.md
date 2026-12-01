# Git Standards

Commit messages follow [Conventional Commits][cc-spec]; branch names
follow [Conventional Branch][cb-spec]. The format rules in those specs
are the canonical source -- this file lists only the **project deltas**:
the type sets we use, project-specific rules the specs do not cover,
and links to where each rule is enforced.

[cc-spec]: https://www.conventionalcommits.org/
[cb-spec]: https://conventional-branch.github.io/

## Enforcement

- **Local `git commit`** -- `conventional-pre-commit` (type / format) +
  `bin/check-commit-msg` (project rules), wired in
  `.pre-commit-config.yaml` at the `commit-msg` stage.
- **Local `git push`** -- `bin/check-branch-name`, wired at the
  `pre-push` stage.
- **CI on every PR** -- `.github/workflows/commit-msg.yml` re-runs the
  same `commit-msg` hooks against every commit on the PR branch, so
  locally-bypassed commits are caught at PR time.

Run `pre-commit install --hook-type pre-commit --hook-type commit-msg
--hook-type pre-push` once per clone, or use `bin/dev` (auto-installs).

---

## Commit Messages

### Allowed types

| Type | When to Use |
| :------ | :------------- |
| `feat` | New user-facing feature (SemVer MINOR) |
| `fix` | Bug fix (SemVer PATCH) |
| `refactor` | Code restructuring without behavior change |
| `perf` | Performance improvement |
| `test` | Adding or updating tests |
| `docs` | Documentation only |
| `chore` | Tooling, dependencies, build process |
| `ci` | CI/CD pipeline changes |

The list above is mirrored verbatim in `.pre-commit-config.yaml` under
`conventional-pre-commit`'s `args:`. If you add a type here, add it
there too.

### Project rules (in addition to the spec)

These are not enforced by `conventional-pre-commit`. The first three
are checked by `bin/check-commit-msg`; the rest are guidance for
humans and agents.

- Subject line MUST NOT exceed **72 characters** total.
- MUST NOT append `Co-Authored-By`, `Signed-off-by`, `Reviewed-by`,
  `Acked-by`, or any attribution footer.
- MUST NOT contain em-dashes (U+2014); use `--` (double-hyphen). See
  `.claude/CLAUDE.md` ## Writing style for the rationale.
- Scope (when present) MUST be lowercase and describe a service or
  area: `feat(parser): ...`, `fix(frontend): ...`, `chore(backend): ...`.
- Description MUST be in imperative mood: "add", "fix", "remove" --
  not "added", "fixes", "removing".
- Body is OPTIONAL. Omit it for changes whose subject line is
  self-explanatory (one-file edits, obvious renames). When included:
  precede with a blank line; bullets convey impact, not mechanics;
  three to four bullets is enough.
- Describe **what** changed and **why**, not **how**. Implementation
  details belong in code comments or PR descriptions, not commit
  subjects.

### What to write

Each block contrasts a good subject with a bad one for the same change.

- **Good:** `feat: add lane pressure visualization`
  **Bad:** `feat: add LanePressureChart component that uses useMemo to
  memoize filtered array`
  -- the bad form names internal symbols and APIs.
- **Good:** `fix: correct creep wave count off-by-one`
  **Bad:** `fix: change <= 4 to < 4 in creep entity loop condition`
  -- the bad form describes the diff, not the user-visible behavior.
- **Good:** `feat(parser): expose boss state in output`
  **Bad:** `feat(parser): add boss_snapshots: Vec<BossSnapshot> field
  and serialize with serde`
  -- the bad form leaks types and library names.
- **Good:** `chore: upgrade parser dependencies`
  **Bad:** `chore: run cargo update and bump serde from 1.0.195 to
  1.0.197`
  -- the bad form rots the moment the version moves.

---

## Branch Names

Format: `<type>/<description>` per [Conventional Branch][cb-spec] 1.1.
Match the spec wherever it speaks; where it offers a choice, pick the
form that matches our commit types.

### Types

| Type | When to Use |
| :------ | :------------- |
| `feat/` | New feature work (same word as the `feat` commit type) |
| `fix/` | Bug fix (same word as the `fix` commit type) |
| `hotfix/` | Urgent production fix |
| `release/` | Release preparation |
| `chore/` | Tooling, deps, docs, maintenance |

The spec's long aliases (`feature/`, `bugfix/`) and its AI-agent
prefixes (`ai/`, `claude/`, `codex/`, `copilot/`, `cursor/`) also pass
the check, so tools that follow the spec keep working, but new branches
use the types above. `bin/check-branch-name` implements the spec's
grammar; if the spec adds a type, update its type list and the one in
`scripts/wt`.

### Rules

From the spec, enforced by `bin/check-branch-name`:

- Description uses only lowercase `a-z`, `0-9`, hyphens, and dots.
- No consecutive hyphens or dots, and none at the start or end.

Not enforced:

- Keep it short and descriptive.
- Include a ticket number when there is one, in lowercase:
  `feat/issue-123-login-flow`.

### Examples

```text
feat/player-lane-pressure
fix/parse-timing
hotfix/security-patch
release/v1.2.0
chore/upgrade-node-v26.14
feat/issue-42-souls-tracking
```

### `scripts/wt` integration

`wt create <name>` defaults the branch to `feat/<name>`. Pass an
explicit second arg for other types:

```bash
scripts/wt create fix-parse-timing fix/parse-timing        # fix/ branch
scripts/wt create souls feat/souls-tracking                # explicit feat/
scripts/wt create release-v2 release/v2.0.0               # release/ with version
```

---

## Submodules

`private/` is a git submodule (its own repo). A parent-repo commit
records the submodule only as a gitlink (a pinned commit SHA).

### Project rules (in addition to the spec)

Not hook-enforced -- guidance for humans and agents, checked at review.

- A submodule gitlink bump MUST travel in the **same commit as the
  parent-repo work that motivated it**. When a feature or fix is
  accompanied by a spec, plan, learnings, or other `private/` change,
  commit inside the submodule first, then `git add private` and fold
  the bump into that same feature/fix commit (amend it if the work is
  already committed locally and unpushed). The submodule change and
  the code it documents or depends on land or revert as one unit.
- A standalone `chore(...): bump private ...` commit is reserved for
  submodule updates with **no parent-repo change to attach to** --
  e.g. a strategy or plan revision unrelated to any code change in
  flight. If there is motivating work in the same branch, the bump
  belongs with it, not on its own.
- Push the submodule before (or together with) the parent, so the
  gitlink the parent records is reachable for everyone else. A parent
  commit pointing at an unpushed submodule commit is broken for every
  other clone.

Rationale: a gitlink bump split from the work it serves makes the
parent history lie about what changed together, and a `git revert` of
the feature leaves the submodule pointer stranded (or vice versa).

### Worktrees and the private submodule

Use `scripts/wt` to create and remove worktrees. It branches `private/`
to match the parent branch, rebases it on `sync`, and cleans it up on
`remove`. Do not hand-roll worktrees: a hand-made worktree leaves
`private/` in detached HEAD, so submodule commits land on no branch and
lose per-worktree isolation.

### Worktree stacks

Each worktree runs its own `app-backend` and `app-frontend`, so several
branches can be tried side by side:

- **Ports:** slot `n`, the lowest free one: frontend on `3000 + 10n`, API on
  `8000 + 10n`, bound to `127.0.0.1`. A slot whose ports another process
  holds is skipped. `scripts/wt list` shows each worktree's ports.
- **Database:** one Postgres, the main checkout's `app-db`. Each worktree
  gets its own databases in it, `recyclable_wt_<name>` and
  `recyclable_wt_<name>_test`. `scripts/wt start` creates them if needed,
  migrates to the branch, and seeds; `scripts/wt sync` migrates again;
  `scripts/wt remove` drops them.
- **Commands:** run inside the worktree, as in the main checkout:
  `docker compose exec app-backend pytest -q`. Compose reads the
  worktree's `.env` and `docker-compose.override.yaml`, both written by
  `scripts/wt`.

The configuration lives in `.wt.conf` and
`docker-compose.override.yaml.example`.
