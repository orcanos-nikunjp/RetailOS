"""Stock count use cases (CNT-01..05): start with snapshot, multi-user scans, variance, recount, approve."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.catalogue.application import services as catalogue
from app.modules.counting.domain.variance import VarianceLine
from app.modules.counting.infrastructure.models import CountLine, CountScan, CountSession
from app.modules.inventory.application import services as inventory
from app.modules.inventory.domain.ledger import MovementType
from app.modules.users.application import audit
from app.modules.users.application.services import authorize
from app.shared.kernel.actor import Actor, Perm
from app.shared.kernel.errors import DomainError, NotFound
from app.shared.kernel.ids import utcnow
from app.shared.kernel.money import ZERO, qty

SCOPES = {"all", "department", "category"}


def get_session_for(session: Session, actor: Actor, count_id: uuid.UUID, lock: bool = False) -> CountSession:
    stmt = select(CountSession).where(CountSession.id == count_id)
    if lock:
        stmt = stmt.with_for_update()
    cs = session.scalars(stmt).one_or_none()
    if cs is None or cs.store_id != actor.store_id:
        raise NotFound("Count session not found", code="COUNT_NOT_FOUND")
    return cs


def start(session: Session, actor: Actor, name: str, scope: dict[str, Any]) -> CountSession:
    kind = scope.get("kind", "all")
    if kind not in SCOPES:
        raise DomainError("Scope must be all, department or category", code="INVALID_SCOPE")
    ids = [uuid.UUID(str(i)) for i in scope.get("ids", [])]
    if kind != "all" and not ids:
        raise DomainError("Choose at least one department or category", code="INVALID_SCOPE")
    variants = catalogue.variants_in_scope(session, kind, ids)
    cs = CountSession(
        store_id=actor.store_id,
        name=name,
        scope={"kind": kind, "ids": [str(i) for i in ids]},
        snapshot_at=utcnow(),
        created_by=actor.user_id,
    )
    balances = inventory.on_hand(session, actor.store_id, [v.id for v in variants])
    cs.lines = [CountLine(variant_id=v.id, expected_qty=balances[v.id], unit_cost=v.cost_price) for v in variants]
    session.add(cs)
    session.flush()
    audit.record(session, actor, "start", "count_session", cs.id, after={"name": name, "lines": len(cs.lines)})
    return cs


def scan(
    session: Session,
    actor: Actor,
    count_id: uuid.UUID,
    *,
    barcode: str | None,
    variant_id: uuid.UUID | None,
    quantity: Decimal | None,
    mode: str,
    client_scan_id: str | None,
) -> CountLine:
    """Each scan adds 1 (or the typed quantity); mode SET replaces the count for a recount (CNT-02)."""
    cs = get_session_for(session, actor, count_id)
    if cs.status != "OPEN":
        raise DomainError("This count is closed", code="COUNT_CLOSED")
    if mode not in ("ADD", "SET"):
        raise DomainError("Mode must be ADD or SET", code="INVALID_MODE")
    if client_scan_id and session.scalar(
        select(CountScan.id).where(CountScan.session_id == cs.id, CountScan.client_scan_id == client_scan_id)
    ):
        line = session.scalar(
            select(CountLine)
            .join(CountScan, CountScan.variant_id == CountLine.variant_id)
            .where(CountScan.client_scan_id == client_scan_id, CountLine.session_id == cs.id)
        )
        if line is not None:
            return line
    if barcode:
        variant = catalogue.find_by_barcode(session, barcode)
        if variant is None:
            raise NotFound("Unknown barcode", code="ITEM_NOT_FOUND", barcode=barcode)
        variant_id = variant.id
    if variant_id is None:
        raise DomainError("Scan a barcode or choose an item", code="ITEM_REQUIRED")
    q = qty(quantity if quantity is not None else Decimal("1"))
    if q < 0 or (mode == "ADD" and q == 0):
        raise DomainError("Quantity must be positive", code="INVALID_QUANTITY")
    line = session.scalars(
        select(CountLine).where(CountLine.session_id == cs.id, CountLine.variant_id == variant_id).with_for_update()
    ).one_or_none()
    if line is None:
        variant = catalogue.get_variant(session, variant_id)
        current = inventory.on_hand(session, cs.store_id, [variant_id])[variant_id]
        since = inventory.movements_since(session, cs.store_id, [variant_id], cs.snapshot_at).get(variant_id, ZERO)
        line = CountLine(
            session_id=cs.id,
            variant_id=variant_id,
            expected_qty=current - since,
            unit_cost=variant.cost_price,
        )
        session.add(line)
    line.counted_qty = q if mode == "SET" else Decimal(line.counted_qty or 0) + q
    if mode == "SET":
        line.recount = False
    session.add(
        CountScan(
            session_id=cs.id,
            variant_id=variant_id,
            qty=q,
            mode=mode,
            client_scan_id=client_scan_id,
            user_id=actor.user_id,
        )
    )
    session.flush()
    return line


def variance(session: Session, actor: Actor, count_id: uuid.UUID) -> list[tuple[CountLine, VarianceLine]]:
    cs = get_session_for(session, actor, count_id)
    ids = [ln.variant_id for ln in cs.lines]
    since = (
        inventory.movements_since(session, cs.store_id, ids, cs.snapshot_at, exclude_types=(MovementType.COUNT.value,))
        if cs.status == "OPEN"
        else {}
    )
    return [
        (
            ln,
            VarianceLine(
                Decimal(ln.expected_qty),
                since.get(ln.variant_id, ZERO),
                Decimal(ln.counted_qty),
                Decimal(ln.unit_cost),
            ),
        )
        for ln in cs.lines
    ]


def item_labels(session: Session, variant_ids: list[uuid.UUID]) -> dict[uuid.UUID, tuple[str, str]]:
    return catalogue.item_labels(session, variant_ids)


def request_recount(session: Session, actor: Actor, count_id: uuid.UUID, line_ids: list[uuid.UUID]) -> int:
    cs = get_session_for(session, actor, count_id)
    if cs.status != "OPEN":
        raise DomainError("This count is closed", code="COUNT_CLOSED")
    n = 0
    for ln in cs.lines:
        if ln.id in line_ids:
            ln.recount, n = True, n + 1
    return n


def approve(session: Session, actor: Actor, count_id: uuid.UUID, pin: str | None) -> CountSession:
    """Admin approves; each difference posts a COUNT movement so the ledger matches the shelf (CNT-05)."""
    approver = authorize(session, actor, Perm.COUNT_APPROVE, pin)
    cs = get_session_for(session, actor, count_id, lock=True)
    if cs.status != "OPEN":
        raise DomainError("This count is already closed", code="COUNT_CLOSED")
    if any(ln.recount for ln in cs.lines):
        raise DomainError("Some lines are waiting for a recount", code="RECOUNT_PENDING")
    posted = 0
    for line, var in variance(session, actor, count_id):
        diff = var.difference
        if diff != 0:
            inventory.record_movement(
                session,
                actor,
                variant_id=line.variant_id,
                store_id=cs.store_id,
                change=diff,
                type=MovementType.COUNT,
                ref_type="count_session",
                ref_id=cs.id,
                reason=f"Stock count {cs.name}",
            )
            posted += 1
    cs.status, cs.approved_by, cs.approved_at = "APPROVED", approver.username, utcnow()
    audit.record(
        session,
        actor,
        "approve",
        "count_session",
        cs.id,
        after={"adjusted_lines": posted, "approved_by": approver.username},
    )
    return cs


def list_sessions(session: Session, actor: Actor) -> list[CountSession]:
    return list(
        session.scalars(
            select(CountSession)
            .where(CountSession.store_id == actor.store_id)
            .order_by(CountSession.id.desc())
            .limit(50)
        )
    )
