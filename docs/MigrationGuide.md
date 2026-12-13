# Migration Guide: platform-gincommon (Go) -> fastapicommon (Python)

This guide maps concepts from the Go/Gin shared middleware library, `platform-gincommon`,
to their Python/FastAPI equivalents in this package, for teams porting a Gin service to
FastAPI.

| Go (Gin) | Python (FastAPI) | Notes |
|---|---|---|
| Gin middleware | Starlette middleware (`fastapicommon.middleware`) | Same request/response interception model. |
| `context.Context` values | `contextvars` (`fastapicommon.context`) | Both are async/goroutine-safe; Python's contextvars are per-`asyncio.Task` instead of per-goroutine. |
| Zap logger (`pkg/logger`) | structlog (`fastapicommon.logging`) | Same output contract: Zap's JSON layout (`level`, `ts`, `caller`, `msg`, fields, `stacktrace`) on stderr, its console layout in dev/local, `LOG_LEVEL` / `LOG_SAMPLING` / `LOG_FILE`, and the same log events (`http_request`, `grpc_request`, `auth: request rejected`, `authz: access denied`, `problem response`, `rate limited`, `otel_*`). |
| Prometheus client (Go) | `prometheus_client` (`fastapicommon.metrics`) | Both libraries emit only the `platform_*` metrics — identical names, labels, label values and buckets from the shared Platform Observability Registry — so dashboards are portable. Both require a domain (`OBSERVABILITY_DOMAIN`, gincommon `Config.Domain`) and fail at startup without one. The pre-standard names (`http_requests_total`, `http_request_duration_seconds`, `grpc_requests_total`, `grpc_request_duration_seconds`) were removed from both libraries with no compatibility period, as neither had been deployed. |
| OpenTelemetry (Go SDK) | OpenTelemetry (Python SDK) (`fastapicommon.telemetry`) | Same `OTEL_*` configuration and defaults, resource attributes, parent-based sampling, span names and attributes (`METHOD route`, bounded `grpc_method`), and helpers (`new_tracer`, `span_trace_id`, `record_span_error`, `inject_trace_context`). |
| gRPC interceptors (Go) | gRPC interceptors (Python) (`fastapicommon.grpc`) | Python interceptors cover every RPC arity (span, context, metrics, log, sanitizing; ADR-004 describes the earlier unary-only state). Auth, permission and timeout interceptors, `register_health` and `register_known_methods` are available. |
| Health endpoints (Gin routes) | `fastapicommon.health` router | Same `/health`, `/ready`, `/live` paths and semantics. |

## Migration steps

1. Replace the service's Gin router bootstrap with `fastapicommon.bootstrap.create_platform_app()`.
2. Port service-specific routes to FastAPI routers; mount them on the returned `app`.
3. Replace direct header reads (`x-user-id`, `x-tenant-id`, etc.) with
   `fastapicommon.context.get_request_context()` / `fastapicommon.auth.get_current_user`.
4. Replace Go RBAC middleware calls with `fastapicommon.rbac.RequireRole` /
   `RequireAnyRole` / `RequireAllRoles` as FastAPI dependencies.
5. Set `OBSERVABILITY_DOMAIN` (and `APP_ENV`) for the service — required, as with gincommon's
   `Config.Domain`.
6. Point log/metrics/tracing dashboards at the new service; metric names, label names and
   header contracts are the same, so existing `platform_*` dashboards work without
   modification.

## Upgrading from 0.8.x to 0.9.0

`0.9.0` tracks platform-gincommon `v2.10.2` and changes five behaviours (`VERSIONING.md` § Recorded exceptions); no public name was removed. Act on:

1. **Metrics identity mismatch raises.** A second `init_metrics` / `create_platform_app` with a different domain, service, environment or version raises `MetricsIdentityMismatchError`. Tests that build apps with different identities pass `init_metrics(..., registry=CollectorRegistry())`.
2. **RBAC 403 detail is fixed:** `The identity is not allowed to perform this operation.` (no role named). Stop matching the old `Requires role '...'` text; branch on `status` / `type` / `errorCode`.
3. **gRPC client metadata is set, not appended**, and now includes `x-tenant-roles` and `traceparent` on all four call arities. Use `ClientPropagationInterceptor` for calls leaving the trust boundary; `ClientIdentityInterceptor` / `ContextClientInterceptor` only for trusted internal services. `create_platform_http_client(forward_identity=False)` is the HTTP counterpart.
4. **gRPC streams are observed:** spans, `platform_grpc_*` metrics (with summed message bytes) and one `grpc_request` log when the stream ends. Expect stream series on dashboards.
5. **A raising readiness check answers `503 not_ready`** instead of a 500.

Also fixed (check your assumptions): the role dependencies now answer 401 for a request with roles but no `x-user-id`; `create_platform_http_client(follow_redirects=True)` no longer sends identity to another origin on a redirect; `TimeoutServerInterceptor` runs sync handlers on a bounded pool (`max_concurrent`, default 64: size it like the server's `max_workers`); the package now ships `py.typed`.

New and optional: `RequireAuthServerInterceptor` / `RequirePermissionServerInterceptor` (inside the context interceptor), `TimeoutServerInterceptor`, `register_health`, `register_known_methods`, `RequirePermission` with an `Authorizer`, `start_span` / `SpanRef` / `set_span_attribute`, `push_metrics`, `problem.openapi_components`. The `grpc` extra now installs `grpcio-health-checking`.
