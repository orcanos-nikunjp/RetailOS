"""The authenticated caller, passed explicitly into application services."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from decimal import Decimal


class Perm:
    """Permission codes. Roles are data (users.role_permission); these are the codes the code checks."""

    POS_BILL = "pos.bill"
    POS_DISCOUNT = "pos.discount"
    POS_OVERRIDE = "pos.override"  # override price / exceed role discount limit
    POS_CANCEL = "pos.cancel"
    POS_RETURN = "pos.return"
    CATALOGUE_EDIT = "catalogue.edit"
    CATALOGUE_DELETE = "catalogue.delete"
    CATALOGUE_PRICE = "catalogue.price"
    INVENTORY_RECEIVE = "inventory.receive"
    INVENTORY_ADJUST = "inventory.adjust"
    COUNT_RUN = "count.run"
    COUNT_APPROVE = "count.approve"
    REPORTS_VIEW = "reports.view"
    REPORTS_ALL = "reports.all"  # see every employee's sales, not only own
    REPORTS_AI = "reports.ai"
    OFFERS_MANAGE = "offers.manage"
    PROMOTIONS_MANAGE = "promotions.manage"
    FEEDBACK_VIEW = "feedback.view"
    FEEDBACK_REPLY = "feedback.reply"
    CUSTOMERS_VIEW = "customers.view"
    CUSTOMERS_PRIVACY = "customers.privacy"  # export / anonymise personal data
    USERS_MANAGE = "users.manage"
    SETTINGS_MANAGE = "settings.manage"
    AUDIT_VIEW = "audit.view"

    @classmethod
    def all(cls) -> list[str]:
        return sorted(v for k, v in vars(cls).items() if k.isupper())


EMPLOYEE_DEFAULT = [
    Perm.POS_BILL,
    Perm.POS_DISCOUNT,
    Perm.CATALOGUE_EDIT,
    Perm.INVENTORY_RECEIVE,
    Perm.COUNT_RUN,
    Perm.REPORTS_VIEW,
    Perm.FEEDBACK_VIEW,
    Perm.CUSTOMERS_VIEW,
]


@dataclass(frozen=True)
class Actor:
    user_id: uuid.UUID
    username: str
    store_id: uuid.UUID
    role: str
    permissions: frozenset[str] = field(default_factory=frozenset)
    max_discount_pct: Decimal = Decimal("0")
    can_see_cost: bool = False
    ip: str | None = None

    def has(self, perm: str) -> bool:
        return perm in self.permissions
