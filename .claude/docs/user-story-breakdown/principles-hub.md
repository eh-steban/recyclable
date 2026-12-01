---
# No auto-load. Reference explicitly from the plan template, specs, or
# agent prompts that break work into stories and tasks.
---

# User story breakdown -- hub

Navigation only. Load a shard when its topic governs the current task.
Default: do not preload shards. If unsure which applies, ask before reading.

How we slice work into deliverable increments: the work hierarchy, what
makes a good story, acceptance criteria, how to split a story that is too
big, and how a story lands in history. Adapted for this repo's plan
structure (`private/plans/`) from a consolidated set of industry practices
-- INVEST (Bill Wake, 2003), Given-When-Then (Dan North, 2003), Richard
Lawrence's story-splitting patterns, and Dave Snowden's Cynefin. See
"Sources" below.

## The work hierarchy

Five nested levels. The generic agile names on the left; how each binds to
this repo on the right.

| Level     | Generic definition                 | In this repo                |
| :-------- | :--------------------------------- | :-------------------------- |
| Theme     | Strategic objective, business area | `private/product/strategy/` |
| Epic      | A goal too big for one delivery    | An experiment (`exp-02`)    |
| Feature   | A capability within an epic        | A spec and its plan         |
| **Story** | A user need that delivers value    | A **story** in a plan       |
| **Task**  | A technical step of a story        | A **task** in a story       |

A feature is one spec, one implementation plan, one branch, one worktree,
and one pull request. A plan is a list of **stories**; each story is a list
of **tasks**; each story lands as **one commit**. An experiment groups
several features the way an epic groups several capabilities.

Keep the terms stable across specs, plans, reviews, and evidence. Do not
call a story a phase or a task a step.

## Core rules

- Every story names a role, an action, and its value, ships a usable
  result, and has Given/When/Then criteria with unique `AC-0X` ids.
- Tasks can follow horizontal technical boundaries inside a story. The story
  as a whole stays vertical across every layer its result needs.
- Security, integrity, compatibility, privacy, and every other mandatory
  invariant ship in the first story that affects them. They are never
  follow-up work.
- Complete a story's tasks without committing, validate the whole story,
  then commit it once. Implementation agents never commit; the main session
  does. The owner reviews once, before the pull request opens.

## When to load a shard

- Writing or slicing a plan's stories -> `stories-and-invest.md`.
- Deciding when a story is "done" / writing criteria ->
  `acceptance-criteria.md`.
- A story feels too big to deliver in one increment ->
  `splitting-patterns.md`.
- Unsure how knowable the work is, or guarding against backlog smells ->
  `context-and-antipatterns.md`.
- Breaking a story into tasks, committing it, or reaching the pull request
  -> `tasks-and-commits.md`.

## Shards

- [`stories-and-invest.md`](stories-and-invest.md) -- the three questions,
  the INVEST checklist, and the vertical-slice rule. Start here.
- [`acceptance-criteria.md`](acceptance-criteria.md) -- Given-When-Then,
  criterion count and quality, and how criteria become checks.
- [`splitting-patterns.md`](splitting-patterns.md) -- Lawrence's 9 splitting
  patterns, how to evaluate a split, and the meta-pattern.
- [`context-and-antipatterns.md`](context-and-antipatterns.md) --
  Cynefin-informed splitting and the anti-patterns.
- [`tasks-and-commits.md`](tasks-and-commits.md) -- tasks, one commit per
  story, and the owner review before the pull request.

## Quick reference

```text
HIERARCHY:    Theme -> Epic -> Feature -> Story -> Task
              strategy  experiment  spec+plan  story   task

STORY FORMAT: As a [role], I want [action] so that [value]

INVEST CHECK: Independent . Negotiable . Valuable . Estimable . Small .
              Testable

AC FORMAT:    AC-0X: Given [context] / When [action] / Then [one outcome]

SPLIT ORDER:  1 Workflow Steps    2 Operations (CRUD)  3 Business Rules
              4 Data Variations   5 Entry Methods      6 Major Effort First
              7 Simple + Complex  8 Defer NFRs         9 Spike (last)

EVALUATE:     reveals deletable work, ships value earliest, keeps
              invariants with behavior, similarly reviewable stories
META-PATTERN: find complexity -> identify variations -> reduce to one slice

COMMITS:      tasks uncommitted -> validate story -> one commit per story
```

## Interactions with other rules

- `private/templates/plans/spec.md` and `implementation.md` -- the
  templates instantiate this hierarchy.
- `../tdd.md` -- a story's acceptance criteria drive its tests: the Given is
  the fixture, the When is the call under test, the Then is the assertion.
- `private/invariants.md` -- wins on conflict. A splitting choice never
  overrides a numbered invariant.
- The project's own docs (README, CLAUDE.md, service rules) stay
  authoritative for architecture, contracts, validation commands, and paths.

## Adaptation note (solo-dev-plus-agent)

The source practices assume a team on sprints. Two criteria are re-anchored
here (details in `stories-and-invest.md`): **Small** means "reviewable in
one sitting," not "6-10 per sprint"; **Estimable** means scope and
uncertainty are bounded, not a size estimate.

## Sources

Derived from a personal practice doc consolidating: Bill Wake, INVEST
(2003); Dan North, Behavior-Driven Development / Given-When-Then (2003);
Richard Lawrence, story-splitting patterns (Humanizing Work); Dave Snowden,
Cynefin. The work-facing original lives outside this repo.

## When to revisit

Update the hub when a shard is added, split, or renamed, or when a
principle proves vacuous in practice. Update via the `spec-writer` agent or
explicit owner approval, per `.claude/rules/doc-ownership.md`.
