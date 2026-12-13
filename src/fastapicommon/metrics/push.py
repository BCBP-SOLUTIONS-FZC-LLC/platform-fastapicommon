"""Push the process's metrics to a Prometheus Pushgateway (platform-gincommon ``PushMetrics``),
for short-lived jobs (CronJobs) Prometheus cannot scrape."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from prometheus_client import push_to_gateway

from fastapicommon.metrics.platform import metrics_registry

DEFAULT_PUSH_TIMEOUT = 10.0


@dataclass(frozen=True)
class PushConfig:
    """Pushgateway target for :func:`push_metrics`.

    ``url`` is the Pushgateway (for example ``PROMETHEUS_PUSHGATEWAY_URL``); empty makes the
    push a no-op. ``job`` is the Pushgateway job name, required when ``url`` is set.
    ``grouping`` holds extra grouping labels (``{"cronjob": "addon-expiry"}``). ``timeout`` is
    in seconds; zero or negative means :data:`DEFAULT_PUSH_TIMEOUT`.
    """

    url: str = ""
    job: str = ""
    grouping: Mapping[str, str] = field(default_factory=dict)
    timeout: float = 0.0


def push_metrics(config: PushConfig) -> None:
    """Push :func:`metrics_registry`'s metrics to the Pushgateway once, at the end of a run.

    A push **replaces** the whole group (HTTP PUT): every metric previously pushed under the same
    job and grouping labels and not pushed now is deleted. A job that fails before it has set
    its gauges would push them at zero and clear firing alerts, so skip the push for a run whose
    results are not trustworthy. Raises ``ValueError`` for a missing ``job``; a failed push
    raises what ``prometheus_client`` raises (``OSError`` / ``HTTPError``).
    """
    if not config.url:
        return
    if not config.job:
        raise ValueError("fastapicommon: PushConfig.job is required")
    push_to_gateway(
        config.url,
        job=config.job,
        registry=metrics_registry(),
        grouping_key=dict(config.grouping),
        timeout=config.timeout if config.timeout > 0 else DEFAULT_PUSH_TIMEOUT,
    )
