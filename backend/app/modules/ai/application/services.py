"""AI use cases behind one gate: enabled check, monthly budget, timeout, logging, one retry (AI governance)."""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.ai.domain.provider import (
    DESCRIPTION_SCHEMA,
    AIError,
    AIProvider,
    AIRequest,
    AIResult,
    budget_state,
    cost_usd,
    validate_description,
    with_one_retry,
)
from app.modules.ai.infrastructure.anthropic_provider import DEFAULT_MODEL, AnthropicProvider
from app.modules.ai.infrastructure.models import AICallLog
from app.shared.kernel.actor import Actor
from app.shared.kernel.errors import DomainError, ServiceUnavailable
from app.shared.kernel.ids import utcnow

TIMEOUT_S = 20.0
_override: AIProvider | None = None


def set_provider(provider: AIProvider | None) -> None:
    global _override
    _override = provider


def _config(session: Session) -> tuple[AIProvider | None, dict[str, Any]]:
    from app.modules.settings.application.services import get_integration, integration_secret

    integ = get_integration(session, "ai")
    cfg = dict(integ.config) if integ else {}
    if _override is not None:
        return _override, cfg
    key = integration_secret(session, "ai")
    if not key:
        return None, cfg
    return AnthropicProvider(key, cfg.get("model") or DEFAULT_MODEL), cfg


def month_spend(session: Session, now: datetime | None = None) -> Decimal:
    now = now or utcnow()
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return Decimal(session.scalar(select(func.coalesce(func.sum(AICallLog.cost), 0)).where(AICallLog.at >= start)) or 0)


def status(session: Session) -> dict[str, Any]:
    provider, cfg = _config(session)
    budget = Decimal(str(cfg.get("monthly_budget_usd", "0")))
    spent = month_spend(session)
    return {
        "enabled": provider is not None,
        "model": cfg.get("model") or DEFAULT_MODEL,
        "monthlyBudgetUsd": f"{budget:.2f}",
        "spentThisMonthUsd": f"{spent:.4f}",
        "budgetState": budget_state(spent, budget),
    }


def run(
    session: Session,
    actor: Actor | None,
    request: AIRequest,
    validate: Callable[[Mapping[str, Any]], dict[str, Any]],
) -> dict[str, Any]:
    """Call the AI provider for one feature; every call is logged, failures included."""
    provider, cfg = _config(session)
    if provider is None:
        raise ServiceUnavailable("AI is switched off; you can write it yourself", code="AI_NOT_CONFIGURED")
    budget = Decimal(str(cfg.get("monthly_budget_usd", "0")))
    if budget_state(month_spend(session), budget) == "EXCEEDED":
        raise ServiceUnavailable("Monthly AI budget is used up", code="AI_BUDGET_EXCEEDED")
    started = time.monotonic()
    log = AICallLog(feature=request.feature, user_id=actor.user_id if actor else None)
    results: list[AIResult] = []

    def call() -> AIResult:
        r = provider.complete_json(request, TIMEOUT_S)
        results.append(r)
        return r

    try:
        data, _ = with_one_retry(call, validate)
        log.status = "OK"
        return data
    except AIError as exc:
        log.status, log.error_code = "FAILED", exc.code
        raise ServiceUnavailable(str(exc), code=exc.code) from exc
    finally:
        log.latency_ms = int((time.monotonic() - started) * 1000)
        if results:
            log.model = results[-1].model
            log.tokens_in = sum(r.tokens_in for r in results)
            log.tokens_out = sum(r.tokens_out for r in results)
            log.cost = sum((cost_usd(r.model, r.tokens_in, r.tokens_out) for r in results), Decimal("0"))
        if log.status == "OK":
            session.add(log)
            session.flush()
        else:
            # The request will roll back, so failed calls are logged in their own transaction.
            from app.shared.db.base import unit_of_work

            with unit_of_work() as own:
                own.add(log)


# ---------- features ----------

DESCRIBE_SYSTEM = (
    "You write product listings for a retail shop. Look at the photos and describe only what is visible. "
    "Never guess size, price or exact fabric composition. Description: 2-3 sentences, at most 60 words. "
    "Use an empty string for any attribute you cannot see. Confidence is 0 to 1."
)


def describe_product(
    session: Session, actor: Actor, photos: list[bytes], department: str, category: str
) -> dict[str, Any]:
    if not photos:
        raise DomainError("Add at least one photo first", code="PHOTOS_REQUIRED")
    request = AIRequest(
        feature="product_description",
        system=DESCRIBE_SYSTEM,
        text=f"Department: {department}. Category: {category}. Return the listing JSON.",
        schema=DESCRIPTION_SCHEMA,
        images=photos[:8],
    )
    return run(session, actor, request, validate_description)


PROMO_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"message": {"type": "string"}},
    "required": ["message"],
    "additionalProperties": False,
}


def _validate_promo(data: Mapping[str, Any]) -> dict[str, Any]:
    msg = str(data.get("message", "")).strip()
    if not msg or len(msg) > 700:
        raise AIError("AI message is empty or too long", code="AI_INVALID_OUTPUT")
    return {"message": msg}


def draft_promotion(session: Session, actor: Actor, brief: str, shop_name: str) -> dict[str, Any]:
    """Draft a WhatsApp promotion from a short brief; the admin edits and approves it (PRM-05)."""
    request = AIRequest(
        feature="promotion_draft",
        system="You write short, friendly WhatsApp promotional messages for an Indian retail shop. "
        "Plain text, at most 3 sentences, no false claims, no customer names.",
        text=f"Shop: {shop_name}. Brief: {brief.strip()[:500]}",
        schema=PROMO_SCHEMA,
    )
    return run(session, actor, request, _validate_promo)


THEMES_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "themes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "theme": {"type": "string"},
                    "sentiment": {"type": "string"},
                    "mentions": {"type": "integer"},
                },
                "required": ["theme", "sentiment", "mentions"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["themes"],
    "additionalProperties": False,
}


def feedback_themes(session: Session, actor: Actor, comments: list[str]) -> dict[str, Any]:
    """Summarise themes from feedback comments; comments carry no names or numbers (FDB-05)."""
    if not comments:
        return {"themes": []}
    text = "\n".join(f"- {c[:300]}" for c in comments[:200])
    request = AIRequest(
        feature="feedback_themes",
        system="Group customer feedback comments into at most 6 themes with sentiment "
        "(positive, negative, mixed) and a mention count.",
        text=text,
        schema=THEMES_SCHEMA,
    )
    return run(session, actor, request, lambda d: {"themes": list(d.get("themes", []))[:6]})


def recent_calls(session: Session, limit: int = 50) -> list[AICallLog]:
    return list(session.scalars(select(AICallLog).order_by(AICallLog.at.desc()).limit(limit)))
