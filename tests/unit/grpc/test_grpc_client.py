"""Client interceptors (gincommon ``UnaryClientInterceptor`` / ``UnaryClientIdentityInterceptor``
and their streaming counterparts; OQ-7)."""

from __future__ import annotations

from typing import Any

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from fastapicommon.context import CurrentUser, RequestContext, request_context_scope
from fastapicommon.grpc import (
    ClientIdentityInterceptor,
    ClientPropagationInterceptor,
    ContextClientInterceptor,
)
from fastapicommon.grpc.client import _ClientCallDetails
from fastapicommon.telemetry import TracingConfig, init_tracing, new_tracer

CONTEXT = RequestContext(
    request_id="r1",
    correlation_id="c1",
    user=CurrentUser(user_id="u1", tenant_id="t1", roles=("admin", "ops")),
)


def _details(metadata: Any = None) -> _ClientCallDetails:
    return _ClientCallDetails("/s/M", 5.0, metadata, None, None, None)


def _run(interceptor: Any, arity: str, metadata: Any = None) -> dict[str, str]:
    captured: list[Any] = []

    def continuation(details: Any, request: Any) -> str:
        captured.append(details)
        return "ok"

    assert getattr(interceptor, f"intercept_{arity}")(continuation, _details(metadata), "r") == "ok"
    (details,) = captured
    assert details.method == "/s/M" and details.timeout == 5.0
    return dict(details.metadata)


ARITIES = ["unary_unary", "unary_stream", "stream_unary", "stream_stream"]


@pytest.mark.parametrize("arity", ARITIES)
def test_context_interceptor_sets_identity_ids_roles_on_every_arity(arity: str) -> None:
    with request_context_scope(CONTEXT):
        metadata = _run(ContextClientInterceptor(), arity)
    assert metadata == {
        "x-request-id": "r1",
        "x-correlation-id": "c1",
        "x-user-id": "u1",
        "x-tenant-id": "t1",
        "x-tenant-roles": "admin,ops",
    }


def test_propagation_interceptor_forwards_no_identity() -> None:
    with request_context_scope(CONTEXT):
        metadata = _run(ClientPropagationInterceptor(), "unary_unary")
    # Go sends only the request id here; x-correlation-id is Python-only and travels with identity.
    assert metadata == {"x-request-id": "r1"}


def test_identity_interceptor_forwards_only_identity() -> None:
    with request_context_scope(CONTEXT):
        metadata = _run(ClientIdentityInterceptor(), "unary_unary")
    assert metadata == {"x-user-id": "u1", "x-tenant-id": "t1", "x-tenant-roles": "admin,ops"}


def test_values_are_replaced_not_appended() -> None:
    """Regression: OQ-7 — the interceptor appended, so a caller's own value was duplicated."""
    existing = [("x-user-id", "attacker"), ("X-Tenant-Roles", "root"), ("x-request-id", "mine")]
    with request_context_scope(CONTEXT):
        details_metadata: list[Any] = []

        def continuation(details: Any, request: Any) -> None:
            details_metadata.extend(details.metadata)

        ContextClientInterceptor().intercept_unary_unary(continuation, _details(existing), "r")
    keys = [key.lower() for key, _ in details_metadata]
    assert keys.count("x-user-id") == 1 and keys.count("x-tenant-roles") == 1
    assert dict(details_metadata)["x-user-id"] == "u1"
    assert dict(details_metadata)["x-request-id"] == "mine"  # an explicit request id is kept


def test_no_roles_header_without_roles_and_nothing_without_a_context() -> None:
    bare = RequestContext(request_id="r1", correlation_id="", user=CurrentUser(user_id="u1"))
    with request_context_scope(bare):
        metadata = _run(ContextClientInterceptor(), "unary_unary", [("x-tenant-roles", "root")])
    assert metadata == {"x-request-id": "r1", "x-user-id": "u1"}
    assert _run(ContextClientInterceptor(), "unary_unary") == {}  # unbound: unchanged
    anonymous = RequestContext(request_id="r2", correlation_id="")
    with request_context_scope(anonymous):
        assert _run(ClientIdentityInterceptor(), "unary_unary", [("x-user-id", "x")]) == {}


def test_trace_context_is_injected_and_replaces_an_existing_traceparent() -> None:
    exporter = InMemorySpanExporter()
    init_tracing(TracingConfig(service_name="svc", endpoint="", sample_ratio=1.0), exporter)
    with new_tracer("t").start_as_current_span("op") as span:
        metadata = _run(ClientPropagationInterceptor(), "unary_unary", [("traceparent", "stale")])
    trace_id = f"{span.get_span_context().trace_id:032x}"
    assert metadata["traceparent"].split("-")[1] == trace_id


def test_propagation_interceptor_sends_no_baggage_but_the_full_one_does() -> None:
    """Regression: a "safe on any connection" interceptor must not forward W3C baggage."""
    from opentelemetry import baggage
    from opentelemetry import context as otel_context

    exporter = InMemorySpanExporter()
    init_tracing(
        TracingConfig(service_name="svc", endpoint="", sample_ratio=1.0, enable_baggage=True),
        exporter,
    )
    token = otel_context.attach(baggage.set_baggage("tenant-note", "secret-value"))
    try:
        with new_tracer("t").start_as_current_span("op"):
            safe = _run(ClientPropagationInterceptor(), "unary_unary")
            full = _run(ContextClientInterceptor(), "unary_unary")
    finally:
        otel_context.detach(token)
    assert "traceparent" in safe and "baggage" not in safe
    assert "baggage" in full
