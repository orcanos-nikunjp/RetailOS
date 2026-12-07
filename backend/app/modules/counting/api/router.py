from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import Field
from sqlalchemy.orm import Session

from app.modules.counting.application import services as svc
from app.modules.users.api.deps import approval_pin, require
from app.shared.api.schemas import ApiModel, MoneyStr, QtyStr
from app.shared.db.base import get_session
from app.shared.kernel.actor import Actor, Perm

router = APIRouter(tags=["counting"])


class ScopeIn(ApiModel):
    kind: Literal["all", "department", "category"] = "all"
    ids: list[uuid.UUID] = []


class StartIn(ApiModel):
    name: str = Field(min_length=1, max_length=120)
    scope: ScopeIn = ScopeIn()


class SessionOut(ApiModel):
    id: uuid.UUID
    name: str
    scope: dict[str, Any]
    status: str
    snapshot_at: datetime
    approved_by: str | None
    approved_at: datetime | None


class ScanIn(ApiModel):
    barcode: str | None = Field(default=None, max_length=60)
    variant_id: uuid.UUID | None = None
    qty: Decimal | None = Field(default=None, ge=0, le=100000)
    mode: Literal["ADD", "SET"] = "ADD"
    client_scan_id: str | None = Field(default=None, max_length=64)


class LineOut(ApiModel):
    id: uuid.UUID
    variant_id: uuid.UUID
    counted_qty: QtyStr
    recount: bool


class VarianceOut(ApiModel):
    line_id: uuid.UUID
    variant_id: uuid.UUID
    item_code: str
    name: str
    expected: QtyStr
    counted: QtyStr
    difference: QtyStr
    value: MoneyStr | None
    recount: bool


class RecountIn(ApiModel):
    line_ids: list[uuid.UUID] = Field(min_length=1)


@router.get("/count-sessions", response_model=list[SessionOut])
def list_sessions(
    actor: Actor = Depends(require(Perm.COUNT_RUN)), session: Session = Depends(get_session, scope="function")
) -> list[Any]:
    return svc.list_sessions(session, actor)


@router.post("/count-sessions", response_model=SessionOut, status_code=201)
def start(
    body: StartIn,
    actor: Actor = Depends(require(Perm.COUNT_RUN)),
    session: Session = Depends(get_session, scope="function"),
) -> Any:
    scope = {"kind": body.scope.kind, "ids": [str(i) for i in body.scope.ids]}
    return svc.start(session, actor, body.name, scope)


@router.get("/count-sessions/{count_id}", response_model=SessionOut)
def get_count(
    count_id: uuid.UUID,
    actor: Actor = Depends(require(Perm.COUNT_RUN)),
    session: Session = Depends(get_session, scope="function"),
) -> Any:
    return svc.get_session_for(session, actor, count_id)


@router.post("/count-sessions/{count_id}/scans", response_model=LineOut)
def scan(
    count_id: uuid.UUID,
    body: ScanIn,
    actor: Actor = Depends(require(Perm.COUNT_RUN)),
    session: Session = Depends(get_session, scope="function"),
) -> Any:
    """Several phones can scan into one session at once (CNT-02)."""
    return svc.scan(
        session,
        actor,
        count_id,
        barcode=body.barcode,
        variant_id=body.variant_id,
        quantity=body.qty,
        mode=body.mode,
        client_scan_id=body.client_scan_id,
    )


@router.get("/count-sessions/{count_id}/variance", response_model=list[VarianceOut])
def variance(
    count_id: uuid.UUID,
    only_differences: bool = False,
    actor: Actor = Depends(require(Perm.COUNT_RUN)),
    session: Session = Depends(get_session, scope="function"),
) -> list[VarianceOut]:
    rows = []
    lines = svc.variance(session, actor, count_id)
    labels = svc.item_labels(session, [line.variant_id for line, _ in lines])
    for line, v in lines:
        if only_differences and v.difference == 0:
            continue
        rows.append(
            VarianceOut(
                line_id=line.id,
                variant_id=line.variant_id,
                item_code=labels.get(line.variant_id, ("", ""))[0],
                name=labels.get(line.variant_id, ("", ""))[1],
                expected=v.expected_now,
                counted=v.counted,
                difference=v.difference,
                value=v.value if actor.can_see_cost else None,
                recount=line.recount,
            )
        )
    return rows


@router.post("/count-sessions/{count_id}:recount")
def recount(
    count_id: uuid.UUID,
    body: RecountIn,
    actor: Actor = Depends(require(Perm.COUNT_RUN)),
    session: Session = Depends(get_session, scope="function"),
) -> dict[str, int]:
    return {"flagged": svc.request_recount(session, actor, count_id, body.line_ids)}


@router.post("/count-sessions/{count_id}:approve", response_model=SessionOut)
def approve(
    count_id: uuid.UUID,
    pin: str | None = Depends(approval_pin),
    actor: Actor = Depends(require(Perm.COUNT_RUN)),
    session: Session = Depends(get_session, scope="function"),
) -> Any:
    return svc.approve(session, actor, count_id, pin)
