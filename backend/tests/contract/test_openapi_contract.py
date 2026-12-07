"""API contract test (Testing strategy: "contract tests against the OpenAPI document").

Schemathesis generates requests from docs/api's OpenAPI schema for every read endpoint and checks that the
server never answers 5xx and that each response matches its documented schema and content type.
"""

from __future__ import annotations

import schemathesis
from hypothesis import HealthCheck, settings
from schemathesis.checks import not_a_server_error
from schemathesis.specs.openapi.checks import content_type_conformance, response_schema_conformance

from app.main import app

schema = schemathesis.openapi.from_asgi("/api/v1/openapi.json", app).include(method="GET")


@schema.parametrize()
@settings(max_examples=5, deadline=None, suppress_health_check=list(HealthCheck))
def test_get_endpoints_honour_contract(case, admin_h):  # type: ignore[no-untyped-def]
    case.call_and_validate(
        headers=admin_h,
        checks=[not_a_server_error, response_schema_conformance, content_type_conformance],
    )
