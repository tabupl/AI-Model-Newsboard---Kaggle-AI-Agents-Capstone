"""adk / agents-cli entrypoint: exposes the newsboard concierge as root_agent.

Construction lives in newsboard.serve.concierge — this thin module only
satisfies the conventional app/ layout so `agents-cli run`, `playground`,
and `eval` can drive the same agent the serve app ships.
"""

from newsboard.config import Settings
from newsboard.serve.concierge import build_concierge

root_agent = build_concierge(Settings.from_env())
