"""Import every module's ORM models so Base.metadata is complete (Alembic, tests, create_all)."""

from __future__ import annotations

from app.modules.ai.infrastructure import models as ai_models
from app.modules.catalogue.infrastructure import models as catalogue_models
from app.modules.counting.infrastructure import models as counting_models
from app.modules.customers.infrastructure import models as customers_models
from app.modules.feedback.infrastructure import models as feedback_models
from app.modules.inventory.infrastructure import models as inventory_models
from app.modules.messaging.infrastructure import models as messaging_models
from app.modules.offers.infrastructure import models as offers_models
from app.modules.pos.infrastructure import models as pos_models
from app.modules.promotions.infrastructure import models as promotions_models
from app.modules.reports.infrastructure import models as reports_models
from app.modules.settings.infrastructure import models as settings_models
from app.modules.users.infrastructure import models as users_models
from app.shared.db import idempotency
from app.shared.db.base import Base

ALL = (
    ai_models,
    catalogue_models,
    counting_models,
    customers_models,
    feedback_models,
    inventory_models,
    messaging_models,
    offers_models,
    pos_models,
    promotions_models,
    reports_models,
    settings_models,
    users_models,
    idempotency,
)

metadata = Base.metadata
