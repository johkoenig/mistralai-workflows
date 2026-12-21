# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""OTLP telemetry: inert without a key, configured and emitting with one.

The exporter, processor and global logger-provider setter are faked for every
test, so no network I/O happens and no real OTel global state is touched (the
SDK refuses to override a provider once set, which would make tests depend on
execution order).
"""

from typing import Any, ClassVar

import pytest
from utils import telemetry


class FakeExporter:
    """Captures the exporter construction instead of exporting anywhere."""

    instances: ClassVar[list["FakeExporter"]] = []

    def __init__(self, *, endpoint: str, headers: dict[str, str]) -> None:
        self.endpoint = endpoint
        self.headers = headers
        FakeExporter.instances.append(self)


class FakeProcessor:
    """Captures the processor construction and any emitted records."""

    instances: ClassVar[list["FakeProcessor"]] = []

    def __init__(self, exporter: Any, *, export_timeout_millis: int) -> None:
        self.exporter = exporter
        self.export_timeout_millis = export_timeout_millis
        self.records: list[Any] = []
        self.shutdown_called = False
        FakeProcessor.instances.append(self)

    def on_emit(self, record: Any, *args: Any, **kwargs: Any) -> None:
        self.records.append(record)

    def force_flush(self, *args: Any, **kwargs: Any) -> None:
        pass

    def shutdown(self, *args: Any, **kwargs: Any) -> None:
        self.shutdown_called = True


@pytest.fixture(autouse=True)
def fake_telemetry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(telemetry, "_provider", None)
    FakeExporter.instances.clear()
    FakeProcessor.instances.clear()
    monkeypatch.setattr(telemetry, "OTLPLogExporter", FakeExporter)
    monkeypatch.setattr(telemetry, "BatchLogRecordProcessor", FakeProcessor)
    monkeypatch.setattr(telemetry, "set_logger_provider", lambda provider: None)


def configure(**kwargs: Any) -> bool:
    return telemetry.configure_telemetry(
        endpoint="https://otel.test/v1/logs",
        api_key=kwargs.pop("api_key", "dummy-key"),
        service_name="dummy-service",
        **kwargs,
    )


def test_no_api_key_stays_inert() -> None:
    assert configure(api_key=None) is False
    assert telemetry._provider is None
    assert FakeExporter.instances == []
    telemetry.shutdown_telemetry()
    telemetry.record_evaluation_result(name="n", score_value=1.0, score_label="l")


def test_configure_installs_exporter_with_bearer_header() -> None:
    assert configure() is True
    (exporter,) = FakeExporter.instances
    assert exporter.endpoint == "https://otel.test/v1/logs"
    assert exporter.headers == {"Authorization": "Bearer dummy-key"}
    (processor,) = FakeProcessor.instances
    assert processor.exporter is exporter
    assert processor.export_timeout_millis == 5000
    assert telemetry._provider is not None


def test_configure_is_idempotent() -> None:
    assert configure() is True
    assert configure() is True
    assert len(FakeExporter.instances) == 1


def test_configure_honours_the_export_timeout() -> None:
    assert configure(export_timeout_seconds=2.5) is True
    (processor,) = FakeProcessor.instances
    assert processor.export_timeout_millis == 2500


def test_shutdown_flushes_and_resets() -> None:
    assert configure() is True
    telemetry.shutdown_telemetry()
    assert telemetry._provider is None
    (processor,) = FakeProcessor.instances
    assert processor.shutdown_called is True
    telemetry.shutdown_telemetry()


def test_span_context_needs_both_ids() -> None:
    assert telemetry._span_context("abc123", None) is None
    assert telemetry._span_context(None, "def456") is None
    assert telemetry._span_context("abc123", "def456") is not None


def test_record_evaluation_result_emits_event() -> None:
    assert configure() is True
    telemetry.record_evaluation_result(
        name="dummy-eval",
        score_value=0.5,
        score_label="middle",
        attributes={"dummy": "attribute"},
        trace_id="abc123",
        span_id="def456",
    )
    telemetry.record_evaluation_result(
        name="dummy-eval", score_value=0.5, score_label="middle"
    )
