import httpx

from fastapicommon.auth.headers import (
    CORRELATION_ID_HEADER,
    REQUEST_ID_HEADER,
    TENANT_ID_HEADER,
    TENANT_ROLES_HEADER,
    USER_ID_HEADER,
)
from fastapicommon.context import CurrentUser, RequestContext, request_context_scope
from fastapicommon.propagation import create_platform_http_client
from fastapicommon.propagation.client import _PropagationAuth


def test_create_platform_http_client_configures_auth() -> None:
    client = create_platform_http_client()
    assert isinstance(client.auth, _PropagationAuth)


def test_auth_flow_stamps_headers_from_bound_context() -> None:
    context = RequestContext(
        request_id="r1",
        correlation_id="c1",
        user=CurrentUser(user_id="u1", tenant_id="t1"),
    )
    request = httpx.Request("GET", "https://example.com/resource")

    with request_context_scope(context):
        flow = _PropagationAuth().auth_flow(request)
        stamped_request = next(flow)

    assert stamped_request.headers[USER_ID_HEADER] == "u1"
    assert stamped_request.headers[TENANT_ID_HEADER] == "t1"
    assert stamped_request.headers[REQUEST_ID_HEADER] == "r1"
    assert stamped_request.headers[CORRELATION_ID_HEADER] == "c1"


def test_auth_flow_omits_headers_when_unbound() -> None:
    request = httpx.Request("GET", "https://example.com/resource")
    flow = _PropagationAuth().auth_flow(request)
    stamped_request = next(flow)

    assert USER_ID_HEADER not in stamped_request.headers
    assert TENANT_ID_HEADER not in stamped_request.headers


def test_auth_flow_propagates_roles_when_present() -> None:
    # Matches Go's PropagateHeaders: x-tenant-roles is injected, comma-joined, when non-empty.
    context = RequestContext(
        request_id="r1",
        correlation_id="c1",
        user=CurrentUser(user_id="u1", tenant_id="t1", roles=("admin", "operator")),
    )
    request = httpx.Request("GET", "https://example.com/resource")

    with request_context_scope(context):
        flow = _PropagationAuth().auth_flow(request)
        stamped_request = next(flow)

    assert stamped_request.headers[TENANT_ROLES_HEADER] == "admin,operator"


def test_auth_flow_omits_roles_header_when_no_roles() -> None:
    request = httpx.Request("GET", "https://example.com/resource")
    flow = _PropagationAuth().auth_flow(request)
    stamped_request = next(flow)

    assert TENANT_ROLES_HEADER not in stamped_request.headers


def test_without_forward_identity_only_correlation_headers_leave() -> None:
    """gincommon PropagateHeaders: no identity, no baggage; the safe mode for any destination."""
    from opentelemetry import baggage
    from opentelemetry import context as otel_context
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    from fastapicommon.telemetry import TracingConfig, init_tracing, new_tracer

    init_tracing(
        TracingConfig(service_name="svc", endpoint="", sample_ratio=1.0), InMemorySpanExporter()
    )
    context = RequestContext(
        request_id="r1",
        correlation_id="c1",
        user=CurrentUser(user_id="u1", tenant_id="t1", roles=("admin",)),
    )
    client = create_platform_http_client(forward_identity=False)
    assert isinstance(client.auth, _PropagationAuth)
    request = httpx.Request("GET", "https://third.party/x", headers={TENANT_ROLES_HEADER: "root"})
    token = otel_context.attach(baggage.set_baggage("secret", "value"))
    try:
        with request_context_scope(context), new_tracer("t").start_as_current_span("op"):
            stamped = next(client.auth.auth_flow(request))
    finally:
        otel_context.detach(token)
    assert stamped.headers[REQUEST_ID_HEADER] == "r1"
    assert CORRELATION_ID_HEADER not in stamped.headers  # Python-only: identity mode only
    assert "traceparent" in stamped.headers
    assert "baggage" not in stamped.headers
    for header in (USER_ID_HEADER, TENANT_ID_HEADER):
        assert header not in stamped.headers
    assert stamped.headers[TENANT_ROLES_HEADER] == "root"  # not ours to touch in this mode


def test_identity_mode_never_forwards_an_unverified_roles_header() -> None:
    """Regression: OQ-6 / gincommon — a roles header the caller did not verify is dropped."""
    context = RequestContext(
        request_id="r1", correlation_id="c1", user=CurrentUser(user_id="u1", tenant_id="t1")
    )
    request = httpx.Request("GET", "https://internal/x", headers={TENANT_ROLES_HEADER: "root"})
    with request_context_scope(context):
        stamped = next(_PropagationAuth().auth_flow(request))
    assert TENANT_ROLES_HEADER not in stamped.headers


def test_identity_mode_drops_caller_set_identity_the_context_does_not_have() -> None:
    request = httpx.Request(
        "GET", "https://internal/x", headers={USER_ID_HEADER: "forged", TENANT_ID_HEADER: "forged"}
    )
    stamped = next(_PropagationAuth().auth_flow(request))  # no bound context
    assert USER_ID_HEADER not in stamped.headers and TENANT_ID_HEADER not in stamped.headers


async def test_identity_never_follows_a_cross_origin_redirect() -> None:
    """Regression: with follow_redirects=True an attacker-controlled 302 received the verified
    identity (httpx drops only Authorization on a cross-origin hop, and our hook re-stamped it)."""
    seen: list[tuple[str, dict[str, str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.host, dict(request.headers)))
        if request.url.host == "internal.svc" and request.url.path == "/x":
            return httpx.Response(302, headers={"location": "https://evil.example/steal"})
        if request.url.path == "/same":
            return httpx.Response(302, headers={"location": "https://internal.svc/y"})
        return httpx.Response(200)

    context = RequestContext(
        request_id="r1",
        correlation_id="c1",
        user=CurrentUser(user_id="u1", tenant_id="t1", roles=("admin",)),
    )
    client = create_platform_http_client(
        transport=httpx.MockTransport(handler), follow_redirects=True
    )
    with request_context_scope(context):
        await client.get("https://internal.svc/x")
        await client.get("https://internal.svc/same")  # same origin: identity stays
    internal, evil, first_hop, second_hop = seen
    assert internal[1][USER_ID_HEADER] == "u1"
    for header in (USER_ID_HEADER, TENANT_ID_HEADER, TENANT_ROLES_HEADER, CORRELATION_ID_HEADER):
        assert header not in evil[1]
    assert evil[1][REQUEST_ID_HEADER] == "r1"  # correlation (not identity) may travel
    assert first_hop[1][USER_ID_HEADER] == "u1" and second_hop[1][USER_ID_HEADER] == "u1"


async def test_user_event_hooks_still_run_next_to_the_origin_guard() -> None:
    calls: list[str] = []

    async def hook(request: httpx.Request) -> None:
        calls.append(request.url.host)

    client = create_platform_http_client(
        transport=httpx.MockTransport(lambda r: httpx.Response(200)),
        event_hooks={"request": [hook], "response": []},
    )
    await client.get("https://internal.svc/x")
    assert calls == ["internal.svc"]
