"""gRPC authentication and permission interceptors (platform-gincommon
``ProtectedUnaryInterceptors`` auth step, ``RequirePermission`` and the health exemption).

Install them **inside** :class:`~fastapicommon.grpc.ContextServerInterceptor` (later in the
``interceptors`` list) so a rejection is recorded by its metrics, log and span::

    interceptors=[ContextServerInterceptor(settings), RequireAuthServerInterceptor(),
                  RequirePermissionServerInterceptor("tender.read", "tender", authorizer)]

``grpc.health.v1.Health`` ``Check`` / ``Watch`` / ``List`` (exact match, never a prefix) carry no
identity and pass through, as probes do over HTTP. All four call arities are covered.
"""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Awaitable, Callable
from typing import Any

import grpc

from fastapicommon.auth.headers import TENANT_ID_HEADER, USER_ID_HEADER
from fastapicommon.auth.validation import normalize_header_value
from fastapicommon.context import get_request_context_or_none
from fastapicommon.logging import get_logger
from fastapicommon.rbac.permission import AccessDenied, Authorizer

_logger = get_logger("fastapicommon.authz")

HEALTH_METHODS = frozenset(
    {
        "/grpc.health.v1.Health/Check",
        "/grpc.health.v1.Health/Watch",
        "/grpc.health.v1.Health/List",
    }
)

_Denial = tuple[grpc.StatusCode, str]
_Check = Callable[[Any, bool], "_Denial | None | Awaitable[_Denial | None]"]


def is_health_method(full_method: str) -> bool:
    """``full_method`` is exactly one of the standard health RPCs (never a prefix match: a
    handler routing on the raw string could otherwise be reached unauthenticated)."""
    return full_method in HEALTH_METHODS


def _required(metadata: dict[str, list[str]], key: str) -> _Denial | None:
    values = metadata.get(key, [])
    if not values:
        return grpc.StatusCode.UNAUTHENTICATED, f"missing {key}"
    if len(values) > 1:
        # Repeated identity metadata is ambiguous: a client could append its own value next to
        # the gateway's, and trusting the first would make the outcome depend on order.
        return grpc.StatusCode.UNAUTHENTICATED, f"ambiguous {key} metadata"
    value = values[0].strip()
    if not value:
        return grpc.StatusCode.UNAUTHENTICATED, f"blank {key}"
    if normalize_header_value(value) is None:
        return grpc.StatusCode.UNAUTHENTICATED, f"invalid {key}"
    return None


def _auth_denial(context: Any, aio: bool) -> _Denial | None:
    metadata: dict[str, list[str]] = {}
    for key, value in context.invocation_metadata() or ():
        if isinstance(value, str):
            metadata.setdefault(key.lower(), []).append(value)
    denial = _required(metadata, USER_ID_HEADER) or _required(metadata, TENANT_ID_HEADER)
    if denial is not None:
        return denial
    # The context interceptor is lenient: an over-cap roles header makes the whole identity
    # absent without aborting (gincommon's context interceptor answers Unauthenticated).
    rpc = get_request_context_or_none()
    if rpc is not None and rpc.identity_rejection is not None:
        return grpc.StatusCode.UNAUTHENTICATED, "invalid tenant roles"
    return None


def _guarded(handler: grpc.RpcMethodHandler, check: _Check, aio: bool) -> grpc.RpcMethodHandler:
    """``handler`` with ``check`` run before the behaviour; a denial aborts the RPC."""

    def wrap(behavior: Callable[..., Any]) -> Callable[..., Any]:
        if aio and inspect.iscoroutinefunction(behavior):

            async def run_coroutine(arg: Any, context: Any) -> Any:
                denial = check(context, True)
                if inspect.isawaitable(denial):
                    denial = await denial
                if denial is not None:
                    await context.abort(*denial)
                return await behavior(arg, context)

            return run_coroutine
        if aio and inspect.isasyncgenfunction(behavior):

            async def run_asyncgen(arg: Any, context: Any) -> Any:
                denial = check(context, True)
                if inspect.isawaitable(denial):
                    denial = await denial
                if denial is not None:
                    await context.abort(*denial)
                async for item in behavior(arg, context):
                    yield item

            return run_asyncgen

        def run(arg: Any, context: Any) -> Any:
            denial: Any = check(context, False)
            if denial is not None:
                context.abort(*denial)
            return behavior(arg, context)

        return run

    kw = {
        "request_deserializer": handler.request_deserializer,
        "response_serializer": handler.response_serializer,
    }
    if handler.unary_unary:
        return grpc.unary_unary_rpc_method_handler(wrap(handler.unary_unary), **kw)
    if handler.unary_stream:
        return grpc.unary_stream_rpc_method_handler(wrap(handler.unary_stream), **kw)
    if handler.stream_unary:
        return grpc.stream_unary_rpc_method_handler(wrap(handler.stream_unary), **kw)
    return grpc.stream_stream_rpc_method_handler(wrap(handler.stream_stream), **kw)


class _Interceptor(grpc.ServerInterceptor):  # type: ignore[misc]
    def __init__(self, check: _Check) -> None:
        self._check = check

    def intercept_service(
        self,
        continuation: Callable[[grpc.HandlerCallDetails], grpc.RpcMethodHandler],
        handler_call_details: grpc.HandlerCallDetails,
    ) -> grpc.RpcMethodHandler:
        handler = continuation(handler_call_details)
        if handler is None or is_health_method(handler_call_details.method):
            return handler
        return _guarded(handler, self._check, aio=False)


class _AsyncInterceptor(grpc.aio.ServerInterceptor):  # type: ignore[misc]
    def __init__(self, check: _Check) -> None:
        self._check = check

    async def intercept_service(
        self,
        continuation: Callable[[grpc.HandlerCallDetails], Awaitable[grpc.RpcMethodHandler]],
        handler_call_details: grpc.HandlerCallDetails,
    ) -> grpc.RpcMethodHandler:
        handler = await continuation(handler_call_details)
        if handler is None or is_health_method(handler_call_details.method):
            return handler
        return _guarded(handler, self._check, aio=True)


class RequireAuthServerInterceptor(_Interceptor):
    """Reject a call without exactly one valid ``x-user-id`` and ``x-tenant-id`` metadata entry
    (``UNAUTHENTICATED``: ``missing`` / ``ambiguous`` / ``blank`` / ``invalid`` ``<key>``), with
    the same validation as the HTTP ``require_authenticated_user`` (gincommon
    ``UnaryRequireAuthInterceptor`` / ``StreamRequireAuthInterceptor``)."""

    def __init__(self) -> None:
        super().__init__(_auth_denial)


class AsyncRequireAuthServerInterceptor(_AsyncInterceptor):
    """:class:`RequireAuthServerInterceptor` for ``grpc.aio`` servers."""

    def __init__(self) -> None:
        super().__init__(_auth_denial)


def _permission_check(action: str, resource: str, authorizer: Authorizer) -> _Check:
    def denial_for(outcome: BaseException) -> _Denial:
        rpc = get_request_context_or_none()
        if isinstance(outcome, AccessDenied):
            _logger.warning(
                "grpc authz: access denied",
                tenant_id=(rpc.tenant_id if rpc else None) or "",
                user_id=(rpc.user_id if rpc else None) or "",
                roles=list(rpc.roles) if rpc else [],
                action=action,
                resource=resource,
            )
            return grpc.StatusCode.PERMISSION_DENIED, "forbidden"
        _logger.error(
            "grpc authz: internal error",
            tenant_id=(rpc.tenant_id if rpc else None) or "",
            user_id=(rpc.user_id if rpc else None) or "",
            action=action,
            resource=resource,
            error_type=type(outcome).__name__,
        )
        return grpc.StatusCode.INTERNAL, "internal server error"

    def check(context: Any, aio: bool) -> Any:
        rpc = get_request_context_or_none()
        if rpc is None:
            # A misconfigured chain, not a server fault: ContextServerInterceptor must run first.
            return (
                grpc.StatusCode.FAILED_PRECONDITION,
                "request context missing: install ContextServerInterceptor before "
                "RequirePermissionServerInterceptor",
            )
        if rpc.identity_rejection is not None or not rpc.user_id or not rpc.tenant_id:
            # Never ask the policy about an unverified or anonymous identity.
            return grpc.StatusCode.UNAUTHENTICATED, "missing or invalid identity"
        is_async = inspect.iscoroutinefunction(authorizer.authorize)
        if not aio:
            if is_async:
                # A coroutine cannot be awaited on a threaded server: say so on every call.
                _logger.error("authz: an async authorizer needs a grpc.aio async handler")
                return grpc.StatusCode.INTERNAL, "internal server error"
            try:
                result = authorizer.authorize(rpc, action, resource)
            except Exception as exc:
                return denial_for(exc)
            if inspect.isawaitable(result):
                result.close()  # type: ignore[attr-defined]  # never awaited
                _logger.error("authz: an async authorizer needs a grpc.aio async handler")
                return grpc.StatusCode.INTERNAL, "internal server error"
            return None

        async def finish() -> _Denial | None:
            try:
                if is_async:
                    await authorizer.authorize(rpc, action, resource)
                else:
                    # A sync policy must not block the event loop; to_thread copies the context.
                    result = await asyncio.to_thread(authorizer.authorize, rpc, action, resource)
                    if inspect.isawaitable(result):
                        await result
            except Exception as exc:
                return denial_for(exc)
            return None

        return finish()

    return check


class RequirePermissionServerInterceptor(_Interceptor):
    """Allow a call only if ``authorizer`` permits ``action`` on ``resource`` for the bound
    RequestContext (gincommon ``RequirePermission`` interceptors): ``PERMISSION_DENIED`` for
    :class:`~fastapicommon.rbac.AccessDenied`, ``INTERNAL`` ``internal server error`` for any
    other failure (logged by type only), ``FAILED_PRECONDITION`` when no RequestContext is bound.
    The authorizer must be sync on a threaded server."""

    def __init__(self, action: str, resource: str, authorizer: Authorizer) -> None:
        super().__init__(_permission_check(action, resource, authorizer))


class AsyncRequirePermissionServerInterceptor(_AsyncInterceptor):
    """:class:`RequirePermissionServerInterceptor` for ``grpc.aio`` servers (the authorizer may
    be ``async``)."""

    def __init__(self, action: str, resource: str, authorizer: Authorizer) -> None:
        super().__init__(_permission_check(action, resource, authorizer))
