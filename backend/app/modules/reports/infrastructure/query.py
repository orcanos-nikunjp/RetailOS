"""Builds parameterised SQL from a validated QueryPlan and runs it on a read-only role with a timeout."""

from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.engine import Connection

from app.modules.reports.domain.semantic import SOURCES, QueryPlan

READ_ONLY_ROLE = "retailos_reporter"
STATEMENT_TIMEOUT_MS = 10_000


def build_sql(plan: QueryPlan, store_id: uuid.UUID, owner_id: uuid.UUID | None) -> tuple[str, dict[str, Any]]:
    """Every identifier comes from the semantic layer; every value is a bound parameter."""
    src = SOURCES[plan.source]
    params: dict[str, Any] = {}
    select_parts = [f'{src.dimensions[d].column} AS "{d}"' for d in plan.dimensions]
    select_parts += [f'{src.metrics[m].expression} AS "{m}"' for m in plan.metrics]
    where = ["1=1"]
    if plan.source != "customers":
        where.append("store_id = :store_id")
        params["store_id"] = store_id
    if owner_id is not None and src.owner_column:
        where.append(f"{src.owner_column} = :owner_id")
        params["owner_id"] = owner_id
    if src.date_column and plan.date_from:
        where.append(f"{src.date_column} >= :date_from")
        params["date_from"] = plan.date_from
    if src.date_column and plan.date_to:
        where.append(f"{src.date_column} < :date_to")
        params["date_to"] = plan.date_to + timedelta(days=1)
    for i, f in enumerate(plan.filters):
        col, key = src.dimensions[f.field].column, f"f{i}"
        match f.op:
            case "eq":
                where.append(f"lower(({col})::text) = lower(:{key})")
                params[key] = str(f.value)
            case "neq":
                where.append(f"lower(({col})::text) <> lower(:{key})")
                params[key] = str(f.value)
            case "in":
                where.append(f"lower(({col})::text) IN :{key}")
                params[key] = tuple(str(v).lower() for v in f.value)
            case "gte":
                where.append(f"({col}) >= :{key}")
                params[key] = f.value
            case "lte":
                where.append(f"({col}) <= :{key}")
                params[key] = f.value
            case "contains":
                where.append(f"({col})::text ILIKE :{key}")
                params[key] = f"%{f.value}%"
    sql = f"SELECT {', '.join(select_parts)} FROM {src.view} WHERE {' AND '.join(where)}"
    if plan.dimensions:
        sql += " GROUP BY " + ", ".join(str(i + 1) for i in range(len(plan.dimensions)))
    order = plan.sort_field or (plan.metrics[0] if plan.dimensions else None)
    if order:
        sql += f' ORDER BY "{order}" {"DESC" if plan.sort_desc else "ASC"} NULLS LAST'
    sql += " LIMIT :row_limit"
    params["row_limit"] = plan.limit
    return sql, params


def execute(conn: Connection, sql: str, params: dict[str, Any]) -> tuple[list[str], list[list[Any]]]:
    """Run inside its own transaction as the read-only role with a 10 s statement timeout."""
    stmt = text(sql)
    for key, value in params.items():
        if isinstance(value, tuple):
            stmt = stmt.bindparams(bindparam(key, expanding=True))
    with conn.begin():
        conn.execute(text(f"SET LOCAL ROLE {READ_ONLY_ROLE}"))
        conn.execute(text(f"SET LOCAL statement_timeout = {STATEMENT_TIMEOUT_MS}"))
        result = conn.execute(stmt, {k: list(v) if isinstance(v, tuple) else v for k, v in params.items()})
        columns = list(result.keys())
        rows = [[_plain(v) for v in row] for row in result]
    return columns, rows


def _plain(value: Any) -> Any:
    if isinstance(value, Decimal):
        exponent = value.as_tuple().exponent
        return str(value.quantize(Decimal("0.01"))) if isinstance(exponent, int) and exponent < -2 else str(value)
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value
