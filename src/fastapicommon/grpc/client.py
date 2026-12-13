from __future__ import annotations

import collections
from collections.abc import Callable
from typing import Any

import grpc
from opentelemetry import propagate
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
    get_request_context_or_none,
    get_request_id,
)

_TRACE_CONTEXT = TraceContextTextMapPropagator()
_IDENTITY_KEYS = (USER_ID_HEADER, TENANT_ID_HEADER, TENANT_ROLES_HEADER)


class _ClientCallDetails(
    collections.namedtuple(
        "_ClientCallDetails",
        ("method", "timeout", "metadata", "credentials", "wait_for_ready", "compression"),
    ),
    grpc.ClientCallDetails,  # type: ignore[misc]
):
    pass


class _ClientInterceptor(
    grpc.UnaryUnaryClientInterceptor,  # type: ignore[misc]
    grpc.UnaryStreamClientInterceptor,  # type: ignore[misc]
    grpc.StreamUnaryClientInterceptor,  # type: ignore[misc]
    grpc.StreamStreamClientInterceptor,  # type: ignore[misc]
):
    """Outbound metadata for all four call arities: ``propagation`` adds the W3C trace context
    (global propagator) and the request / correlation ids a caller did not set; ``identity``
    *replaces* ``x-user-id``, ``x-tenant-id`` and ``x-tenant-roles`` from the RequestContext (no
    roles header when there are none; nothing without a RequestContext)."""

    def __init__(self, *, propagation: bool, identity: bool) -> None:
        self._propagation = propagation
        self._identity = identity

    def _details(self, details: grpc.ClientCallDetails) -> grpc.ClientCallDetails:
        metadata = [(key, value) for key, value in (details.metadata or [])]
        if self._propagation:
            carrier: dict[str, str] = {}
            if self._identity:
                propagate.inject(carrier)  # the full propagator, baggage included
            else:
                # Safe on any connection: trace context only, no baggage (it may carry
                # application data); the HTTP `forward_identity=False` does the same.
                _TRACE_CONTEXT.inject(carrier)
            metadata = [(k, v) for k, v in metadata if k.lower() not in carrier]
            metadata.extend(carrier.items())
            existing = {key.lower() for key, _ in metadata}
            # Go sends only the request id on the identity-free path: the Python-only
            # x-correlation-id travels with identity (trusted channels), never to third parties.
            ids = [(REQUEST_ID_HEADER, get_request_id())]
            if self._identity:
                ids.append((CORRELATION_ID_HEADER, get_correlation_id()))
            for key, value in ids:
                if value and key not in existing:
                    metadata.append((key, value))
        context = get_request_context_or_none()
        if self._identity and context is not None:
            metadata = [(k, v) for k, v in metadata if k.lower() not in _IDENTITY_KEYS]
            user = context.user
            if user.user_id:
                metadata.append((USER_ID_HEADER, user.user_id))
            if user.tenant_id:
                metadata.append((TENANT_ID_HEADER, user.tenant_id))
            if user.roles:
                metadata.append((TENANT_ROLES_HEADER, TENANT_ROLES_SEPARATOR.join(user.roles)))
        return _ClientCallDetails(
            method=details.method,
            timeout=details.timeout,
            metadata=metadata,
            credentials=details.credentials,
            wait_for_ready=details.wait_for_ready,
            compression=details.compression,
        )

    def intercept_unary_unary(
        self,
        continuation: Callable[[grpc.ClientCallDetails, Any], Any],
        client_call_details: grpc.ClientCallDetails,
        request: Any,
    ) -> Any:
        return continuation(self._details(client_call_details), request)

    def intercept_unary_stream(
        self,
        continuation: Callable[[grpc.ClientCallDetails, Any], Any],
        client_call_details: grpc.ClientCallDetails,
        request: Any,
    ) -> Any:
        return continuation(self._details(client_call_details), request)

    def intercept_stream_unary(
        self,
        continuation: Callable[[grpc.ClientCallDetails, Any], Any],
        client_call_details: grpc.ClientCallDetails,
        request_iterator: Any,
    ) -> Any:
        return continuation(self._details(client_call_details), request_iterator)

    def intercept_stream_stream(
        self,
        continuation: Callable[[grpc.ClientCallDetails, Any], Any],
        client_call_details: grpc.ClientCallDetails,
        request_iterator: Any,
    ) -> Any:
        return continuation(self._details(client_call_details), request_iterator)


class ClientPropagationInterceptor(_ClientInterceptor):
    """The caller's W3C trace context and request / correlation ids onto outbound metadata
    (gincommon ``UnaryClientInterceptor`` / ``StreamClientInterceptor``). It forwards **no
    identity**, so it is safe on any connection."""

    def __init__(self) -> None:
        super().__init__(propagation=True, identity=False)


class ClientIdentityInterceptor(_ClientInterceptor):
    """The verified caller identity (``x-user-id``, ``x-tenant-id``, ``x-tenant-roles``) onto
    outbound metadata, replacing any value already set (gincommon
    ``UnaryClientIdentityInterceptor``). Opt-in on purpose: install it only on connections to
    trusted internal services that accept gateway-style identity metadata, never on calls leaving
    the trust boundary. Combine with :class:`ClientPropagationInterceptor`."""

    def __init__(self) -> None:
        super().__init__(propagation=False, identity=True)


class ContextClientInterceptor(_ClientInterceptor):
    """Propagation **and** identity in one interceptor (all four call arities): everything
    :class:`ClientPropagationInterceptor` and :class:`ClientIdentityInterceptor` do. Use it for
    trusted internal services; for any other destination use the propagation interceptor alone.
    Values are set, not appended, and ``x-tenant-roles`` is forwarded."""

    def __init__(self) -> None:
        super().__init__(propagation=True, identity=True)
