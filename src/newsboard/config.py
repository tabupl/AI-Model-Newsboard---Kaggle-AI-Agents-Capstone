"""Runtime configuration.

Mode semantics (architecture.md §8 — the dual-mode security design):
- demo:     public judge service. Read-only MCP tools, seeded "demo" database.
- personal: IAM-authed service and local dev. Full toolset, live database.
- pipeline: ingestion job. Write tools enabled, live database.

The mode is an environment contract (NEWSBOARD_MODE) so one container image
serves all three roles.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from enum import StrEnum

from dotenv import load_dotenv


class Mode(StrEnum):
    DEMO = "demo"
    PERSONAL = "personal"
    PIPELINE = "pipeline"


DEFAULT_PROJECT = "alien-root-499614-p1"

# The demo service reads an isolated seeded snapshot: judges never see (or
# touch) live personal data, and the demo service account only has viewer
# rights on this database (IAM is the real enforcement layer).
DATABASE_FOR_MODE = {
    Mode.DEMO: "demo",
    Mode.PERSONAL: "(default)",
    Mode.PIPELINE: "(default)",
}


@dataclass(frozen=True)
class Settings:
    mode: Mode
    project: str
    database: str

    @classmethod
    def from_env(cls) -> Settings:
        load_dotenv()
        mode = Mode(os.environ.get("NEWSBOARD_MODE", "personal"))
        return cls(
            mode=mode,
            project=os.environ.get("GOOGLE_CLOUD_PROJECT", DEFAULT_PROJECT),
            database=os.environ.get("NEWSBOARD_DB", DATABASE_FOR_MODE[mode]),
        )
