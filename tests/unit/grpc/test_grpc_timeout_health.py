"""Timeout interceptors, ``register_health`` and ``register_known_methods`` (gincommon
``TimeoutUnaryInterceptor``, ``RegisterHealth``, ``RegisterKnownMethods``)."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Iterator
from concurrent import futures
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
    time.sleep(0.3)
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
    assert interceptor.intercept_service(lambda details: handler, object()) is handler  # type: ignore[arg-type]
    assert interceptor.intercept_service(lambda details: None, object()) is None  # type: ignore[arg-type,return-value]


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

    assert await interceptor.intercept_service(continuation, object()) is handler  # type: ignore[arg-type]
    stream = AsyncTimeoutServerInterceptor(1)
    stream_handler = HANDLERS["Stream"]

    async def continue_stream(details: Any) -> Any:
        return stream_handler

    assert await stream.intercept_service(continue_stream, object()) is stream_handler  # type: ignore[arg-type]

    async def nothing(details: Any) -> Any:
        return None

    assert await stream.intercept_service(nothing, object()) is None  # type: ignore[arg-type]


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
