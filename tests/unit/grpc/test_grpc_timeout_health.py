"""Timeout interceptors, ``register_health`` and ``register_known_methods`` (gincommon
``TimeoutUnaryInterceptor``, ``RegisterHealth``, ``RegisterKnownMethods``)."""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections.abc import AsyncIterator, Iterator
from concurrent import futures
from types import SimpleNamespace
from typing import Any

import grpc
import pytest
from grpc_health.v1 import health_pb2, health_pb2_grpc

from fastapicommon.grpc import (
    AsyncTimeoutServerInterceptor,
    ContextServerInterceptor,
    TimeoutServerInterceptor,
    register_health,
    register_known_methods,
)
from fastapicommon.metrics.platform import grpc_method_label

SECRET = "pq: duplicate key users_email_key email=john@example.com"
_DETAILS = SimpleNamespace(method="/t.T/M")


def _ident(b: bytes) -> bytes:
    return b


def _slow(request: bytes, context: grpc.ServicerContext) -> bytes:
    time.sleep(2)
    return b"late"


def _fast(request: bytes, context: grpc.ServicerContext) -> bytes:
    return b"ok"


def _boom(request: bytes, context: grpc.ServicerContext) -> bytes:
    raise RuntimeError(SECRET)


def _stream(request: bytes, context: grpc.ServicerContext) -> Iterator[bytes]:
    time.sleep(0.01)
    yield b"s"


HANDLERS = {
    "Slow": grpc.unary_unary_rpc_method_handler(_slow, _ident, _ident),
    "Fast": grpc.unary_unary_rpc_method_handler(_fast, _ident, _ident),
    "Boom": grpc.unary_unary_rpc_method_handler(_boom, _ident, _ident),
    "Stream": grpc.unary_stream_rpc_method_handler(_stream, _ident, _ident),
}


@pytest.fixture
def sync_channel() -> Iterator[grpc.Channel]:
    server = grpc.server(
        futures.ThreadPoolExecutor(max_workers=4),
        interceptors=[ContextServerInterceptor(), TimeoutServerInterceptor(0.2)],
    )
    server.add_generic_rpc_handlers((grpc.method_handlers_generic_handler("t.T", HANDLERS),))
    port = server.add_insecure_port("127.0.0.1:0")
    server.start()
    channel = grpc.insecure_channel(f"127.0.0.1:{port}")
    try:
        yield channel
    finally:
        channel.close()
        server.stop(None)


def _call(channel: grpc.Channel, name: str, **kwargs: Any) -> Any:
    return channel.unary_unary(f"/t.T/{name}", _ident, _ident)(b"x", **kwargs)


def test_sync_slow_handler_is_deadline_exceeded(sync_channel: grpc.Channel) -> None:
    started = time.monotonic()
    with pytest.raises(grpc.RpcError) as info:
        _call(sync_channel, "Slow")
    assert info.value.code() is grpc.StatusCode.DEADLINE_EXCEEDED
    assert info.value.details() == "deadline exceeded"
    assert time.monotonic() - started < 1.5


def test_sync_fast_handler_and_streams_are_untouched(sync_channel: grpc.Channel) -> None:
    assert _call(sync_channel, "Fast") == b"ok"
    stream = sync_channel.unary_stream("/t.T/Stream", _ident, _ident)(b"x")
    assert list(stream) == [b"s"]  # streaming RPCs are not limited


def test_sync_handler_exception_is_sanitized_and_never_leaks(
    sync_channel: grpc.Channel, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    with pytest.raises(grpc.RpcError) as info:
        _call(sync_channel, "Boom")
    assert info.value.code() is grpc.StatusCode.INTERNAL
    assert info.value.details() == "internal server error"
    assert SECRET not in caplog.text


def test_sync_a_zero_limit_is_a_noop() -> None:
    interceptor = TimeoutServerInterceptor(0)
    handler = HANDLERS["Slow"]
    assert interceptor.intercept_service(lambda details: handler, _DETAILS) is handler  # type: ignore[arg-type]
    assert interceptor.intercept_service(lambda details: None, _DETAILS) is None  # type: ignore[arg-type,return-value]


def test_sync_the_clients_earlier_deadline_is_kept(sync_channel: grpc.Channel) -> None:
    with pytest.raises(grpc.RpcError) as info:
        _call(sync_channel, "Slow", timeout=0.05)
    assert info.value.code() is grpc.StatusCode.DEADLINE_EXCEEDED


async def _async_slow(request: bytes, context: grpc.aio.ServicerContext) -> bytes:
    await asyncio.sleep(2)
    return b"late"  # pragma: no cover


async def _async_fast(request: bytes, context: grpc.aio.ServicerContext) -> bytes:
    return b"ok"


@pytest.fixture
async def aio_channel() -> AsyncIterator[grpc.aio.Channel]:
    handlers = {
        "Slow": grpc.unary_unary_rpc_method_handler(_async_slow, _ident, _ident),
        "Fast": grpc.unary_unary_rpc_method_handler(_async_fast, _ident, _ident),
        "SyncSlow": grpc.unary_unary_rpc_method_handler(_slow, _ident, _ident),
        "Stream": grpc.unary_stream_rpc_method_handler(_stream, _ident, _ident),
    }
    server = grpc.aio.server(
        interceptors=[AsyncTimeoutServerInterceptor(0.2)],
        migration_thread_pool=futures.ThreadPoolExecutor(max_workers=4),
    )
    server.add_generic_rpc_handlers((grpc.method_handlers_generic_handler("t.T", handlers),))
    port = server.add_insecure_port("127.0.0.1:0")
    await server.start()
    channel = grpc.aio.insecure_channel(f"127.0.0.1:{port}")
    try:
        yield channel
    finally:
        await channel.close()
        await server.stop(None)


async def test_aio_async_and_sync_handlers_are_limited(aio_channel: grpc.aio.Channel) -> None:
    for name in ("Slow", "SyncSlow"):
        with pytest.raises(grpc.aio.AioRpcError) as info:
            await aio_channel.unary_unary(f"/t.T/{name}", _ident, _ident)(b"x")
        assert info.value.code() is grpc.StatusCode.DEADLINE_EXCEEDED
    assert await aio_channel.unary_unary("/t.T/Fast", _ident, _ident)(b"x") == b"ok"


async def test_aio_streams_and_zero_limit_pass_through() -> None:
    interceptor = AsyncTimeoutServerInterceptor(0)
    handler = HANDLERS["Slow"]

    async def continuation(details: Any) -> Any:
        return handler

    assert await interceptor.intercept_service(continuation, _DETAILS) is handler  # type: ignore[arg-type]
    stream = AsyncTimeoutServerInterceptor(1)
    stream_handler = HANDLERS["Stream"]

    async def continue_stream(details: Any) -> Any:
        return stream_handler

    # Streams are limited too: the handler comes back wrapped, not unchanged.
    wrapped = await stream.intercept_service(continue_stream, _DETAILS)  # type: ignore[arg-type]
    assert wrapped is not stream_handler and wrapped.unary_stream is not None

    async def nothing(details: Any) -> Any:
        return None

    assert await stream.intercept_service(nothing, _DETAILS) is None  # type: ignore[arg-type]


def test_register_health_serves_and_reports_status() -> None:
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=2))
    servicer = register_health(server)
    port = server.add_insecure_port("127.0.0.1:0")
    server.start()
    try:
        with grpc.insecure_channel(f"127.0.0.1:{port}") as channel:
            stub = health_pb2_grpc.HealthStub(channel)
            request = health_pb2.HealthCheckRequest(service="")
            assert stub.Check(request).status == health_pb2.HealthCheckResponse.SERVING
            servicer.enter_graceful_shutdown()
            assert stub.Check(request).status == health_pb2.HealthCheckResponse.NOT_SERVING
    finally:
        server.stop(None)


async def test_register_health_on_an_aio_server() -> None:
    server = grpc.aio.server()
    register_health(server)
    port = server.add_insecure_port("127.0.0.1:0")
    await server.start()
    try:
        async with grpc.aio.insecure_channel(f"127.0.0.1:{port}") as channel:
            stub = health_pb2_grpc.HealthStub(channel)
            response = await stub.Check(health_pb2.HealthCheckRequest(service=""))
            assert response.status == health_pb2.HealthCheckResponse.SERVING
    finally:
        await server.stop(None)


def test_known_methods_allow_list() -> None:
    assert grpc_method_label("/pkg.Foo/Bar") == "/pkg.Foo/Bar"  # pattern-bounded only
    descriptor = health_pb2.DESCRIPTOR.services_by_name["Health"]
    register_known_methods(descriptor, "/pkg.Foo/Bar", "not a method")
    assert grpc_method_label("/grpc.health.v1.Health/Check") == "/grpc.health.v1.Health/Check"
    assert grpc_method_label("/pkg.Foo/Bar") == "/pkg.Foo/Bar"
    assert grpc_method_label("/pkg.Foo/Other") == "unknown"  # well-formed but not served
    assert grpc_method_label("not a method") == "unknown"


# ----------------------------------------------------------------------------- streaming RPCs


def _slow_between(request: Any, context: Any) -> Iterator[bytes]:
    yield b"first"
    time.sleep(2)
    yield b"late"


def _slow_bidi(requests: Iterator[bytes], context: Any) -> Iterator[bytes]:
    yield from requests
    time.sleep(2)
    yield b"late"


def _slow_client_stream(requests: Iterator[bytes], context: Any) -> bytes:
    list(requests)
    time.sleep(2)
    return b"late"


def _quick_stream(request: Any, context: Any) -> Iterator[bytes]:
    yield b"a"
    yield b"b"


def _stream_boom(request: Any, context: Any) -> Iterator[bytes]:
    yield b"a"
    raise RuntimeError(SECRET)


STREAM_HANDLERS = {
    "SlowBetween": grpc.unary_stream_rpc_method_handler(_slow_between, _ident, _ident),
    "SlowBidi": grpc.stream_stream_rpc_method_handler(_slow_bidi, _ident, _ident),
    "SlowClient": grpc.stream_unary_rpc_method_handler(_slow_client_stream, _ident, _ident),
    "Quick": grpc.unary_stream_rpc_method_handler(_quick_stream, _ident, _ident),
    "Boom": grpc.unary_stream_rpc_method_handler(_stream_boom, _ident, _ident),
}


@pytest.fixture
def stream_channel() -> Iterator[grpc.Channel]:
    server = grpc.server(
        futures.ThreadPoolExecutor(max_workers=6),
        interceptors=[ContextServerInterceptor(), TimeoutServerInterceptor(0.3)],
    )
    server.add_generic_rpc_handlers(
        (grpc.method_handlers_generic_handler("t.St", STREAM_HANDLERS),)
    )
    port = server.add_insecure_port("127.0.0.1:0")
    server.start()
    channel = grpc.insecure_channel(f"127.0.0.1:{port}")
    try:
        yield channel
    finally:
        channel.close()
        server.stop(None)


def test_sync_streams_are_limited_as_a_whole(stream_channel: grpc.Channel) -> None:
    started = time.monotonic()
    got: list[bytes] = []
    with pytest.raises(grpc.RpcError) as info:
        for message in stream_channel.unary_stream("/t.St/SlowBetween", _ident, _ident)(b"x"):
            got.append(message)
    assert got == [b"first"]  # what was produced before the deadline is delivered
    assert info.value.code() is grpc.StatusCode.DEADLINE_EXCEEDED
    assert info.value.details() == "stream deadline exceeded"
    with pytest.raises(grpc.RpcError) as info:
        list(stream_channel.stream_stream("/t.St/SlowBidi", _ident, _ident)(iter([b"1"])))
    assert info.value.details() == "stream deadline exceeded"
    with pytest.raises(grpc.RpcError) as info:
        stream_channel.stream_unary("/t.St/SlowClient", _ident, _ident)(iter([b"1"]))
    assert info.value.code() is grpc.StatusCode.DEADLINE_EXCEEDED
    assert info.value.details() == "stream deadline exceeded"
    assert time.monotonic() - started < 3


def test_a_quick_stream_and_a_failing_stream(stream_channel: grpc.Channel) -> None:
    assert list(stream_channel.unary_stream("/t.St/Quick", _ident, _ident)(b"x")) == [b"a", b"b"]
    with pytest.raises(grpc.RpcError) as info:
        list(stream_channel.unary_stream("/t.St/Boom", _ident, _ident)(b"x"))
    assert info.value.code() is grpc.StatusCode.INTERNAL  # sanitized by the context interceptor
    assert info.value.details() == "internal server error"


async def _a_slow_between(request: bytes, context: Any) -> AsyncIterator[bytes]:
    yield b"first"
    await asyncio.sleep(2)
    yield b"late"  # pragma: no cover


async def _a_quick(request: bytes, context: Any) -> AsyncIterator[bytes]:
    yield b"a"


async def _a_slow_client(requests: Any, context: Any) -> bytes:
    await asyncio.sleep(2)
    return b"late"  # pragma: no cover


async def _a_write_slow(request: bytes, context: Any) -> None:
    await context.write(b"w")
    await asyncio.sleep(2)


async def _a_bidi_write(requests: Any, context: Any) -> None:
    async for item in requests:
        await context.write(item)
    await asyncio.sleep(2)


async def _a_bidi_slow(requests: Any, context: Any) -> AsyncIterator[bytes]:
    async for item in requests:
        yield item
    await asyncio.sleep(2)
    yield b"late"  # pragma: no cover


@pytest.fixture
async def aio_stream_channel() -> AsyncIterator[grpc.aio.Channel]:
    handlers = {
        "SlowBetween": grpc.unary_stream_rpc_method_handler(_a_slow_between, _ident, _ident),
        "Quick": grpc.unary_stream_rpc_method_handler(_a_quick, _ident, _ident),
        "SlowClient": grpc.stream_unary_rpc_method_handler(_a_slow_client, _ident, _ident),
        "WriteSlow": grpc.unary_stream_rpc_method_handler(_a_write_slow, _ident, _ident),
        "Bidi": grpc.stream_stream_rpc_method_handler(_a_bidi_slow, _ident, _ident),
        "BidiWrite": grpc.stream_stream_rpc_method_handler(_a_bidi_write, _ident, _ident),
        "SyncStream": grpc.unary_stream_rpc_method_handler(_slow_between, _ident, _ident),
    }
    server = grpc.aio.server(
        interceptors=[AsyncTimeoutServerInterceptor(0.3)],
        migration_thread_pool=futures.ThreadPoolExecutor(max_workers=4),
    )
    server.add_generic_rpc_handlers((grpc.method_handlers_generic_handler("t.St", handlers),))
    port = server.add_insecure_port("127.0.0.1:0")
    await server.start()
    channel = grpc.aio.insecure_channel(f"127.0.0.1:{port}")
    try:
        yield channel
    finally:
        await channel.close()
        await server.stop(None)


async def test_aio_streams_are_limited_whatever_the_handler_kind(
    aio_stream_channel: grpc.aio.Channel,
) -> None:
    ch = aio_stream_channel
    assert [m async for m in ch.unary_stream("/t.St/Quick", _ident, _ident)(b"x")] == [b"a"]
    for name in ("SlowBetween", "WriteSlow", "SyncStream"):
        with pytest.raises(grpc.aio.AioRpcError) as info:
            async for _ in ch.unary_stream(f"/t.St/{name}", _ident, _ident)(b"x"):
                pass
        assert info.value.code() is grpc.StatusCode.DEADLINE_EXCEEDED
        assert info.value.details() == "stream deadline exceeded"

    async def one() -> AsyncIterator[bytes]:
        yield b"1"

    with pytest.raises(grpc.aio.AioRpcError) as info:
        await ch.stream_unary("/t.St/SlowClient", _ident, _ident)(one())
    assert info.value.details() == "stream deadline exceeded"
    for name in ("Bidi", "BidiWrite"):
        with pytest.raises(grpc.aio.AioRpcError) as info:
            async for _ in ch.stream_stream(f"/t.St/{name}", _ident, _ident)(one()):
                pass
        assert info.value.details() == "stream deadline exceeded"


# ------------------------------------------------------------------ bounded pool and hardening


def _worker_threads() -> int:
    import threading

    return sum(t.name.startswith("fastapicommon-grpc-timeout") for t in threading.enumerate())


def test_abandoned_streams_release_their_pool_workers() -> None:
    """Regression: the producer thread of an abandoned stream blocked forever on a full queue
    (100 of 100 leaked), so the relay's single drain freed nothing."""
    interceptor = TimeoutServerInterceptor(5, max_concurrent=4)

    def three(request: Any, context: Any) -> Iterator[bytes]:
        yield b"1"
        yield b"2"
        yield b"3"

    handler = interceptor.intercept_service(
        lambda d: grpc.unary_stream_rpc_method_handler(three, _ident, _ident), _DETAILS
    )

    class Ctx:
        def time_remaining(self) -> None:
            return None

        def abort(self, code: Any, details: str) -> None:
            raise AssertionError("abort")

    for _ in range(40):  # far more than the 4 workers: a leak would exhaust the pool
        for _attempt in range(100):  # a worker is freed within a moment of the abandon
            try:
                stream = handler.unary_stream(b"x", Ctx())
                assert next(stream) == b"1"
                break
            except AssertionError:
                time.sleep(0.02)
        else:
            pytest.fail("the pool never recovered: abandoned producers leaked their workers")
        stream.close()  # the client went away with items still pending
    deadline = time.monotonic() + 5
    while _worker_threads() and interceptor._pool._slots._value < 4 and time.monotonic() < deadline:
        time.sleep(0.05)
    assert interceptor._pool._slots._value == 4  # every worker is free again


def test_a_saturated_pool_answers_resource_exhausted_and_recovers() -> None:
    release = threading.Event()

    def blocked(request: bytes, context: Any) -> bytes:
        release.wait(5)
        return b"done"

    interceptor = TimeoutServerInterceptor(5, max_concurrent=1)
    server = grpc.server(
        futures.ThreadPoolExecutor(max_workers=4),
        interceptors=[interceptor],
    )
    server.add_generic_rpc_handlers(
        (
            grpc.method_handlers_generic_handler(
                "t.B", {"Blocked": grpc.unary_unary_rpc_method_handler(blocked, _ident, _ident)}
            ),
        )
    )
    port = server.add_insecure_port("127.0.0.1:0")
    server.start()
    try:
        with grpc.insecure_channel(f"127.0.0.1:{port}") as channel:
            call = channel.unary_unary("/t.B/Blocked", _ident, _ident)
            first = call.future(b"x")
            time.sleep(0.3)
            with pytest.raises(grpc.RpcError) as info:
                call(b"x")
            assert info.value.code() is grpc.StatusCode.RESOURCE_EXHAUSTED
            assert info.value.details() == "too many concurrent requests"
            release.set()
            assert first.result(timeout=5) == b"done"
            assert call(b"x") == b"done"  # the worker is free again
    finally:
        server.stop(None)


def test_a_handler_is_not_started_when_the_deadline_already_passed() -> None:
    started: list[bool] = []

    def side_effect(request: bytes, context: Any) -> bytes:
        started.append(True)
        return b"x"

    handler = TimeoutServerInterceptor(5).intercept_service(
        lambda d: grpc.unary_unary_rpc_method_handler(side_effect, _ident, _ident), _DETAILS
    )

    class Expired:
        def time_remaining(self) -> float:
            return 0.0

        def abort(self, code: Any, details: str) -> None:
            raise RuntimeError(f"{code.name}:{details}")

    with pytest.raises(RuntimeError, match="DEADLINE_EXCEEDED:deadline exceeded"):
        handler.unary_unary(b"x", Expired())
    stream_handler = TimeoutServerInterceptor(5).intercept_service(
        lambda d: grpc.unary_stream_rpc_method_handler(_quick_stream, _ident, _ident), _DETAILS
    )
    with pytest.raises(RuntimeError, match="stream deadline exceeded"):
        next(stream_handler.unary_stream(b"x", Expired()))
    assert started == []


def test_health_rpcs_are_never_limited() -> None:
    handler = grpc.unary_stream_rpc_method_handler(_quick_stream, _ident, _ident)
    health = SimpleNamespace(method="/grpc.health.v1.Health/Watch")
    assert TimeoutServerInterceptor(1).intercept_service(lambda d: handler, health) is handler


async def test_aio_a_handlers_own_timeout_is_not_reported_as_our_deadline() -> None:
    """Regression: any TimeoutError (an httpx / socket / asyncio.timeout call in the handler) was
    answered DEADLINE_EXCEEDED; only the interceptor's own expiry is."""

    async def own_timeout(request: bytes, context: Any) -> bytes:
        raise TimeoutError(SECRET)

    async def own_stream_timeout(request: bytes, context: Any) -> AsyncIterator[bytes]:
        yield b"one"
        raise TimeoutError(SECRET)

    handlers = {
        "Own": grpc.unary_unary_rpc_method_handler(own_timeout, _ident, _ident),
        "OwnStream": grpc.unary_stream_rpc_method_handler(own_stream_timeout, _ident, _ident),
    }
    server = grpc.aio.server(interceptors=[AsyncTimeoutServerInterceptor(5)])
    server.add_generic_rpc_handlers((grpc.method_handlers_generic_handler("t.O", handlers),))
    port = server.add_insecure_port("127.0.0.1:0")
    await server.start()
    try:
        async with grpc.aio.insecure_channel(f"127.0.0.1:{port}") as ch:
            with pytest.raises(grpc.aio.AioRpcError) as info:
                await ch.unary_unary("/t.O/Own", _ident, _ident)(b"x")
            assert info.value.code() is not grpc.StatusCode.DEADLINE_EXCEEDED
            with pytest.raises(grpc.aio.AioRpcError) as info:
                async for _ in ch.unary_stream("/t.O/OwnStream", _ident, _ident)(b"x"):
                    pass
            assert info.value.code() is not grpc.StatusCode.DEADLINE_EXCEEDED
    finally:
        await server.stop(None)


def test_stream_edge_cases_slow_consumer_plain_iterable_and_saturation() -> None:
    class Ctx:
        def time_remaining(self) -> None:
            return None

        def abort(self, code: Any, details: str) -> None:
            raise RuntimeError(f"{code.name}:{details}")

    def many(request: Any, context: Any) -> Iterator[bytes]:
        yield from (b"1", b"2", b"3")

    def plain_list(request: Any, context: Any) -> Any:
        return [b"a", b"b"]  # an iterable without close()

    def make(behavior: Any, size: int = 4) -> Any:
        interceptor = TimeoutServerInterceptor(5, max_concurrent=size)
        handler = interceptor.intercept_service(
            lambda d: grpc.unary_stream_rpc_method_handler(behavior, _ident, _ident), _DETAILS
        )
        return interceptor, handler

    # A consumer slower than the producer keeps the producer waiting on the full queue.
    interceptor, handler = make(many)
    stream = handler.unary_stream(b"x", Ctx())
    assert next(stream) == b"1"
    time.sleep(0.35)  # the producer's put times out and retries while the consumer idles
    assert list(stream) == [b"2", b"3"]
    # A plain iterable (no close()) streams too.
    _, handler = make(plain_list)
    assert list(handler.unary_stream(b"x", Ctx())) == [b"a", b"b"]
    # Every worker busy: the next stream is refused.
    release = threading.Event()

    def blocked(request: Any, context: Any) -> Iterator[bytes]:
        release.wait(5)
        yield b"x"

    _, handler = make(blocked, size=1)
    first = handler.unary_stream(b"x", Ctx())
    holder = threading.Thread(target=lambda: list(first), daemon=True)
    holder.start()
    time.sleep(0.2)
    with pytest.raises(RuntimeError, match="RESOURCE_EXHAUSTED:too many concurrent requests"):
        next(handler.unary_stream(b"x", Ctx()))
    release.set()
    holder.join(5)
