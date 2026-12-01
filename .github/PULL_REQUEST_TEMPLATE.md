<!-- markdownlint-disable-file MD041 -- GitHub shows the PR title -->

## Summary

[1-3 sentences on what changed and why. Link the spec and the
implementation, fix, or refactor plan in `private/`.]

## Stories

> One commit per story, in story order. Link each story's
> `build-and-qa` run record (`~/.claude/runs/<run>/`).

- `[hash]` Story 1 -- [capability] -- build-and-qa CLEAN
- `[hash]` Story 2 -- [capability] -- build-and-qa CLEAN

## Invariants touched

> List the ids from `private/invariants.md` this change preserves,
> alters, or proposes. A change with zero invariant impact says so
> explicitly -- "no invariants touched" -- not a blank section.

- `[INV-XXX-NNN]` -- [how this change relates: preserved /
  enforced / proposed]

## Validation Evidence

> Shape and discipline live in `.claude/docs/validation.md`. Paste
> the four-field record(s) from the plan's story checkpoints -- do
> not summarize as "tests pass."

**Command:** `[exact bash invocation]`

**Exit code:** `[integer]`

**Output excerpt:**

```text
[relevant lines]
```

**Why this validates:** [cite invariant ids, the changed behavior,
and the error path or regression case exercised.]

## Acceptance

> From `acceptance-checks`, run once on the branch with the app
> running from the worktree.

- **Result:** PASS | FAIL | BLOCKED -- [n] pass, [n] fail,
  [n] blocked, [n] not-observable
- **Criteria checked:** AC-01 .. AC-0X

## Noticed, not touched

> Problems the developer agents saw outside this change and left
> alone. Each needs a home: an issue, a plan, or
> `private/product/strategy/parking-lot.md`.

- [item] -- [where it is tracked]

## Before merge

- [ ] Every story is one commit, and its `build-and-qa` run ended
      CLEAN (code-reviewer, test-auditor, adversarial-reviewer,
      and comment-reviewer last).
- [ ] Invariants touched are listed by id (or "none" stated
      explicitly).
- [ ] Validation Evidence includes exact commands, exit codes, and
      output excerpts -- "tests pass" alone is rejected.
- [ ] `acceptance-checks` passed, or each blocked criterion is
      explained.
- [ ] `floor-guard --base origin/main` is clean.
- [ ] knip and unref report nothing new against the merge base.
- [ ] Every "noticed, not touched" item has a home.
- [ ] CI passed.
