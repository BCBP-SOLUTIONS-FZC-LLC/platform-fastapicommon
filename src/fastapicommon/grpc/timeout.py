"""Per-RPC time limit for unary and streaming RPCs (platform-gincommon
``grpccommon.TimeoutUnaryInterceptor`` / ``TimeoutStreamInterceptor``, the gRPC counterpart of
``TimeoutMiddleware``).

Place it **after** (innermost of) the observability interceptors so the ``DeadlineExceeded`` the
client receives is what the metrics, log and span record::

    server = grpc.server(pool, interceptors=[ContextServerInterceptor(settings),
                                             TimeoutServerInterceptor(30)])

The limit is cooperative, like the HTTP one (OQ-17): a sync handler keeps running after the abort
and its late result is discarded; an ``async def`` handler is cancelled. Streaming RPCs are
limited too: the whole stream, from the call to its last message, must finish within the limit,
else it ends ``DEADLINE_EXCEEDED`` ``stream deadline exceeded``. ``grpc.health.v1`` RPCs
(including a long-lived ``Watch``) are never limited.

**Sync handlers run on a bounded pool** owned by the interceptor (``max_concurrent`` workers,
default 64), so a hung dependency cannot pile up unbounded threads: an abandoned handler keeps its
worker until it returns, and when every worker is busy a new call is answered
``RESOURCE_EXHAUSTED`` instead. Size it like the server's own ``max_workers``. A handler that
already ran past its deadline is never started, and thread-local state is per pool worker, not per
call. Prefer the ``grpc.aio`` interceptor (no threads for ``async def`` handlers).
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextvars
import inspect
import queue
import threading
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from typing import Any

import grpc

from fastapicommon.grpc.authz import is_health_method

DEADLINE_MESSAGE = "deadline exceeded"
STREAM_DEADLINE_MESSAGE = "stream deadline exceeded"
BUSY_MESSAGE = "too many concurrent requests"
DEFAULT_MAX_CONCURRENT = 64


def _limit(seconds: float, context: Any) -> float:
    """``seconds``, or the client's earlier deadline."""
    remaining_fn = getattr(context, "time_remaining", None)
    remaining = remaining_fn() if callable(remaining_fn) else None
    return seconds if remaining is None else min(seconds, max(remaining, 0.0))


class _Pool:
    """A bounded executor: at most ``size`` handlers run (or stay abandoned) at once."""

    def __init__(self, size: int) -> None:
        self._slots = threading.BoundedSemaphore(size)
        self._executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=size, thread_name_prefix="fastapicommon-grpc-timeout"
        )

    def submit(self, fn: Callable[[], Any]) -> concurrent.futures.Future[Any] | None:
        """Run ``fn`` on a worker, or ``None`` when every worker is busy."""
        if not self._slots.acquire(blocking=False):
            return None
        future = self._executor.submit(fn)
        future.add_done_callback(lambda _: self._slots.release())
        return future


def wrap_sync_unary(
    handler: grpc.RpcMethodHandler,
    seconds: float,
    pool: _Pool,
    message: str = DEADLINE_MESSAGE,
    arity: str = "unary_unary",
) -> grpc.RpcMethodHandler:
    original = getattr(handler, arity)

    def limited(request: Any, context: Any) -> Any:
        limit = _limit(seconds, context)
        if limit <= 0:  # the deadline already passed: nobody is waiting, so do not start
            context.abort(grpc.StatusCode.DEADLINE_EXCEEDED, message)
        run_in = contextvars.copy_context()
        future = pool.submit(lambda: run_in.run(original, request, context))
        if future is None:
            context.abort(grpc.StatusCode.RESOURCE_EXHAUSTED, BUSY_MESSAGE)
        assert future is not None  # abort raises
        try:
            return future.result(timeout=limit)
        except concurrent.futures.TimeoutError:
            context.abort(grpc.StatusCode.DEADLINE_EXCEEDED, message)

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


def wrap_sync_stream(
    handler: grpc.RpcMethodHandler, seconds: float, pool: _Pool
) -> grpc.RpcMethodHandler:
    """Limit a streaming handler (any arity) to ``seconds`` for the whole stream. A response
    stream is produced on a pool worker and relayed, so a handler blocked between messages is
    abandoned at the deadline; a unary response (client streaming) is limited like a unary RPC."""
    kw = {
        "request_deserializer": handler.request_deserializer,
        "response_serializer": handler.response_serializer,
    }
    if handler.stream_unary:
        return wrap_sync_unary(
            handler, seconds, pool, message=STREAM_DEADLINE_MESSAGE, arity="stream_unary"
        )
    behavior = handler.unary_stream or handler.stream_stream
    done = object()

    def limited_iter(arg: Any, context: Any) -> Iterator[Any]:
        limit = _limit(seconds, context)
        if limit <= 0:
            context.abort(grpc.StatusCode.DEADLINE_EXCEEDED, STREAM_DEADLINE_MESSAGE)
        deadline = time.monotonic() + limit
        items: queue.Queue[Any] = queue.Queue(maxsize=1)
        abandoned = threading.Event()
        run_in = contextvars.copy_context()

        def put(value: Any) -> bool:
            """Hand ``value`` to the relay, giving up once the stream was abandoned (a producer
            blocked on a full queue would otherwise hold its worker forever)."""
            while not abandoned.is_set():
                try:
                    items.put(value, timeout=0.1)
                    return True
                except queue.Full:
                    continue
            return False

        def produce() -> None:
            iterator = run_in.run(iter, run_in.run(behavior, arg, context))
            try:
                while True:
                    try:
                        item = run_in.run(next, iterator)
                    except StopIteration:
                        put((done, None))
                        return
                    if not put(("item", item)):
                        return
            except BaseException as exc:  # handed back to the RPC thread
                put(("error", exc))
            finally:
                close = getattr(iterator, "close", None)
                if callable(close):
                    run_in.run(close)  # let the handler's own cleanup run

        future = pool.submit(produce)
        if future is None:
            context.abort(grpc.StatusCode.RESOURCE_EXHAUSTED, BUSY_MESSAGE)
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
            abandoned.set()
            # Wake a producer blocked on the full queue at once; it then sees the flag and exits.
            while True:
                try:
                    items.get_nowait()
                except queue.Empty:
                    break

    if handler.unary_stream:
        return grpc.unary_stream_rpc_method_handler(limited_iter, **kw)
    return grpc.stream_stream_rpc_method_handler(limited_iter, **kw)


class TimeoutServerInterceptor(grpc.ServerInterceptor):  # type: ignore[misc]
    """Caps each RPC (the whole stream, for a streaming one) at ``seconds`` (an earlier client
    deadline is kept); zero or negative is a no-op. Aborts with ``DEADLINE_EXCEEDED``. Sync
    handlers run on a pool of ``max_concurrent`` workers (see the module docstring)."""

    def __init__(self, seconds: float, max_concurrent: int = DEFAULT_MAX_CONCURRENT) -> None:
        self._seconds = seconds
        self._pool = _Pool(max_concurrent)

    def intercept_service(
        self,
        continuation: Callable[[grpc.HandlerCallDetails], grpc.RpcMethodHandler],
        handler_call_details: grpc.HandlerCallDetails,
    ) -> grpc.RpcMethodHandler:
        handler = continuation(handler_call_details)
        if handler is None or self._seconds <= 0 or is_health_method(handler_call_details.method):
            return handler
        if handler.unary_unary:
            return wrap_sync_unary(handler, self._seconds, self._pool)
        return wrap_sync_stream(handler, self._seconds, self._pool)


class AsyncTimeoutServerInterceptor(grpc.aio.ServerInterceptor):  # type: ignore[misc]
    """:class:`TimeoutServerInterceptor` for ``grpc.aio`` servers: ``async def`` handlers are
    cancelled at the limit, sync handlers are limited like the threaded interceptor does (on a
    pool of ``max_concurrent`` workers)."""

    def __init__(self, seconds: float, max_concurrent: int = DEFAULT_MAX_CONCURRENT) -> None:
        self._seconds = seconds
        self._pool = _Pool(max_concurrent)

    async def intercept_service(
        self,
        continuation: Callable[[grpc.HandlerCallDetails], Awaitable[grpc.RpcMethodHandler]],
        handler_call_details: grpc.HandlerCallDetails,
    ) -> grpc.RpcMethodHandler:
        handler = await continuation(handler_call_details)
        if handler is None or self._seconds <= 0 or is_health_method(handler_call_details.method):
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
                return wrap_sync_unary(handler, self._seconds, self._pool)
            return wrap_sync_stream(handler, self._seconds, self._pool)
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
                    remaining = deadline - time.monotonic()
                    expiry = asyncio.timeout(max(remaining, 0.0))
                    try:
                        async with expiry:
                            item = await iterator.__anext__()
                    except StopAsyncIteration:
                        return
                    except TimeoutError:
                        if not expiry.expired():
                            raise  # the handler's own timeout, not ours
                        await context.abort(grpc.StatusCode.DEADLINE_EXCEEDED, message)
                    yield item

            if handler.unary_stream:
                return grpc.unary_stream_rpc_method_handler(limited_stream, **kw)
            return grpc.stream_stream_rpc_method_handler(limited_stream, **kw)

        async def limited(request: Any, context: Any) -> Any:
            expiry = asyncio.timeout(_limit(seconds, context))
            try:
                async with expiry:
                    return await behavior(request, context)
            except TimeoutError:
                if not expiry.expired():
                    raise  # the handler's own timeout, not ours
                await context.abort(grpc.StatusCode.DEADLINE_EXCEEDED, message)

        if handler.unary_unary:
            return grpc.unary_unary_rpc_method_handler(limited, **kw)
        if handler.stream_unary:
            return grpc.stream_unary_rpc_method_handler(limited, **kw)
        if handler.unary_stream:  # a coroutine that writes with context.write
            return grpc.unary_stream_rpc_method_handler(limited, **kw)
        return grpc.stream_stream_rpc_method_handler(limited, **kw)
