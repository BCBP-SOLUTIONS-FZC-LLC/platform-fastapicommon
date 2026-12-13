"""Pluggable permission checks (platform-gincommon ``port.Authorizer`` and ``RequirePermission``).

The library owns the *mechanism* — context lookup, audit logging, 403 / 500 mapping — and the
service owns the *policy*: implement :class:`Authorizer` and hand it to :class:`RequirePermission`
(HTTP) or ``fastapicommon.grpc.RequirePermissionServerInterceptor`` (gRPC).
"""

from __future__ import annotations

import inspect
from typing import Any, Protocol

from starlette.concurrency import run_in_threadpool

from fastapicommon.context import RequestContext, get_request_context_or_none
from fastapicommon.exceptions import ForbiddenException, PlatformException, UnauthorizedException
from fastapicommon.logging import get_logger
from fastapicommon.logging.audit import log_access_denied
from fastapicommon.rbac.dependencies import DETAIL_FORBIDDEN

_logger = get_logger("fastapicommon.authz")


class AccessDenied(Exception):  # noqa: N818 - like gincommon's ErrForbidden
    """Raised by an :class:`Authorizer` to deny (403 / ``PERMISSION_DENIED``). Any other exception
    is an internal failure (500 / ``INTERNAL``): logged by type only, never answered with its
    message."""


class Authorizer(Protocol):
    """Decides whether ``context`` may perform ``action`` on ``resource``: return normally to
    allow, raise :class:`AccessDenied` to deny. May be ``async``."""

    def authorize(self, context: RequestContext, action: str, resource: str) -> Any:
        raise NotImplementedError


async def authorize(authorizer: Authorizer, action: str, resource: str) -> None:
    """Run ``authorizer`` for the bound RequestContext; the shared core of the HTTP dependency.

    Raises ``ForbiddenException`` on a denial and ``PlatformException`` (an unclassified-free 500
    without detail) when the context is missing, or the authorizer fails.
    """
    context = get_request_context_or_none()
    if context is None:
        _logger.error("authz: request context missing", action=action, resource=resource)
        raise PlatformException()
    if context.identity_rejection is not None or not context.user_id or not context.tenant_id:
        # Never ask the policy about an unverified or anonymous identity.
        raise UnauthorizedException()
    try:
        if inspect.iscoroutinefunction(authorizer.authorize):
            result = await authorizer.authorize(context, action, resource)
        else:
            # A sync policy (a database or HTTP lookup) must not block the event loop; the thread
            # keeps the request context (contextvars are copied).
            result = await run_in_threadpool(authorizer.authorize, context, action, resource)
            if inspect.isawaitable(result):
                await result
    except AccessDenied:
        log_access_denied(action, resource)
        raise ForbiddenException(DETAIL_FORBIDDEN) from None
    except Exception as exc:
        _logger.error(
            "authz: internal authorization error",
            tenant_id=context.tenant_id or "",
            user_id=context.user_id or "",
            action=action,
            resource=resource,
            error_type=type(exc).__name__,
        )
        raise PlatformException() from None


class RequirePermission:
    """FastAPI dependency: allow the request only if ``authorizer`` permits ``action`` on
    ``resource`` for the current identity.

    Usage: ``Depends(RequirePermission("tender.read", "tender", authorizer))``. A denial is a 403
    ``platform/forbidden`` problem (and the ``authz: access denied`` audit entry); an authorizer
    failure or a missing RequestContext is a 500 problem without detail.
    """

    def __init__(self, action: str, resource: str, authorizer: Authorizer) -> None:
        self.action = action
        self.resource = resource
        self.authorizer = authorizer

    async def __call__(self) -> None:
        await authorize(self.authorizer, self.action, self.resource)
