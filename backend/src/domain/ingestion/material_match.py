"""The stored material a proposed material names (D36).

A rule the model linked to a stored slug is about that material, whatever
name it proposes; any other proposed name meets a stored material only
by its own name or slug.
"""

import re
from collections.abc import Iterable

from src.domain.knowledge_base.material import Material

_NOT_SLUG = re.compile(r"[^a-z0-9]+")


def slug_for(name: str) -> str:
    return _NOT_SLUG.sub("-", name.lower()).strip("-")


def stored_material_for(
    name: str, linked_slug: str | None, stored: Iterable[Material]
) -> Material | None:
    materials = list(stored)
    if linked_slug is not None:
        return next((m for m in materials if m.slug == linked_slug), None)
    folded = name.casefold()
    slug = slug_for(name)
    return next(
        (
            m
            for m in materials
            if m.canonical_name.casefold() == folded or m.slug == slug
        ),
        None,
    )
