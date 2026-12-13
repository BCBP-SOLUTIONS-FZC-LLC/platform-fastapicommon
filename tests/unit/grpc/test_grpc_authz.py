"""gRPC auth / permission interceptors (gincommon ``UnaryRequireAuthInterceptor``,
``UnaryAuthZInterceptor`` and the health exemption; OQ-12)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from concurrent import futures
from typing import Any

import grpc
import pytest

from fastapicommon.grpc import (
    AsyncRequireAuthServerInterceptor,
    AsyncRequirePermissionServerInterceptor,
    ContextServerInterceptor,
    RequireAuthServerInterceptor,
    RequirePermissionServerInterceptor,
    register_health,
)
from fastapicommon.grpc.authz import is_health_method
from fastapicommon.grpc.server import AsyncContextServerInterceptor
from fastapicommon.logging import configure_logging
from fastapicommon.rbac import AccessDenied

SECRET = "pq: password authentication failed for user admin"
IDENTITY = (("x-user-id", "u1"), ("x-tenant-id", "t1"))


def _ident(b: bytes) -> bytes:
    return b


class Policy:
    def __init__(self, outcome: str = "allow") -> None:
        self.outcome = outcome
        self.calls = 0

    def authorize(self, context: Any, action: str, resource: str) -> None:
        self.calls += 1
        if self.outcome == "deny":
            raise AccessDenied
        if self.outcome == "fail":
            raise RuntimeError(SECRET)


class AsyncPolicy(Policy):
    async def authorize(self, context: Any, action: str, resource: str) -> None:  # type: ignore[override]
        super().authorize(context, action, resource)


def _unary(request: bytes, context: Any) -> bytes:
    return b"ok"


def _server_stream(request: bytes, context: Any) -> Iterator[bytes]:
    yield b"a"
    yield b"b"


def _client_stream(requests: Iterator[bytes], context: Any) -> bytes:
    return b"".join(requests)


def _bidi(requests: Iterator[bytes], context: Any) -> Iterator[bytes]:
    yield from requests


SYNC_HANDLERS = {
    "Unary": grpc.unary_unary_rpc_method_handler(_unary, _ident, _ident),
    "ServerStream": grpc.unary_stream_rpc_method_handler(_server_stream, _ident, _ident),
    "ClientStream": grpc.stream_unary_rpc_method_handler(_client_stream, _ident, _ident),
    "Bidi": grpc.stream_stream_rpc_method_handler(_bidi, _ident, _ident),
}


def _calls(channel: Any) -> dict[str, Any]:
    return {
        "Unary": lambda **kw: channel.unary_unary("/t.T/Unary", _ident, _ident)(b"x", **kw),
        "ServerStream": lambda **kw: list(
            channel.unary_stream("/t.T/ServerStream", _ident, _ident)(b"x", **kw)
        ),
        "ClientStream": lambda **kw: channel.stream_unary("/t.T/ClientStream", _ident, _ident)(
            iter([b"1", b"2"]), **kw
        ),
        "Bidi": lambda **kw: list(
            channel.stream_stream("/t.T/Bidi", _ident, _ident)(iter([b"1"]), **kw)
        ),
    }


def _serve(interceptors: list[Any]) -> tuple[grpc.Server, grpc.Channel]:
    configure_logging("INFO")
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=4), interceptors=interceptors)
    server.add_generic_rpc_handlers((grpc.method_handlers_generic_handler("t.T", SYNC_HANDLERS),))
    register_health(server)
    port = server.add_insecure_port("127.0.0.1:0")
    server.start()
    return server, grpc.insecure_channel(f"127.0.0.1:{port}")


@pytest.fixture
def auth_channel() -> Iterator[grpc.Channel]:
    server, channel = _serve([ContextServerInterceptor(), RequireAuthServerInterceptor()])
    yield channel
    channel.close()
    server.stop(None)


@pytest.mark.parametrize("name", ["Unary", "ServerStream", "ClientStream", "Bidi"])
def test_auth_passes_with_identity_and_rejects_without(
    auth_channel: grpc.Channel, name: str
) -> None:
    call = _calls(auth_channel)[name]
    assert call(metadata=IDENTITY) is not None
    with pytest.raises(grpc.RpcError) as info:
        call()
    assert info.value.code() is grpc.StatusCode.UNAUTHENTICATED
    assert info.value.details() == "missing x-user-id"


@pytest.mark.parametrize(
    ("metadata", "detail"),
    [
        ((("x-user-id", "u1"),), "missing x-tenant-id"),
        (
            (("x-user-id", "u1"), ("x-user-id", "evil"), ("x-tenant-id", "t")),
            "ambiguous x-user-id metadata",
        ),
        ((("x-user-id", "  "), ("x-tenant-id", "t")), "blank x-user-id"),
        ((("x-user-id", "u1"), ("x-tenant-id", "a" * 300)), "invalid x-tenant-id"),
    ],
)
def test_auth_rejection_reasons(
    auth_channel: grpc.Channel, metadata: tuple[tuple[str, str], ...], detail: str
) -> None:
    with pytest.raises(grpc.RpcError) as info:
        _calls(auth_channel)["Unary"](metadata=metadata)
    assert info.value.code() is grpc.StatusCode.UNAUTHENTICATED
    assert info.value.details() == detail


def test_health_probes_need_no_identity(auth_channel: grpc.Channel) -> None:
    from grpc_health.v1 import health_pb2, health_pb2_grpc

    response = health_pb2_grpc.HealthStub(auth_channel).Check(health_pb2.HealthCheckRequest())
    assert response.status == health_pb2.HealthCheckResponse.SERVING
    assert is_health_method("/grpc.health.v1.Health/Watch")
    assert not is_health_method("/grpc.health.v1.Health/Check/admin.Svc/Delete")


def _permission_channel(policy: Policy) -> tuple[grpc.Server, grpc.Channel]:
    return _serve(
        [
            ContextServerInterceptor(),
            RequirePermissionServerInterceptor("tender.read", "tender", policy),
        ]
    )


@pytest.mark.parametrize("name", ["Unary", "ServerStream", "ClientStream", "Bidi"])
def test_permission_allow_and_deny(name: str, capsys: pytest.CaptureFixture[str]) -> None:
    allow = Policy()
    server, channel = _permission_channel(allow)
    try:
        assert _calls(channel)[name](metadata=IDENTITY) is not None
        assert allow.calls == 1
    finally:
        channel.close()
        server.stop(None)
    deny = Policy("deny")
    server, channel = _permission_channel(deny)
    try:
        with pytest.raises(grpc.RpcError) as info:
            _calls(channel)[name](metadata=IDENTITY)
        assert info.value.code() is grpc.StatusCode.PERMISSION_DENIED
        assert info.value.details() == "forbidden"
    finally:
        channel.close()
        server.stop(None)
    assert "grpc authz: access denied" in capsys.readouterr().err


def test_permission_failure_is_internal_and_never_leaks(
    capsys: pytest.CaptureFixture[str],
) -> None:
    server, channel = _permission_channel(Policy("fail"))
    try:
        with pytest.raises(grpc.RpcError) as info:
            _calls(channel)["Unary"](metadata=IDENTITY)
    finally:
        channel.close()
        server.stop(None)
    assert info.value.code() is grpc.StatusCode.INTERNAL
    assert info.value.details() == "internal server error"
    err = capsys.readouterr().err
    assert "grpc authz: internal error" in err and "RuntimeError" in err
    assert SECRET not in err


def test_permission_without_a_bound_context_is_a_failed_precondition() -> None:
    server, channel = _serve([RequirePermissionServerInterceptor("a", "r", Policy())])
    try:
        with pytest.raises(grpc.RpcError) as info:
            _calls(channel)["Unary"](metadata=IDENTITY)
    finally:
        channel.close()
        server.stop(None)
    assert info.value.code() is grpc.StatusCode.FAILED_PRECONDITION


def test_an_async_authorizer_on_a_sync_server_is_an_internal_error_not_a_hang(
    capsys: pytest.CaptureFixture[str],
) -> None:
    server, channel = _permission_channel(AsyncPolicy())
    try:
        with pytest.raises(grpc.RpcError) as info:
            _calls(channel)["Unary"](metadata=IDENTITY)
    finally:
        channel.close()
        server.stop(None)
    assert info.value.code() is grpc.StatusCode.INTERNAL
    assert "needs a grpc.aio async handler" in capsys.readouterr().err


def test_a_missing_handler_passes_through() -> None:
    for interceptor in (
        RequireAuthServerInterceptor(),
        RequirePermissionServerInterceptor("a", "r", Policy()),
    ):
        assert interceptor.intercept_service(lambda d: None, object()) is None  # type: ignore[arg-type,return-value]


# ---------------------------------------------------------------------------------- grpc.aio


async def _a_unary(request: bytes, context: Any) -> bytes:
    return b"ok"


async def _a_server_stream(request: bytes, context: Any) -> AsyncIterator[bytes]:
    yield b"a"


@pytest.fixture
async def aio_serve() -> AsyncIterator[Any]:
    started: list[tuple[grpc.aio.Server, grpc.aio.Channel]] = []

    async def start(interceptors: list[Any]) -> grpc.aio.Channel:
        configure_logging("INFO")
        handlers = {
            "Unary": grpc.unary_unary_rpc_method_handler(_a_unary, _ident, _ident),
            "SyncUnary": grpc.unary_unary_rpc_method_handler(_unary, _ident, _ident),
            "Stream": grpc.unary_stream_rpc_method_handler(_a_server_stream, _ident, _ident),
        }
        server = grpc.aio.server(
            interceptors=interceptors,
            migration_thread_pool=futures.ThreadPoolExecutor(max_workers=2),
        )
        server.add_generic_rpc_handlers((grpc.method_handlers_generic_handler("t.T", handlers),))
        register_health(server)
        port = server.add_insecure_port("127.0.0.1:0")
        await server.start()
        channel = grpc.aio.insecure_channel(f"127.0.0.1:{port}")
        started.append((server, channel))
        return channel

    yield start
    for server, channel in started:
        await channel.close()
        await server.stop(None)


async def test_aio_auth_all_handler_kinds_and_health(aio_serve: Any) -> None:
    from grpc_health.v1 import health_pb2, health_pb2_grpc

    channel = await aio_serve(
        [AsyncContextServerInterceptor(), AsyncRequireAuthServerInterceptor()]
    )
    for name in ("Unary", "SyncUnary"):
        call = channel.unary_unary(f"/t.T/{name}", _ident, _ident)
        assert await call(b"x", metadata=IDENTITY) == b"ok"
        with pytest.raises(grpc.aio.AioRpcError) as info:
            await call(b"x")
        assert info.value.code() is grpc.StatusCode.UNAUTHENTICATED
    stream = channel.unary_stream("/t.T/Stream", _ident, _ident)
    assert [m async for m in stream(b"x", metadata=IDENTITY)] == [b"a"]
    with pytest.raises(grpc.aio.AioRpcError) as info:
        [m async for m in stream(b"x")]
    assert info.value.code() is grpc.StatusCode.UNAUTHENTICATED
    response = await health_pb2_grpc.HealthStub(channel).Check(health_pb2.HealthCheckRequest())
    assert response.status == health_pb2.HealthCheckResponse.SERVING

    async def nothing(details: Any) -> Any:
        return None

    for interceptor in (
        AsyncRequireAuthServerInterceptor(),
        AsyncRequirePermissionServerInterceptor("a", "r", Policy()),
    ):
        assert await interceptor.intercept_service(nothing, object()) is None  # type: ignore[arg-type]


@pytest.mark.parametrize("policy", [Policy("allow"), AsyncPolicy("allow")])
async def test_aio_permission_allow_deny_fail(aio_serve: Any, policy: Policy) -> None:
    channel = await aio_serve(
        [
            AsyncContextServerInterceptor(),
            AsyncRequirePermissionServerInterceptor("tender.read", "tender", policy),
        ]
    )
    call = channel.unary_unary("/t.T/Unary", _ident, _ident)
    assert await call(b"x", metadata=IDENTITY) == b"ok"
    stream = channel.unary_stream("/t.T/Stream", _ident, _ident)
    assert [m async for m in stream(b"x", metadata=IDENTITY)] == [b"a"]
    assert policy.calls == 2
    for outcome, code in (
        ("deny", grpc.StatusCode.PERMISSION_DENIED),
        ("fail", grpc.StatusCode.INTERNAL),
    ):
        bad = type(policy)(outcome)
        denied = await aio_serve(
            [
                AsyncContextServerInterceptor(),
                AsyncRequirePermissionServerInterceptor("a", "r", bad),
            ]
        )
        with pytest.raises(grpc.aio.AioRpcError) as info:
            await denied.unary_unary("/t.T/Unary", _ident, _ident)(b"x", metadata=IDENTITY)
        assert info.value.code() is code
        assert SECRET not in (info.value.details() or "")


def test_permission_never_asks_the_policy_about_an_anonymous_or_rejected_identity() -> None:
    """Regression: the context interceptor binds a context for anonymous calls and for an
    over-cap roles header (identity absent), so the authorizer used to run without an identity."""
    policy = Policy()
    server, channel = _permission_channel(policy)
    try:
        for metadata in (
            (),
            IDENTITY + (("x-tenant-roles", ",".join(f"r{i}" for i in range(100))),),
        ):
            with pytest.raises(grpc.RpcError) as info:
                _calls(channel)["Unary"](metadata=metadata)
            assert info.value.code() is grpc.StatusCode.UNAUTHENTICATED
    finally:
        channel.close()
        server.stop(None)
    assert policy.calls == 0


def test_auth_rejects_an_over_cap_roles_header(auth_channel: grpc.Channel) -> None:
    metadata = IDENTITY + (("x-tenant-roles", ",".join(f"r{i}" for i in range(100))),)
    with pytest.raises(grpc.RpcError) as info:
        _calls(auth_channel)["Unary"](metadata=metadata)
    assert info.value.code() is grpc.StatusCode.UNAUTHENTICATED
    assert info.value.details() == "invalid tenant roles"


class ReturnsCoroutine:
    """A plain ``def`` that returns a coroutine: not detectable as async up front."""

    def __init__(self) -> None:
        self.calls = 0

    def authorize(self, context: Any, action: str, resource: str) -> Any:
        async def inner() -> None:
            self.calls += 1

        return inner()


def test_a_sync_authorizer_returning_a_coroutine_on_a_threaded_server_is_internal(
    capsys: pytest.CaptureFixture[str],
) -> None:
    server, channel = _permission_channel(ReturnsCoroutine())  # type: ignore[arg-type]
    try:
        with pytest.raises(grpc.RpcError) as info:
            _calls(channel)["Unary"](metadata=IDENTITY)
    finally:
        channel.close()
        server.stop(None)
    assert info.value.code() is grpc.StatusCode.INTERNAL


async def test_aio_a_sync_authorizer_runs_off_the_event_loop_and_may_return_a_coroutine(
    aio_serve: Any,
) -> None:
    import threading

    loop_thread = threading.get_ident()
    seen: list[int] = []

    class SyncPolicy(Policy):
        def authorize(self, context: Any, action: str, resource: str) -> None:
            seen.append(threading.get_ident())
            assert context.user_id == "u1"  # the request context travels to the worker thread

    sync = SyncPolicy()
    returns_coro = ReturnsCoroutine()
    for policy in (sync, returns_coro):
        channel = await aio_serve(
            [
                AsyncContextServerInterceptor(),
                AsyncRequirePermissionServerInterceptor("a", "r", policy),
            ]
        )
        assert (
            await channel.unary_unary("/t.T/Unary", _ident, _ident)(b"x", metadata=IDENTITY)
            == b"ok"
        )
    assert seen and seen[0] != loop_thread  # a blocking policy cannot stall the loop
    assert returns_coro.calls == 1
