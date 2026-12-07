"""Attribute definitions drive dynamic product forms and variant generation."""

from __future__ import annotations

import itertools
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from app.shared.kernel.errors import DomainError

DATA_TYPES = {"text", "number", "list", "colour", "size", "date", "boolean"}
OPTION_TYPES = {"list", "colour", "size"}


@dataclass(frozen=True)
class Option:
    code: str
    label: str


@dataclass(frozen=True)
class AttributeSpec:
    name: str
    label: str
    data_type: str
    is_required: bool
    is_variant: bool
    options: tuple[Option, ...] = ()

    def option_code(self, value: str) -> str:
        for opt in self.options:
            if value in (opt.code, opt.label):
                return opt.code
        return re.sub(r"[^A-Z0-9]", "", value.upper())


def parse_options(raw: Any) -> tuple[Option, ...]:
    if not raw:
        return ()
    opts = []
    for item in raw:
        if isinstance(item, Mapping):
            opts.append(Option(str(item["code"]), str(item.get("label", item["code"]))))
        else:
            opts.append(Option(str(item), str(item)))
    return tuple(opts)


def validate_values(specs: Sequence[AttributeSpec], values: Mapping[str, Any], variant: bool) -> dict[str, Any]:
    """Validate product-level (variant=False) or variant-level (variant=True) attribute values."""
    by_name = {s.name: s for s in specs if s.is_variant == variant}
    unknown = set(values) - set(by_name)
    if unknown and variant:
        raise DomainError(f"Unknown variant attributes: {', '.join(sorted(unknown))}", code="UNKNOWN_ATTRIBUTE")
    clean: dict[str, Any] = {k: v for k, v in values.items() if k in unknown}  # free-form extras kept
    for name, spec in by_name.items():
        value = values.get(name)
        if value in (None, ""):
            if spec.is_required:
                raise DomainError(f"{spec.label} is required", code="ATTRIBUTE_REQUIRED", field=name)
            continue
        clean[name] = _coerce(spec, value)
    return clean


def _coerce(spec: AttributeSpec, value: Any) -> Any:
    match spec.data_type:
        case "number":
            try:
                return str(Decimal(str(value)))
            except InvalidOperation as exc:
                raise DomainError(f"{spec.label} must be a number", code="INVALID_ATTRIBUTE", field=spec.name) from exc
        case "boolean":
            if not isinstance(value, bool):
                raise DomainError(f"{spec.label} must be yes or no", code="INVALID_ATTRIBUTE", field=spec.name)
            return value
        case "date":
            try:
                return date.fromisoformat(str(value)).isoformat()
            except ValueError as exc:
                raise DomainError(
                    f"{spec.label} must be a date (YYYY-MM-DD)", code="INVALID_ATTRIBUTE", field=spec.name
                ) from exc
        case "list" | "colour" | "size" if spec.options:
            if not any(str(value) in (o.code, o.label) for o in spec.options):
                raise DomainError(f"{value} is not a valid {spec.label}", code="INVALID_ATTRIBUTE", field=spec.name)
            return str(value)
    return str(value)[:500]


def variant_combinations(specs: Sequence[AttributeSpec], chosen: Mapping[str, Sequence[str]]) -> list[dict[str, str]]:
    """Cartesian product of the chosen values per variant attribute, e.g. sizes S-XXL x 3 colours."""
    variant_specs = [s for s in specs if s.is_variant]
    missing = [s.label for s in variant_specs if s.is_required and not chosen.get(s.name)]
    if missing:
        raise DomainError(f"Choose at least one value for: {', '.join(missing)}", code="VARIANT_VALUES_REQUIRED")
    axes = [(s, list(dict.fromkeys(chosen[s.name]))) for s in variant_specs if chosen.get(s.name)]
    for spec, values in axes:
        for v in values:
            _coerce(spec, v)
    if not axes:
        return [{}]
    names = [s.name for s, _ in axes]
    return [dict(zip(names, combo, strict=True)) for combo in itertools.product(*(v for _, v in axes))]
