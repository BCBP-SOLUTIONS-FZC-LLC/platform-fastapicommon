"""``RequirePermission`` / ``Authorizer`` (gincommon ``RequirePermission``, ``port.Authorizer``)."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from fastapicommon.bootstrap import create_platform_app
from fastapicommon.config import PlatformSettings
from fastapicommon.context import RequestContext
from fastapicommon.logging import configure_logging
from fastapicommon.rbac import AccessDenied, RequirePermission

SECRET = "pq: password authentication failed for user admin"


class _Policy:
    def __init__(self, outcome: str) -> None:
        self.outcome = outcome
        self.seen: tuple[str, str, str | None] | None = None

    def authorize(self, context: RequestContext, action: str, resource: str) -> None:
        self.seen = (action, resource, context.user_id)
        if self.outcome == "deny":
            raise AccessDenied("nope")
        if self.outcome == "fail":
            raise RuntimeError(SECRET)


class _AsyncPolicy:
    async def authorize(self, context: RequestContext, action: str, resource: str) -> None:
        raise AccessDenied


def _client(policy: object, with_platform: bool = True) -> TestClient:
    app: FastAPI
    if with_platform:
        app = create_platform_app(
            settings=PlatformSettings(
                _env_file=None, app_name="svc", observability_domain="iam", environment="prod"
            )
        )
    else:
        app = FastAPI()

    @app.get("/t", dependencies=[Depends(RequirePermission("tender.read", "tender", policy))])  # type: ignore[arg-type]
    def route() -> dict[str, str]:
        return {"ok": "yes"}

    return TestClient(app, raise_server_exceptions=False)


def test_allowed(capsys: pytest.CaptureFixture[str]) -> None:
    policy = _Policy("allow")
    response = _client(policy).get("/t", headers={"x-user-id": "u1", "x-tenant-id": "t1"})
    assert response.status_code == 200
    assert policy.seen == ("tender.read", "tender", "u1")


@pytest.mark.parametrize("policy", [_Policy("deny"), _AsyncPolicy()])
def test_denial_is_403_with_the_fixed_detail_and_an_audit_entry(
    policy: object, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging("INFO")
    response = _client(policy).get("/t", headers={"x-user-id": "u1", "x-tenant-id": "t1"})
    assert response.status_code == 403
    body = response.json()
    assert body["detail"] == "The identity is not allowed to perform this operation."
    assert "authz: access denied" in capsys.readouterr().err


def test_authorizer_failure_is_a_500_without_detail_and_never_leaks(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging("INFO")
    response = _client(_Policy("fail")).get("/t", headers={"x-user-id": "u1", "x-tenant-id": "t1"})
    assert response.status_code == 500
    assert "detail" not in response.json()
    assert SECRET not in response.text
    err = capsys.readouterr().err
    assert "authz: internal authorization error" in err and "RuntimeError" in err
    assert SECRET not in err


def test_missing_request_context_is_a_500(capsys: pytest.CaptureFixture[str]) -> None:
    """Without ContextMiddleware nothing binds a RequestContext: a wiring error, never a 403."""
    configure_logging("INFO")
    response = _client(_Policy("allow"), with_platform=False).get("/t")
    assert response.status_code == 500
    assert "authz: request context missing" in capsys.readouterr().err


def test_the_policy_is_never_asked_about_an_anonymous_identity() -> None:
    """Regression: the context is bound even for anonymous requests, so the authorizer used to
    run with no user (gincommon's AuthZ sits behind the protected stack)."""
    policy = _Policy("allow")
    response = _client(policy).get("/t")  # no identity headers
    assert response.status_code == 401
    assert policy.seen is None


def test_the_policy_is_never_asked_about_a_rejected_identity() -> None:
    policy = _Policy("allow")
    headers = {
        "x-user-id": "u1",
        "x-tenant-id": "t1",
        "x-tenant-roles": ",".join(f"r{i}" for i in range(100)),
    }
    assert _client(policy).get("/t", headers=headers).status_code == 401
    assert policy.seen is None


def test_a_sync_policy_runs_off_the_event_loop_with_the_context_and_may_return_a_coroutine() -> (
    None
):
    import threading

    seen: list[tuple[int, str | None]] = []

    class Sync:
        def authorize(self, context: RequestContext, action: str, resource: str) -> None:
            seen.append((threading.get_ident(), context.user_id))

    class ReturnsCoroutine:
        def authorize(self, context: RequestContext, action: str, resource: str) -> Any:
            async def inner() -> None:
                seen.append((0, context.user_id))

            return inner()

    headers = {"x-user-id": "u1", "x-tenant-id": "t1"}
    assert _client(Sync()).get("/t", headers=headers).status_code == 200
    assert _client(ReturnsCoroutine()).get("/t", headers=headers).status_code == 200
    assert [user for _, user in seen] == ["u1", "u1"]
    assert seen[0][0] != threading.get_ident()  # not the test's (event loop's) thread
