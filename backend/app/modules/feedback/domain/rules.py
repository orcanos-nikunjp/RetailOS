"""Feedback rules (FDB-01, FDB-03)."""

from __future__ import annotations

from collections.abc import Mapping

from app.shared.kernel.errors import DomainError

ASPECTS = ("product", "staff", "store", "price")
LOW_RATING_MAX = 2


def validate_ratings(ratings: Mapping[str, int]) -> dict[str, int]:
    clean: dict[str, int] = {}
    for aspect in ASPECTS:
        value = ratings.get(aspect)
        if value is None:
            continue
        if not isinstance(value, int) or not 1 <= value <= 5:
            raise DomainError("Ratings are 1 to 5 stars", code="INVALID_RATING", field=aspect)
        clean[aspect] = value
    if not clean:
        raise DomainError("Give at least one rating", code="INVALID_RATING")
    return clean


def is_low(ratings: Mapping[str, int]) -> bool:
    """Any aspect rated 2 stars or less alerts the admin."""
    return any(v <= LOW_RATING_MAX for v in ratings.values())
