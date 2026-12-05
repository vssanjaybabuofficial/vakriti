"""Per-stage latency measurement. Feeds the console badge, eval reports and Cloud Trace."""
from __future__ import annotations

import statistics
import time
from collections import defaultdict, deque
from collections.abc import Iterator
from contextlib import contextmanager

from opentelemetry import trace

tracer = trace.get_tracer("vakriti")


class LatencyRecorder:
    def __init__(self, window: int = 2000) -> None:
        self._samples: dict[str, deque[float]] = defaultdict(lambda: deque(maxlen=window))

    def record(self, stage: str, ms: float) -> None:
        self._samples[stage].append(ms)

    @contextmanager
    def span(self, stage: str, **attrs: object) -> Iterator[None]:
        start = time.perf_counter()
        with tracer.start_as_current_span(stage, attributes={k: str(v) for k, v in attrs.items()}):
            try:
                yield
            finally:
                self.record(stage, (time.perf_counter() - start) * 1000)

    def summary(self) -> dict[str, dict[str, float]]:
        out: dict[str, dict[str, float]] = {}
        for stage, xs in self._samples.items():
            if not xs:
                continue
            ordered = sorted(xs)
            out[stage] = {
                "n": len(ordered),
                "p50": statistics.median(ordered),
                "p95": ordered[min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1))))],
                "max": ordered[-1],
            }
        return out


latency = LatencyRecorder()


def setup_tracing(project: str | None) -> None:
    """Export spans to Cloud Trace when running on GCP; no-op locally."""
    if not project:
        return
    try:
        from opentelemetry.exporter.cloud_trace import CloudTraceSpanExporter
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except ImportError:
        return
    provider = TracerProvider()
    provider.add_span_processor(BatchSpanProcessor(CloudTraceSpanExporter(project_id=project)))
    trace.set_tracer_provider(provider)
