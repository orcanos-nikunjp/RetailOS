"""Reporting semantic layer: approved read-only views, dimensions and metric definitions (RPT-06 safe design).

The AI model only ever sees this description and returns a query plan; the plan is validated here and
the backend builds parameterised SQL itself. No free SQL from the model is ever executed.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app.shared.kernel.errors import DomainError

MAX_ROWS = 10_000
CHARTS = {"bar", "line", "pie", "table"}
OPS = {"eq", "neq", "in", "gte", "lte", "contains"}


@dataclass(frozen=True)
class Dimension:
    name: str
    column: str  # SQL expression over the view's columns; fixed here, never from input
    description: str


@dataclass(frozen=True)
class Metric:
    name: str
    expression: str
    description: str


@dataclass(frozen=True)
class Source:
    name: str
    view: str
    date_column: str | None
    dimensions: dict[str, Dimension]
    metrics: dict[str, Metric]
    owner_column: str | None = None  # row-level rule: employees see only their own rows
    personal: bool = False  # never summarised by AI when True


def _dims(*items: tuple[str, str, str]) -> dict[str, Dimension]:
    return {n: Dimension(n, c, d) for n, c, d in items}


def _mets(*items: tuple[str, str, str]) -> dict[str, Metric]:
    return {n: Metric(n, e, d) for n, e, d in items}


SALES = Source(
    "sales",
    "reports.v_sales_lines",
    "sale_date",
    _dims(
        ("sale_date", "sale_date", "Day of sale"),
        ("sale_month", "date_trunc('month', sale_date)::date", "Month of sale"),
        ("weekday", "trim(to_char(sale_date, 'Day'))", "Day of week"),
        ("department", "department", "Department, e.g. Men, Women, Kids"),
        ("category", "category", "Category, e.g. Shirts"),
        ("brand", "brand", "Brand"),
        ("item_code", "item_code", "Variant item code"),
        ("product_name", "product_name", "Product name"),
        ("size", "size", "Size or pack size"),
        ("colour", "colour", "Colour"),
        ("cashier", "cashier_name", "Employee who billed"),
        ("hsn", "hsn", "HSN code"),
        ("gst_rate", "gst_rate", "GST rate %"),
        ("customer_type", "customer_type", "WALK_IN, REGISTERED or B2B"),
    ),
    _mets(
        ("net_sales", "sum(net_sales)", "Amount paid by customers incl. GST, after discounts"),
        ("quantity", "sum(qty)", "Units sold"),
        ("bills", "count(distinct invoice_id)", "Number of bills"),
        (
            "average_bill",
            "round(sum(net_sales) / nullif(count(distinct invoice_id), 0), 2)",
            "Net sales per bill",
        ),
        ("discount", "sum(discount)", "All discounts given"),
        ("tax", "sum(tax)", "GST collected"),
        ("taxable_value", "sum(taxable_value)", "Sales excluding GST"),
        ("margin", "sum(taxable_value - cost)", "Taxable value minus cost price"),
    ),
    owner_column="cashier_id",
)

STOCK = Source(
    "stock",
    "reports.v_stock",
    None,
    _dims(
        ("department", "department", "Department"),
        ("category", "category", "Category"),
        ("brand", "brand", "Brand"),
        ("item_code", "item_code", "Variant item code"),
        ("product_name", "product_name", "Product name"),
        ("size", "size", "Size"),
        ("colour", "colour", "Colour"),
    ),
    _mets(
        ("on_hand", "sum(on_hand)", "Units in stock"),
        ("stock_value_cost", "sum(on_hand * cost_price)", "Stock value at cost"),
        ("stock_value_price", "sum(on_hand * selling_price)", "Stock value at selling price"),
        ("items", "count(*)", "Number of variants"),
    ),
)

CUSTOMERS = Source(
    "customers",
    "reports.v_customers_summary",
    "first_seen",
    _dims(
        ("gender", "gender", "Gender"),
        ("source", "source", "How the customer joined"),
        ("first_month", "date_trunc('month', first_seen)::date", "Month the customer joined"),
    ),
    _mets(
        ("customers", "count(*)", "Number of customers"),
        ("total_spend", "sum(total_spend)", "Lifetime spend"),
        ("average_spend", "round(avg(total_spend), 2)", "Average lifetime spend"),
        ("visits", "sum(visits)", "Number of visits"),
    ),
    personal=True,
)

SOURCES: dict[str, Source] = {s.name: s for s in (SALES, STOCK, CUSTOMERS)}


@dataclass(frozen=True)
class Filter:
    field: str
    op: str
    value: Any


@dataclass(frozen=True)
class QueryPlan:
    source: str
    metrics: tuple[str, ...]
    dimensions: tuple[str, ...] = ()
    filters: tuple[Filter, ...] = ()
    date_from: date | None = None
    date_to: date | None = None
    sort_field: str | None = None
    sort_desc: bool = True
    limit: int = 100
    chart: str = "table"
    title: str = ""
    extra: Mapping[str, Any] = field(default_factory=dict)


def describe_layer() -> str:
    """Text given to the AI model: views, dimensions and metric definitions only (no data, no PII)."""
    lines = []
    for s in SOURCES.values():
        lines.append(f"Source '{s.name}'" + (f" (date field: {s.date_column})" if s.date_column else ""))
        lines += [f"  dimension {d.name}: {d.description}" for d in s.dimensions.values()]
        lines += [f"  metric {m.name}: {m.description}" for m in s.metrics.values()]
    return "\n".join(lines)


def parse_plan(data: Mapping[str, Any]) -> QueryPlan:
    """Validate a plan (from the AI or a standard report) against the semantic layer."""
    source = SOURCES.get(str(data.get("source", "")))
    if source is None:
        raise DomainError("Unknown data source in the report plan", code="INVALID_PLAN")
    metrics = tuple(str(m) for m in data.get("metrics") or [])
    dims = tuple(str(d) for d in data.get("dimensions") or [])
    if not metrics or any(m not in source.metrics for m in metrics):
        raise DomainError("Report plan uses an unknown metric", code="INVALID_PLAN")
    if len(dims) > 3 or any(d not in source.dimensions for d in dims):
        raise DomainError("Report plan uses an unknown dimension", code="INVALID_PLAN")
    filters = []
    for f in data.get("filters") or []:
        fld, op = str(f.get("field", "")), str(f.get("op", "eq"))
        if fld not in source.dimensions or op not in OPS:
            raise DomainError("Report plan has an invalid filter", code="INVALID_PLAN")
        value = f.get("value")
        if op == "in" and not isinstance(value, list):
            raise DomainError("'in' filter needs a list", code="INVALID_PLAN")
        if isinstance(value, list) and len(value) > 100:
            raise DomainError("Too many filter values", code="INVALID_PLAN")
        filters.append(Filter(fld, op, value))
    dr = data.get("date_range") or {}
    try:
        dfrom = date.fromisoformat(dr["from"]) if dr.get("from") else None
        dto = date.fromisoformat(dr["to"]) if dr.get("to") else None
    except (TypeError, ValueError) as exc:
        raise DomainError("Report plan has an invalid date", code="INVALID_PLAN") from exc
    if dfrom and dto and dto < dfrom:
        raise DomainError("Report end date is before the start date", code="INVALID_PLAN")
    sort = data.get("sort") or {}
    sort_field = sort.get("field")
    if sort_field and sort_field not in metrics and sort_field not in dims:
        raise DomainError("Report plan sorts by a field it doesn't return", code="INVALID_PLAN")
    chart = str(data.get("chart", "table"))
    if chart not in CHARTS:
        chart = "table"
    limit = int(data.get("limit") or 100)
    return QueryPlan(
        source.name,
        metrics,
        dims,
        tuple(filters),
        dfrom,
        dto,
        sort_field,
        str(sort.get("direction", "desc")).lower() != "asc",
        max(1, min(limit, MAX_ROWS)),
        chart,
        str(data.get("title", ""))[:200],
    )


def interpret(plan: QueryPlan) -> str:
    """Human-readable restatement shown above the result so the user can confirm it (RPT-06 rule 5)."""
    src = SOURCES[plan.source]
    parts = [", ".join(src.metrics[m].description.split(",")[0].lower() for m in plan.metrics)]
    if plan.dimensions:
        parts.append("by " + ", ".join(plan.dimensions).replace("_", " "))
    for f in plan.filters:
        value = ", ".join(map(str, f.value)) if isinstance(f.value, list) else str(f.value)
        parts.append(f"{f.field.replace('_', ' ')} {f.op} {value}")
    if plan.date_from or plan.date_to:
        parts.append(f"{plan.date_from or '...'} to {plan.date_to or '...'}")
    if plan.sort_field:
        parts.append(f"{'top' if plan.sort_desc else 'bottom'} {plan.limit} by {plan.sort_field.replace('_', ' ')}")
    return "Showing: " + "; ".join(parts)


PLAN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "source": {"type": "string", "enum": list(SOURCES)},
        "metrics": {"type": "array", "items": {"type": "string"}},
        "dimensions": {"type": "array", "items": {"type": "string"}},
        "filters": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "field": {"type": "string"},
                    "op": {"type": "string", "enum": sorted(OPS)},
                    "value": {
                        "anyOf": [
                            {"type": "string"},
                            {"type": "number"},
                            {"type": "array", "items": {"type": "string"}},
                        ]
                    },
                },
                "required": ["field", "op", "value"],
                "additionalProperties": False,
            },
        },
        "date_range": {
            "type": "object",
            "properties": {"from": {"type": "string"}, "to": {"type": "string"}},
            "required": ["from", "to"],
            "additionalProperties": False,
        },
        "sort": {
            "type": "object",
            "properties": {
                "field": {"type": "string"},
                "direction": {"type": "string", "enum": ["asc", "desc"]},
            },
            "required": ["field", "direction"],
            "additionalProperties": False,
        },
        "limit": {"type": "integer"},
        "chart": {"type": "string", "enum": sorted(CHARTS)},
        "title": {"type": "string"},
    },
    "required": [
        "source",
        "metrics",
        "dimensions",
        "filters",
        "date_range",
        "sort",
        "limit",
        "chart",
        "title",
    ],
    "additionalProperties": False,
}
