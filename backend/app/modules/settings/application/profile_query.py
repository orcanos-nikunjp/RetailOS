"""Read-only access to the active business profile and store, used by other modules."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.settings.infrastructure.models import BusinessProfile, Store
from app.shared.kernel.errors import NotFound


@dataclass(frozen=True)
class ProfileView:
    id: uuid.UUID
    business_type: str
    name: str
    tax_regime: dict[str, Any]
    units: list[str]
    feature_flags: dict[str, Any]
    code_format: dict[str, Any]
    invoice_template: dict[str, Any]
    terminology: dict[str, Any]
    size_charts: dict[str, Any]
    enabled_modules: list[str]

    @property
    def default_gst_rate(self) -> Decimal:
        return Decimal(str(self.tax_regime.get("default_gst_rate", "0")))

    def feature(self, name: str) -> bool:
        return bool(self.feature_flags.get(name, False))


def active_profile(session: Session) -> ProfileView:
    p = session.scalar(select(BusinessProfile).where(BusinessProfile.is_active.is_(True)))
    if p is None:
        raise NotFound("No business profile is set up yet", code="PROFILE_NOT_CONFIGURED")
    return ProfileView(
        p.id,
        p.business_type,
        p.name,
        p.tax_regime,
        p.units,
        p.feature_flags,
        p.code_format,
        p.invoice_template,
        p.terminology,
        p.size_charts,
        p.enabled_modules,
    )


def get_store(session: Session, store_id: uuid.UUID) -> Store:
    store = session.get(Store, store_id)
    if store is None:
        raise NotFound("Store not found", code="STORE_NOT_FOUND")
    return store
