"""Configurable item codes (e.g. M-SHT-00123-L-BLU). The format comes from the business profile."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.shared.kernel.errors import DomainError

SEGMENT_TYPES = {"department", "category", "sequence", "attribute", "store", "year", "literal"}
CODE_CHARS = re.compile(r"[^A-Z0-9]")


@dataclass(frozen=True)
class Segment:
    type: str
    name: str | None = None  # attribute name, or literal value
    length: int | None = None


@dataclass(frozen=True)
class CodeFormat:
    separator: str
    segments: tuple[Segment, ...]

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> CodeFormat:
        segments = tuple(Segment(s["type"], s.get("name"), s.get("length")) for s in data.get("segments", []))
        fmt = cls(str(data.get("separator", "-")), segments)
        fmt.validate()
        return fmt

    def validate(self) -> None:
        if len(self.separator) > 1 or (self.separator and self.separator.isalnum()):
            raise DomainError("Separator must be one non-alphanumeric character or empty", code="INVALID_CODE_FORMAT")
        types = [s.type for s in self.segments]
        if any(t not in SEGMENT_TYPES for t in types):
            raise DomainError("Unknown segment type in code format", code="INVALID_CODE_FORMAT")
        if types.count("sequence") != 1:
            raise DomainError("Code format needs exactly one sequence segment", code="INVALID_CODE_FORMAT")
        for s in self.segments:
            if s.type in ("attribute", "literal") and not s.name:
                raise DomainError(f"{s.type} segment needs a name", code="INVALID_CODE_FORMAT")
            if s.length is not None and not 1 <= s.length <= 12:
                raise DomainError("Segment length must be 1-12", code="INVALID_CODE_FORMAT")

    @property
    def sequence_index(self) -> int:
        return next(i for i, s in enumerate(self.segments) if s.type == "sequence")

    @property
    def variant_attribute_names(self) -> list[str]:
        return [s.name for s in self.segments[self.sequence_index + 1 :] if s.type == "attribute" and s.name]


@dataclass(frozen=True)
class CodeContext:
    department_code: str
    category_code: str
    store_code: str = ""
    year: int = 0
    attributes: Mapping[str, str] = field(default_factory=dict)  # attribute name -> option code


class SequenceSource(Protocol):
    """Port: hands out the next never-reused number for a key (backed by a DB row lock)."""

    def next_value(self, key: str) -> int: ...


def _clean(value: str, length: int | None) -> str:
    code = CODE_CHARS.sub("", value.upper())
    return code[:length] if length else code


class SegmentCodeGenerator:
    """Default ItemCodeGenerator: builds codes from the profile's segments."""

    def __init__(self, fmt: CodeFormat) -> None:
        self.fmt = fmt

    def _render(self, seg: Segment, ctx: CodeContext) -> str:
        match seg.type:
            case "department":
                return _clean(ctx.department_code, seg.length)
            case "category":
                return _clean(ctx.category_code, seg.length)
            case "store":
                return _clean(ctx.store_code, seg.length)
            case "year":
                return str(ctx.year)[-(seg.length or 2) :]
            case "literal":
                return _clean(seg.name or "", seg.length)
            case "attribute":
                return _clean(ctx.attributes.get(seg.name or "", ""), seg.length)
        raise DomainError(f"Cannot render segment {seg.type}", code="INVALID_CODE_FORMAT")

    def _join(self, parts: list[str]) -> str:
        return self.fmt.separator.join(p for p in parts if p)

    def sequence_key(self, ctx: CodeContext) -> str:
        """Running numbers are kept per prefix (e.g. per department + category)."""
        return self._join([self._render(s, ctx) for s in self.fmt.segments[: self.fmt.sequence_index]]) or "_"

    def style_code(self, ctx: CodeContext, sequence: int) -> str:
        seq_seg = self.fmt.segments[self.fmt.sequence_index]
        prefix = [self._render(s, ctx) for s in self.fmt.segments[: self.fmt.sequence_index]]
        return self._join([*prefix, str(sequence).zfill(seq_seg.length or 5)])

    def item_code(self, style_code: str, ctx: CodeContext) -> str:
        suffix = [self._render(s, ctx) for s in self.fmt.segments[self.fmt.sequence_index + 1 :]]
        return self._join([style_code, *suffix])

    def new_style_code(self, ctx: CodeContext, sequences: SequenceSource) -> str:
        return self.style_code(ctx, sequences.next_value(self.sequence_key(ctx)))
