# Ubiquitous language

The words recyclable uses for its concepts, one meaning each, in code, schema,
routes, commit messages, and conversation. Agents name things by these terms.

The source is `ontology/terms.toml`. Manage it on the admin page,
`python3 ontology/terms.py serve`, where only the owner approves a term. A
term marked *(proposed)* is not yet the vocabulary.

## Terms

<!-- markdownlint-disable MD013 -- generated below -->
<!-- Rendered from ontology/terms.toml by `python3 ontology/terms.py render`. Edit the terms there, not here. -->

### Knowledge base

**Jurisdiction** *(proposed)* -- a place whose recycling rules the product answers for: a city, county, or state. Identified by its slug ("denver"). Its supported status says whether answers are offered for it yet.

**Material** *(proposed)* -- a kind of thing a person wants to get rid of, such as a glass beverage bottle. Has one canonical name, a slug, a category, and optionally a parent material. What a person types is matched to a material through its aliases.

**Material alias** *(proposed)* -- one word or phrase people use for a material ("milk jug", "bubble mailer"), with a weight: a higher weight is a stronger match. Normalization matches a query against aliases to find the material meant.

**Material category** *(proposed)* -- the broad family a material belongs to: glass, plastic, metal, paper, organic, hazardous, electronic, textile, or other.

**Rule** *(proposed)* -- what one jurisdiction says about one material: its disposition, its accepted status, preparation steps, exceptions, and warnings, backed by a source quote from one source document. A rule is never deleted; a newer rule supersedes it, and only the current rule reaches users.

**Disposition** *(proposed)* -- where a material goes in a jurisdiction: curbside recycling, drop-off, compost, landfill, hazardous waste, donation, or unknown.

**Accepted status** *(proposed)* -- whether a jurisdiction takes a material: accepted, rejected, conditional (accepted only with preparation or limits), or unknown.

**Source document** *(proposed)* -- a published text a rule rests on, such as a city's what-to-recycle page, fetched and stored with its extracted text, its authority level, and when a person last reviewed it.

**Source quote** *(proposed)* -- the exact span of a source document's text that backs a rule. It must appear in the source's text as written.

**Authority level** *(proposed)* -- how authoritative a source document is, from 1 (official municipal) to 6 (a blog). Lower is more authoritative.

**Facility** *(proposed)* -- a place that accepts materials, such as a drop-off center, with its address, hours, accepted materials, and restrictions.

### Answering

**Query** *(proposed)* -- what a person asks the assistant: their words, and the jurisdiction they ask about.

**Normalization** *(proposed)* -- finding which material a query means, by matching its words against material aliases, with a model's help when the match is uncertain. The result is resolved, ambiguous, or uncertain.

**Citation** *(proposed)* -- a reference from an answer to the source document behind it, carrying the source quote shown to the person. Every definitive answer has at least one.

**Evaluated answer** *(proposed)* -- the assistant's answer when it has grounded rules to answer from: a verdict for each material asked about, each with its citations.

**No evaluation** *(proposed)* -- the assistant's refusal to answer when the evidence is missing, with exactly one reason for it. Never a guess presented as an answer.

**Grounding** *(proposed)* -- the check that every claim in an answer is backed by a rule and cites its source, before the answer reaches a person.

### Audit and quality

**Answer audit record** *(proposed)* -- the record of one answer as it was given: the query, the rules and sources retrieved, the prompt and model used, the answer, and the grounding result. Kept so any answer can be explained later.

**Regression case** *(proposed)* -- a query with the answer it must produce: the expected material, accepted status, and disposition, whether it must cite a source, and whether it must be refused. The regression suite runs every case.

**Ingestion report** *(proposed)* -- what one research run proposes for a jurisdiction: the sources found, the rule changes proposed, the conflicts with current rules, and the fields it could not extract. A person approves or rejects it before any rule changes.

**Escalation** *(proposed)* -- a question the product could not answer well, kept for a person to follow up: an unsupported jurisdiction, an unknown material, a low-confidence answer, or a user's flag.

**Feedback** *(proposed)* -- a person's verdict on an answer: helpful, wrong, outdated, or missing a source, with an optional note.

<!-- End of rendered terms. -->
<!-- markdownlint-enable MD013 -->
