"""Shared OpenAPI components (gincommon ``OpenAPIComponents`` / ``StandardResponses``)."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from fastapicommon.problem import (
    add_problem_openapi,
    openapi_components,
    problem_responses,
    standard_responses,
)


def test_standard_responses_match_gincommon() -> None:
    assert standard_responses() == {
        400: "BadRequest",
        401: "Unauthorized",
        403: "Forbidden",
        404: "NotFound",
        409: "Conflict",
        422: "UnprocessableEntity",
        429: "TooManyRequests",
        500: "InternalServerError",
    }


def test_components_have_schemas_and_every_standard_response() -> None:
    components = openapi_components()
    assert set(components["schemas"]) == {"ProblemDetails", "ValidationError"}
    assert set(components["responses"]) == set(standard_responses().values())
    problem = components["schemas"]["ProblemDetails"]
    assert problem["required"] == ["type", "title", "status"]
    assert "code" in components["schemas"]["ValidationError"]["properties"]
    ref = components["responses"]["NotFound"]["content"]["application/problem+json"]["schema"]
    assert ref == {"$ref": "#/components/schemas/ProblemDetails"}
    components["schemas"].clear()  # a fresh copy each call
    assert openapi_components()["schemas"]


def test_add_problem_openapi_resolves_the_refs_and_keeps_existing_components() -> None:
    app = FastAPI()

    @app.get("/x", responses=problem_responses())  # type: ignore[arg-type]
    def x() -> dict[str, str]:
        return {}

    app.openapi_schema = None
    original = app.openapi
    app.openapi = lambda: {
        "components": {"schemas": {"ProblemDetails": {"own": True}}},
        **original(),
    }  # type: ignore[method-assign]
    add_problem_openapi(app)
    document = TestClient(app).get("/openapi.json").json()
    assert document["components"]["schemas"]["ProblemDetails"] == {"own": True}
    assert "NotFound" in document["components"]["responses"]
    assert (
        document["paths"]["/x"]["get"]["responses"]["404"]["$ref"]
        == "#/components/responses/NotFound"
    )
