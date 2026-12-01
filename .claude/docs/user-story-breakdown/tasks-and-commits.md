---
# No auto-load. Load from `principles-hub.md` when breaking a story into
# tasks, committing a story, or reaching the pull request.
---

# Tasks and commits

This shard is specific to this repo. The industry sources (see the hub) name
**Task** in the hierarchy but give it no guidance -- all their rules are
about stories. This is where a story becomes code: how it decomposes into
tasks, and how the story lands in history.

## What a task is

A **task** is the technical sub-unit of a story (`N.k` in a plan). Unlike a
story, a task is **not** independently valuable and **not** independently
shippable -- it is one move down the stack inside the slice (domain ->
infra -> application -> API -> UI). Do not apply INVEST to a task, and do
not dress a task up as a story ("As a developer, I want a repo"). Tasks have
no user; stories do.

The story stays a vertical slice. Its tasks are the horizontal layers
*inside* that slice -- which is fine, because the slice as a whole still
ships value. Horizontal is only a smell at the story boundary, never inside
one.

A task holds:

- One coherent technical objective.
- Its inputs and expected outputs.
- The `AC-0X` ids it advances or proves.
- The evidence needed before the next task.
- Any blocking dependency on an earlier task.
- Optionally, `TR-0X` lines: rules no user observes, in EARS form.

**Tasks are not commit boundaries.**

## Ordering tasks

Order tasks so that risk and contracts become visible early while the story
is still uncommitted. A common order:

1. Capture failing behavior or type evidence.
1. Define an affected contract when needed: an API schema, a database model
   and its generated migration, or a shared type.
1. Implement domain and integration behavior.
1. Connect the user-facing surface.
1. Run targeted checks, and record the `AC-0X` ids each one proves.
1. Run the story validation command.

The **contract task** (`N.1`, only when the story crosses a service
boundary) is exempt from the red/green record -- its spec diff is the
artifact -- but it still blocks the rest of the story. Change the order when
the dependency graph requires it. Never copy a sequence from another
repository.

## One commit per story

Each story is one reviewable change:

1. Complete all of the story's tasks without committing.
1. `build-and-qa` reviews and fixes the cumulative diff until it is clean;
   it runs the story validation and the floor guard on every pass.
1. Once it returns CLEAN, the main session commits the story and starts the
   next one. Do not stop for owner review between stories.

Implementation agents never commit, stage, or stash; the main session does.

If a task or validation fails, keep the story uncommitted. Record the
failure, its evidence, and the next safe action. If evidence changes scope,
stop and revise the spec with the owner: do not hide scope expansion in a
task.

## Branches and pull requests

The work unit is the whole feature: one spec, one plan, one branch, one
worktree (`scripts/wt`), and one pull request. A story is not a work unit;
each story is one commit on that branch, in story order. Use more than one
branch only when an owner decision records the split.

## Before the pull request

After the last story commit, once, on the whole branch:

1. `acceptance-checks` checks every criterion the pull request delivers,
   with the app running from the worktree. Do not run it per story unless
   the owner asks.
1. The floor guard and the dead-code checks run against the merge base, so
   code the branch made dead in files it never touched is caught.
1. The main session writes the draft PR description: the change summary,
   risk and impact, the exact verification commands, and the problems the
   developers noticed but left alone.
1. The owner reviews the commits, the evidence, and the draft together, and
   approves opening the pull request.

## Story checkpoint

Record each story's evidence in the checkpoint block the implementation
template defines, per `../tdd.md`. Replace `pending` with the commit hash
after the commit succeeds. The owner review before the pull request covers
every story checkpoint at once.
