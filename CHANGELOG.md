# Changelog

All notable changes to this project are documented in this file. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to
[Semantic Versioning](https://semver.org/) — see [VERSIONING.md](./VERSIONING.md) for the
pre-1.0 caveat on what SemVer guarantees currently apply.

## [Unreleased]

### Changed

- **Registry re-vendored from platform-gincommon `v2.12.0`** (byte for byte; PRs #89, #90): the nine `approved` `platform_web_*` Tier 1 entries owned by `platform-reactcommon` (web vitals, browser HTTP client calls, streamed responses `platform_web_http_stream_duration_seconds` / `platform_web_http_stream_failures_total`, remote loads, errors), the labels `page_route`, `mfe`, `vital`, `rating`, the bucket presets `web_vitals` and `web_stream`, and `page_route` / `mfe` as `label` values of `platform_telemetry_label_overflow_total`. Additive; Python services have no use for them yet. `docs/observability/metric-registry.md` regenerated.

## [0.10.0] - 2026-12-17

> **Versioning:** this release is **0.10.0**, a MINOR: additive only (the registry re-vendored from platform-gincommon `v2.11.1`, plus an example-image security fix). Nothing changes for existing services; a service on `0.9.x` only changes the pin. `platform-encryption-py` needs this release (or later) to register its `platform_encryption_*` collectors.

> Tracks platform-gincommon **v2.11.1** (was v2.10.2).

### Security

- **Example image:** `login.defs` / `passwd` pinned to 1:4.17.5-0+deb13u1 (CVE-2026-150246, shadow-utils; the Trivy gate flagged it) and the `python:3.15-slim` digest re-pinned (`make pin-base-images`). The new base already carries the zlib, zstd, glibc and OpenSSL fixes, so those apt pins are dropped.

### Changed

- **Registry re-vendored from platform-gincommon `v2.11.1`** (byte for byte; gincommon v2.11.0 and v2.11.1, PRs #84, #86): the three `platform_encryption_*` Tier 1 entries (`platform_encryption_operations_total`, `platform_encryption_duration_seconds`, `platform_encryption_decrypt_failures_total`; `approved`, owner `platform-encryption`), the `platform-encryption` and `platform-encryption-py` `library` values, and the OpenBao transit operations named in the `platform_dependency_request_seconds` help. `platform-encryption-py` can now build its collectors from them. Additive: nothing existing changes meaning, and the reference rules are unchanged. `GINCOMMON_REF` bumped; `metric-registry.md` regenerated; entry counts updated (139 entries, 29 `approved`).

## [0.9.0] - 2026-12-13

> **Versioning:** this release is **0.9.0**, a MINOR: additive features plus behavioural breaks recorded in `VERSIONING.md` (§ Recorded exceptions). The library now tracks platform-gincommon `v2.10.2` (0.8.0 tracked `v2.8.0`): the registry (sealing metrics), span helpers, `push_metrics`, gRPC auth / permission / timeout / health / known-method interceptors, streaming-RPC observability, `RequirePermission` and the OWASP Dependency-Check gate. **Services must act** on the five `### Changed (breaking)` items below: tests that build apps with different metrics identities pass `registry=`; clients that matched the RBAC 403 detail text, `/ready` on a raising check (now 503), or relied on the appended gRPC client metadata must adapt; gRPC dashboards gain stream series. The registry is byte-identical to `v2.10.2`'s; see `docs/MigrationGuide.md` § Upgrading from 0.8.x.

> Tracks platform-gincommon **v2.10.2** (was v2.7.0 plus the v2.8.0 field-error work shipped in 0.8.0).

### Security

- **Identity no longer follows a cross-origin redirect**: `create_platform_http_client(follow_redirects=True)` re-sent the verified `x-user-id` / `x-tenant-id` / `x-tenant-roles` (httpx drops only `Authorization`) to a host an attacker-controlled `302` named. A request hook now remembers the first hop's origin and strips identity, `x-correlation-id` and baggage from any hop to another origin.
- **The role dependencies reject an anonymous caller:** `RequireRole` / `RequireAnyRole` / `RequireAllRoles` answered 200 for a request with `x-tenant-roles: admin` and no `x-user-id` (the roles were kept); they now answer 401, as `SECURITY.md` always said.
- **A sync `Authorizer` no longer blocks the event loop** (`RequirePermission` and the aio gRPC interceptor run it on a worker thread with the request context); the authorizer is never asked about an anonymous or rejected identity.
- **Log hygiene:** `/metrics` scrape failures log the exception type only (a collector error may carry client-derived label data), and `sanitize_log_value` also strips U+2028 / U+2029 and the bidi override / isolate controls.
- **Example image:** `libc6` / `libc-bin` pinned to 2.41-12+deb13u6 (CVE-2026-136270, glibc), the OpenSSL 3.5.10 pins and a re-pinned `python:3.15-slim` digest (Trivy gate), (Trivy gate).
- **Example image re-pinned** (`python:3.15-slim` digest) and `libssl3t64` / `openssl` / `openssl-provider-legacy` pinned to 3.5.10-1~deb13u1 for the OpenSSL fixes for CVE-2026-107494 and CVE-2026-124709 that Trivy flagged.

### Changed (breaking)

Replicating platform-gincommon more closely; each closes an LLD §16 open question. Allowed as a MINOR before 1.0 (`VERSIONING.md`).

- **A metrics identity mismatch raises** (OQ-9): a second `init_metrics` / `create_platform_app` in one process with a different domain, service, environment or version raises `MetricsIdentityMismatchError` (a `ValueError`) naming the field, as gincommon's `ErrIdentityMismatch`. The same identity is a no-op; a real build version upgrades an established `unknown` (`platform_build_info` is relabelled). Tests that build apps with different identities pass `registry=` to `init_metrics`.
- **The RBAC 403 detail is fixed** (OQ-8): `RequireRole` / `RequireAnyRole` / `RequireAllRoles` answer `The identity is not allowed to perform this operation.` instead of naming the missing role(s).
- **`ContextClientInterceptor` sets, does not append** (OQ-7): `x-user-id`, `x-tenant-id`, `x-request-id`, `x-correlation-id` replace a caller's value (an explicit `x-request-id` is kept), `x-tenant-roles` is now forwarded (and removed when there are none), `traceparent` is injected without `instrument_grpc_client()`, and unary-stream, stream-unary and stream-stream calls are covered.
- **gRPC streaming RPCs are observed** (OQ-11): a server span, the bound RequestContext for the whole stream, `platform_grpc_*` metrics and one `grpc_request` log when the stream ends (a client cancel is `Canceled`). Dashboards gain stream series; the message bytes of a stream are summed into the size histograms, as in gincommon.
- **A raising readiness check is `503 not_ready`** (OQ-18), logged as `readiness_check_failed` with the exception type only, instead of an unclassified 500.

### Fixed

- **`py.typed` is shipped** (PEP 561): the package declared `Typing :: Typed` but never carried the marker, so `mypy --strict` consumers got no types. The wheel check now asserts it.
- **gRPC timeout hardening** (found in the pre-release review): sync handlers run on a bounded pool (`max_concurrent`, default 64) instead of a thread per RPC, so a hung dependency cannot pile up threads (a full pool answers `RESOURCE_EXHAUSTED`); abandoned stream producers no longer leak their thread (100 of 100 did); a handler whose deadline already passed is not started; a handler's own `TimeoutError` is no longer reported as `DEADLINE_EXCEEDED`; `grpc.health.v1` RPCs (a long-lived `Watch`) are never limited.
- **gRPC stream bookkeeping:** `finish()` survives a stream closed from another task or thread (the span is always ended; it used to raise and leak), is idempotent, and an aio stream cancelled while suspended is `Canceled`, not `OK`.
- **`platform_build_info` has no scrape gap** when an `unknown` version is upgraded.

### Added

- **OWASP Dependency-Check in CI and the release gate** (`validate-dependencies.yml`, `.github/scripts/dependency-check.sh`; ported from platform-gincommon v2.10.2): the CLI at a pinned version and SHA-256, run on the locked runtime dependencies (`uv export` installed into a throwaway venv, its dist-info scanned), blocking at CVSS 7; suppressions only in `config/dependency-check-suppressions.xml` (reason, owner, expiry; none today). Needs the secret `NVD_API_KEY`. Trivy and pip-audit stay the primary gates. CI only: no library change.
- **gRPC auth and permission interceptors** (OQ-12; gincommon `RequireAuth` / `RequirePermission`): `RequireAuthServerInterceptor` (exactly one valid `x-user-id` and `x-tenant-id`; `UNAUTHENTICATED` `missing` / `ambiguous` / `blank` / `invalid`), `RequirePermissionServerInterceptor(action, resource, authorizer)` (`PERMISSION_DENIED`, `INTERNAL` without the message, `FAILED_PRECONDITION` when no context is bound), each with an `Async…` twin and covering all four call arities; `grpc.health.v1` `Check` / `Watch` / `List` pass without identity.
- **`fastapicommon.rbac.RequirePermission`, `Authorizer`, `AccessDenied`** (gincommon `RequirePermission`, `port.Authorizer`): the policy stays in the service; a denial is the 403 plus the `authz: access denied` entry, any other failure a 500 without detail.
- **`RequirePermission` and the gRPC permission interceptor never run the policy for an anonymous or rejected identity** (401 / `UNAUTHENTICATED`; `RequireAuthServerInterceptor` also rejects an over-cap roles header), since the context is bound even for such requests.
- **`TimeoutServerInterceptor` / `AsyncTimeoutServerInterceptor`** (gincommon `TimeoutUnaryInterceptor`): cap a unary RPC (or a whole stream) at N seconds (`DEADLINE_EXCEEDED`; a shorter client deadline is kept; cooperative like the HTTP timeout, OQ-17). Streams are limited too (gincommon `TimeoutStreamInterceptor`): the whole stream must finish in time, else `DEADLINE_EXCEEDED` `stream deadline exceeded`.
- **`register_health(server)`** (gincommon `RegisterHealth`; needs the new `grpcio-health-checking` in the `grpc` extra) and **`register_known_methods(*services)`** (OQ-10; gincommon `RegisterKnownMethods`): a process-wide, additive allow-list that bounds `grpc_method` and the span name to the served methods.
- **`ClientPropagationInterceptor` / `ClientIdentityInterceptor`** (gincommon `UnaryClientInterceptor` / `UnaryClientIdentityInterceptor`): trace context (no baggage) and `x-request-id` without identity, and identity alone; `ContextClientInterceptor` is both.
- **`create_platform_http_client(forward_identity=False)`** (OQ-6; gincommon `PropagateHeaders`): only `traceparent` and `x-request-id` leave (no identity, no baggage; the Python-only `x-correlation-id` travels with identity), for destinations outside the trust boundary. The default is unchanged (`True`, `PropagateIdentityHeaders`), which now also drops a roles header the caller did not verify.
- **`fastapicommon.problem.openapi_components()`, `standard_responses()`, `problem_responses()`, `add_problem_openapi(app)`** (gincommon `OpenAPIComponents`, `StandardResponses`): the shared `ProblemDetails` / `ValidationError` schemas and the eight standard error responses for FastAPI's OpenAPI document.
- **`fastapicommon.telemetry.start_span`** (gincommon v2.9.0 `StartSpan`): a context manager that runs a block in a new span with `kind` (`SpanKind`, re-exported), `links` (`SpanRef`s; an invalid one is ignored), string `attributes` and a tracer `scope` (default `platform-fastapicommon`), without importing OpenTelemetry. An exception leaving the block is recorded by **type only** (Go's `end(err)` also exports the message; this library never does) and re-raised.
- **`SpanRef` / `span_ref_from_context`** (gincommon v2.9.0 `SpanRef`, `SpanRefFromContext`): the W3C hex trace and span ids of the current span, to carry in an event envelope and link back to from a consumer.
- **`set_span_attribute(key, value)`** (gincommon v2.10.0 `SetSpanAttribute`): set a string attribute on the current span after `start_span`; a no-op without a recording span.
- **`fastapicommon.metrics.push_metrics` / `PushConfig`** (gincommon v2.9.0 `PushMetrics`): push the registry `/metrics` serves to a Prometheus Pushgateway for short-lived jobs; empty URL is a no-op; a push replaces the whole group.

### Changed

- **Dependencies consolidated** (Dependabot #97-#103): `astral-sh/uv` 0.13.13 → 0.13.14 (Dockerfile, `setup-uv` `version`), `astral-sh/setup-uv` 10.4.2; locked `fastapi` 0.166.0, `uvicorn` 0.56.0, `opentelemetry-*` 1.46.1 / 0.67b1, `black` 26.12.0 and every other locked package at its latest (`uv lock --upgrade`); the `pyproject.toml` floors are unchanged.
- **Registry re-vendored from platform-gincommon v2.10.2**, byte for byte: the three `platform_sealing_*` entries (`approved` since v2.10.2; proposed in v2.10.0) and the `platform-sealing` `library` value, the `platform_dependency_request_seconds` help text naming the platform-sealing dependencies, and `""` in `platform_sealing_operations_total`'s `reason` values. Inventory regenerated; `GINCOMMON_REF` is `v2.10.2`.
- **A registry entry may document an empty label value** (gincommon v2.10.1): the self-check exempts `""` from the label's global vocabulary (other values stay strict) and the inventory renders it as `""`; a successful `platform_sealing_operations_total{reason=""}` is not reported as outside the vocabulary.

### Not ported

Divergences that remain are deliberate and recorded in LLD §16 OQ-21.

- `problem.SwaggerDefinitions()` (v2.9.0) and the Gin validator field-name fix: FastAPI generates OpenAPI 3 itself and reports pydantic field names; there is no Swagger 2 and no build-order dependency here.

## [0.8.0] - 2026-12-02

> **Versioning:** this release is **0.8.0**, a MINOR: additive only. A field error can carry an optional machine-readable `code`, and `StrictModel` refuses unknown body fields, matching platform-gincommon `v2.8.0`; locked dependencies move to their latest releases. No change for existing services: from `0.7.x` only the pin changes. The registry is unchanged (still platform-gincommon `v2.7.0`'s).

### Added

- **`FieldError.code`** (PG-1): optional machine-readable code, in `validationErrors[].code` only when set; `parse_problem` reads it.
- **`fastapicommon.problem.StrictModel`** (PG-3): body base model with `extra="forbid"`; unknown fields map to `is not a known field` (sorted, at most 20). Data after the JSON value was already a 400 invalid-JSON problem. PG-2 (UUID reported as an array) does not occur: pydantic reports `must be a valid UUID`.

### Changed

- **Dependencies consolidated** (Dependabot #82-#90): `grpcio` and `grpcio-tools` 1.85.1 → 1.86.0 (latest; `setuptools` is no longer locked), `pytest-asyncio` 1.4.1.post1 → 1.5.0 (`uv.lock`); `packaging` 26.4 and `tomlkit` 0.15.3 (`build-constraints.txt`); `astral-sh/uv` 0.13.9 → 0.13.10 (Dockerfile, `setup-uv` `version`), `astral-sh/setup-uv` 10.4.0, `sigstore/cosign-installer` 4.1.4, `github/codeql-action/upload-sarif` 4.39.5. Every other locked package moved to its latest release (`uv lock --upgrade`: OpenTelemetry 1.45.3 / 0.66b3, httpx 0.29.0, uvicorn 0.55.0, ...); the `pyproject.toml` floors are unchanged.

## [0.7.0] - 2026-11-23

> **Versioning:** this release is **0.7.0**, a MINOR: additive only. The registry is re-vendored from platform-gincommon `v2.7.0`: a new `domain` value, `commercial`, 17 ratified `platform_audit_*` entries, and `platform_outbox_oldest_pending_age` deprecated in favour of `…_seconds`; locked dependencies move to their latest releases and the example image to `python:3.15-slim`. No API, setting or behaviour change for existing services: from `0.6.x`, only the pin changes. A Commercial domain service upgrades, then sets `OBSERVABILITY_DOMAIN=commercial`; alerts on the old outbox metric name move to `_seconds` before its sunset.

### Changed

- **Registry re-vendored from platform-gincommon `v2.7.0`** (`src/fastapicommon/metrics/registry.json`, byte for byte; was `v2.4.0`). Additive for every existing service; this library's own collectors are unchanged.
  - **`commercial` added to the approved `domain` label vocabulary** (gincommon `v2.7.0`, #67). The Commercial domain services (`commercial-billing`, `commercial-entitlements`, `commercial-usage-metering`) identify with `OBSERVABILITY_DOMAIN=commercial`, which raised `ValueError` at startup before this change; their Tier 3 prefixes are `commercial_billing_*`, `commercial_entitlements_*`, `commercial_usage_metering_*`.
  - **17 ratified `platform_audit_*` entries**, the `audit_delivery_lag` bucket preset and `platform-audit` in the `library` value set (gincommon `v2.5.0`, #61); help-text corrections to two of them (`v2.6.1`, #65).
  - **`platform_outbox_oldest_pending_age` renamed `platform_outbox_oldest_pending_age_seconds`** (gincommon `v2.6.0`, #63; governance PA-D34). The old name stays as the registry's first `legacy` / `deprecated` entry (sunset: 30 days after the first release that deprecates it, or two production releases, whichever is longer; pending governance confirmation), so `fastapicommon-metricslint check` / `refs` now warn on it, and `refs --deny-deprecated` fails on it. Alerts on the old name should move to `_seconds` before the sunset.

  `GINCOMMON_REF` bumped to `v2.7.0`; `docs/observability/metric-registry.md` regenerated via `make metrics-inventory`. The reference Prometheus rules are unchanged.
- **Dependencies (locked, `uv.lock`):** FastAPI 0.162.0 → 0.165.0, pydantic 2.14.2 → 2.14.4 (pydantic-core 2.50.2 → 2.50.5), pydantic-settings 2.16.2 → 2.16.3, ruff (dev) 0.17.3 → 0.17.6 (and the `.pre-commit-config.yaml` ruff hook). LLD §3.1 locked versions updated. Locked with `uv` 0.13.9, which writes lockfile `revision = 5`. No `pyproject.toml` floor changes.
- **Example image: base moved to `python:3.15-slim`** (from `3.14-slim`; Debian 13 as before) and `uv` 0.13.7 → 0.13.9 (Dockerfile `ghcr.io/astral-sh/uv` and every workflow's `setup-uv` `version`, so CI matches the image). The new base still ships `zlib1g` `…-1+b1`, so the `deb13u1` pin stays. Trivy: 0 findings; smoke and e2e tests pass. Example image only: the published wheel is unaffected.
- **CI:** `docker/login-action` 4.7.0 → 4.8.0.

  Consolidates Dependabot #67, #69, #70, #74 – #77, taking the latest release of each at the time of the change.

## [0.6.0] - 2026-11-13

> **Versioning:** this release is **0.6.0**, a MINOR: additive only. The registry accepts a new `domain` value, `llm`, from platform-gincommon `v2.4.0`; the example image fixes `zlib1g` and `apt` advisories; `uv` and two CI actions are bumped. No API, setting or behaviour change for existing domains: from `0.5.x`, only the pin changes. An LLM platform service upgrades, then sets `OBSERVABILITY_DOMAIN=llm`.

### Security

- **Example image: `python:3.14-slim` re-pinned** (`make pin-base-images`, `sha256:a2b82f3c…` → `sha256:9aaa4740…`), which brings `apt` / `libapt-pkg7.0` 3.0.3 → 3.0.4 (CVE-2026-109518, high), and **`zlib1g` 1:1.3.dfsg+really1.3.1-1+b1 → 1:1.3.dfsg+really1.3.1-1+deb13u1** (CVE-2026-76844, CVE-2026-85091, high), pinned in the Dockerfile until the base digest moves past it. The new base already carries the `liblzma5` (DSA-6549-1) and `ca-certificates` (DSA-6572-1) fixes, so those pins are dropped. The pinned base failed CI's *Trivy CVE scan* on `main` as well. Example image only: the published wheel is unaffected.

### Changed

- **Registry: `llm` added to the approved `domain` label vocabulary** (`src/fastapicommon/metrics/registry.json`, re-vendored byte for byte from platform-gincommon `v2.4.0`). LLM platform services identify with `domain="llm"` (gincommon #54); their Tier 3 metrics are `llm_<service>_*`, e.g. `llm_retrieval_generation_*`. Unblocks the retrieval and generation service, which ran with `ENABLE_METRICS=false` because `OBSERVABILITY_DOMAIN=llm` raised `ValueError` at startup. `docs/observability/metric-registry.md` regenerated via `make metrics-inventory`; CI's gincommon parity check now compares with `GINCOMMON_REF: v2.4.0`. The reference Prometheus rules are unchanged at `v2.4.0`.
- **Dependencies:** example image and CI `uv` 0.13.6 → 0.13.7 (Dockerfile `ghcr.io/astral-sh/uv` and every workflow's `setup-uv` `version`, so CI matches the image); CI actions `github/codeql-action/upload-sarif` 4.39.1 → 4.39.3 and `sigstore/cosign-installer` 4.1.2 → 4.1.3. Workflows and `Dockerfile` only; no `uv.lock` or `pyproject.toml` change (consolidates Dependabot #61 – #63).

## [0.5.0] - 2026-11-03

> **Versioning:** this release is **0.5.0**, a MINOR that **drops Python 3.11** (allowed pre-1.0; [VERSIONING.md § Recorded exceptions](./VERSIONING.md#recorded-exceptions)). Everything else is additive: the registry accepts two new `domain` values (`bff`, `portal`) from platform-gincommon `v2.3.0`, Python 3.15 is supported, every dependency is locked to its latest version, and a sync gRPC handler's own abort on a `grpc.aio` server is no longer counted as a panic. A service already on Python ≥ 3.12 upgrades from `0.4.x` by changing only the pin.

### Security

- **Locked `virtualenv` 21.14.12 → 21.15.2**, fixing GHSA-cx6f-vjhg-g3cc (Bash activator leaves `--prompt` unescaped in `PS1`; Dependabot alert #14, high). `uv.lock` only; a development tool, not a runtime dependency.

### Changed (breaking)

- **Python 3.11 is no longer supported: `requires-python = ">=3.12"`.** pip and uv will not install `0.5.0` on 3.11; a 3.11 service stays on `0.4.1` until it moves to Python ≥ 3.12. The 3.11 trove classifier and CI job are removed; ruff / black / mypy now target 3.12, and `metrics/api.py`'s private `_register` uses PEP 695 type-parameter syntax. No public API change.

### Added

- **Python 3.15** trove classifier and CI job (`Validate / Test / python 3.15`). The CI matrix is now 3.13 / 3.14 / 3.15, beside the required 3.12 `test` job. Verified locally on 3.15.0b4: 433 passed, 4 skipped, the same as on 3.12 – 3.14.

### Fixed

- **`AsyncContextServerInterceptor`: a sync handler's own `context.abort` is no longer reported as a panic.** On a `grpc.aio` server a sync handler's context has no `code()` / `details()`, so the wrapper took the handler's `AbortError` for an unclassified exception: it logged `unclassified error`, logged the request at ERROR as `Unknown`, counted `5xx` / `server_error`, `platform_grpc_panics_total` and `platform_unclassified_errors_total`, and aborted a second time (grpc logged `UsageError`). The client always received the right status. From the worker thread that second abort could also block forever once the server's event loop had stopped, hanging process exit. The wrapper now records the status a sync handler sets or aborts with, and re-raises its `AbortError` without aborting again, as the async path already did. A sync handler's `set_code` / `set_details` before raising is now honoured too (the client got `INTERNAL` before). Threaded `grpc.server` behaviour is unchanged.

### Changed

- **Registry: `bff` and `portal` added to the approved `domain` label vocabulary** (`src/fastapicommon/metrics/registry.json`, re-vendored byte for byte from platform-gincommon v2.3.0). `bff` is for Backend-for-Frontend services (gincommon #49); `portal` is the page domain of a web shell that fronts several business domains (the frontend SDK's design, §D1). Services can set `OBSERVABILITY_DOMAIN=bff` or `portal` without a startup `ValueError`. `docs/observability/metric-registry.md` regenerated via `make metrics-inventory`; CI's gincommon parity check now compares with `GINCOMMON_REF: v2.3.0`.
- **Dependencies (all locked to latest, `uv lock --upgrade`):** runtime `fastapi` 0.156.4 → 0.162.0, `starlette` 1.9.0 → 1.10.0, `pydantic` 2.14.1 → 2.14.2, `pydantic-settings` 2.16.1 → 2.16.2, `anyio` 4.15.1 → 4.16.0, OpenTelemetry 1.45.1 → 1.45.2 / 0.66b1 → 0.66b2, `googleapis-common-protos` 1.75.5 → 1.76.0, `wrapt` 2.5.1 → 2.5.2, `importlib-metadata` 9.0.1 → 10.1.0, `certifi` 2026.10.23; `grpc` extra `grpcio` 1.84.0 → 1.85.1; dev `grpcio-tools` 1.85.1, `ruff` 0.17.3 (and its pre-commit rev), `pytest` 9.2.0, `pytest-asyncio` 1.4.1.post1, `mypy` 2.4.1, `coverage` 7.17.0, `griffe` 2.4.1, `filelock` 4.2.7 and other transitive tools; build backend `hatchling` 1.32.4 → 1.33.0 (`build-constraints.txt`); example image and CI `uv` 0.13.5 / 0.13.1 → 0.13.6 (CI now matches the Dockerfile again); CI actions `astral-sh/setup-uv` 10.3.1 → 10.3.3 and `docker/login-action` 4.6.0 → 4.7.0. No `pyproject.toml` floor changes; pytest sets `asyncio_default_fixture_loop_scope = "function"` (its default) to silence pytest-asyncio 1.4.1's deprecation warning. Consolidates Dependabot #51 – #58. CI and release pin `platform-interop-tests`' `interop.yml` to `93e3481` (#9), which checks out `platform-reactcommon` for pair 4 (the frontend SDK ts-probe); the old pin ran the new harness without the SDK and failed.

## [0.4.1] - 2026-10-27

> **Versioning:** this release is **0.4.1**, a PATCH: dependency updates and security fixes only. No public API or behaviour change.

### Security

- **Locked `filelock` 4.2.0 → 4.2.4 and `setuptools` 84.0.0 → 84.2.1**, fixing CVE-2026-112906, -112907, -112913, -112914, -112937, -112940 and GHSA-xmj3-9gf7-h52w, which failed `make vulncheck` (CI's *Vulnerability check (pip-audit)*). `uv.lock` only; both are development or build tools, not runtime dependencies.

### Changed

- **Dependencies:** locked `fastapi` 0.143.3 → 0.156.4, `starlette` 1.8.0 → 1.9.0, `pydantic-settings` 2.16.0 → 2.16.1 and (dev) `griffe` 2.3.2 → 2.4.0; example image `astral-sh/uv` 0.13.1 → 0.13.5; CI actions `astral-sh/setup-uv` 10.3.0 → 10.3.1, `pypa/gh-action-pypi-publish` 1.14.2 → 1.14.3 and `github/codeql-action/upload-sarif` 4.38.3 → 4.39.1. `uv.lock`, `Dockerfile` and workflows only; no `pyproject.toml` floor changes (consolidates Dependabot #39 – #46).

## [0.4.0] - 2026-10-22

> **Versioning:** this release is **0.4.0**, an additive MINOR. It ports platform-gincommon `v2.1.0`'s RFC 9457 extension members. Nothing changes for problems without extensions: their JSON is byte-for-byte identical to `0.3.0`'s.

### Security

- **Locked `certifi` 2026.7.22 → 2026.10.19 and `virtualenv` 21.14.8 → 21.14.12**, fixing PYSEC-2026-4320 and CVE-2026-113722, which failed `make vulncheck` (CI's *Vulnerability check (pip-audit)*) on `main` as well, so every PR was blocked. `uv.lock` only; no `pyproject.toml` floor changes.
- **Runtime image: `ca-certificates` 20250419 → 20250419+deb13u1** (DSA-6572-1), pinned in the Dockerfile next to the `liblzma5` fix until the base digest is refreshed past it. The pinned `python:3.14-slim` base failed CI's *Trivy CVE scan* on it, on `main` as well.

### Added

- **RFC 9457 §3.2 extension members** on problems, the port of platform-gincommon `v2.1.0` ([gincommon #47](https://github.com/BCBP-SOLUTIONS-FZC-LLC/platform-gincommon/pull/47)). Services no longer need to hand-build a `JSONResponse` to add members such as `record_version`, which bypassed `problem_response`'s `traceId`, `instance`, verified `tenantId` and logging.
  - `PlatformException(..., extensions=...)`, `PlatformException.with_extension(name, value)` and `with_extensions(mapping)` (both return the exception, so `raise ConflictException(...).with_extension("record_version", 7)` works); `platform_exception_handler` carries them through with `traceId`, `instance`, verified `tenantId` and logging unchanged. `problem_response(..., extensions=)` and `build_problem(..., extensions=)` take them directly.
  - Extensions are serialised as top-level members after the standard ones, sorted by name. `fastapicommon.problem.valid_extension_name(name)`: RFC 9457's letter + `[A-Za-z0-9_]`, 3+ characters, and not a standard or platform member in any letter case (gincommon's reserved list). Other names are **dropped**, so an extension can never overwrite `status`, `traceId`, `tenantId` or any other standard member.
  - An `internal-error` drops every extension, as it drops its detail.
  - An extension value that cannot be serialised as JSON (a `set`, `NaN`, an arbitrary object) drops all the extensions, the problem is still sent, and a warn-level `problem extensions dropped` entry is logged with gincommon's fields (`traceId`, `type`, `status`, `errorCode`, `service`), never the values.
  - `parse_problem` / `problem_from_response` keep every unrecognised top-level member in the new `Problem.extensions` (it used to ignore them); `Problem.extension(name, typ, default=None)` decodes one strictly into a typed value with pydantic (gincommon's `Problem.Extension`). `Problem.extensions` is excluded from the hash, so a `Problem` stays hashable.

## [0.3.0] - 2026-10-17

> **Versioning:** this release is **0.3.0**, a MINOR that breaks, as SemVer allows while the
> package is `0.y.z` (see *Recorded exceptions* in `VERSIONING.md`). It aligns the library with
> platform-gincommon `v2.0.0`. Follow *Upgrading to 0.3.0* in `README.md` and
> `docs/observability/migration.md`.

### Security

#### Unclassified errors (platform-gincommon OQ-24 / OQ-25)

- **gRPC exception messages no longer reach clients or logs.** grpcio answered a handler exception with `UNKNOWN "Exception calling application: <message>"` and logged the traceback with the message. `ContextServerInterceptor` now sanitizes every RPC (unary and streaming). A status the handler chose (`context.abort`, or `set_code` then raise) is kept, re-aborted with its own details. Any other exception is aborted as `INTERNAL "internal server error"` and logged at ERROR as `unclassified error` (`grpc_method`, `grpc_code=Internal`, ids, `error_type` / `error_chain`, `stack`; never the message). This is the same contract as platform-gincommon's gRPC error sanitizer. Callers that matched on `UNKNOWN` or on the details text must use status codes. Unclassified exceptions still count in `platform_grpc_panics_total`, now with code `Internal`.
- **Unclassified exceptions are logged as a defect, without their message** (parity with platform-gincommon's OQ-24 resolution). `unhandled_exception_handler` used to call `logger.exception(...)`, which logged the exception text and the full traceback. It now logs one error-level `unclassified error` entry: `classified=false`, ids, `service`, `method`, `route`, `operation`, `status`, `errorCode`, `error_type` / `error_chain` (exception types) and `stack` (`file:line in function` frames, no source lines). The client response is unchanged: a 500 `internal-error` without detail.
- **New `UnhandledErrorMiddleware`**, installed by `create_platform_app` just inside `LoggingMiddleware` (so `http_request` logs the 500). It also records the exception type on the server span (`exception` event, status `panic`). Starlette's `ServerErrorMiddleware` re-raises after the `Exception` handler, so the server (uvicorn) logged the traceback *with the message*. The middleware answers the 500 problem itself and does not re-raise. Apps that call `register_exception_handlers` without `create_platform_app` should add it.
- **`platform_unclassified_errors_total{transport}`** (platform-gincommon registry, `approved`): incremented for every unclassified exception, HTTP (`transport="http"`) and gRPC (`transport="grpc"`). Both series start at 0. This is the alerting signal; the `unclassified error` log event stays for diagnostics. The vendored `registry.json` is re-synced (new label `transport`).

#### Gateway identity and request ids

- **repeated identity headers are ambiguous, and roles are capped** (platform-gincommon
  SEC-3, `ParseRolesStrict`), on HTTP and gRPC. A repeated `x-user-id` or `x-tenant-id` was
  resolved first-value-wins (gRPC: last-value-wins), so a client-appended value could be ignored
  or used; `x-tenant-roles` had no total caps (500 roles were kept). Now a repeated id, or a
  joined roles header over 4096 bytes or 64 distinct roles, makes the whole identity absent
  (`RequestContext.identity_rejection`), and `require_authenticated_user` answers gincommon's 401
  (`Ambiguous x-user-id header.`, `Ambiguous x-tenant-id header.`, `Invalid tenant roles.`) with
  the matching `auth: request rejected` reason. Repeated `x-tenant-roles` values are joined. New:
  `resolve_identity`, `parse_roles_strict`, `InvalidRolesError`, `MAX_ROLES_HEADER_LEN`,
  `MAX_ROLES` in `fastapicommon.auth.validation` (not re-exported from `fastapicommon.auth`).
- **the client IP can no longer be spoofed.** `X-Forwarded-For` / `X-Real-IP` were
  believed from any client. They are now believed only when the socket peer is a trusted proxy
  (new `PlatformSettings.trusted_proxies` / `TRUSTED_PROXIES`, IPs or CIDRs; Gin's
  `SetTrustedProxies` algorithm, walking `X-Forwarded-For` from the right); by default the client
  IP is the peer. **Behind a proxy or load balancer, set `TRUSTED_PROXIES`**, or the logged and
  traced client IP is the proxy's.
- **`x-correlation-id` is validated** like `x-request-id` (`[A-Za-z0-9._-]`, at most 128 bytes) on
  HTTP and gRPC; an invalid one falls back to the request id instead of being echoed on the
  response, logged and propagated verbatim. On gRPC, `x-request-id` itself was not validated
  either (Go's request-id interceptor applies `NormalizeRequestID`); an invalid one is now
  replaced by a new UUID, as on HTTP.
- **gRPC validates the identity like HTTP.** `x-user-id` / `x-tenant-id` went through unchecked
  and `x-tenant-roles` was split without validation, so an identity the HTTP path rejects (over
  256 bytes, control characters, role tokens like `admin;drop`) was authenticated, checked by
  RBAC and logged as verified on gRPC. It now uses the same `normalize_header_value` /
  `parse_roles` as `ContextMiddleware`.

#### Dependencies

- Locked dependency upgrades for the `pip-audit` gate: `cryptography` 50.0.2 (PYSEC-2026-3552), `urllib3` 2.8.0 (PYSEC-2026-4175/4176/4177), `virtualenv` 21.14.5 (PYSEC-2026-4011–4014) and `pip` 26.2.1 (PYSEC-2026-3721).
- **Every locked dependency upgraded to its latest release** (`uv lock --upgrade`, 64 packages), among
  them FastAPI 0.143.3, Starlette 1.8.0, pydantic 2.14.1 / pydantic-settings 2.16.0, OpenTelemetry
  1.45.1 / instrumentation 0.66b1, grpcio 1.84.0, uvicorn 0.54.0, ruff 0.17.1, black 26.10.1, mypy
  2.4.0, twine 7.0.0. The declared floors are unchanged (the `lowest-deps` job still passes).
- The example service image removes `pip` from its runtime stage. pip's vendored `urllib3`, `msgpack` and `setuptools` were what Trivy flagged, even with the base image's current pip, and nothing runs pip at runtime.

### Changed (breaking)

#### Logs and traces aligned with platform-gincommon

**Logs** now use gincommon's Zap output contract:

- **Format:**
  - JSON on **stderr** in Zap's production layout, with the keys `level`
    (`debug`/`info`/`warn`/`error`), `ts` (Unix seconds), `caller`, `msg`, the fields, and
    `stacktrace` on error entries.
  - This replaces structlog's `event` / `level` / `timestamp` on stdout. Loki queries on
    `event` must use `msg`.
- **Dev:** `dev` / `local` use Zap's console layout. ADR-001 is amended accordingly.
- **Settings:**
  - `LOG_LEVEL` defaults to debug in dev/local and info otherwise (`PlatformSettings.log_level`
    defaults to `""`).
  - New: `LOG_SAMPLING`.
  - `LOG_FILE` is written by the library. `make run` no longer pipes output through `tee`.
- **`http_request`:** a new access log (`LoggingMiddleware`, installed by
  `create_platform_app`) records `trace_id`, `request_id`, `method`, the route template as
  `path`, `status`, `duration_ms`, and either the verified identity or `claimed_*` values.
- **`grpc_request`** replaces `grpc_request_completed`. Its fields are `method` (bounded),
  `grpc_code` (Go names), `duration_ms` (was `duration_seconds`), `request_id` and the
  identity. The level follows the code.
- **New audit and diagnostic entries:** `auth: request rejected` (`require_authenticated_user`),
  `authz: access denied` (role dependencies), `rate limited` (429, at most 1 per route per
  second), `metrics handler error`, and the `otel_*` entries.
- **Correlation:** every entry written in a request now also carries `trace_id`.
- **Sanitising:** the access, auth and gRPC entries apply gincommon's sanitiser
  (`fastapicommon.logging.sanitize`).

**Traces:**

- **Spans:** the library starts its own server spans, `TracingMiddleware` for HTTP and
  `ContextServerInterceptor` for gRPC.
  - HTTP spans are named `METHOD route` (`GET /items/:item_id`), with gincommon's attributes
    and Error-status rules.
  - gRPC spans are named after the bounded `grpc_method`, with `rpc.*` and both status-code
    attributes.
  - Exceptions are recorded by type only.
  - `FastAPIInstrumentor` is gone, along with the `opentelemetry-instrumentation-fastapi`
    dependency.
- **Rollout:** a service with no collector configured now tries to export to `localhost:4317`
  (TLS outside dev/local) and logs exporter retry warnings. Set `OTEL_EXPORTER_OTLP_ENDPOINT` to
  the collector, or `OTEL_TRACES_EXPORTER=none`, before upgrading. `APP_ENV=development` is no
  longer a dev environment (only `dev` / `local`): it gets JSON logs at info, TLS export and 10%
  sampling.
- **Configuration:**
  - gincommon's `OTEL_*` variables: `OTEL_EXPORTER_OTLP_ENDPOINT` (default
    **`localhost:4317`**, where previously nothing was exported unless `OTLP_ENDPOINT` was
    set; `none` disables export), `OTEL_EXPORTER_OTLP_INSECURE`,
    `OTEL_TRACES_SAMPLER_RATIO` / `_ARG`, `OTEL_TRACES_IGNORE_REMOTE_PARENT_SAMPLED` and
    `OTEL_PROPAGATOR_BAGGAGE`.
  - `OTLP_ENDPOINT` still overrides the endpoint.
- **Sampling:** parent-based, at 1.0 in dev/local and **0.1** otherwise (it was always 1.0).
- **Resource:** adds `service.version`, `service.namespace` (the domain) and
  `deployment.environment.name`.
- **Provider:** set once (delegating). The first configured install wins, a later one swaps
  it safely, a provider the service installed itself is kept, and the app's lifespan flushes
  it on shutdown.
- **New API:**
  - `TracingConfig`, `init_tracing`, `init_tracing_from_env`, `ensure_tracing` and
    `shutdown_tracing`;
  - `new_tracer`, `noop_tracer`, `span_trace_id`, `record_span_error`, `inject_trace_context`
    and `extract_trace_context`.
- **gRPC example:** `instrument_grpc_server()` would now nest a second span, so the example
  uses `init_tracing_from_env()` instead.

**Metrics:** `grpc_method` is bounded as in gincommon: a malformed or over-256-byte method
is `unknown`.

**Fixed:** with FastAPI ≥ 0.12x (0.140 is locked), every route added through
`include_router()` (including `/health`, `/ready` and `/metrics`) was labelled
`route="unknown"`, because FastAPI now keeps included routers as lazy entries. Routes are
now resolved through FastAPI's public `iter_route_contexts`, so they get their full template
(`/widgets/:widget_id`). This applies to the metrics label, the `http_request` log `path`
and the span name.

#### RFC 9457 Problem Details (platform-gincommon v2.0.0)

- Every HTTP error is an RFC 9457 problem (`application/problem+json`) instead of
  `{error, status, trace_id, request_id}`: `type`, `title`, `status`, `detail`, `instance`,
  `traceId`, `errorCode`, `tenantId`, `timestamp`, `validationErrors`. The types, titles, error
  codes, trace-id resolution and validation messages are gincommon v2's; see
  [docs/problem-details.md](docs/problem-details.md).
- `ValidationException` and `RequestValidationError` are **400** `platform/validation-failed`
  (was 422), with `validationErrors` carrying JSON field paths and gincommon's fixed messages.
- `TimeoutMiddleware` answers **503** `platform/service-unavailable` with `errorCode`
  `REQUEST_TIMEOUT` (was 504), the response gincommon's `TimeoutMiddleware` sends.
- `PlatformException.code` is now the upper-snake `errorCode` (`NOT_FOUND`); `status_code` derives
  from the new `problem_type`. Default messages of `UnauthorizedException` and
  `ForbiddenException` are gincommon's details. A 5xx never carries a detail.

#### Observability identity is required

- `OBSERVABILITY_DOMAIN` (or `PlatformSettings.observability_domain`) is now
  mandatory whenever metrics are enabled (the default). `create_platform_app()`,
  `init_metrics()`, `init_metrics_from_settings()` and `ContextServerInterceptor(settings)` raise
  `ValueError` without one; set `enable_metrics=False` to run without metrics.

#### `PlatformSettings.environment` defaults to `""`

It defaulted to `"development"`, which is not in the registry's vocabulary (`local`, `dev`,
`test`, `staging`, `prod`) and was ignored everywhere. Unset now reads as unset: production log
and trace defaults, and `create_platform_app` still rejects it while metrics are enabled. Code
reading `settings.environment == "development"` must set `APP_ENV`.

#### Raised dependency floors

The new `lowest-deps` CI job installs every runtime dependency at its declared floor. The old
floors did not work:

- `opentelemetry-instrumentation-fastapi` / `-grpc` below 0.49b0 import `pkg_resources`, so
  `fastapicommon` failed to import on an environment without setuptools.
- With `starlette` below 0.46, an exception raised after a streaming response has started
  reaches the error handling wrapped in an `ExceptionGroup`, which hides its real type from
  the error logs.

New floors: `fastapi>=0.115.10`, `starlette>=0.46`, `opentelemetry-api` / `-sdk` /
`-exporter-otlp-proto-grpc>=1.28`, and `opentelemetry-instrumentation-fastapi` /
`-grpc>=0.49b0`. The locked (tested) versions are unchanged.

### Added

#### Enterprise Platform Observability Standard (platform-gincommon parity)

- `platform_*` metrics — now the only HTTP/gRPC metrics the library emits — for the registry
  domain (`PlatformSettings.observability_domain` / `OBSERVABILITY_DOMAIN`), with the const labels
  `domain`, `service` (`app_name`) and `environment` on every series:
  `platform_build_info{version}`, `platform_http_requests_total`,
  `platform_http_request_duration_seconds`, `platform_http_request_size_bytes`,
  `platform_http_response_size_bytes` (all `{method, route, status_class, error_class}`),
  `platform_http_active_requests{route}`, `platform_http_panics_total`,
  `platform_http_rate_limited_requests_total`, `platform_http_request_timeouts_total` (all
  `{method, route}`), `platform_grpc_server_handled_total{grpc_method, grpc_code, status_class,
  error_class}`, `platform_grpc_server_handling_seconds`,
  `platform_grpc_server_request_size_bytes`, `platform_grpc_server_response_size_bytes` (all
  `{grpc_method, status_class, error_class}`), `platform_grpc_server_inflight_requests`,
  `platform_grpc_rate_limited_requests_total` and `platform_grpc_panics_total` (all
  `{grpc_method}`). Names, help, label order and buckets come from the Platform Observability
  Registry, vendored byte-for-byte from gincommon at `src/fastapicommon/metrics/registry.json`.
- The platform `method` label is bounded (standard methods, else `OTHER`); `route` is the
  Gin-style route template (`/items/:item_id`) or `unknown`, never the raw path.
- New `PlatformSettings` fields `observability_domain` (required while `enable_metrics` is on)
  and `build_version` (`BUILD_VERSION`). The environment label is the explicitly provided `environment`
  (`APP_ENV`, then `ENVIRONMENT`), trimmed and lowercased, and must be one of
  `local, dev, test, staging, prod` (no aliases).
- `create_platform_app()` raises `ValueError` at startup on a missing domain (the message names
  `OBSERVABILITY_DOMAIN`), an unknown domain, an invalid service label
  (`^[a-z][a-z0-9_-]{0,62}$`), or a missing/out-of-vocabulary environment. With
  `enable_metrics=False` no domain is needed; a configured one is still validated.
- `ContextServerInterceptor(settings=None)`: pass `PlatformSettings` to initialize metrics in a
  gRPC-only service (same validation; nothing is initialized with `enable_metrics=False`).
- `fastapicommon.metrics`: `MetricsOptions`, `MetricsIdentity`, `init_metrics`,
  `init_metrics_from_settings`, `resolve_metrics_options`, `platform_metrics`,
  `platform_metrics_enabled`, `metrics_identity`, `metrics_registry`, `http_method_label`,
  `PlatformMetrics`, `ObservabilityRegistry`, `default_registry`.
- Compliance test `tests/integration/test_metrics_compliance.py` checks every emitted
  `platform_*` sample against the vendored registry's labels and vocabularies.

#### The standard's metrics schema strategy

- **Registry re-synced** with platform-gincommon v2.0.0 (adds the `transport` label and the
  `platform_unclassified_errors_total` entry; fastapicommon does not emit it yet).
- **Metric constructors for a service's own metrics** (Go `NewShared*` / `NewCounterVec` ...):
  - `new_shared_counter` / `new_shared_gauge` / `new_shared_histogram` build Tier 1/2 metrics
    from their registry entry: the name, help, labels and buckets all come from the registry.
  - `new_counter` / `new_gauge` / `new_histogram` build Tier 3 `<domain>_<service>_*` metrics.
    They reject registry and `platform_*` names, wrong suffixes, prohibited labels and the
    const labels.
  - `register_labeled` adds the identity labels to a third-party collector.
  - The constructors raise `MetricsNotInitializedError` before metrics are initialized.
- **`fastapicommon.metrics.compliance`**: `validate()` / `validate_text()` apply the full rule
  set of Go's `obsregistry.Validate`, using the same rule names. They accept Prometheus text
  and OpenMetrics, and support strict mode with `allow_proposed_owners`.
- **`fastapicommon-metricslint`** console script, a port of Go's `metricslint`. It has the
  same `check` / `refs` / `registry` / `inventory` commands and exit codes.
- **`parse_registry()`** applies Go `Parse`'s self-consistency rules. `default_registry()` now
  parses strictly.
- **`docs/observability/`:**
  - `README.md`, `migration.md` and `runbooks.md`;
  - `metric-registry.md`, generated by `make metrics-inventory` and identical to gincommon's.
- **Reference Prometheus rules** vendored from gincommon (`docker/prometheus/rules/`:
  recording rules, SLO burn-rate alerts, promtool tests). The local Prometheus loads them.
- **CI:** `make metrics-lint` runs the registry self-check, rule refs, promtool and an
  inventory drift check. `make gincommon-parity` compares the registry, rules and inventory
  with platform-gincommon at `GINCOMMON_REF`; this is required on `main` and for a release.
  The integration test validates the scrape with `validate()` (0 errors).

#### RFC 9457 Problem Details

- `fastapicommon.problem`: `ProblemType`, the 15 platform types, `problem_type(...)` for domain
  types, `build_problem`, `resolve_trace_id`, `problem_from_response` / `parse_problem` for
  clients.
- Exceptions `BusinessException` (alias of `PlatformException`, which now takes
  `problem_type=`, `code=` and `validation_errors=`), `ResourceNotFoundException`,
  `BusinessRuleViolationException` (422), `RateLimitException` (429),
  `UnsupportedOperationException` (501), `ServiceUnavailableException` (503); `NotImplementedError`
  maps to 501. Unmatched routes are `ROUTE_NOT_FOUND`; 405 is `method-not-allowed`.
- `PlatformSettings.problem_type_base` (`PROBLEM_TYPE_BASE`) and
  `register_exception_handlers(app, type_base=, service=)`; `problem_response(request, type, ...)`.
- One WARN `problem response` log line per problem (`traceId`, `type`, `status`, `errorCode`,
  `service`, `tenantId`).

#### `AsyncContextServerInterceptor` for `grpc.aio` servers

The asyncio counterpart of `ContextServerInterceptor`: server span, request context,
`platform_grpc_*` metrics, `grpc_request` log, and exception sanitizing (unary and streaming).

### Fixed

#### Production-readiness reviews

- **`@app.on_event` / `on_startup` / `on_shutdown` handlers run again with tracing on.**
  `create_platform_app` passed its own `lifespan` to FastAPI, which then skipped them. It now wraps
  the router's lifespan after FastAPI built it, so every form FastAPI accepts runs: those
  handlers, an `@asynccontextmanager` lifespan, and a plain (async) generator lifespan, which used
  to fail at startup with `'async_generator' object does not support the asynchronous context
  manager protocol`.
- **An app's shutdown no longer stops tracing for the rest of the process.** It calls the new
  `flush_tracing()` (export buffered spans, keep the provider) instead of `shutdown_tracing()`, so
  other apps and gRPC servers sharing the provider keep recording. A provider the service
  installed itself is not touched. The SDK shuts the provider down at interpreter exit.
- **`LOG_SAMPLING=true` can no longer crash a request.** The sampler raised `structlog.DropEvent`
  (a `BaseException`) out of the formatter into the caller of a stdlib logger, from the 101st
  identical entry in a second. It is now a handler filter that drops the entry, and decides once
  per record, so stderr and `LOG_FILE` count an entry once.
- **`OTLP_ENDPOINT=none` (also `off` / `disabled`) disables export** instead of building an
  exporter for the host `none`, and `OTEL_TRACES_EXPORTER=none` also applies when
  `OTLP_ENDPOINT` is set.
- **An explicit environment decides the dev trace defaults.** `TracingConfig.from_env(environment=
  "local")` with `APP_ENV=prod` got the `local` label but production insecure / sampling defaults.
- **`new_tracer(...).start_as_current_span(...)` as a decorator follows the provider per call.** It
  bound the tracer when applied, so a function decorated at import never produced spans, or kept
  writing to a provider that had been shut down.
- **`PlatformException` subclasses with the old class attributes are rejected.** `status_code`,
  `code` or `error_code` set on a subclass no longer select the response, so such a subclass
  silently answered 500 `internal-error`. Defining one now raises `TypeError` pointing at
  `problem_type`.
- **The route label is matched once per request** and kept in the scope, instead of once each in
  the tracing, logging, metrics, timeout and error paths.
- **`AsyncContextServerInterceptor`: a handler's own `context.abort` is passed through.** It was
  aborted a second time, so grpc.aio logged `UsageError('Abort already called!')` at ERROR on
  every deliberate 4xx. Sync handlers on a `grpc.aio` server keep running in its migration
  thread pool, wrapped like `ContextServerInterceptor`'s (they were wrapped as coroutines, so a
  sync stream sent no messages and a sync `abort` did nothing). `context.write` streams work.
- **Route labels under a `Mount` are right without metrics.** With `enable_metrics=False` the
  label was resolved after routing rewrote the scope (`/admin/users/1` logged as `/users/:uid`);
  `TracingMiddleware` and `LoggingMiddleware` now resolve it before calling the app.
- **A failure after the response started is logged as an aborted request** (gincommon's
  `ErrAbortHandler` path): `http_request` at debug with `"aborted": true` and the status sent, the
  span annotated `http.aborted` (no Error status), and the `unclassified error` entry carries the
  real `traceId` instead of `""`.
- **`OTEL_TRACES_SAMPLER_RATIO=nan` falls back to the default** instead of crashing startup.
- **A metric named `..._created` is no longer dropped from scrapes**: only prometheus_client's
  `<family>_created` timestamp samples of counters, histograms and summaries are removed.
- **The `LOG_SAMPLING` counter table is bounded** (expired windows swept, at most 4096 keys).
- The HTTP and gRPC server-span code obtains its tracer once instead of per request.
- **A response cut short by an exception now drops the connection.** `ContextMiddleware`,
  `PrometheusMiddleware` and `TimeoutMiddleware` are pure ASGI instead of Starlette
  `BaseHTTPMiddleware`, which always ended the body cleanly, so the client got a truncated but
  complete-looking 200. The request context also stays bound while a streaming body is produced.
  `PrometheusMiddleware` records when the request finishes (latency includes the body, response
  size is the bytes sent, as in Go), and an exception after the response started keeps the status
  sent and is not a panic. `TimeoutMiddleware` still only times out a response that has not
  started.
- **`grpc.aio` deadlines and cancellations are recorded as `DeadlineExceeded` / `Canceled`**, not
  `OK` (the handler task's `CancelledError` skipped the error path).
- **The end of an RPC can no longer leave the request context bound.** Each step (metrics, log,
  context reset, span end) is guarded, so a failing metric or logger cannot leave a stale
  `RequestContext` on a reused worker thread or the span unended.
- **App shutdown flushes spans off the event loop** (`force_flush` waits up to 5 s).
- **`init_tracing` / `setup_tracing` keep a `TracerProvider` the service installed itself**
  (returned unchanged, propagator untouched, `otel_provider_kept` logged), as `ensure_tracing`
  already did.
- **`record_span_error` records the exception type only.** It called `span.record_exception`,
  exporting the message and stack trace. A deliberate difference from Go's `span.RecordError`,
  consistent with the library's own spans.
- **Cheaper logging.** Loggers are cached on first use (level and stack threshold are read per
  entry, so `configure_logging` still applies), and `stacktrace` uses Zap's layout (function,
  then `file:line`, innermost first) without reading source lines: error entries cost about half.
- **A cancelled request is aborted, not a panic.** A request the server cancels (graceful
  shutdown, client disconnect) was recorded as a 500 panic in the span, the `http_request` log
  and the metrics, so every rollout raised panic and error-rate alerts. It is now an aborted
  request, as in Go: status 499 (or the status already sent), `http_request` at debug with
  `"aborted": true`, the span annotated `http.aborted`, counted as `4xx` / `client_error` and
  never in `platform_http_panics_total`. Tracing, logging and metrics share one outcome rule.
- **`TimeoutMiddleware` no longer swallows the server's cancellation** of a request whose
  handler is still unwinding after a timeout (it then sent a 503 to a gone client and could
  stall shutdown).
- **gRPC forwards inbound W3C baggage** to the handler and outbound calls (the server span was
  attached on the current context instead of the extracted one).
- **`LOG_LEVEL=critical` / `fatal` are accepted** again (they fell back to info with a warning).
- Route matching iterates the routes lazily and stops at the first match.
- Span `exception.type` is the fully qualified type name (`module.Class`, builtins bare), the
  same as `error_type` in logs and OTel's convention; one helper writes it for every span, and
  HTTP and gRPC share one `unclassified error` builder.
- Internal: one boolean environment parser (`env_bool`, invalid values warned once), one
  force-flush helper, and a scope flag instead of reading SDK span internals.
- Internal: one Gin `ClientIP()` (`fastapicommon.middleware.context.client_ip`), one UTF-8
  truncation (`fastapicommon.logging.sanitize.truncate_utf8`), one panic-span helper, and no
  serialise-then-parse of the 500 problem body. The caller field no longer uses structlog's private
  `_frames` API.

#### FastAPI's native telemetry

- **One server span per request again on FastAPI ≥ 0.143.** FastAPI 0.143 instruments itself
  with OpenTelemetry by default, so every request had a second root server span (route in
  FastAPI's `{param}` syntax, scope `fastapi`) beside the platform span, plus operation spans,
  HTTP metrics outside the registry, and — once a service configures an OTel logger provider —
  log records carrying exception messages. `create_platform_app` now passes
  `telemetry={"tracing": False, "metrics": False, "logs": False, "operation_spans": False,
  "auto_configure": False}`; a `telemetry=` from the service replaces it. New
  `fastapicommon.bootstrap.FASTAPI_NATIVE_TELEMETRY_OFF` for apps built by hand (`{}` before
  FastAPI 0.143).

#### Registry

- Re-vendored `src/fastapicommon/metrics/registry.json` from gincommon (it had drifted behind
  gincommon v1.5.0's four Tier 2 `iam_*` metrics).

### Changed

#### CI/CD pipeline (platform-gincommon parity)

- **Example image budget: 170 MB** (uncompressed, linux/amd64), measured for this Python image
  (~154 MB) instead of gincommon's 150 MB Go budget, which it never met: the limit had been
  calibrated on the compressed size Docker Desktop reports. To shrink it, the `examples` extra
  installs plain `uvicorn` instead of `uvicorn[standard]` (no uvloop, httptools, watchfiles,
  websockets, PyYAML or python-dotenv: about 26 MB; `make run` keeps them through the dev
  group), and the runtime stage drops the stdlib's ensurepip, IDLE, Tk, turtle demos and pydoc
  topic data.
- `.github/` now follows platform-gincommon's pipeline, translated to Python as
  platform-pgcommon-py and platform-eventcommon did: reusable `validate-test.yml` /
  `validate-quality.yml` (replacing `validate.yml`, `quality.yml` and `test.yml`; the
  required check names are unchanged), a `changes` job that skips build/test jobs on
  documentation-only changes, SHA-pinned actions, and `changelog-check.yml` / `docs.yml`.
- Tests run on Python 3.11–3.14 and with every runtime dependency at its floor (`lowest-deps`).
- `api-compat` (griffe) reports public-API breaks against the last tag; `release.yml` fails a
  release that may not break.
- The example image is pushed (on `main` and on release) only when its content fingerprint
  matches the image Trivy and the smoke tests judged. The image is Cosign keyless-signed.
- `release.yml` checks the tag first: it must be at HEAD and on `main`, the package version
  must match, and the CHANGELOG section must be dated. It builds the wheel and sdist once,
  reproducibly, from the hash-locked `build-constraints.txt`. The GitHub Release carries
  the wheel, the sdist, a Cosign-signed `SHA256SUMS`, the image's SLSA provenance and its
  SBOM.
- The example image's base images are digest-pinned (`make pin-base-images`). It installs
  the locked dependency set with hashes and runs as numeric UID 10001. Its HEALTHCHECK now
  uses Python instead of `curl`, which is no longer installed.
- Dependabot uses the `uv` ecosystem.

#### CI and tooling versions

- GitHub Actions: `astral-sh/setup-uv` v9.0.0 → v10.3.0 (its cache change affects only
  `pull_request_target` / `workflow_run` / `release`, which these workflows don't use),
  `actions/upload-artifact` v7.0.2, `actions/download-artifact` v8.0.2,
  `github/codeql-action/upload-sarif` v4.38.3; every other action was already at its latest.
- pre-commit hooks in line with the locked tools: ruff-pre-commit v0.17.1 (hook id `ruff-check`),
  black 26.10.1, pre-commit-hooks v6.0.0 (they were ruff 0.4.10 / black 24.4.2, so the hook and
  `make lint` checked different rules).
- `promtool` image `prom/prometheus:v3.15.0` (digest-pinned; gincommon pins v3.5.0) — the vendored
  rules and their unit tests pass on it. Local stack: Tempo 3.1.0 (checked against
  `docker/tempo/tempo.yaml`: ready, OTLP ingest, trace query). uv 0.13.1, the build backend and
  the Dockerfile base-image digests were already current.

#### Metrics

- `metrics_router` serves `metrics_registry()` (prometheus_client's default `REGISTRY` unless
  `init_metrics(..., registry=...)` was given one) instead of always the default registry.
- `init_metrics_from_settings()` honours `settings.enable_metrics` (initializes nothing when it
  is false). `PrometheusMiddleware` is a pass-through until metrics are initialized.
- `PlatformMetrics.record_http` always takes the response size (the bytes sent); the unused
  deferred path, `response_size=None` with `observe_http_response_size`, is removed. Both were
  new in this release.

#### Documentation and tooling

- **ARCHITECTURE.md rewritten after platform-gincommon's** (same sections: layer model, module
  graph, stack composition, request / gRPC / identity / RBAC / abort / error / timeout / tracing /
  metrics / registry flows, observability stack, wiring, concurrency, failure domains,
  invariants, release, testing, conformance checklist, registry lifecycle, STRIDE threat model,
  developer tools, decisions, documentation assets), from the current code. 16 diagrams: five new
  (`layer-model`, `auth-context-flow`, `unhandled-error-flow`, `timeout-flow`,
  `registry-governance`) and the stale ones regenerated. Every diagram (and the LLD's) is now
  rendered with the Mermaid CLI; that found three `;` in sequence diagrams that broke them on
  GitHub (`request-flow`, `rbac-dependency-flow`, an LLD diagram).
- **Makefile restructured after `platform-pgcommon-py`'s**: per-target `.PHONY` and comments,
  `UV` / test-directory / image variables, and its aliases (`fmt`, `fmt-check`, `vuln-check`,
  `hadolint`, `test`, `test-integration`, `test-smoke-image`, `metrics-doc`). New targets:
  `install-hooks`, `docs-serve`, `show-config`, `cover-check`, `cover-func`, `docker-reset`,
  `docker-ps`. `make setup` now also runs `uv sync` and installs the git hook (`make install`
  is `uv sync` only), `make format` also applies ruff's autofixes, `make lint-docker` falls back
  to the pinned hadolint image without a local hadolint, `make pin-base-images` reports what
  changed, and `make ci` sequences the coverage gate after `test-ci` (safe under `make -j`).
  `make test-int` runs with `--no-cov`: the integration subset alone failed the 90% gate
  although every test passed.
- **README.md, CONTRIBUTING.md, SECURITY.md and VERSIONING.md rewritten after platform-gincommon's**
  (same sections): the README's mental model, API overview, validation rules, integration guide
  (HTTP, gRPC, authorization, outbound calls, custom metrics, errors, upgrading to 0.3.0),
  observability walkthrough, environment, security, release and CI sections; CONTRIBUTING's
  registry-first metric workflow and current layout; SECURITY's validated trust model and
  scope; VERSIONING's recorded exception for 0.3.0 and the release pipeline as it runs. Stale
  statements corrected (identity headers "read verbatim", no `LOG_FILE`, `metrics/definitions.py`,
  a GitFlow `develop` branch that does not exist).
- **`.claude/` added** in the Python siblings' layout (platform-pgcommon-py, platform-eventcommon):
  `CLAUDE.md` (always-in-context rules, commands, status) and `architecture.md`, `api-reference.md`,
  `request-flows.md`, `wire-contracts.md` (headers, problem types, log events, metric and span
  contracts — this library has no database, so it replaces the siblings' `database-schema.md`),
  `operations.md` and `settings.json`; `.gitignore` keeps personal settings and worktrees out.
  The LLD (rev 1.2), README and ARCHITECTURE are updated to the current tests, coverage and doc
  set, and no longer list `resolve_identity` / `parse_roles_strict` as exports of
  `fastapicommon.auth` (they live in `fastapicommon.auth.validation`).
- **Tests for the remaining untested paths**: `TracingMiddleware` on its own (client address
  without `ContextMiddleware`, span status per response class, an escaped exception as a `panic`
  span without its message), forwarding headers from a non-IP peer and an IPv6 trusted proxy, a
  handler that fails while cancelled after a timeout, `grpc.aio` bidirectional streams, unknown
  methods and `AsyncContextServerInterceptor(settings)`, the flush-timeout warning, false boolean
  env values, non-JSON log field values and untyped OpenMetrics samples. Then every remaining
  line and branch (coverage 100%): a gRPC context that cannot abort, binary `-bin` metadata,
  HTTP trailers in the response size, the pre-`iter_route_contexts` route matching, an audit
  entry outside a request, a prohibited label reported once per metric, and histogram suffixes
  on non-histograms in `metricslint refs`. `X-Forwarded-For` parsing was restructured so it has
  no unreachable branch (behaviour unchanged).

### Removed (breaking)

#### Legacy metrics

- the legacy metrics `http_requests_total`, `http_request_duration_seconds`,
  `grpc_requests_total` and `grpc_request_duration_seconds` are no longer defined or emitted
  (status `removed` in the registry). Use the `platform_*` equivalents.
- the `fastapicommon.metrics` exports `HTTP_REQUESTS_TOTAL`,
  `HTTP_REQUEST_DURATION_SECONDS`, `GRPC_REQUESTS_TOTAL`, `GRPC_REQUEST_DURATION_SECONDS` and
  `record_grpc_request`, and the `fastapicommon.metrics.definitions` module.
- The `disable_legacy_metrics` setting (`DISABLE_LEGACY_METRICS`) and
  `MetricsOptions.disable_legacy_metrics` / `MetricsIdentity.disable_legacy_metrics` /
  `MetricsIdentity.platform_enabled`.
- There is **no compatibility period**: the Enterprise Platform Observability Standard's
  parallel-emission window is unnecessary because neither `platform-fastapicommon` nor
  `platform-gincommon` was ever deployed to production or dev, so no dashboard, alert or
  recording rule depends on the legacy names.

## [0.2.0] - 2026-07-27

### Added

- New CI job **Cross-language compatibility** (`ci.yml`) calls the shared
  `platform-interop-tests` reusable workflow against this branch's ref, checking this
  library's wire behavior against the Go `platform-gincommon` library and the other
  platform sibling repos on every PR.

### Fixed — cross-language compatibility with the Go `platform-gincommon` library

**Breaking:** these changes bring the interop-critical HTTP surface into byte-for-byte parity
with `platform-gincommon`, since a Go service and a Python service must produce/consume
identical headers and error bodies over the same call. Full-parity items still open (a
pluggable `Authorizer` port, blanket route-group auth enforcement) are tracked separately.

- `exceptions.errors.PlatformException` no longer serializes to `{"code": ..., "message": ...}`.
  Every registered exception handler (`exceptions/handlers.py`) now returns
  `{"error": str, "status": int, "trace_id": str, "request_id": str}` — matching Go
  `gincommon`'s `ErrorResponse` exactly. `PlatformException.code` remains as a Python-side
  categorization attribute; it is no longer part of the wire response. `TimeoutMiddleware`'s
  504 response uses the same shape.
- `context.RequestContext` gained `trace_id: str` (`""` when no OTel span is active) and
  `client_ip: str | None` fields, for parity with Go's `RequestContext{TenantID, UserID, Roles,
  TraceID, ClientIP}`. New `get_trace_id()`/`get_client_ip()` accessors in `context.vars`.
- `ContextMiddleware` now validates `x-user-id`/`x-tenant-id` (non-empty, <=256 bytes, no
  control characters) and `x-request-id` (<=128 bytes, `^[a-zA-Z0-9._-]+$`) using the same rules
  as Go's `internal/core/domain/validation.go`; an invalid value is treated as absent rather
  than accepted. `x-tenant-roles` parsing now validates each token against `^[a-zA-Z0-9_-]+$`,
  enforces a 64-byte cap, and deduplicates — matching Go's `ParseRoles` exactly (new
  `auth.validation` module: `normalize_header_value`, `normalize_request_id`, `parse_roles`).
- `ContextMiddleware` now echoes `X-Request-ID` and (when a valid trace is active) `X-Trace-ID`
  response headers, matching Go's exact casing, in addition to the existing lowercase
  `x-request-id`/`x-correlation-id` pair.
- `propagation.create_platform_http_client()` now propagates `x-tenant-roles` (comma-joined,
  only when non-empty) on outbound requests — Go's `PropagateHeaders` always included it;
  Python's outbound propagation previously omitted it.

## [0.1.1] - 2026-07-26

### Added

- `tests/e2e/test_smoke.py` — a real `tests/e2e` tier (`pytest.mark.e2e`), matching
  `platform-pgcommon-py`'s `unit`/`integration`/`e2e` convention. `tests/integration`'s
  `TestClient` runs the ASGI app in-process via `ASGITransport` and neither tier ever
  imports the app the way `uvicorn examples.fastapi_service.main:app` actually does or
  verifies the packaged Docker image works at all — `tests/e2e` builds the real image,
  runs it as a real container, and makes real HTTP calls against it over a real socket
  (health/readiness, metrics, anonymous `/widgets/me`, and RBAC-gated `DELETE
  /widgets/{id}` both without and with the required role). Requires Docker; skipped
  automatically if the `docker` CLI isn't on `PATH`. An `E2E_IMAGE_TAG` env var lets a
  pipeline that already built the image (e.g. CI's "Smoke tests" job) reuse it instead of
  building another one. New `make test-e2e` target (`--no-cov`, see Fixed below);
  `make test-all`/`make ci` now run all three tiers together. `make smoke-test` is now an
  alias for `make test-e2e`, and CI's "Smoke tests" job now runs `tests/e2e` against the
  image it already built with cached buildx, instead of a separate raw
  `docker run`/`curl` script — the two were duplicating the same check.

### Changed

- `tests/` restructured into `tests/unit/` and `tests/integration/` tiers, matching
  `platform-pgcommon-py`'s `unit`/`integration`/`e2e` convention (the `e2e` tier followed
  separately — see Added, above). `tests/bootstrap/test_bootstrap.py` moved to
  `tests/integration/test_bootstrap.py` and is now tagged `pytest.mark.integration`
  (registered in `pyproject.toml`, `--strict-markers` enabled); everything else moved
  under `tests/unit/<module>/` unchanged. `Makefile` gained `test-unit`, `test-int`,
  `test-all` (replacing `test`), and `cover` (replacing `coverage`); `lint` now runs ruff
  only, with mypy split into a new `typecheck` target — also matching `pgcommon-py`. `make
  ci` is now `format-check + lint + typecheck + test-all + build`.
- Local/CI dependency management migrated from plain `pip` + `venv` to
  [`uv`](https://docs.astral.sh/uv/), matching `platform-pgcommon-py`'s convention.
  `uv.lock` is now committed for reproducible installs. `[project.optional-dependencies]`
  keeps `grpc` and `examples` as real, publicly installable extras; local/CI-only tooling
  (pytest, ruff, mypy, black, pre-commit, pip-audit, twine, plus `grpcio`/`uvicorn`
  duplicated for convenience) moved to a new `[dependency-groups].dev`
  (`[tool.uv] default-groups = ["dev"]`). `Makefile` targets now run `uv sync` / `uv run`
  / `uv build` instead of manually managing `.venv` with `pip`; `.pre-commit-config.yaml`'s
  local `mypy`/`pytest` hooks now invoke `uv run` instead of `.venv/bin/python -m`; all 5
  CI jobs that installed dependencies now use `astral-sh/setup-uv` + `uv sync` instead of
  `actions/setup-python` + `pip install -e`.

### Fixed

- While migrating, `uvicorn` was briefly moved out of the `examples` extra entirely into
  the new dev group — which would have broken `Dockerfile`'s
  `pip install ".[grpc,examples]"` (the `examples` extra wouldn't have existed). Caught
  before committing by actually rebuilding the Docker image; `examples` now stays a real
  project extra (for the Dockerfile's plain-pip install) *and* is duplicated into the dev
  group (for local `uv sync` convenience), matching the same pattern already used for
  `grpc`.
- Running `tests/e2e` alone (`make test-e2e`) failed pytest's default `--cov=fastapicommon`
  coverage gate at 0%: `tests/e2e` runs the app inside a separate Docker container
  process, so coverage.py — instrumenting the host pytest process — genuinely collects
  nothing. `make test-e2e` now passes `--no-cov`; `make test-all`/`make ci` are unaffected
  since unit/integration tests in that same combined run still produce valid coverage
  data (verified: coverage stays 99.81% whether or not `tests/e2e` is included alongside
  them). CI's per-Python-version "Coverage" matrix job and the required "Validate / Test /
  test" check now scope their pytest invocation to `tests/unit tests/integration`
  explicitly, so they don't build a Docker image on every run — `tests/e2e` runs
  separately in CI's "Smoke tests" job instead (see Added, above).
- CI failed with "Unable to resolve action `astral-sh/setup-uv@v9`, unable to find
  version `v9`": as of v8.0.0, `astral-sh/setup-uv` publishes only immutable exact-version
  release tags and no longer maintains floating major/minor tags. All 7 usages across
  `ci.yml`/`test.yml`/`quality.yml`/`release.yml` now pin `@v9.0.0`.
- `ruff check` failed in CI on a missing blank line between the third-party `import grpc`
  and first-party `fastapicommon.*` import groups in `src/fastapicommon/grpc/{client,server}.py`
  and `examples/grpc_service/server.py` — never caught locally because a stale
  `.ruff_cache` predating the ruff 0.4→0.16 bump (see uv migration, above) masked it, and
  CI never reached the lint step before now (it was failing earlier at the `setup-uv`
  action-resolution step above).
- Follow-up doc-vs-code audit: `docs/architecture/mermaid/module-dependencies.mmd` (and
  its embedded copy in `ARCHITECTURE.md`) drew a `health -> config` dependency edge that
  doesn't exist in code; `ARCHITECTURE.md`'s `fastapicommon.health` Public API table was
  missing `ReadinessCheck`, which `health/__init__.py`'s `__all__` already exports.

## [0.1.0] - 2026-07-25

First release of `fastapicommon`.

### Added

- Authentication context (`x-user-id`, `x-tenant-id`, `x-tenant-roles`, `x-request-id`,
  `x-correlation-id`) via `fastapicommon.auth` and `fastapicommon.context`.
- contextvars-based request context propagation, safe across async tasks and gRPC handlers.
- Structured JSON logging via `fastapicommon.logging`, enriched with request/tenant/user
  context.
- OpenTelemetry tracing setup for FastAPI and gRPC in `fastapicommon.telemetry`.
- Prometheus HTTP/gRPC metrics and `/metrics` router in `fastapicommon.metrics`.
- Context propagation and request timeout middleware in `fastapicommon.middleware`.
- Outbound header propagation via `fastapicommon.propagation.create_platform_http_client`.
- RBAC dependencies (`RequireRole`, `RequireAnyRole`, `RequireAllRoles`) in `fastapicommon.rbac`.
- `PlatformException` hierarchy and FastAPI exception handlers in `fastapicommon.exceptions`.
- Health probe router (`/health`, `/ready`, `/live`) in `fastapicommon.health`.
- `PlatformSettings` in `fastapicommon.config`.
- `create_platform_app()` bootstrap helper in `fastapicommon.bootstrap`.
- gRPC server/client interceptors for logging, tracing, and context propagation in
  `fastapicommon.grpc`.
- Local observability stack (`docker-compose.yml`, `docker/`) with Grafana, Prometheus,
  Tempo, and Loki; `Dockerfile` for the example FastAPI service; `Makefile` targets
  (`docker-up`, `docker-down`, `run`, `docker-build`) — see the README's "Local testing
  with the observability stack".
- `ARCHITECTURE.md` with Mermaid diagrams under `docs/architecture/mermaid/`, covering the
  module dependency graph, bootstrap flow, request/exception/RBAC flows, tracing and
  metrics initialization, the gRPC interceptor stack, and the observability stack.
- CI/CD: reusable `validate.yml` workflow, `ci.yml` (validate → coverage → build → Docker
  image push to GHCR), and tag-triggered `release.yml` (adds a GitHub Release from the
  matching `CHANGELOG.md` section). Plus `CODEOWNERS`, `dependabot.yml` (pip,
  github-actions, docker), `SECURITY.md`-linked issue templates, and a PR template.
- `VERSIONING.md` and root `SECURITY.md` documenting the SemVer policy, trust model, and
  vulnerability reporting process.
- `make format-check`, `make vulncheck` (pip-audit), and `make build` targets; `make ci`
  now runs `format-check + lint + test + build` (previously `lint + test + docker-build`,
  which made the local pipeline needlessly slow). `validate.yml` runs the same format
  check in CI.
- `release.yml`'s `pypi-publish` job — publishes the built wheel/sdist to public PyPI via
  Trusted Publishing (OIDC), no API token stored anywhere. Requires a one-time Trusted
  Publisher registration on PyPI's side — see
  [VERSIONING.md § Publishing to PyPI](./VERSIONING.md#publishing-to-pypi).
- CI jobs restructured to match the org's `protect-main-branch` required-status-checks
  ruleset by name: `validate.yml` now fans out into two nested reusable workflows
  (`quality.yml`, `test.yml`), producing `Validate / Quality / quality` and
  `Validate / Test / test`. New real (not just renamed) checks in `ci.yml`: **Lint
  Dockerfile** (hadolint), **Build image (cache)**, **Trivy CVE scan**
  (`--ignore-unfixed`, HIGH/CRITICAL), **Smoke tests** (build + run + curl
  `/health`/`/ready`/`/metrics`/`/widgets/me`), and **PR summary** (posts/updates a PR
  comment). New `make lint-docker`, `make scan`, `make smoke-test` targets run the
  Dockerfile/Trivy/smoke checks locally. Fixed a real `DL3008` hadolint finding
  (unpinned `apt-get install curl`) in `Dockerfile` along the way.

### Changed

- `create_platform_app` now wires `PlatformSettings.otlp_endpoint` through to an
  `OTLPSpanExporter` when set (the field existed but was previously unused — tracing was
  always recorded-but-not-exported regardless of this setting).
- Declared and CI-tested Python support extended to 3.13 and 3.14 (previously 3.11/3.12
  only in classifiers and the CI matrix, even though `requires-python = ">=3.11"` already
  had no upper bound). Verified: all key dependencies (`grpcio`, `pydantic-core`, `fastapi`,
  `opentelemetry-*`, `uvicorn`) ship genuine prebuilt `cp314` wheels — no source
  compilation required — and the full test suite passes under Python 3.14.6.
- **PyPI distribution renamed to `platform-fastapicommon`** (`[project].name` in
  `pyproject.toml`). The name `fastapicommon` was rejected by PyPI as too similar to an
  existing, unrelated package (`fastapi-common`). This only changes what you `pip install`
  — the importable package is still `fastapicommon`
  (`from fastapicommon.bootstrap import create_platform_app` is unaffected). Updated
  everywhere this was documented: README, ARCHITECTURE.md, VERSIONING.md, and the
  `pypi-publish` job's environment URL in `release.yml`.

### Fixed

- `PlatformSettings.environment` now accepts the `APP_ENV` environment variable (the name
  used throughout `Dockerfile`, `Makefile`, and `.env-example`, matching
  `platform-gincommon`'s convention) in addition to `ENVIRONMENT`. Previously `APP_ENV` was
  silently ignored — `settings.environment` always fell back to its `"development"`
  default regardless of what `APP_ENV` was set to, so `OTLP_EXPORTER` insecure-mode
  detection and any environment-conditional behavior never actually responded to it.
- The `Makefile`'s `export` of `APP_NAME`/`OTLP_ENDPOINT`/etc. was previously file-wide,
  leaking into `make test`'s pytest subprocess and silently overriding
  `PlatformSettings` defaults in tests that assert on them. These are now set only on the
  `run` target, which is the only place a real environment variable (as opposed to a Make
  variable) is actually needed.
- `tests/bootstrap/test_create_platform_app_wires_otlp_exporter_without_raising` made a
  real HTTP request through an app wired with a real `OTLPSpanExporter` targeting
  `localhost:4317`, which spawned a genuine background export thread that spent the rest
  of the test run retrying a connection to a collector that doesn't exist in CI/local
  dev, spamming stderr with `Transient error ... Failed to export traces` after every
  test run. The test now only asserts construction doesn't raise (its actual purpose);
  request-handling with instrumentation enabled is already covered elsewhere with
  `otlp_endpoint` unset.
- Full doc-vs-code audit (README, ARCHITECTURE.md, mermaid sources): `examples/fastapi_service/main.py`
  had a `POST /widgets/` route while the README's "Complete HTTP example" and "Calling the
  API" curl commands both documented a `DELETE /widgets/{widget_id}` route with
  `NotFoundException` handling — the README's own `curl -X DELETE` example would have 404'd
  against the real example service. The example app now matches exactly what's documented
  (verified with real requests, not just read). Also fixed: `ARCHITECTURE.md`'s "Minimal
  wiring example" still showed the old `POST` snippet; the `fastapicommon.config` public-API
  table entry didn't mention the `APP_ENV`/`ENVIRONMENT` alias; `documentation-assets.mmd`
  (and its embedded copy) said "10 x .mmd source diagrams" when there are 11; and the
  README's CI section implied `pypi-publish` and `docker` run strictly sequentially in
  `release.yml` when they actually run in parallel (both depend only on `build`).
- `docker/setup-buildx-action` occasionally fails to boot with `context deadline exceeded`
  pulling `moby/buildkit` from Docker Hub (a transient network/rate-limit blip on the
  shared GitHub-hosted runner IP). All 5 places it's used across `ci.yml`/`release.yml`
  now retry once with the same action before failing the job.

[Unreleased]: https://github.com/BCBP-SOLUTIONS-FZC-LLC/platform-fastapicommon/compare/v0.10.0...HEAD
[0.10.0]: https://github.com/BCBP-SOLUTIONS-FZC-LLC/platform-fastapicommon/compare/v0.9.0...v0.10.0
[0.9.0]: https://github.com/BCBP-SOLUTIONS-FZC-LLC/platform-fastapicommon/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/BCBP-SOLUTIONS-FZC-LLC/platform-fastapicommon/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/BCBP-SOLUTIONS-FZC-LLC/platform-fastapicommon/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/BCBP-SOLUTIONS-FZC-LLC/platform-fastapicommon/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/BCBP-SOLUTIONS-FZC-LLC/platform-fastapicommon/compare/v0.4.1...v0.5.0
[0.4.1]: https://github.com/BCBP-SOLUTIONS-FZC-LLC/platform-fastapicommon/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/BCBP-SOLUTIONS-FZC-LLC/platform-fastapicommon/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/BCBP-SOLUTIONS-FZC-LLC/platform-fastapicommon/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/BCBP-SOLUTIONS-FZC-LLC/platform-fastapicommon/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/BCBP-SOLUTIONS-FZC-LLC/platform-fastapicommon/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/BCBP-SOLUTIONS-FZC-LLC/platform-fastapicommon/releases/tag/v0.1.0
