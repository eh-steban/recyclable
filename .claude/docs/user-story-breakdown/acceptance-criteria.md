---
# No auto-load. Load from `principles-hub.md` when defining "done" for a story.
---

# Acceptance criteria

Acceptance criteria are the confirmation that a story is done -- the "T" in
INVEST. Without them a story becomes a vague aspiration that can never be
closed. They define system behavior, not implementation tasks or review
process: owner approval, reviews, and command runs are not criteria.

## The 3 C's

- **Card** -- the written story.
- **Conversation** -- the discussion that builds shared understanding of
  how it will be implemented.
- **Confirmation** -- the acceptance criteria that define when it is done.

## Given-When-Then

Write every behavioral criterion as Given-When-Then (Dan North, 2003, from
Behavior-Driven Development), with a unique id:

```text
AC-01:
Given [the context: the state before the event]
When  [the action or event]
Then  [one observable outcome]
```

Use `And` for extra context or extra steps, never for a second outcome. A
second outcome is a second criterion.

**Unwanted conditions** need no special form: set up the unwanted condition
in the Given or the When, and state the safe response in the Then.

```text
AC-02:
Given an export request names a format the system does not support
When the request is submitted
Then the error names the supported formats
```

Ids run in one feature-wide sequence, in document order: `AC-01`, `AC-02`,
and so on. Plans and evidence records map each test, demonstration, probe,
and manual check to these ids. The ids stay in the plan: never put one in a
test name, describe label, or code comment, because a later reader cannot
resolve it. Name a test by the behavior it proves.

EARS ("IF ..., THEN the component SHALL ...") is not used for acceptance
criteria. It appears only in optional `TR-0X` lines inside an implementation
plan, for rules no user observes.

## Criterion count

State each rule once, at the level a user or operator observes. A story has
no more criteria than distinct rules. Each criterion is one yes-or-no check:
one outcome that a single observation passes or fails.

Keep a criterion only when removing it loses a distinct test. Remove:

- A criterion that another criterion implies.
- A criterion that is an example of another, or covers one path or UI
  detail of a rule. The mockup, the plan, or the tests own that detail.
- A criterion that says what no longer happens, or only restates another
  in the negative.
- A criterion that holds implementation detail the plan owns.

## Examples

```text
AC-01:
Given a signed-in user has saved a report filter
When they open their saved filters
Then the filter appears in the list

AC-02:
Given compatibility mode is active
When a client requests a published resource
Then the response keeps the published shape

AC-03:
Given audit output is enabled
When a rule is applied
Then the audit record holds the origin id
```

## Criterion quality

A strong criterion is:

- Observable by a person, test, probe, or approved system record. If you
  cannot phrase the Then as something a person or a test can observe, it is
  not done-able.
- Specific about the context and the event.
- Focused on one outcome.
- Independent of an implementation mechanism unless that mechanism is a
  ratified contract.
- Traceable to the Goal, a user story, a kata-step item, or an invariant.
- Stable enough to survive refactoring.

Replace vague words such as fast, secure, correct, or robust with observable
limits or outcomes: "the system is fast" is not a criterion; "search returns
in under 5 seconds" is. Do not invent a limit the source does not give;
record the missing decision for the owner instead.

## How criteria become checks in this repo

- Each criterion becomes a **behavior check** in the story checkpoint, and
  the story's primary criterion is its **increment demo** (run the CLI, walk
  the UI, or hit the endpoint the story makes usable).
- A criterion with a definite input and output is a candidate for an
  automated test; write it per `../tdd.md`: the Given is the fixture, the
  When is the call under test, the Then is the assertion. Write the failing
  test first and record its failing and passing runs.
- A type-only criterion can use failing and passing type-check evidence.
  Runtime schemas and parsers need ordinary behavior evidence.
- A criterion is checked off only after acceptance verification:
  `acceptance-verifier` or `frontend-inspector` observed the behavior and
  `test-auditor` found a passing test that asserts it.

Map each criterion to its proof in the plan:

```markdown
- **AC-01:** automated test `<test id>`
- **AC-02:** manual check `<action and expected result>`
- **AC-03:** compatibility probe `<command and expected result>`
```

A test name alone is not evidence: the checkpoint records the result.

## Invariants

Express the observable effect of each affected invariant as criteria when
behavioral proof is needed, and keep the invariant id in traceability.
Security, integrity, compatibility, privacy, accessibility, and operational
safety criteria belong in the first affected story or in feature criteria.

## Review checklist

- [ ] Every behavioral criterion is Given/When/Then with one outcome.
- [ ] Every criterion has a unique `AC-0X` id.
- [ ] No criterion is implied by another, or an example of another.
- [ ] No criterion covers one path or UI detail of a rule, says what no
      longer happens, restates another in the negative, or holds
      implementation detail.
- [ ] Every id maps to one story or to all stories.
- [ ] Every check maps to the id it proves in the plan, and no test name or
      code comment carries the id.
- [ ] Every affected mandatory invariant has timely coverage.
- [ ] Process gates stay outside the behavioral criteria.
- [ ] Missing product limits stay visible decisions, not invented facts.
