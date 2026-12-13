from __future__ import annotations

from collections.abc import Generator
from typing import Any

import httpx
from opentelemetry.propagate import inject
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

from fastapicommon.auth.headers import (
    CORRELATION_ID_HEADER,
    REQUEST_ID_HEADER,
    TENANT_ID_HEADER,
    TENANT_ROLES_HEADER,
    TENANT_ROLES_SEPARATOR,
    USER_ID_HEADER,
)
from fastapicommon.context import (
    get_correlation_id,
    get_request_id,
    get_roles,
    get_tenant_id,
    get_user_id,
)

_TRACE_CONTEXT = TraceContextTextMapPropagator()
_ORIGIN_EXTENSION = "fastapicommon.origin"
_IDENTITY_HEADERS = (
    USER_ID_HEADER,
    TENANT_ID_HEADER,
    TENANT_ROLES_HEADER,
    CORRELATION_ID_HEADER,
    "baggage",
)


class _PropagationAuth(httpx.Auth):
    """httpx auth hook that stamps outbound requests with the current platform request context
    and W3C trace headers on every send, including redirects and retries.

    ``forward_identity=False`` is gincommon's ``PropagateHeaders``: only ``traceparent`` /
    ``tracestate`` and the request / correlation ids, no identity and no baggage, so it is safe
    for any destination. ``True`` is ``PropagateIdentityHeaders``: also ``x-user-id``,
    ``x-tenant-id`` and ``x-tenant-roles`` (no roles header when there are none) and the full
    propagator output (baggage when enabled), for trusted internal services only.
    """

    def __init__(self, forward_identity: bool = True) -> None:
        self._forward_identity = forward_identity

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response, None]:
        request_id = get_request_id()
        if request_id:
            request.headers[REQUEST_ID_HEADER] = request_id

        if self._forward_identity:
            # The Python-only x-correlation-id travels with identity (trusted services) only.
            correlation_id = get_correlation_id()
            if correlation_id:
                request.headers[CORRELATION_ID_HEADER] = correlation_id
            user_id = get_user_id()
            tenant_id = get_tenant_id()
            roles = get_roles()
            # Never forward identity the caller did not verify: a header already on the request
            # is replaced by the verified value, or dropped when there is none.
            for header, value in ((USER_ID_HEADER, user_id), (TENANT_ID_HEADER, tenant_id)):
                if value:
                    request.headers[header] = value
                else:
                    request.headers.pop(header, None)
            if roles:
                request.headers[TENANT_ROLES_HEADER] = TENANT_ROLES_SEPARATOR.join(roles)
            else:
                # Never forward a roles header the caller did not verify.
                request.headers.pop(TENANT_ROLES_HEADER, None)
            inject(request.headers)
        else:
            _TRACE_CONTEXT.inject(request.headers)

        yield request


async def _keep_identity_in_its_origin(request: httpx.Request) -> None:
    """httpx request hook, run for every hop of a redirect chain. The auth flow stamps identity
    once, on the first request, and httpx copies every header but ``Authorization`` to a redirect
    hop, so a ``follow_redirects=True`` call answered with a 302 to another host would hand that
    host the verified identity. The first hop's origin is remembered in the request extensions
    (httpx carries them to the hops); a hop to another origin loses identity and baggage."""
    origin = (request.url.scheme, request.url.host, request.url.port)
    if request.extensions.setdefault(_ORIGIN_EXTENSION, origin) != origin:
        for header in _IDENTITY_HEADERS:
            request.headers.pop(header, None)


def create_platform_http_client(
    *, forward_identity: bool = True, **kwargs: Any
) -> httpx.AsyncClient:
    """Build an httpx.AsyncClient that propagates the current RequestContext onto every outbound
    request: ``traceparent``, ``x-request-id``, ``x-correlation-id`` and, with
    ``forward_identity`` (the default, as before), ``x-user-id``, ``x-tenant-id`` and
    ``x-tenant-roles``.

    The downstream service treats forwarded identity as authenticated, so pass
    ``forward_identity=False`` for any destination outside the trust boundary (third parties,
    user-supplied URLs): then only correlation headers leave (gincommon ``PropagateHeaders``;
    ``forward_identity=True`` is ``PropagateIdentityHeaders``). OQ-6.
    """
    hooks = dict(kwargs.pop("event_hooks", None) or {})
    hooks["request"] = [_keep_identity_in_its_origin, *hooks.get("request", [])]
    return httpx.AsyncClient(auth=_PropagationAuth(forward_identity), event_hooks=hooks, **kwargs)
