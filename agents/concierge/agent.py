"""adk-web adapter: the newsboard concierge as a discoverable root_agent."""

from newsboard.config import Settings
from newsboard.serve.concierge import build_concierge

root_agent = build_concierge(Settings.from_env())
