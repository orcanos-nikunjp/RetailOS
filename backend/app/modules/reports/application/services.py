"""Standard reports, dashboard and AI text-to-report (RPT-01..07)."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.modules.ai.application import services as ai
from app.modules.ai.domain.provider import AIError, AIRequest
from app.modules.reports.domain.semantic import PLAN_SCHEMA, QueryPlan, describe_layer, interpret, parse_plan
from app.modules.reports.infrastructure import query
from app.modules.reports.infrastructure.models import SavedReport
from app.modules.users.application import audit
from app.shared.config.settings import get_settings
from app.shared.db.base import get_engine
from app.shared.kernel.actor import Actor, Perm
from app.shared.kernel.errors import DomainError, Forbidden, NotFound
from app.shared.kernel.ids import utcnow

ReportResult = dict[str, Any]


def today_local() -> date:
    return utcnow().astimezone(ZoneInfo(get_settings().timezone)).date()


def _owner(actor: Actor) -> uuid.UUID | None:
    """Row-level rule: without 'reports.all', an employee only sees their own sales."""
    return None if actor.has(Perm.REPORTS_ALL) else actor.user_id


def run_plan(actor: Actor, plan: QueryPlan) -> ReportResult:
    sql, params = query.build_sql(plan, actor.store_id, _owner(actor))
    with get_engine().connect() as conn:
        columns, rows = query.execute(conn, sql, params)
    return {
        "title": plan.title or interpret(plan),
        "interpretation": interpret(plan),
        "columns": columns,
        "rows": rows,
        "chart": plan.chart,
        "plan": _plan_dict(plan),
    }


def _plan_dict(plan: QueryPlan) -> dict[str, Any]:
    return {
        "source": plan.source,
        "metrics": list(plan.metrics),
        "dimensions": list(plan.dimensions),
        "filters": [{"field": f.field, "op": f.op, "value": f.value} for f in plan.filters],
        "date_range": {
            "from": plan.date_from.isoformat() if plan.date_from else "",
            "to": plan.date_to.isoformat() if plan.date_to else "",
        },
        "sort": {"field": plan.sort_field or "", "direction": "desc" if plan.sort_desc else "asc"},
        "limit": plan.limit,
        "chart": plan.chart,
        "title": plan.title,
    }


def _fixed(actor: Actor, title: str, sql: str, params: dict[str, Any], owner_col: str | None = None) -> ReportResult:
    """Run a fixed report query on the read-only role. SQL here is a constant; values are bound parameters."""
    params = {**params, "store_id": actor.store_id}
    owner = _owner(actor)
    if owner_col and owner:
        sql = sql.replace("WHERE ", f"WHERE {owner_col} = :owner_id AND ", 1)
        params["owner_id"] = owner
    with get_engine().connect() as conn:
        columns, rows = query.execute(conn, sql, params)
    return {"title": title, "columns": columns, "rows": rows, "chart": "table"}


SALES_GROUPS = {
    "day": "sale_date",
    "month": "sale_month",
    "department": "department",
    "category": "category",
    "item": "item_code",
    "size": "size",
    "colour": "colour",
    "employee": "cashier",
    "brand": "brand",
    "customer_type": "customer_type",
}


def sales_report(actor: Actor, group_by: str, date_from: date, date_to: date) -> ReportResult:
    if group_by == "payment_mode":
        return _fixed(
            actor,
            "Sales by payment mode",
            "SELECT mode AS payment_mode, sum(amount) AS amount, count(*) AS payments FROM reports.v_payments "
            "WHERE store_id = :store_id AND sale_date BETWEEN :f AND :t GROUP BY mode ORDER BY 2 DESC",
            {"f": date_from, "t": date_to},
            owner_col="cashier_id",
        )
    if group_by == "customer":
        if not actor.has(Perm.CUSTOMERS_VIEW):
            raise Forbidden("You can't see customer reports", code="FORBIDDEN")
        return _fixed(
            actor,
            "Sales by customer",
            "SELECT c.name AS customer, count(distinct s.invoice_id) AS bills, sum(s.net_sales) AS net_sales "
            "FROM reports.v_sales_lines s JOIN customers.customer c ON c.id = s.customer_id "
            "WHERE s.store_id = :store_id AND s.sale_date BETWEEN :f AND :t "
            "GROUP BY c.name ORDER BY 3 DESC LIMIT 500",
            {"f": date_from, "t": date_to},
            owner_col="s.cashier_id",
        )
    dim = SALES_GROUPS.get(group_by)
    if dim is None:
        raise DomainError("Unknown grouping", code="INVALID_REPORT")
    plan = parse_plan(
        {
            "source": "sales",
            "metrics": ["net_sales", "quantity", "bills", "discount", "tax"],
            "dimensions": [dim],
            "date_range": {"from": date_from.isoformat(), "to": date_to.isoformat()},
            "sort": {
                "field": dim if group_by in ("day", "month") else "net_sales",
                "direction": "asc" if group_by in ("day", "month") else "desc",
            },
            "limit": 1000,
            "chart": "line" if group_by in ("day", "month") else "bar",
            "title": f"Sales by {group_by.replace('_', ' ')}",
        }
    )
    return run_plan(actor, plan)


def stock_report(actor: Actor, kind: str, days: int = 90) -> ReportResult:
    base = (
        "SELECT item_code, product_name, department, category, size, colour, on_hand, "
        "on_hand * cost_price AS value_at_cost, on_hand * selling_price AS value_at_price, "
        "last_sale_at, last_receipt_at FROM reports.v_stock WHERE store_id = :store_id"
    )
    match kind:
        case "on_hand":
            return _fixed(actor, "Stock on hand", base + " AND on_hand <> 0 ORDER BY item_code LIMIT 10000", {})
        case "slow_moving":
            return _fixed(
                actor,
                f"Slow-moving stock (no sale in {days} days)",
                base
                + " AND on_hand > 0 AND last_sale_at IS NOT NULL AND last_sale_at < now() - make_interval(days => :d) "
                "ORDER BY last_sale_at LIMIT 10000",
                {"d": days},
            )
        case "dead":
            return _fixed(
                actor,
                "Dead stock (never sold)",
                base + " AND on_hand > 0 AND last_sale_at IS NULL ORDER BY last_receipt_at LIMIT 10000",
                {},
            )
        case "ageing":
            return _fixed(
                actor,
                "Stock ageing by last receipt",
                "SELECT CASE WHEN last_receipt_at IS NULL THEN 'unknown' "
                "WHEN last_receipt_at > now() - interval '30 days' THEN '0-30 days' "
                "WHEN last_receipt_at > now() - interval '90 days' THEN '31-90 days' "
                "WHEN last_receipt_at > now() - interval '180 days' THEN '91-180 days' ELSE '180+ days' END AS age, "
                "sum(on_hand) AS units, sum(on_hand * cost_price) AS value_at_cost "
                "FROM reports.v_stock WHERE store_id = :store_id AND on_hand > 0 GROUP BY 1 ORDER BY 1",
                {},
            )
        case "low":
            return _fixed(
                actor,
                "Low stock",
                base + " AND reorder_level > 0 AND on_hand <= reorder_level ORDER BY on_hand LIMIT 10000",
                {},
            )
    raise DomainError("Unknown stock report", code="INVALID_REPORT")


def gst_report(actor: Actor, kind: str, date_from: date, date_to: date) -> ReportResult:
    """GST summaries in a shape ready for GSTR-1: rate/HSN, B2B vs B2C, B2B invoice list (RPT-04)."""
    p = {"f": date_from, "t": date_to}
    match kind:
        case "rate_hsn":
            return _fixed(
                actor,
                "GST by rate and HSN",
                "SELECT hsn, gst_rate, sum(qty) AS quantity, sum(taxable_value) AS taxable_value, "
                "sum(cgst) AS cgst, sum(sgst) AS sgst, sum(igst) AS igst, sum(net_sales) AS total_value "
                "FROM reports.v_sales_lines WHERE store_id = :store_id AND sale_date BETWEEN :f AND :t "
                "GROUP BY hsn, gst_rate ORDER BY gst_rate, hsn",
                p,
            )
        case "b2b_b2c":
            return _fixed(
                actor,
                "B2B and B2C supplies",
                "SELECT CASE WHEN customer_type = 'B2B' THEN 'B2B' ELSE 'B2C' END AS supply_type, gst_rate, "
                "sum(taxable_value) AS taxable_value, sum(cgst) AS cgst, sum(sgst) AS sgst, sum(igst) AS igst "
                "FROM reports.v_sales_lines WHERE store_id = :store_id AND sale_date BETWEEN :f AND :t "
                "GROUP BY 1, gst_rate ORDER BY 1, gst_rate",
                p,
            )
        case "b2b_invoices":
            return _fixed(
                actor,
                "B2B invoices (GSTR-1 table 4)",
                "SELECT customer_gstin, number, sale_date, grand_total, place_of_supply, taxable_total, tax_total "
                "FROM reports.v_invoices WHERE store_id = :store_id AND status = 'PAID' AND supply_type = 'B2B' "
                "AND sale_date BETWEEN :f AND :t ORDER BY sale_date, number",
                p,
            )
        case "credit_notes":
            return _fixed(
                actor,
                "Credit notes (GSTR-1 table 9B)",
                "SELECT number, return_date, invoice_number, gst_rate, sum(taxable_value) AS taxable_value, "
                "sum(cgst) AS cgst, sum(sgst) AS sgst, sum(igst) AS igst FROM reports.v_returns "
                "WHERE store_id = :store_id AND return_date BETWEEN :f AND :t "
                "GROUP BY number, return_date, invoice_number, gst_rate ORDER BY return_date",
                p,
            )
    raise DomainError("Unknown GST report", code="INVALID_REPORT")


def performance_report(actor: Actor, kind: str, date_from: date, date_to: date) -> ReportResult:
    p = {"f": date_from, "t": date_to}
    match kind:
        case "offers":
            return _fixed(
                actor,
                "Offer performance",
                "SELECT offer_name, offer_type, count(*) AS uses, sum(amount) AS discount_given, "
                "sum(invoice_total) AS sales_with_offer FROM reports.v_offer_redemptions "
                "WHERE store_id = :store_id AND redeemed_on BETWEEN :f AND :t "
                "GROUP BY offer_name, offer_type ORDER BY 4 DESC",
                p,
            )
        case "discounts":
            return _fixed(
                actor,
                "Discounts given",
                "SELECT cashier_name, sum(manual_discount) AS line_discounts, sum(offer_discount) AS offer_discounts, "
                "sum(bill_discount) AS bill_discounts, sum(discount) AS total_discount, sum(gross) AS gross_sales "
                "FROM reports.v_sales_lines WHERE store_id = :store_id AND sale_date BETWEEN :f AND :t "
                "GROUP BY cashier_name ORDER BY 5 DESC",
                p,
                owner_col="cashier_id",
            )
        case "returns":
            return _fixed(
                actor,
                "Returns",
                "SELECT number, return_date, invoice_number, item_code, product_name, qty, amount, reason, "
                "refund_mode, approved_by FROM reports.v_returns WHERE store_id = :store_id "
                "AND return_date BETWEEN :f AND :t ORDER BY return_date DESC",
                p,
                owner_col="cashier_id",
            )
        case "cancelled":
            return _fixed(
                actor,
                "Cancelled bills",
                "SELECT number, sale_date, cashier_name, grand_total, cancelled_by, cancel_reason, cancelled_at "
                "FROM reports.v_invoices WHERE store_id = :store_id AND status = 'CANCELLED' "
                "AND sale_date BETWEEN :f AND :t ORDER BY cancelled_at DESC",
                p,
                owner_col="cashier_id",
            )
        case "employees":
            if not actor.has(Perm.REPORTS_ALL):
                raise Forbidden("You can only see your own sales", code="FORBIDDEN")
            return _fixed(
                actor,
                "Sales by employee",
                "SELECT cashier_name, count(distinct invoice_id) AS bills, sum(qty) AS quantity, "
                "sum(net_sales) AS net_sales FROM reports.v_sales_lines WHERE store_id = :store_id "
                "AND sale_date BETWEEN :f AND :t GROUP BY cashier_name ORDER BY 4 DESC",
                p,
            )
    raise DomainError("Unknown report", code="INVALID_REPORT")


def dashboard(session: Session, actor: Actor) -> dict[str, Any]:
    """Today's numbers plus alerts (RPT-01)."""
    from app.modules.feedback.application.services import open_low_ratings
    from app.modules.messaging.application.services import queue_status
    from app.modules.settings.application.backups import latest_status

    today = today_local()
    owner = _owner(actor)
    owner_sql = " AND cashier_id = :owner_id" if owner else ""
    params = {"store_id": actor.store_id, "d": today, "owner_id": owner}
    totals = session.execute(
        text(
            "SELECT coalesce(sum(grand_total), 0), count(*) FROM reports.v_invoices "
            f"WHERE store_id = :store_id AND status = 'PAID' AND sale_date = :d{owner_sql}"
        ),
        params,
    ).one()
    top = session.execute(
        text(
            "SELECT item_code, product_name, sum(qty) AS qty, sum(net_sales) AS net FROM reports.v_sales_lines "
            f"WHERE store_id = :store_id AND sale_date = :d{owner_sql} GROUP BY item_code, product_name "
            "ORDER BY 3 DESC LIMIT 5"
        ),
        params,
    ).all()
    modes = session.execute(
        text(
            "SELECT mode, sum(amount) FROM reports.v_payments "
            f"WHERE store_id = :store_id AND sale_date = :d{owner_sql} "
            "GROUP BY mode ORDER BY 2 DESC"
        ),
        params,
    ).all()
    low = session.execute(
        text(
            "SELECT item_code, product_name, on_hand, reorder_level FROM reports.v_stock WHERE store_id = :store_id "
            "AND reorder_level > 0 AND on_hand <= reorder_level ORDER BY on_hand LIMIT 10"
        ),
        params,
    ).all()
    sales, bills = totals
    result: dict[str, Any] = {
        "date": today.isoformat(),
        "sales": f"{sales:.2f}",
        "bills": int(bills),
        "averageBill": f"{(sales / bills if bills else 0):.2f}",
        "topItems": [{"itemCode": r[0], "name": r[1], "qty": str(r[2]), "netSales": f"{r[3]:.2f}"} for r in top],
        "paymentModes": [{"mode": r[0], "amount": f"{r[1]:.2f}"} for r in modes],
        "lowStock": [{"itemCode": r[0], "name": r[1], "onHand": str(r[2]), "reorderLevel": str(r[3])} for r in low],
    }
    if actor.has(Perm.FEEDBACK_VIEW):
        result["lowRatingFeedback"] = open_low_ratings(session)
    if actor.has(Perm.SETTINGS_MANAGE):
        result["backup"] = latest_status(session)
        result["messageQueue"] = queue_status(session)
        result["ai"] = ai.status(session)
    return result


# ---------- AI text-to-report ----------

PLANNER_SYSTEM = (
    "You turn a shop owner's question into a JSON query plan over the semantic layer below. "
    "Use only the listed sources, metrics and dimensions. Resolve relative dates against today. "
    "Use an empty string for date_range values or sort field when not needed. Pick the chart that fits: "
    "line for trends over time, bar for comparisons, pie for shares of a small set, table otherwise.\n\n"
)


def ai_report(session: Session, actor: Actor, question: str) -> ReportResult:
    """Question -> validated plan -> SQL built by us -> result. The model never touches the database."""
    question = question.strip()
    if not 3 <= len(question) <= 500:
        raise DomainError("Ask a question of 3 to 500 characters", code="INVALID_QUESTION")
    request = AIRequest(
        feature="report_plan",
        system=PLANNER_SYSTEM + describe_layer(),
        text=f"Today is {today_local().isoformat()}. Question: {question}",
        schema=PLAN_SCHEMA,
    )

    def validate(data: Any) -> dict[str, Any]:
        try:
            parse_plan(data)
        except DomainError as exc:
            raise AIError(exc.message, code="AI_INVALID_OUTPUT") from exc
        return dict(data)

    plan = parse_plan(ai.run(session, actor, request, validate))
    if plan.source == "customers" and not actor.has(Perm.CUSTOMERS_VIEW):
        raise Forbidden("You can't see customer data", code="FORBIDDEN")
    result = run_plan(actor, plan)
    result["question"] = question
    audit.record(session, actor, "ai_report", "report", None, after={"question": question, "plan": result["plan"]})
    return result


# ---------- saved reports ----------


def save_report(
    session: Session,
    actor: Actor,
    name: str,
    question: str | None,
    plan: dict[str, Any],
    schedule: dict[str, Any] | None,
) -> SavedReport:
    parse_plan(plan)
    rep = SavedReport(
        name=name,
        kind="AI" if question else "STANDARD",
        question=question,
        query_plan=plan,
        owner_id=actor.user_id,
        schedule=schedule,
        created_by=actor.user_id,
    )
    session.add(rep)
    session.flush()
    return rep


def list_saved(session: Session, actor: Actor) -> list[SavedReport]:
    return list(
        session.scalars(select(SavedReport).where(SavedReport.owner_id == actor.user_id).order_by(SavedReport.name))
    )


def run_saved(session: Session, actor: Actor, report_id: uuid.UUID) -> ReportResult:
    rep = session.get(SavedReport, report_id)
    if rep is None or rep.owner_id != actor.user_id:
        raise NotFound("Saved report not found", code="REPORT_NOT_FOUND")
    return run_plan(actor, parse_plan(rep.query_plan))


def default_range(date_from: date | None, date_to: date | None) -> tuple[date, date]:
    today = today_local()
    return date_from or today.replace(day=1), date_to or today


def month_ago() -> date:
    return today_local() - timedelta(days=30)
