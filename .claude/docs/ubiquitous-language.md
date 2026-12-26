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

**Material** *(proposed)* -- a kind of thing a person wants to get rid of, such as a glass bottle or an aluminum can. It is named by what it is made of and its form, not by what it held or how it was used: those are qualifiers. Has one canonical name, a slug, a category, and optionally a parent material. What a person types is matched to a material through its aliases.

**Form** *(proposed)* -- what a material is, apart from what it is made of: "cup" for a plastic cup. Forms are a tree: a cup is a kind of container, so a note on containers reaches it.

**Substance** *(proposed)* -- what a material is made of: "aluminum" for an aluminum can. Substances are a tree: aluminum is a kind of metal. Blank when the source does not say, never guessed.

**Material alias** *(proposed)* -- one word or phrase people use for a material ("milk jug", "bubble mailer"), with a weight: a higher weight is a stronger match. Normalization matches a query against aliases to find the material meant. An alias may name what the item held or was used for when that never changes the answer ("milk carton" and "juice carton" for carton).

**Qualifier** *(proposed)* -- a word in a query that describes the material rather than naming it: its state ("greasy", "wet", "loose", "empty") or what it held, when that may change how it is handled ("food"), and that may change the answer. A query is matched against aliases first; the words a matched alias covers are not qualifiers. A qualifier is recognized only when some rule's exception or condition mentions it; a word that matches no material, alias, or known qualifier is shown in the answer as unrecognized.

**Analogy** *(proposed)* -- a material alias the owner marks, when approving it, as an item handled like its material though no source names it ("soiled gift box" on pizza box). Only an analogy's extra words are known qualifiers, and its answer names the material the rule was written for as its basis.

**Material category** *(proposed)* -- the broad family a material belongs to: glass, plastic, metal, paper, organic, hazardous, electronic, textile, or other.

**Rule** *(proposed)* -- what one jurisdiction says about one material: its disposition, its accepted status, preparation steps, exceptions, and warnings, backed by a source quote from one source document. A rule is never deleted; a newer rule supersedes it, and only the current rule reaches users.

**Disposition** *(proposed)* -- where a material goes in a jurisdiction: curbside recycling, drop-off, compost, landfill, hazardous waste, donation, or unknown.

**Accepted status** *(proposed)* -- whether a jurisdiction takes a material: accepted, rejected, conditional (accepted only with preparation or limits), or unknown.

**Source document** *(proposed)* -- a published text a rule rests on, such as a city's what-to-recycle page, fetched and stored with its extracted text, its authority level, and when a person last reviewed it.

**Source quote** *(proposed)* -- the exact span of a source document's text that backs a rule. It must appear in the source's text as written.

**Authority level** *(proposed)* -- how authoritative a source document is, from 1 (official municipal) to 6 (a blog). Lower is more authoritative.

**Facility** *(proposed)* -- a place that accepts materials, such as a drop-off center, with its address, hours, accepted materials, and restrictions.

**Service provider** *(proposed)* -- an organization that collects materials from a home or business in a jurisdiction: the city's own collection service or a licensed private hauler. Each provider accepts its own set of materials, so two neighbors with different providers can get different answers for the same material. The city is one provider among several, not the default.

**Licensed hauler list** *(proposed)* -- a jurisdiction's published list of private haulers licensed to collect there. Ingested as a source and refreshed, it is how the product finds the service providers it may cover.

**Registered source** *(proposed)* -- one source the ingestion pipeline watches: its URL, jurisdiction, service provider, kind, and crawl settings. Sources are data: adding one is a change to the registry, not to code.

**Provider change** *(proposed)* -- a recorded change in what a service provider accepts: which material, its accepted status before and after, and when the change was detected. Recorded now so a later feature can act on it, such as telling tenants within the 30 days Denver requires.

### Answering

**Query** *(proposed)* -- what a person asks the assistant: their words, and the jurisdiction they ask about.

**Normalization** *(proposed)* -- finding which material a query means, by matching its words against material aliases, with a model's help when the match is uncertain. The result is resolved, ambiguous, or uncertain.

**Citation** *(proposed)* -- a reference from an answer to the source document behind it, carrying the source quote shown to the person. Every definitive answer has at least one.

**Evaluated answer** *(proposed)* -- the assistant's answer when it has grounded rules to answer from: a verdict for each material asked about, each with its citations.

**No evaluation** *(proposed)* -- the assistant's refusal to answer when the evidence is missing, with exactly one reason for it. Never a guess presented as an answer.

**Grounding** *(proposed)* -- the check that every claim in an answer is backed by a rule and cites its source, before the answer reaches a person.

**Layer** *(proposed)* -- one level of rules that can cover an item: `state`, `local`, or `provider`. A layer is a place, and a rule's layer is its place's type; Colorado is the state layer beneath Denver's local one. An answer states every covering layer with its own quote, source, and dated label, and one layer may appear twice when two of its rules are cited.

**Catch-all line** *(proposed)* -- a source's approved line about the items it does not list, such as "if it is not on this list, it goes in the trash". Stored once per source with its quote, never as a rule on a material. An answer may state it as its place's layer when no rule names the item.

**Status not stated** *(proposed)* -- the refusal given when every current rule on an item states accepted status `unknown`: the source names the item but does not say whether it is taken. Distinct from no evidence, where no current rule names the item.

### Audit and quality

**Answer audit record** *(proposed)* -- the record of one answer as it was given: the query, the rules and sources retrieved, the prompt and model used, the answer, and the grounding result. Kept so any answer can be explained later.

**Regression case** *(proposed)* -- a query with the answer it must produce: the expected material, accepted status, and disposition, whether it must cite a source, and whether it must be refused. The regression suite runs every case.

**Gold answer** *(proposed)* -- the answer a gold eval question must get, verified by the owner against its source: the accepted status (or conflicted, when the layers disagree and none decides), the deciding layer, every layer that covers the item with its quote, source, and dated label, and the action when the source states one. A question that no source covers carries a gold refusal instead.

**Deciding layer** *(proposed)* -- the one layer -- state, local, or provider -- whose rule settles an item's accepted status when several layers cover it. A conflicted answer has none: its layers disagree and the call is left to the person.

**Preparation step** *(proposed)* -- one instruction in a gold answer's action, quoted from its source, with the key terms (stems) a system answer must state for the action to match, and a polarity.

**Polarity** *(proposed)* -- whether a preparation step is something to do (`do`) or something not to do (`do_not`). A step's key terms match only an instruction of the same polarity, so "crush it" never satisfies "do not crush".

**Ingestion report** *(proposed)* -- what one research run proposes for a jurisdiction: the sources found, the rule changes proposed, the conflicts with current rules, and the fields it could not extract. A person approves or rejects it before any rule changes.

**Escalation** *(proposed)* -- a question the product could not answer well, kept for a person to follow up: an unsupported jurisdiction, an unknown material, a low-confidence answer, or a user's flag.

**Feedback** *(proposed)* -- a person's verdict on an answer: helpful, wrong, outdated, or missing a source, with an optional note.

### Ingestion

**Candidate rule** *(proposed)* -- a rule that extraction proposes from one source document, carrying the source quote it rests on. It is not a rule yet: it becomes one only after it passes verification and review.

**Source candidate** *(proposed)* -- a page discovery found for a place, read through the fetcher and sorted: official or not, its layer, and its domain class, whose trust weight ranks it (gov above hauler above news). Nothing is extracted from it; only the owner's approval makes it a registered source. A candidate whose address the fetcher refused keeps the refusal and nothing read from it.

**Verification result** *(proposed)* -- an independent check's verdict on whether a candidate rule says what its source quote says: pass or fail, with a probability. It checks agreement with the source, not that the source is current; freshness comes from when the source was last seen and last verified.

**Review queue** *(proposed)* -- the candidate rules waiting for a person's decision: the ones flagged after failing verification three times, and whichever verified ones the review policy still sends to a person.

### People and partners

**Resident** *(proposed)* -- a signed-in person using the product to decide what to do with their things. Has a saved location, a lookup history, and their own referrals, and can delete all of them. Anyone can look up a material without signing in; signing in is only for what is theirs.

**Partner** *(proposed)* -- a business that has agreed to receive referrals from residents, such as junk removal or hauling. Identified by its organization; its users see only their own organization's referrals. Paying the product never changes a rule or an answer.

**Referral** *(proposed)* -- a resident's request for help with specific materials, sent to one partner with the resident's consent. Shares only the material, a general area, and a contact method.

**Consent record** *(proposed)* -- the proof that a resident agreed to share specific fields with a specific partner: the fields, the partner, the time, and the version of the policy they agreed to. No referral exists without one.

**Correction** *(proposed)* -- a claim that a rule is wrong, with the proposed fix and the evidence for it. An operator approves or rejects it; an approved correction produces a new rule that supersedes the old one.

### MCP server

**Principal** *(proposed)* -- whoever is behind an authenticated request to the MCP server: a resident or a partner's user. A partner principal carries its organization, and every query it makes is scoped to that organization. An anonymous caller is not a principal.

**MCP tool** *(proposed)* -- an operation the MCP server offers a client's model, such as looking up a material. Each declares whether it only reads or also changes something, an input schema, and the scope it requires, if any.

**MCP resource** *(proposed)* -- read-only data the MCP server exposes at a URI, such as a jurisdiction's rules or its registered sources, paginated and addressed by URI templates.

**MCP prompt** *(proposed)* -- a reusable prompt template the MCP server offers a client, such as one that checks a material.

<!-- End of rendered terms. -->
<!-- markdownlint-enable MD013 -->
