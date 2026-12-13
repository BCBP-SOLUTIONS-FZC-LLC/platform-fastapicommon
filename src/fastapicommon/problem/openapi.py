"""The shared OpenAPI 3.1 components for RFC 9457 problems (platform-gincommon
``problem.OpenAPIComponents`` / ``StandardResponses``): the ``ProblemDetails`` and
``ValidationError`` schemas and the eight standard error responses every endpoint declares."""

from __future__ import annotations

import copy
from typing import Any

from fastapi import FastAPI

from fastapicommon.problem.core import PROBLEM_MEDIA_TYPE

_RESPONSES: dict[int, tuple[str, str]] = {
    400: ("BadRequest", "The request is malformed or failed validation."),
    401: ("Unauthorized", "The request has no valid identity."),
    403: ("Forbidden", "The identity may not perform this operation."),
    404: ("NotFound", "Resource not found."),
    409: ("Conflict", "The request conflicts with the current state of the resource."),
    422: ("UnprocessableEntity", "A business rule rejected the request."),
    429: ("TooManyRequests", "Rate limit exceeded."),
    500: ("InternalServerError", "Unexpected server error."),
}

_PROBLEM_SCHEMA: dict[str, Any] = {
    "type": "object",
    "description": (
        "RFC 9457 problem details with the platform extensions. A problem type may add its own "
        "extension members (RFC 9457 §3.2), sent at the top level after the members below; a "
        "service documents them by extending this schema with allOf. Clients ignore extension "
        "members they do not know."
    ),
    "required": ["type", "title", "status"],
    "properties": {
        "type": {
            "type": "string",
            "format": "uri-reference",
            "description": (
                "Stable type URI, https://errors.company.com/{domain}/{error}, or about:blank."
            ),
            "example": "https://errors.company.com/platform/not-found",
        },
        "title": {
            "type": "string",
            "description": "Fixed summary of the problem type.",
            "example": "Not Found",
        },
        "status": {
            "type": "integer",
            "format": "int32",
            "minimum": 400,
            "maximum": 599,
            "description": "HTTP status code of this response.",
            "example": 404,
        },
        "detail": {
            "type": "string",
            "description": "Occurrence-specific explanation. Absent on 5xx internal errors.",
            "example": "Tender 123 was not found.",
        },
        "instance": {
            "type": "string",
            "format": "uri-reference",
            "description": "Request path of the occurrence.",
            "example": "/api/tenders/123",
        },
        "traceId": {
            "type": "string",
            "description": "Correlation id for logs and traces (W3C trace-id or x-request-id).",
            "example": "4bf92f3577b34da6a3ce929d0e0e4736",
        },
        "errorCode": {
            "type": "string",
            "pattern": "^[A-Z][A-Z0-9]*(_[A-Z0-9]+)*$",
            "description": "Stable machine-readable error code.",
            "example": "TENDER_NOT_FOUND",
        },
        "tenantId": {
            "type": "string",
            "description": "Tenant of the verified request context, when there is one.",
            "example": "tenant-001",
        },
        "timestamp": {
            "type": "string",
            "format": "date-time",
            "description": "When the problem was created (RFC 3339, UTC).",
            "example": "2026-10-15T10:45:22Z",
        },
        "validationErrors": {
            "type": "array",
            "description": "Invalid fields of a validation-failed problem.",
            "items": {"$ref": "#/components/schemas/ValidationError"},
        },
    },
    "additionalProperties": True,
}

_VALIDATION_ERROR_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["field", "message"],
    "properties": {
        "field": {
            "type": "string",
            "description": "JSON path of the invalid field.",
            "example": "deadline",
        },
        "message": {
            "type": "string",
            "description": "Fixed message; never the rejected value.",
            "example": "must be in the future",
        },
        "code": {
            "type": "string",
            "description": "Optional stable machine-readable code of this field error.",
            "example": "DUPLICATE_SEQUENCE_FLOW",
        },
    },
}


def standard_responses() -> dict[int, str]:
    """Each status every endpoint declares → its shared response component name
    (``#/components/responses/<name>``; Go ``StandardResponses``)."""
    return {status: name for status, (name, _) in _RESPONSES.items()}


def openapi_components() -> dict[str, Any]:
    """The shared ``components`` object: the ``ProblemDetails`` / ``ValidationError`` schemas and
    the standard error responses, a fresh copy each call (Go ``OpenAPIComponents``)."""
    responses = {
        name: {
            "description": description,
            "content": {
                PROBLEM_MEDIA_TYPE: {"schema": {"$ref": "#/components/schemas/ProblemDetails"}}
            },
        }
        for name, description in _RESPONSES.values()
    }
    return copy.deepcopy(
        {
            "schemas": {
                "ProblemDetails": _PROBLEM_SCHEMA,
                "ValidationError": _VALIDATION_ERROR_SCHEMA,
            },
            "responses": responses,
        }
    )


def problem_responses() -> dict[int | str, dict[str, Any]]:
    """The standard error responses as FastAPI's ``responses=`` argument (``$ref`` to the shared
    components, which :func:`add_problem_openapi` installs)::

        @app.get("/tenders/{id}", responses=problem_responses())
    """
    return {
        status: {"$ref": f"#/components/responses/{name}"}
        for status, name in standard_responses().items()
    }


def add_problem_openapi(app: FastAPI) -> None:
    """Merge :func:`openapi_components` into ``app``'s generated OpenAPI document (existing
    components of the same name are kept), so :func:`problem_responses` resolves."""
    original = app.openapi

    def openapi() -> dict[str, Any]:
        schema = original()
        components = schema.setdefault("components", {})
        for section, items in openapi_components().items():
            target = components.setdefault(section, {})
            for name, value in items.items():
                target.setdefault(name, value)
        return schema

    app.openapi = openapi  # type: ignore[method-assign]
