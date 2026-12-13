"""``start_span`` / ``SpanRef`` / ``set_span_attribute`` against gincommon v2.9.0 / v2.10.0
(``StartSpan``, ``SpanRefFromContext``, ``SetSpanAttribute``)."""

from __future__ import annotations

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from fastapicommon.telemetry import (
    SpanKind,
    SpanRef,
    TracingConfig,
    init_tracing,
    set_span_attribute,
    shutdown_tracing,
    span_ref_from_context,
    start_span,
)

SECRET = "s3cret-token-do-not-leak"


def _install() -> InMemorySpanExporter:
    exporter = InMemorySpanExporter()
    init_tracing(TracingConfig(service_name="svc", endpoint="", sample_ratio=1.0), exporter)
    return exporter


def test_span_ref_is_none_without_a_valid_span() -> None:
    assert span_ref_from_context() is None


def test_start_span_kind_links_attributes_and_ref() -> None:
    exporter = _install()
    with start_span("producer", kind=SpanKind.PRODUCER) as producer:
        ref = span_ref_from_context()
        assert ref is not None
        assert len(ref.trace_id) == 32 and len(ref.span_id) == 16
        assert ref.span_id == f"{producer.get_span_context().span_id:016x}"
    with start_span(
        "consumer",
        scope="orders",
        kind=SpanKind.CONSUMER,
        links=[
            ref,
            SpanRef("z" * 32, "z" * 16),
            SpanRef("short", "short"),
            SpanRef("0" * 32, "0" * 16),
        ],
        attributes={"messaging.destination.name": "queue-a"},
    ):
        pass
    shutdown_tracing()
    producer_span, consumer = exporter.get_finished_spans()
    assert producer_span.kind is SpanKind.PRODUCER
    assert consumer.kind is SpanKind.CONSUMER
    assert consumer.instrumentation_scope is not None
    assert consumer.instrumentation_scope.name == "orders"
    assert consumer.attributes == {"messaging.destination.name": "queue-a"}
    assert len(consumer.links) == 1  # the invalid refs are ignored
    assert f"{consumer.links[0].context.span_id:016x}" == ref.span_id


def test_start_span_defaults_scope_and_kind() -> None:
    exporter = _install()
    with start_span("op"):
        pass
    shutdown_tracing()
    (span,) = exporter.get_finished_spans()
    assert span.kind is SpanKind.INTERNAL
    assert span.instrumentation_scope is not None
    assert span.instrumentation_scope.name == "platform-fastapicommon"


def test_start_span_records_the_error_type_never_the_message() -> None:
    """Regression: gincommon's end(err) exports err.Error(); here only the type may leave."""
    exporter = _install()
    with pytest.raises(ValueError), start_span("op"):
        raise ValueError(SECRET)
    shutdown_tracing()
    (span,) = exporter.get_finished_spans()
    assert span.status.status_code.name == "ERROR"
    assert SECRET not in repr(span.status) + repr(span.events) + repr(span.attributes)
    assert [e.attributes["exception.type"] for e in span.events if e.attributes] == ["ValueError"]


def test_set_span_attribute_inside_and_without_a_span() -> None:
    exporter = _install()
    set_span_attribute("outcome", "ignored")  # no recording span: no-op
    with start_span("op") as span:
        set_span_attribute("outcome", "ok")
    set_span_attribute("late", "x", None)  # after the span ended: no-op
    shutdown_tracing()
    (finished,) = exporter.get_finished_spans()
    assert finished.attributes == {"outcome": "ok"}
    assert span.is_recording() is False


def test_cancellation_is_not_a_span_error() -> None:
    """Regression: BaseException handling marked a cancelled operation as a failed span."""
    import asyncio

    exporter = _install()
    with pytest.raises(asyncio.CancelledError), start_span("op"):
        raise asyncio.CancelledError
    shutdown_tracing()
    (span,) = exporter.get_finished_spans()
    assert span.status.status_code.name == "UNSET"
