"""AIProvider port (one interface for every AI feature) and output validation rules."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Protocol


class AIError(Exception):
    def __init__(self, message: str, code: str = "AI_UNAVAILABLE") -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class AIRequest:
    feature: str
    system: str
    text: str
    schema: Mapping[str, Any]
    images: Sequence[bytes] = ()


@dataclass(frozen=True)
class AIResult:
    data: dict[str, Any]
    model: str
    tokens_in: int
    tokens_out: int


class AIProvider(Protocol):
    def complete_json(self, request: AIRequest, timeout_s: float) -> AIResult:
        """Return JSON matching request.schema. Raise AIError on failure or timeout."""


@dataclass
class FakeAIProvider:
    """Test double. Responses per feature can be a dict or a function of the request."""

    responses: dict[str, Any] = field(default_factory=dict)
    calls: list[AIRequest] = field(default_factory=list)
    fail: AIError | None = None

    def complete_json(self, request: AIRequest, timeout_s: float) -> AIResult:
        self.calls.append(request)
        if self.fail:
            raise self.fail
        resp = self.responses.get(request.feature)
        if resp is None:
            raise AIError(f"No fake response for {request.feature}")
        data = resp(request) if callable(resp) else resp
        if isinstance(data, list):  # a list gives successive responses (to test the retry)
            data = data.pop(0) if len(data) > 1 else data[0]
        return AIResult(dict(data), "fake-model", 100, 50)


# Approximate list prices (USD per million tokens); configurable per model in settings.
DEFAULT_PRICES: dict[str, tuple[Decimal, Decimal]] = {
    "claude-opus-5-5": (Decimal("4"), Decimal("20")),
    "claude-sonnet-5-5": (Decimal("2"), Decimal("10")),
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),
}


def cost_usd(
    model: str,
    tokens_in: int,
    tokens_out: int,
    prices: Mapping[str, tuple[Decimal, Decimal]] = DEFAULT_PRICES,
) -> Decimal:
    pin, pout = prices.get(model, (Decimal("0"), Decimal("0")))
    return ((pin * tokens_in + pout * tokens_out) / Decimal(1_000_000)).quantize(Decimal("0.000001"))


def budget_state(spent: Decimal, budget: Decimal) -> str:
    """OK, WARNING (80% or more) or EXCEEDED."""
    if budget <= 0:
        return "OK"
    if spent >= budget:
        return "EXCEEDED"
    return "WARNING" if spent >= budget * Decimal("0.8") else "OK"


# ---------- photo-to-description (INV-06) ----------

DESCRIPTION_ATTRS = ("colour", "pattern", "sleeve", "collar", "neckline", "fabric_look", "fit", "occasion")
DESCRIPTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "short_name": {"type": "string"},
        "description": {"type": "string"},
        "attributes": {
            "type": "object",
            "properties": {a: {"type": "string"} for a in DESCRIPTION_ATTRS},
            "required": list(DESCRIPTION_ATTRS),
            "additionalProperties": False,
        },
        "tags": {"type": "array", "items": {"type": "string"}},
        "confidence": {"type": "number"},
    },
    "required": ["short_name", "description", "attributes", "tags", "confidence"],
    "additionalProperties": False,
}
NEVER_FROM_AI = {"size", "price", "fabric_composition", "mrp", "cost"}


def validate_description(data: Mapping[str, Any]) -> dict[str, Any]:
    """Enforce the output contract: types, 60-word limit, and never size/price/composition."""
    try:
        name = str(data["short_name"]).strip()
        desc = str(data["description"]).strip()
        attrs = {
            k: str(v).strip() for k, v in dict(data["attributes"]).items() if k not in NEVER_FROM_AI and str(v).strip()
        }
        tags = [str(t).strip().lower() for t in data.get("tags", []) if str(t).strip()][:10]
        confidence = float(data["confidence"])
    except (KeyError, TypeError, ValueError) as exc:
        raise AIError("AI output did not match the schema", code="AI_INVALID_OUTPUT") from exc
    if not name or not desc or not 0 <= confidence <= 1:
        raise AIError("AI output did not match the schema", code="AI_INVALID_OUTPUT")
    if len(re.findall(r"\S+", desc)) > 60:
        raise AIError("AI description is longer than 60 words", code="AI_INVALID_OUTPUT")
    return {
        "short_name": name[:160],
        "description": desc,
        "attributes": attrs,
        "tags": tags,
        "confidence": round(confidence, 2),
    }


def with_one_retry(
    call: Callable[[], AIResult], validate: Callable[[Mapping[str, Any]], dict[str, Any]]
) -> tuple[dict[str, Any], AIResult]:
    """Validate output; retry once on invalid output (not on timeouts or outages)."""
    result = call()
    try:
        return validate(result.data), result
    except AIError as first:
        if first.code != "AI_INVALID_OUTPUT":
            raise
    result = call()
    return validate(result.data), result
