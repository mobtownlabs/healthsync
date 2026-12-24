"""AI assistants that can use the healthsync MCP server: who may sign in, what each is called, and how to add it.

Any assistant that supports remote MCP servers with OAuth can connect. Sign-in sends the person back to
the assistant at a return address the assistant registers, and the server accepts only known ones, so a
stranger cannot make a connector link that delivers someone's data to their own site. The addresses
below are the ones each assistant is reported to use. Anything else is refused and logged by host (see
`mcp_server.oauth`), and `MCP_ALLOWED_REDIRECTS` can add an exact address without a code change.

`guides()` is the one copy of the setup steps, shown by the app's setup walkthrough, its Connections
screen and the website's Connections page.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

# Variable parts of a return address: letters, digits, "_" and "-" only, so no path, query or fragment.
_ID = r"[A-Za-z0-9_-]{1,100}"


@dataclass(frozen=True)
class Assistant:
    name: str
    steps: tuple[str, ...]
    exact: tuple[str, ...] = ()
    patterns: tuple[str, ...] = ()
    note: str = ""
    compiled: tuple[re.Pattern, ...] = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        object.__setattr__(self, "compiled", tuple(re.compile(p) for p in self.patterns))

    def accepts(self, uri: str) -> bool:
        return uri in self.exact or any(p.fullmatch(uri) for p in self.compiled)


ASSISTANTS: tuple[Assistant, ...] = (
    Assistant(
        name="Claude",
        exact=("https://claude.ai/api/mcp/auth_callback", "https://claude.com/api/mcp/auth_callback"),
        steps=(
            "In Claude, open Settings, then Connectors.",
            "Choose Add custom connector, name it healthsync and paste the address.",
            "Sign in with your healthsync email and password when asked.",
        ),
        note="Works in Claude on the web, the desktop app and your phone, and in Claude Duet.",
    ),
    Assistant(
        name="ChatGPT",
        exact=("https://chatgpt.com/connector_platform_oauth_redirect",),
        patterns=(rf"https://chatgpt\.com/connector/oauth/{_ID}",),
        steps=(
            "In ChatGPT on the web, open Settings, then Apps and Connectors.",
            "If you see no Create button, turn on Developer mode under Advanced settings.",
            "Choose Create, name it healthsync, paste the address and pick OAuth.",
            "Sign in with your healthsync email and password when asked.",
        ),
        note="Custom connectors need a paid ChatGPT plan.",
    ),
    Assistant(
        name="Gemini",
        # Google's redirect host is shared with other projects, so only Gemini's own prefix is accepted.
        patterns=(rf"https://oauth-redirect(?:-sandbox|-test)?\.googleusercontent\.com/[ra]/user_bound_custom-mcp-{_ID}/?",),
        steps=(
            "On gemini.google.com, open Settings, then Connectors.",
            "Add a custom connector, name it healthsync and paste the address.",
            "Sign in with your healthsync email and password when asked.",
        ),
    ),
    Assistant(
        name="Grok",
        # Grok Bot signs in through Cursor's connector service, so its address is Cursor's.
        exact=("https://grok.com/connectors-oauth-exchange-code/", "https://www.cursor.com/agents/mcp/oauth/callback"),
        steps=(
            "On grok.com, open Connectors, choose New Connector, then Custom.",
            "Name it healthsync, paste the address and save.",
            "Sign in with your healthsync email and password when asked.",
        ),
    ),
    Assistant(
        name="Meta Muse",
        exact=("https://agent.meta.ai/api/hatch/oauth/callback",),
        steps=(
            "In Muse, open Settings, then Connectors, and choose Add custom connector.",
            "Paste the address. If there is no place for it, ask Muse in a chat to add a custom connector "
            "with this address.",
            "Sign in with your healthsync email and password when asked.",
        ),
    ),
)

LOCAL = "An app on your computer"
UNKNOWN = "An AI assistant"


def redirect_known(uri: str) -> bool:
    """Whether a return address belongs to one of the assistants above."""
    return any(a.accepts(uri) for a in ASSISTANTS)


def name_for(uri: str) -> str:
    """What to call the assistant that registered this return address, for pages and the Connected light."""
    for a in ASSISTANTS:
        if a.accepts(uri):
            return a.name
    host = urlsplit(uri).hostname or ""
    return LOCAL if host in ("localhost", "127.0.0.1") else UNKNOWN


def guides() -> list[dict]:
    """How to add healthsync to each assistant, in the order they are shown."""
    return [{"name": a.name, "steps": list(a.steps), "note": a.note} for a in ASSISTANTS]
