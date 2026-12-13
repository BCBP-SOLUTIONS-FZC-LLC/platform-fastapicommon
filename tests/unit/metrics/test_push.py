"""``push_metrics`` against gincommon v2.9.0 ``PushMetrics`` (PGC-2)."""

from __future__ import annotations

from typing import Any

import pytest

import fastapicommon.metrics.push as push
from fastapicommon.metrics import PushConfig, push_metrics
from fastapicommon.metrics.platform import metrics_registry


def test_empty_url_is_a_noop(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(push, "push_to_gateway", lambda *a, **k: pytest.fail("pushed"))
    push_metrics(PushConfig())


def test_job_is_required_with_a_url() -> None:
    with pytest.raises(ValueError, match="job is required"):
        push_metrics(PushConfig(url="http://pg:9091"))


@pytest.mark.parametrize(("timeout", "expected"), [(0.0, 10.0), (-1.0, 10.0), (2.5, 2.5)])
def test_push_uses_registry_grouping_and_timeout(
    monkeypatch: pytest.MonkeyPatch, timeout: float, expected: float
) -> None:
    calls: list[tuple[Any, dict[str, Any]]] = []
    monkeypatch.setattr(push, "push_to_gateway", lambda *a, **k: calls.append((a, k)))
    push_metrics(
        PushConfig(url="http://pg:9091", job="expiry", grouping={"cronjob": "a"}, timeout=timeout)
    )
    ((args, kwargs),) = calls
    assert args == ("http://pg:9091",)
    assert kwargs == {
        "job": "expiry",
        "registry": metrics_registry(),
        "grouping_key": {"cronjob": "a"},
        "timeout": expected,
    }
