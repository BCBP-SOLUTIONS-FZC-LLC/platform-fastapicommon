"""Streaming RPCs are observed like unary ones: span, bound RequestContext, metrics, the
``grpc_request`` log and sanitizing (OQ-11; they used to get sanitizing only)."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Iterator
from concurrent import futures
from typing import Any

import grpc
import pytest
from prometheus_client import CollectorRegistry

from fastapicommon.context import get_request_context_or_none
from fastapicommon.grpc import AsyncContextServerInterceptor, ContextServerInterceptor
from fastapicommon.grpc.authz import _auth_denial
from fastapicommon.logging import configure_logging
from fastapicommon.metrics import MetricsOptions, init_metrics

SECRET = "pq: password authentication failed for user admin"
IDENTITY = (("x-request-id", "req-s"), ("x-user-id", "u1"), ("x-tenant-id", "t1"))
CONST = {"domain": "iam", "environment": "prod", "service": "orders-api"}


def _ident(b: bytes) -> bytes:
    return b


def _who() -> bytes:
    context = get_request_context_or_none()
    return (context.user_id or "-").encode() if context else b"unbound"


def _server_stream(request: bytes, context: Any) -> Iterator[bytes]:
    yield _who()
    yield b"two"


def _client_stream(requests: Iterator[bytes], context: Any) -> bytes:
    return _who() + b":" + b"".join(requests)


def _fails_mid_stream(request: bytes, context: Any) -> Iterator[bytes]:
    yield b"one"
    raise RuntimeError(SECRET)


def _forever(request: bytes, context: Any) -> Iterator[bytes]:
    while context.is_active():
        yield b"tick"
        time.sleep(0.01)


def _count(registry: CollectorRegistry, method: str, code: str) -> float | None:
    return registry.get_sample_value(
        "platform_grpc_server_handled_total",
        {
            **CONST,
            "grpc_method": method,
            "grpc_code": code,
            "status_class": _klass(code),
            "error_class": "success" if code == "OK" else _eclass(code),
        },
    )


def _klass(code: str) -> str:
    return {"OK": "2xx", "Canceled": "4xx", "Unknown": "5xx"}.get(code, "5xx")


def _eclass(code: str) -> str:
    return {"Canceled": "client_error"}.get(code, "server_error")


@pytest.fixture
def served() -> Iterator[tuple[grpc.Channel, CollectorRegistry]]:
    configure_logging("INFO")
    registry = CollectorRegistry()
    init_metrics(MetricsOptions("orders-api", domain="iam", environment="prod"), registry=registry)
    handlers = {
        "ServerStream": grpc.unary_stream_rpc_method_handler(_server_stream, _ident, _ident),
        "ClientStream": grpc.stream_unary_rpc_method_handler(_client_stream, _ident, _ident),
        "Fails": grpc.unary_stream_rpc_method_handler(_fails_mid_stream, _ident, _ident),
        "Forever": grpc.unary_stream_rpc_method_handler(_forever, _ident, _ident),
    }
    server = grpc.server(
        futures.ThreadPoolExecutor(max_workers=4), interceptors=[ContextServerInterceptor()]
    )
    server.add_generic_rpc_handlers((grpc.method_handlers_generic_handler("t.S", handlers),))
    port = server.add_insecure_port("127.0.0.1:0")
    server.start()
    channel = grpc.insecure_channel(f"127.0.0.1:{port}")
    yield channel, registry
    channel.close()
    server.stop(None)


def test_server_and_client_streams_see_the_context_and_are_counted(
    served: tuple[grpc.Channel, CollectorRegistry], caplog: pytest.LogCaptureFixture
) -> None:
    channel, registry = served
    caplog.set_level(logging.INFO)
    stream = channel.unary_stream("/t.S/ServerStream", _ident, _ident)(b"x", metadata=IDENTITY)
    assert list(stream) == [b"u1", b"two"]
    reply = channel.stream_unary("/t.S/ClientStream", _ident, _ident)(
        iter([b"a", b"b"]), metadata=IDENTITY
    )
    assert reply == b"u1:ab"
    assert _count(registry, "/t.S/ServerStream", "OK") == 1
    assert _count(registry, "/t.S/ClientStream", "OK") == 1
    logged = [r for r in caplog.records if "grpc_request" in r.getMessage()]
    assert len(logged) == 2  # once per stream, at its end


def test_a_mid_stream_exception_is_internal_counted_and_never_leaks(
    served: tuple[grpc.Channel, CollectorRegistry], caplog: pytest.LogCaptureFixture
) -> None:
    channel, registry = served
    caplog.set_level(logging.INFO)
    with pytest.raises(grpc.RpcError) as info:
        list(channel.unary_stream("/t.S/Fails", _ident, _ident)(b"x", metadata=IDENTITY))
    assert info.value.code() is grpc.StatusCode.INTERNAL
    assert info.value.details() == "internal server error"
    err = caplog.text
    assert SECRET not in err and "grpc_request" in err
    assert registry.get_sample_value(
        "platform_grpc_panics_total", {**CONST, "grpc_method": "/t.S/Fails"}
    )


def test_a_client_cancel_mid_stream_is_recorded_as_canceled(
    served: tuple[grpc.Channel, CollectorRegistry],
) -> None:
    channel, registry = served
    call = channel.unary_stream("/t.S/Forever", _ident, _ident)(b"x", metadata=IDENTITY)
    assert next(call) == b"tick"
    call.cancel()
    deadline = time.monotonic() + 3
    while _count(registry, "/t.S/Forever", "Canceled") is None and time.monotonic() < deadline:
        time.sleep(0.02)
    assert _count(registry, "/t.S/Forever", "Canceled") == 1


# ---------------------------------------------------------------------------------- grpc.aio


async def _a_stream(request: bytes, context: Any) -> AsyncIterator[bytes]:
    yield _who()


async def _a_client_stream(requests: AsyncIterator[bytes], context: Any) -> bytes:
    return _who() + b":" + b"".join([m async for m in requests])


async def _a_forever(request: bytes, context: Any) -> AsyncIterator[bytes]:
    while True:
        yield b"tick"
        await asyncio.sleep(0.01)


async def _requests(*items: bytes) -> AsyncIterator[bytes]:
    for item in items:
        yield item


async def test_aio_streams_are_observed_and_a_cancel_is_recorded() -> None:
    configure_logging("INFO")
    registry = CollectorRegistry()
    init_metrics(MetricsOptions("orders-api", domain="iam", environment="prod"), registry=registry)
    handlers = {
        "Stream": grpc.unary_stream_rpc_method_handler(_a_stream, _ident, _ident),
        "ClientStream": grpc.stream_unary_rpc_method_handler(_a_client_stream, _ident, _ident),
        "Forever": grpc.unary_stream_rpc_method_handler(_a_forever, _ident, _ident),
    }
    server = grpc.aio.server(interceptors=[AsyncContextServerInterceptor()])
    server.add_generic_rpc_handlers((grpc.method_handlers_generic_handler("t.S", handlers),))
    port = server.add_insecure_port("127.0.0.1:0")
    await server.start()
    try:
        async with grpc.aio.insecure_channel(f"127.0.0.1:{port}") as channel:
            call = channel.unary_stream("/t.S/Stream", _ident, _ident)(b"x", metadata=IDENTITY)
            assert [m async for m in call] == [b"u1"]
            reply = await channel.stream_unary("/t.S/ClientStream", _ident, _ident)(
                _requests(b"a", b"b"), metadata=IDENTITY
            )
            assert reply == b"u1:ab"
            forever = channel.unary_stream("/t.S/Forever", _ident, _ident)(b"x", metadata=IDENTITY)
            assert await forever.read() == b"tick"
            forever.cancel()
            for _ in range(150):
                if _count(registry, "/t.S/Forever", "Canceled") is not None:
                    break
                await asyncio.sleep(0.02)
    finally:
        await server.stop(None)
    assert _count(registry, "/t.S/Stream", "OK") == 1
    assert _count(registry, "/t.S/ClientStream", "OK") == 1
    assert _count(registry, "/t.S/Forever", "Canceled") == 1


def test_binary_metadata_is_ignored_by_the_auth_check() -> None:
    class Context:
        def invocation_metadata(self) -> Any:
            return (("x-user-id", "u1"), ("x-tenant-id", "t1"), ("trace-bin", b"\x00\x01"))

    assert _auth_denial(Context(), False) is None


def test_a_closed_response_generator_is_recorded_as_canceled(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """grpc closes the response generator of a stream it abandons (GeneratorExit)."""
    registry = CollectorRegistry()
    init_metrics(MetricsOptions("orders-api", domain="iam", environment="prod"), registry=registry)

    class Context:
        def invocation_metadata(self) -> tuple[tuple[str, str], ...]:
            return IDENTITY

        def time_remaining(self) -> None:
            return None

        def code(self) -> None:
            return None

        def is_active(self) -> bool:
            return True

    handler = grpc.unary_stream_rpc_method_handler(_forever, _ident, _ident)
    wrapped = ContextServerInterceptor()._wrap(handler, "/t.S/Forever")
    stream = wrapped.unary_stream(b"x", Context())
    assert next(stream) == b"tick"
    stream.close()
    assert _count(registry, "/t.S/Forever", "Canceled") == 1


def _size_sum(registry: CollectorRegistry, kind: str, method: str) -> float | None:
    return registry.get_sample_value(
        f"platform_grpc_server_{kind}_size_bytes_sum",
        {**CONST, "grpc_method": method, "status_class": "2xx", "error_class": "success"},
    )


def test_stream_message_bytes_are_summed_like_gincommons_stream_wrapper() -> None:
    """gincommon's StreamMetricsInterceptor observes the accumulated received and sent bytes."""
    from google.protobuf.wrappers_pb2 import BytesValue

    registry = CollectorRegistry()
    init_metrics(MetricsOptions("orders-api", domain="iam", environment="prod"), registry=registry)

    def encode(m: Any) -> bytes:
        return bytes(m.SerializeToString())

    def decode(b: bytes) -> Any:
        return BytesValue.FromString(b)

    def server_stream(request: Any, context: Any) -> Iterator[Any]:
        yield BytesValue(value=b"x" * 10)
        yield BytesValue(value=b"y" * 20)

    def client_stream(requests: Iterator[Any], context: Any) -> Any:
        return BytesValue(value=b"".join(r.value for r in requests))

    def bidi(requests: Iterator[Any], context: Any) -> Iterator[Any]:
        yield from requests

    handlers = {
        "SS": grpc.unary_stream_rpc_method_handler(server_stream, decode, encode),
        "CS": grpc.stream_unary_rpc_method_handler(client_stream, decode, encode),
        "BI": grpc.stream_stream_rpc_method_handler(bidi, decode, encode),
    }
    server = grpc.server(
        futures.ThreadPoolExecutor(max_workers=4), interceptors=[ContextServerInterceptor()]
    )
    server.add_generic_rpc_handlers((grpc.method_handlers_generic_handler("t.Z", handlers),))
    port = server.add_insecure_port("127.0.0.1:0")
    server.start()
    try:
        with grpc.insecure_channel(f"127.0.0.1:{port}") as ch:
            one = BytesValue(value=b"a" * 5)  # 7 bytes encoded
            assert len(list(ch.unary_stream("/t.Z/SS", encode, decode)(one))) == 2
            ch.stream_unary("/t.Z/CS", encode, decode)(iter([one, one]))
            assert len(list(ch.stream_stream("/t.Z/BI", encode, decode)(iter([one, one])))) == 2
    finally:
        server.stop(None)
    size = float(one.ByteSize())
    assert _size_sum(registry, "request", "/t.Z/SS") == size
    assert _size_sum(registry, "response", "/t.Z/SS") == 12.0 + 22.0  # 2 + 10, 2 + 20 bytes
    assert _size_sum(registry, "request", "/t.Z/CS") == 2 * size
    assert _size_sum(registry, "response", "/t.Z/CS") == 2 + 10
    assert _size_sum(registry, "request", "/t.Z/BI") == 2 * size
    assert _size_sum(registry, "response", "/t.Z/BI") == 2 * size


async def test_aio_stream_message_bytes_are_summed() -> None:
    from google.protobuf.wrappers_pb2 import BytesValue

    registry = CollectorRegistry()
    init_metrics(MetricsOptions("orders-api", domain="iam", environment="prod"), registry=registry)

    def encode(m: Any) -> bytes:
        return bytes(m.SerializeToString())

    def decode(b: bytes) -> Any:
        return BytesValue.FromString(b)

    async def bidi(requests: AsyncIterator[Any], context: Any) -> AsyncIterator[Any]:
        async for r in requests:
            yield r

    async def client_stream(requests: AsyncIterator[Any], context: Any) -> Any:
        return BytesValue(value=b"".join([r.value async for r in requests]))

    handlers = {
        "BI": grpc.stream_stream_rpc_method_handler(bidi, decode, encode),
        "CS": grpc.stream_unary_rpc_method_handler(client_stream, decode, encode),
    }
    server = grpc.aio.server(interceptors=[AsyncContextServerInterceptor()])
    server.add_generic_rpc_handlers((grpc.method_handlers_generic_handler("t.Z", handlers),))
    port = server.add_insecure_port("127.0.0.1:0")
    await server.start()
    one = BytesValue(value=b"a" * 5)
    try:
        async with grpc.aio.insecure_channel(f"127.0.0.1:{port}") as ch:

            async def two() -> AsyncIterator[Any]:
                yield one
                yield one

            assert len([m async for m in ch.stream_stream("/t.Z/BI", encode, decode)(two())]) == 2
            await ch.stream_unary("/t.Z/CS", encode, decode)(two())
    finally:
        await server.stop(None)
    size = float(one.ByteSize())
    assert _size_sum(registry, "request", "/t.Z/BI") == 2 * size
    assert _size_sum(registry, "response", "/t.Z/BI") == 2 * size
    assert _size_sum(registry, "request", "/t.Z/CS") == 2 * size
    assert _size_sum(registry, "response", "/t.Z/CS") == 2 + 10


def test_finish_survives_a_close_from_another_context_and_is_idempotent() -> None:
    """Regression: a stream closed by another task / thread raised ValueError in the context reset,
    which skipped ending the span (never exported, OTel context left attached)."""
    import contextvars

    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    from fastapicommon.grpc.server import _UnaryRpc
    from fastapicommon.telemetry import TracingConfig, flush_tracing, init_tracing

    exporter = InMemorySpanExporter()
    init_tracing(TracingConfig(service_name="svc", endpoint="", sample_ratio=1.0), exporter)

    class Ctx:
        def invocation_metadata(self) -> tuple[tuple[str, str], ...]:
            return IDENTITY

        def code(self) -> None:
            return None

    context = Ctx()
    started_in = contextvars.copy_context()  # keeps the test's own Context clean
    rpc = started_in.run(_UnaryRpc, "/t.S/X", context)
    contextvars.copy_context().run(rpc.finish, context, None, None)  # closed in another Context
    contextvars.copy_context().run(rpc.finish, context, None, None)  # a second close is a no-op
    flush_tracing()
    spans = exporter.get_finished_spans()
    assert [s.name for s in spans] == ["/t.S/X"]  # ended exactly once


async def test_aio_a_stream_closed_while_suspended_is_recorded_as_canceled() -> None:
    """The aio generator had no GeneratorExit branch: a cancelled stream was logged as OK."""
    registry = CollectorRegistry()
    init_metrics(MetricsOptions("orders-api", domain="iam", environment="prod"), registry=registry)

    async def ticks(request: bytes, context: Any) -> AsyncIterator[bytes]:
        while True:
            yield b"t"

    from fastapicommon.grpc.server import _wrap_async

    class Ctx:
        def invocation_metadata(self) -> tuple[tuple[str, str], ...]:
            return IDENTITY

        def code(self) -> None:
            return None

        def time_remaining(self) -> None:
            return None

    handler = _wrap_async(grpc.unary_stream_rpc_method_handler(ticks, _ident, _ident), "/t.S/T", "")
    stream = handler.unary_stream(b"x", Ctx())
    assert await stream.__anext__() == b"t"
    await stream.aclose()
    assert _count(registry, "/t.S/T", "Canceled") == 1
