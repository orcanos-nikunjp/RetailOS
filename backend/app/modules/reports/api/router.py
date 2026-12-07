from __future__ import annotations

import uuid
from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse, Response
from pydantic import Field
from sqlalchemy.orm import Session

from app.modules.reports.application import services as svc
from app.modules.reports.domain.semantic import parse_plan
from app.modules.reports.infrastructure import exports
from app.modules.users.api.deps import require
from app.modules.users.application import audit
from app.shared.api.schemas import ApiModel
from app.shared.db.base import get_session
from app.shared.kernel.actor import Actor, Perm

router = APIRouter(tags=["reports"])

Format = Literal["json", "csv", "xlsx", "pdf"]
MEDIA = {
    "csv": "text/csv; charset=utf-8",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
}
# `format` picks JSON or a downloadable file; say so in the contract.
EXPORTS: dict[int | str, dict[str, Any]] = {
    200: {
        "description": "The report as JSON, or as a file when `format` is csv, xlsx or pdf",
        "content": {m.split(";")[0]: {"schema": {"type": "string", "format": "binary"}} for m in MEDIA.values()},
    }
}


def render(result: dict[str, Any], fmt: Format, session: Session, actor: Actor) -> Response:
    """JSON for the screen, or a download in CSV, Excel or PDF (RPT-07). Exports are audited."""
    if fmt == "json":
        return JSONResponse(result)
    title = str(result.get("title") or "Report")
    cols, rows = result["columns"], result["rows"]
    if fmt == "csv":
        data = exports.to_csv(cols, rows)
    elif fmt == "xlsx":
        data = exports.to_xlsx(title, cols, rows)
    else:
        data = exports.to_pdf(title, cols, rows)
    audit.record(
        session,
        actor,
        "export_report",
        "report",
        None,
        after={"title": title, "format": fmt, "rows": len(rows)},
    )
    safe = "".join(ch if ch.isalnum() else "-" for ch in title.lower()).strip("-")[:60] or "report"
    return Response(
        data, media_type=MEDIA[fmt], headers={"Content-Disposition": f'attachment; filename="{safe}.{fmt}"'}
    )


@router.get("/reports/dashboard")
def dashboard(
    actor: Actor = Depends(require(Perm.REPORTS_VIEW)),
    session: Session = Depends(get_session, scope="function"),
) -> dict[str, Any]:
    return svc.dashboard(session, actor)


@router.get("/reports/sales", responses=EXPORTS)
def sales(
    group_by: str = "day",
    date_from: date | None = None,
    date_to: date | None = None,
    format: Format = "json",
    actor: Actor = Depends(require(Perm.REPORTS_VIEW)),
    session: Session = Depends(get_session, scope="function"),
) -> Response:
    f, t = svc.default_range(date_from, date_to)
    return render(svc.sales_report(actor, group_by, f, t), format, session, actor)


@router.get("/reports/stock", responses=EXPORTS)
def stock(
    kind: str = "on_hand",
    days: int = 90,
    format: Format = "json",
    actor: Actor = Depends(require(Perm.REPORTS_VIEW)),
    session: Session = Depends(get_session, scope="function"),
) -> Response:
    return render(svc.stock_report(actor, kind, days), format, session, actor)


@router.get("/reports/gst", responses=EXPORTS)
def gst(
    kind: str = "rate_hsn",
    date_from: date | None = None,
    date_to: date | None = None,
    format: Format = "json",
    actor: Actor = Depends(require(Perm.REPORTS_VIEW, Perm.REPORTS_ALL)),
    session: Session = Depends(get_session, scope="function"),
) -> Response:
    f, t = svc.default_range(date_from, date_to)
    return render(svc.gst_report(actor, kind, f, t), format, session, actor)


@router.get("/reports/performance", responses=EXPORTS)
def performance(
    kind: str = "offers",
    date_from: date | None = None,
    date_to: date | None = None,
    format: Format = "json",
    actor: Actor = Depends(require(Perm.REPORTS_VIEW)),
    session: Session = Depends(get_session, scope="function"),
) -> Response:
    f, t = svc.default_range(date_from, date_to)
    return render(svc.performance_report(actor, kind, f, t), format, session, actor)


class AskIn(ApiModel):
    question: str = Field(min_length=3, max_length=500)


@router.post("/reports/ai")
def ask(
    body: AskIn,
    actor: Actor = Depends(require(Perm.REPORTS_VIEW, Perm.REPORTS_AI)),
    session: Session = Depends(get_session, scope="function"),
) -> dict[str, Any]:
    """Plain-language question to a report (RPT-04). The answer shows how it was understood."""
    return svc.ai_report(session, actor, body.question)


class PlanIn(ApiModel):
    plan: dict[str, Any]
    format: Format = "json"


@router.post("/reports/plan", responses=EXPORTS)
def run_plan(
    body: PlanIn,
    actor: Actor = Depends(require(Perm.REPORTS_VIEW)),
    session: Session = Depends(get_session, scope="function"),
) -> Response:
    """Re-run or export an edited plan (the user can adjust filters shown under an AI answer)."""
    return render(svc.run_plan(actor, parse_plan(body.plan)), body.format, session, actor)


class SaveIn(ApiModel):
    name: str = Field(min_length=1, max_length=120)
    question: str | None = Field(default=None, max_length=500)
    plan: dict[str, Any]
    schedule: dict[str, Any] | None = None


class SavedOut(ApiModel):
    id: uuid.UUID
    name: str
    kind: str
    question: str | None
    query_plan: dict[str, Any]
    schedule: dict[str, Any] | None


@router.get("/saved-reports", response_model=list[SavedOut])
def list_saved(
    actor: Actor = Depends(require(Perm.REPORTS_VIEW)),
    session: Session = Depends(get_session, scope="function"),
) -> list[Any]:
    return svc.list_saved(session, actor)


@router.post("/saved-reports", response_model=SavedOut, status_code=201)
def save(
    body: SaveIn,
    actor: Actor = Depends(require(Perm.REPORTS_VIEW)),
    session: Session = Depends(get_session, scope="function"),
) -> Any:
    return svc.save_report(session, actor, body.name, body.question, body.plan, body.schedule)


@router.get("/saved-reports/{report_id}/run", responses=EXPORTS)
def run_saved(
    report_id: uuid.UUID,
    format: Format = "json",
    actor: Actor = Depends(require(Perm.REPORTS_VIEW)),
    session: Session = Depends(get_session, scope="function"),
) -> Response:
    return render(svc.run_saved(session, actor, report_id), format, session, actor)
