import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fastapicommon.health import create_health_router, health_router


def test_default_health_router() -> None:
    app = FastAPI()
    app.include_router(health_router)
    client = TestClient(app)

    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/live").json() == {"status": "ok"}
    assert client.get("/ready").json() == {"status": "ok"}


def test_ready_returns_503_when_sync_check_fails() -> None:
    app = FastAPI()
    app.include_router(create_health_router(readiness_checks=[lambda: False]))
    client = TestClient(app)

    response = client.get("/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "not_ready"}


async def _async_check_ok() -> bool:
    return True


def test_ready_supports_async_checks() -> None:
    app = FastAPI()
    app.include_router(create_health_router(readiness_checks=[_async_check_ok]))
    client = TestClient(app)

    response = client.get("/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def _raising_check() -> bool:
    raise RuntimeError("pq: password authentication failed for user admin")


def test_a_raising_readiness_check_is_not_ready_never_a_500(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Regression: OQ-18 — a raising check answered an unclassified 500."""
    from fastapicommon.logging import configure_logging

    configure_logging("INFO")
    app = FastAPI()
    app.include_router(create_health_router(readiness_checks=[_raising_check]))
    response = TestClient(app).get("/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "not_ready"}
    err = capsys.readouterr().err
    assert "readiness_check_failed" in err and "RuntimeError" in err
    assert "password" not in err
