"""The standard ``grpc.health.v1.Health`` service and the known-method allow-list
(platform-gincommon ``grpccommon.RegisterHealth`` / ``RegisterKnownMethods``)."""

from __future__ import annotations

from typing import Any

import grpc
from grpc_health.v1 import health, health_pb2_grpc

from fastapicommon.metrics.platform import register_grpc_methods


def register_health(server: grpc.Server | grpc.aio.Server) -> Any:
    """Register ``grpc.health.v1.Health`` on ``server`` (threaded or ``grpc.aio``) and return its
    servicer, initially ``SERVING`` for the overall ``""`` service. Use its ``set`` to report
    per-service health and ``enter_graceful_shutdown`` before stopping, so clients see
    ``NOT_SERVING`` before the listener closes (Go ``RegisterHealth``). Call
    :func:`register_known_methods` after it so the health methods are in the allow-list."""
    servicer = (
        health.aio.HealthServicer()
        if isinstance(server, grpc.aio.Server)
        else health.HealthServicer()
    )
    health_pb2_grpc.add_HealthServicer_to_server(servicer, server)
    return servicer


def register_known_methods(*services: Any) -> None:
    """Bound the ``grpc_method`` metric label and the server span name to the methods the server
    actually serves (Go ``RegisterKnownMethods``). Pass each served protobuf
    ``ServiceDescriptor`` (``pb2.DESCRIPTOR.services_by_name["Foo"]``, and
    ``health_pb2.DESCRIPTOR.services_by_name["Health"]`` for :func:`register_health`) or full
    method strings (``"/pkg.Foo/Bar"``). Afterwards any other method is recorded as ``unknown``
    (span ``rpc.method="_OTHER"`` plus ``rpc.method_original``).

    The allow-list is **process-wide** and additive: the first call switches every server in the
    process into allow-list mode, so register every server's services, and only after all of them
    are known. A spike of ``unknown`` after a deploy almost always means one of those mistakes,
    not client abuse.
    """
    methods: list[str] = []
    for service in services:
        if isinstance(service, str):
            methods.append(service)
            continue
        methods.extend(f"/{service.full_name}/{method.name}" for method in service.methods)
    register_grpc_methods(*methods)
