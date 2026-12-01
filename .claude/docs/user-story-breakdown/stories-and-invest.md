---
# No auto-load. Load from `principles-hub.md` when slicing a plan's stories.
---

# Stories and INVEST

A **story** describes a change in system behavior from the perspective of a
user: something they want to do that is not possible today. It sits in the
solution space, not the problem space. In this repo a story is the unit that
ships a usable, demoable increment, and it lands as one commit.

## The three questions

Every story answers three things. The classic `As a [role], I want
[action] so that [value]` format is one way to capture them; the format
matters less than answering all three.

1. **Who** is it for? (role / persona)
2. **What** do they want to do that is not possible today?
3. **Why** do they want it? (the value)

A short title often carries the "what," with the "why" in notes. If you
cannot state the "what" without naming a layer ("the repos exist," "the
schema is migrated"), it is not a story -- it is a task, or a horizontal
slice. Re-slice it.

## INVEST

Every story ready to build passes the INVEST checklist (Bill Wake, 2003).
There is deliberate tension between the attributes: as stories get smaller,
independence and value get harder to hold.

- **I**ndependent -- dependencies are minimal and stated. Dependencies
  bottleneck and delay value.
- **N**egotiable -- preserves implementation choices that evidence has not
  fixed. Details emerge through conversation.
- **V**aluable -- delivers a visible increment of value. Stops technical
  tasks from masquerading as stories.
- **E**stimable -- scope and uncertainty are bounded well enough to plan
  safely.
- **S**mall -- the cumulative diff is reviewable in one sitting.
- **T**estable -- Given/When/Then criteria define observable completion.

## Stories are vertical slices, not horizontal layers

A **vertical slice** touches every layer it needs (UI -> logic -> database,
across services when required) and produces observable value when shipped.
A **horizontal slice** is one layer -- "build the API this story, the UI
next" -- which produces shippable code but no shippable value.

Do **not** split stories by architectural layer. It fails Valuable and
Independent, delays integration, and hides risk until the last story.
Horizontal work belongs as tasks inside a vertical story.

Story size is whatever the slicing produces. Do not make a story larger on
purpose so later stories become thin; let the first story be as big as its
end-to-end path requires, and no bigger.

## Adaptation for this repo (solo-dev-plus-agent)

The source practices assume a team on sprints. Two re-anchorings:

- **Small** is not "6-10 per sprint" (there is no sprint). Anchor it to
  *reviewable in one sitting* -- a diff a human can hold in one pass. When a
  story exceeds that, split it (`splitting-patterns.md`).
- **Estimable** carries little weight without sprint planning. It does not
  require numeric sizing. A story you cannot bound at all is a candidate for
  a spike (Pattern 9).

## Story dependencies

Independence is a design pressure, not a reason to hide real dependencies.
A later story can build on an earlier one when each story stays usable
after it ships. Record, in the plan's "Depends on" line:

- The capability that the earlier story provides.
- The reason the later story cannot safely ship first.
- The independent value that the later story adds.

Do not create a foundation-only story that no user or operator can
exercise.

## Mandatory invariants

A story includes every mandatory invariant its behavior affects
(`private/invariants.md`). Security, integrity, compatibility, privacy,
accessibility, and operational safety cannot be postponed as later quality
work. If an invariant makes the story too large, split by a different
vertical boundary; each resulting story must stay safe and compliant on its
own.

## Story readiness questions

Ask these before implementation:

- Can a user or operator demonstrate the increment?
- Do all required layers fit inside the story boundary?
- Are scope and uncertainty bounded?
- Can one cumulative diff, one commit, explain the full change?
- Do Given/When/Then criteria cover success, limits, and unwanted
  conditions?
- Does each criterion have a unique `AC-0X` id?
- Are all affected mandatory invariants included?

If an answer is no, revise or split the story before implementation.
