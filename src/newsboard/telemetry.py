"""Optional Cloud Trace export for ADK spans.

ADK emits OpenTelemetry spans for every invocation (invocation → agent_run →
call_llm / execute_tool) through the *global* tracer — with no provider
configured they are no-ops. When NEWSBOARD_TRACE_TO_CLOUD is truthy, install
a provider that batches spans to Cloud Trace, so deployed runs (the daily
ingestion job, the services) are inspectable in Trace Explorer span-by-span —
the production counterpart of the local `adk web` trace view.

Requires roles/cloudtrace.agent on the runtime service account (ADC locally).
"""

from __future__ import annotations

import os

_INSTALLED = False


def setup_cloud_trace(project: str) -> bool:
    """Install the Cloud Trace exporter once; returns whether tracing is on."""
    global _INSTALLED
    if not os.environ.get("NEWSBOARD_TRACE_TO_CLOUD", "").lower() in ("1", "true", "yes"):
        return False
    if _INSTALLED:
        return True

    from opentelemetry import trace
    from opentelemetry.exporter.cloud_trace import CloudTraceSpanExporter
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider()
    provider.add_span_processor(
        BatchSpanProcessor(CloudTraceSpanExporter(project_id=project))
    )
    trace.set_tracer_provider(provider)
    _INSTALLED = True
    return True
