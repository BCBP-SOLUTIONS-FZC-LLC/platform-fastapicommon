"""Per-RPC time limit for unary RPCs (platform-gincommon ``grpccommon.TimeoutUnaryInterceptor``,
the gRPC counterpart of ``TimeoutMiddleware``).

Place it **after** (innermost of) the observability interceptors so the ``DeadlineExceeded`` the
client receives is what the metrics, log and span record::

    server = grpc.server(pool, interceptors=[ContextServerInterceptor(settings),
                                             TimeoutServerInterceptor(30)])

The limit is cooperative, like the HTTP one (OQ-17): a sync handler keeps running in its worker
thread after the abort and its late result is discarded; an ``async def`` handler is cancelled.
Streaming RPCs are limited too (gincommon ``TimeoutStreamInterceptor``): the whole stream, from the
call to its last message, must finish within the limit, else it ends ``DEADLINE_EXCEEDED``
``stream deadline exceeded``.
"""

from __future__ import annotations

import asyncio
import contextvars
import inspect
import queue
import threading
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from typing import Any

import grpc

DEADLINE_MESSAGE = "deadline exceeded"
STREAM_DEADLINE_MESSAGE = "stream deadline exceeded"


def _limit(seconds: float, context: Any) -> float:
    """``seconds``, or the client's earlier deadline."""
    remaining_fn = getattr(context, "time_remaining", None)
    remaining = remaining_fn() if callable(remaining_fn) else None
    return seconds if remaining is None else min(seconds, max(remaining, 0.0))


def wrap_sync_unary(
    handler: grpc.RpcMethodHandler,
    seconds: float,
    message: str = DEADLINE_MESSAGE,
    arity: str = "unary_unary",
) -> grpc.RpcMethodHandler:
    original = getattr(handler, arity)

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
            context.abort(grpc.StatusCode.DEADLINE_EXCEEDED, message)
        if failure:
            raise failure[0]
        return box[0]

    make = (
        grpc.unary_unary_rpc_method_handler
        if arity == "unary_unary"
        else grpc.stream_unary_rpc_method_handler
    )
    return make(
        limited,
        request_deserializer=handler.request_deserializer,
        response_serializer=handler.response_serializer,
    )


def wrap_sync_stream(handler: grpc.RpcMethodHandler, seconds: float) -> grpc.RpcMethodHandler:
    """Limit a streaming handler (any arity) to ``seconds`` for the whole stream. A response
    stream is produced on a worker thread and relayed, so a handler blocked between messages is
    abandoned at the deadline; a unary response (client streaming) is limited like a unary RPC."""
    kw = {
        "request_deserializer": handler.request_deserializer,
        "response_serializer": handler.response_serializer,
    }
    if handler.stream_unary:
        limited = wrap_sync_unary(
            handler, seconds, message=STREAM_DEADLINE_MESSAGE, arity="stream_unary"
        )
        return limited
    behavior = handler.unary_stream or handler.stream_stream
    done = object()

    def limited_iter(arg: Any, context: Any) -> Iterator[Any]:
        deadline = time.monotonic() + _limit(seconds, context)
        items: queue.Queue[Any] = queue.Queue(maxsize=1)
        abandoned = threading.Event()
        run_in = contextvars.copy_context()

        def produce() -> None:
            try:
                for item in run_in.run(behavior, arg, context):
                    if abandoned.is_set():
                        return
                    items.put(("item", item))
                items.put((done, None))
            except BaseException as exc:  # handed back to the RPC thread
                items.put(("error", exc))

        threading.Thread(target=produce, daemon=True).start()
        try:
            while True:
                try:
                    kind, value = items.get(timeout=max(deadline - time.monotonic(), 0.0))
                except queue.Empty:
                    context.abort(grpc.StatusCode.DEADLINE_EXCEEDED, STREAM_DEADLINE_MESSAGE)
                if kind is done:
                    return
                if kind == "error":
                    raise value
                yield value
        finally:
            # A producer blocked on the full queue is released by one drain, then sees the flag.
            abandoned.set()
            while True:
                try:
                    items.get_nowait()
                except queue.Empty:
                    break

    if handler.unary_stream:
        return grpc.unary_stream_rpc_method_handler(limited_iter, **kw)
    return grpc.stream_stream_rpc_method_handler(limited_iter, **kw)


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
        if handler is None or self._seconds <= 0:
            return handler
        if handler.unary_unary:
            return wrap_sync_unary(handler, self._seconds)
        return wrap_sync_stream(handler, self._seconds)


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
        if handler is None or self._seconds <= 0:
            return handler
        behavior = (
            handler.unary_unary
            or handler.unary_stream
            or handler.stream_unary
            or handler.stream_stream
        )
        is_async = inspect.iscoroutinefunction(behavior) or inspect.isasyncgenfunction(behavior)
        if not is_async:
            if handler.unary_unary:
                return wrap_sync_unary(handler, self._seconds)
            return wrap_sync_stream(handler, self._seconds)
        seconds = self._seconds
        kw = {
            "request_deserializer": handler.request_deserializer,
            "response_serializer": handler.response_serializer,
        }
        message = DEADLINE_MESSAGE if handler.unary_unary else STREAM_DEADLINE_MESSAGE

        if inspect.isasyncgenfunction(behavior):

            async def limited_stream(request: Any, context: Any) -> AsyncIterator[Any]:
                deadline = time.monotonic() + _limit(seconds, context)
                iterator = behavior(request, context).__aiter__()
                while True:
                    try:
                        item = await asyncio.wait_for(
                            iterator.__anext__(), timeout=max(deadline - time.monotonic(), 0.0)
                        )
                    except StopAsyncIteration:
                        return
                    except TimeoutError:
                        await context.abort(grpc.StatusCode.DEADLINE_EXCEEDED, message)
                    yield item

            if handler.unary_stream:
                return grpc.unary_stream_rpc_method_handler(limited_stream, **kw)
            return grpc.stream_stream_rpc_method_handler(limited_stream, **kw)

        async def limited(request: Any, context: Any) -> Any:
            try:
                return await asyncio.wait_for(
                    behavior(request, context), timeout=_limit(seconds, context)
                )
            except TimeoutError:
                await context.abort(grpc.StatusCode.DEADLINE_EXCEEDED, message)

        if handler.unary_unary:
            return grpc.unary_unary_rpc_method_handler(limited, **kw)
        if handler.stream_unary:
            return grpc.stream_unary_rpc_method_handler(limited, **kw)
        if handler.unary_stream:  # a coroutine that writes with context.write
            return grpc.unary_stream_rpc_method_handler(limited, **kw)
        return grpc.stream_stream_rpc_method_handler(limited, **kw)
