"""Domain-layer exceptions. All are pure Python -- no framework imports."""

import textwrap


class DomainError(Exception):
    """Base class for all domain errors."""


class EntityNotFoundError(DomainError):
    """A required entity does not exist."""

    entity_type: str
    identifier: str

    def __init__(self, entity_type: str, identifier: str) -> None:
        self.entity_type = entity_type
        self.identifier = identifier
        super().__init__(f"{entity_type} not found: {identifier}")


class SeedIntegrityError(DomainError):
    """source_quote is not a substring of the source document's source_text."""

    rule_slug: str
    quote_excerpt: str

    def __init__(self, rule_slug: str, quote_excerpt: str) -> None:
        self.rule_slug = rule_slug
        self.quote_excerpt = quote_excerpt
        wrapped = textwrap.fill(
            quote_excerpt,
            width=80,
            initial_indent="  ",
            subsequent_indent="  ",
            break_long_words=False,
            break_on_hyphens=False,
        )
        msg = (
            f"Quote integrity violation for rule '{rule_slug}': "
            f"normalized quote not found in normalized source_text:\n{wrapped}"
        )
        super().__init__(msg)


class SeedSchemaError(DomainError):
    """Fixture content does not match the domain model schema."""

    def __init__(self, message: str) -> None:
        super().__init__(f"Seed schema error: {message}")


class RepositoryConcurrencyError(DomainError):
    """An OperationalError-class persistence failure surfaced from a repo."""


class DuplicateAggregateError(DomainError):
    """An IntegrityError-class duplicate-id / unique-violation from a repo."""

    aggregate: str
    identifier: str

    def __init__(self, aggregate: str, identifier: str) -> None:
        self.aggregate = aggregate
        self.identifier = identifier
        super().__init__(f"{aggregate} already exists: {identifier}")


class AnswerAuditRecordValidationError(DomainError):
    """AnswerAuditRecord construction violated INV-PROD-001 or INV-LLM-002.

    Raised by the AnswerAuditRecordValidator Specification when a definitive
    verdict has empty citations or when a citation URL is not in the
    retrieved source set.

    The application service catches this and maps it to
    NoEvaluation(reason=ValidatorRejected).
    """

    violations: list[str]

    def __init__(self, violations: list[str]) -> None:
        self.violations = violations
        detail = "; ".join(violations)
        super().__init__(f"AnswerAuditRecord grounding violation(s): {detail}")


class SourceUrlImmutableError(DomainError):
    """A save would change the address of a stored source (INV-DATA-003)."""

    def __init__(self, source_id: str, stored_url: str, new_url: str) -> None:
        super().__init__(
            f"source {source_id} is at {stored_url!r}; its address cannot"
            + f" change to {new_url!r}: register the new address as a new"
            + " source"
        )


class SourceDocumentPlaceConflictError(DomainError):
    """An address's source document belongs to a different place.

    Proposals read for one place must never cite a document another place
    owns, so the address is refused rather than moved between places.
    """

    def __init__(
        self, url: str, stored_place: str, requested_place: str
    ) -> None:
        super().__init__(
            f"{url} already has a source document under {stored_place};"
            + f" it cannot be read for {requested_place}"
        )


class CitedSourceTextChangeError(DomainError):
    """A new reading drops text an approved current rule quotes.

    Refused until re-ingestion versions source text (plan Task 4.4,
    TR-25).
    """

    def __init__(self, url: str, quotes: list[str]) -> None:
        listed = "; ".join(repr(quote[:60]) for quote in quotes)
        super().__init__(
            f"the new reading of {url} no longer holds what"
            + f" {len(quotes)} approved rule(s) quote, so its stored text"
            + f" is kept: {listed}"
        )
