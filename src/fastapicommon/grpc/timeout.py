"""Per-RPC time limit for unary RPCs (platform-gincommon ``grpccommon.TimeoutUnaryInterceptor``,
the gRPC counterpart of ``TimeoutMiddleware``).

Place it **after** (innermost of) the observability interceptors so the ``DeadlineExceeded`` the
client receives is what the metrics, log and span record::

    server = grpc.server(pool, interceptors=[ContextServerInterceptor(settings),
                                             TimeoutServerInterceptor(30)])

The limit is cooperative, like the HTTP one (OQ-17): a sync handler keeps running in its worker
thread after the abort and its late result is discarded; an ``async def`` handler is cancelled.
Streaming RPCs are not limited.
"""

from __future__ import annotations

import asyncio
import contextvars
import inspect
import threading
from collections.abc import Awaitable, Callable
from typing import Any

import grpc

DEADLINE_MESSAGE = "deadline exceeded"


def _limit(seconds: float, context: Any) -> float:
    """``seconds``, or the client's earlier deadline."""
    remaining_fn = getattr(context, "time_remaining", None)
    remaining = remaining_fn() if callable(remaining_fn) else None
    return seconds if remaining is None else min(seconds, max(remaining, 0.0))


def wrap_sync_unary(handler: grpc.RpcMethodHandler, seconds: float) -> grpc.RpcMethodHandler:
    original = handler.unary_unary

    def limited(request: Any, context: Any) -> Any:
        box: list[Any] = []
        failure: list[BaseException] = []
        run_in = contextvars.copy_context()

        def target() -> None:
            try:
                box.append(run_in.run(original, request, context))
            except BaseException as exc:  # handed back to the RPC thread
                failure.append(exc)

        worker = threading.Thread(target=target, daemon=True)
        worker.start()
        worker.join(_limit(seconds, context))
        if worker.is_alive():
            context.abort(grpc.StatusCode.DEADLINE_EXCEEDED, DEADLINE_MESSAGE)
        if failure:
            raise failure[0]
        return box[0]

    return grpc.unary_unary_rpc_method_handler(
        limited,
        request_deserializer=handler.request_deserializer,
        response_serializer=handler.response_serializer,
    )


class TimeoutServerInterceptor(grpc.ServerInterceptor):  # type: ignore[misc]
    """Caps each unary RPC at ``seconds`` (an earlier client deadline is kept); zero or negative
    is a no-op. Aborts with ``DEADLINE_EXCEEDED``."""

    def __init__(self, seconds: float) -> None:
        self._seconds = seconds

    def intercept_service(
        self,
        continuation: Callable[[grpc.HandlerCallDetails], grpc.RpcMethodHandler],
        handler_call_details: grpc.HandlerCallDetails,
    ) -> grpc.RpcMethodHandler:
        handler = continuation(handler_call_details)
        if handler is None or self._seconds <= 0 or not handler.unary_unary:
            return handler
        return wrap_sync_unary(handler, self._seconds)


class AsyncTimeoutServerInterceptor(grpc.aio.ServerInterceptor):  # type: ignore[misc]
    """:class:`TimeoutServerInterceptor` for ``grpc.aio`` servers: ``async def`` handlers are
    cancelled at the limit, sync handlers are limited like the threaded interceptor does."""

    def __init__(self, seconds: float) -> None:
        self._seconds = seconds

    async def intercept_service(
        self,
        continuation: Callable[[grpc.HandlerCallDetails], Awaitable[grpc.RpcMethodHandler]],
        handler_call_details: grpc.HandlerCallDetails,
    ) -> grpc.RpcMethodHandler:
        handler = await continuation(handler_call_details)
        if handler is None or self._seconds <= 0 or not handler.unary_unary:
            return handler
        original = handler.unary_unary
        if not inspect.iscoroutinefunction(original):
            return wrap_sync_unary(handler, self._seconds)
        seconds = self._seconds

        async def limited(request: Any, context: Any) -> Any:
            try:
                return await asyncio.wait_for(
                    original(request, context), timeout=_limit(seconds, context)
                )
            except TimeoutError:
                await context.abort(grpc.StatusCode.DEADLINE_EXCEEDED, DEADLINE_MESSAGE)

        return grpc.unary_unary_rpc_method_handler(
            limited,
            request_deserializer=handler.request_deserializer,
            response_serializer=handler.response_serializer,
        )
