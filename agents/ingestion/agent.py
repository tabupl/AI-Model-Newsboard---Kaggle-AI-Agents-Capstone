"""adk-web adapter: the daily ingestion pipeline as a discoverable root_agent.

The pipeline's instruction templates ({run_date}, {since_days}, ...) expect
state the CLI normally seeds — here a leading PyStep injects it, so you can
trigger a full run from the dev UI by sending any message and then watch the
gather/resolve/curate/pulse/digest nodes in the Trace and Graph views.

⚠ This performs a REAL ingestion against the live database and spends real
model tokens (same magnitude as one scheduled daily run).
"""

from datetime import datetime, timezone

from google.adk.agents import SequentialAgent

from newsboard.config import Settings
from newsboard.pipeline.agents import PyStep, build_pipeline
from newsboard.pipeline.cli import _initial_state
from newsboard.store import Store

_settings = Settings.from_env()


def _bootstrap(_state: dict) -> dict:
    run_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return _initial_state(run_date, since_days=2)


root_agent = SequentialAgent(
    name="ingestion_dev",
    sub_agents=[
        PyStep(name="bootstrap", step_fn=_bootstrap),
        build_pipeline(_settings, Store(_settings)),
    ],
)
