---
# No auto-load. Load from `principles-hub.md` for splitting judgment and smells.
---

# Context and anti-patterns

## Cynefin-informed splitting

Not all work is equally knowable. Dave Snowden's Cynefin model changes how
you approach splitting -- match the effort to how predictable the work is.

- **Obvious** -- just build it. If too big, enumerate all the stories and
  do the most valuable first.
- **Complicated** -- evidence can compare known alternatives. Resolve the
  important choice, enumerate stories, and do the most valuable or most
  risky first.
- **Complex** -- do not try to find all stories. Find 1-2 that deliver
  value AND teach you something. Build and learn.
- **Chaotic** -- put out the fire. Restore safety first, then plan the
  durable correction.

For complex work -- most high-value software -- enumerating every story
up front creates an *illusion of predictability*. The stories will change
as you learn. Be transparent about the uncertainty instead of pretending
the backlog is fixed. Use a spike for one blocking factual unknown, and a
discovery for several linked unknowns or owner decisions.

## Anti-patterns

- **Splitting by architectural layer** ("build the API this story") --
  produces no shippable value; fails Valuable and Independent. Put the
  layers inside one vertical story.
- **Tasks dressed up as stories** ("As a developer, I want a DB schema") --
  a contract, schema, migration, or component is a task unless it is a
  usable capability by itself.
- **Infrastructure without a caller** -- a large foundation does not justify
  a story. Even Pattern 6 (Major Effort First) ships one usable result in
  its first story.
- **An inflated first story** -- making Story 1 large on purpose so later
  stories are thin. Let each story be as big as its slice requires.
- **Skipping acceptance criteria** -- "done" becomes subjective; rework and
  disputes follow. Write Given/When/Then criteria before implementation.
- **Spike as the first move** -- delays real learning; working code teaches
  more. Use one only for a blocking factual unknown.
- **Deferring a mandatory invariant** -- shipping behavior without its
  security, integrity, compatibility, privacy, accessibility, or operational
  safety creates an invalid slice.
- **Shipping "make it work" without queuing the NFR** -- accumulates debt
  that is expensive to retrofit.
- **Equal-size optimization** -- forcing stories to match size breaks value
  and coherence. Prefer similarly reviewable slices.
- **Hidden scope expansion** -- a task cannot introduce new product behavior
  or architecture choices. Return changed scope to the spec and the owner.
- **Premature commits** -- committing before whole-story validation leaves
  broken commits in history and splits one reviewable change.
- **An epic in the increment** -- you will not finish it; break it down
  first.
- **Repository assumptions** -- a familiar path, agent, command, or
  framework from another project is not evidence. Get every
  repository-specific rule from this repo's own docs and code.

## Recovery questions

When a story smells wrong, ask:

- What usable result does this story deliver, and to whom?
- Which layers does the complete path need?
- Which uncertainty prevents a bounded plan?
- Which mandatory invariants apply immediately?
- Can one cumulative diff receive a coherent review?
- Can every behavior map to a Given/When/Then `AC-0X` criterion?

If the answers stay unclear, revise the story boundary before
implementation.
