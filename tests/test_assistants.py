"""AI assistants that may connect to the MCP server: which return addresses each may use, and their names."""
import pytest

from healthsync import assistants

ACCEPTED = {
    "https://claude.ai/api/mcp/auth_callback": "Claude",
    "https://claude.com/api/mcp/auth_callback": "Claude",
    "https://chatgpt.com/connector_platform_oauth_redirect": "ChatGPT",
    "https://chatgpt.com/connector/oauth/AbC_12-x": "ChatGPT",
    "https://oauth-redirect.googleusercontent.com/r/user_bound_custom-mcp-557a97d817c3bb7ec9d8d287": "Gemini",
    "https://oauth-redirect.googleusercontent.com/a/user_bound_custom-mcp-1-example_com/": "Gemini",
    "https://oauth-redirect-sandbox.googleusercontent.com/r/user_bound_custom-mcp-52daa21ec0e98956d5f21956": "Gemini",
    "https://oauth-redirect-test.googleusercontent.com/a/user_bound_custom-mcp-52daa21ec0e98956d5f21956": "Gemini",
    "https://grok.com/connectors-oauth-exchange-code/": "Grok",
    "https://www.cursor.com/agents/mcp/oauth/callback": "Grok",
    "https://agent.meta.ai/api/hatch/oauth/callback": "Meta Muse",
}


@pytest.mark.parametrize("uri", sorted(ACCEPTED))
def test_known_assistants_are_accepted_and_named(uri):
    assert assistants.redirect_known(uri)
    assert assistants.name_for(uri) == ACCEPTED[uri]


@pytest.mark.parametrize("uri", [
    "https://evil.test/cb",
    "http://chatgpt.com/connector_platform_oauth_redirect",
    "https://chatgpt.com/connector/oauth/",
    "https://chatgpt.com/connector/oauth/abc/def",
    "https://chatgpt.com.evil.test/connector_platform_oauth_redirect",
    # Google's redirect host also serves other projects' links, so only Gemini's own path prefix counts.
    "https://oauth-redirect.googleusercontent.com/r/some-other-project",
    "https://oauth-redirect.googleusercontent.com/r/user_bound_custom-mcp-abc?x=1",
    "https://oauth-redirect.googleusercontent.com/r/user_bound_custom-mcp-abc/more",
    "https://evil.googleusercontent.com/r/user_bound_custom-mcp-abc",
    "https://grok.com/connectors-oauth-exchange-code/extra",
    "https://agent.meta.ai/api/hatch/oauth/callback?next=evil",
    "https://muse.ai/api/hatch/oauth/callback",
])
def test_lookalikes_are_refused(uri):
    assert not assistants.redirect_known(uri)


def test_local_apps_are_named_but_not_listed_here():
    # Claude Code and other apps on the person's computer come in through the localhost entries.
    assert not assistants.redirect_known("http://localhost:3000/callback")
    assert assistants.name_for("http://localhost:3000/callback") == "An app on your computer"
    assert assistants.name_for("https://evil.test/cb") == "An AI assistant"


def test_every_guide_has_steps_and_no_colon_dashes():
    names = [g["name"] for g in assistants.guides()]
    assert names == ["Claude", "ChatGPT", "Gemini", "Grok", "Meta Muse"]
    for g in assistants.guides():
        assert g["steps"] and all(s.strip() for s in g["steps"])
        assert all(" -- " not in s for s in g["steps"])
    claude = assistants.guides()[0]
    assert "Claude Duet" in claude["note"]


def test_connection_names_each_connected_assistant(db):
    import time

    from healthsync import queries, tenancy
    from healthsync.db.models import OAuthClient, OAuthGrant, session_scope

    def client(cid, uri):
        with session_scope() as s:
            s.add(OAuthClient(client_id=cid, info={"client_id": cid, "redirect_uris": [uri]}))

    def grant(h, cid, user=1, expires=time.time() + 999):
        with session_scope() as s:
            s.add(OAuthGrant(token_hash=h * 64, kind="refresh", client_id=cid, data={"user_id": user}, expires_at=expires))

    client("c1", "https://chatgpt.com/connector_platform_oauth_redirect")
    client("c2", "https://claude.ai/api/mcp/auth_callback")
    client("c3", "https://grok.com/connectors-oauth-exchange-code/")
    grant("a", "c1")
    grant("b", "c2")
    grant("c", "c2")
    grant("d", "c3", expires=time.time() - 5)
    grant("e", "c3", user=2)
    grant("f", "healthsync-app")
    with tenancy.unscoped(), session_scope() as s:
        got = queries.claude_connection(s, 1)
    assert got == {"connected": True, "clients": 2, "assistants": ["ChatGPT", "Claude"]}


def test_connections_carry_the_guides(db):
    from healthsync import connections, tenancy
    from healthsync.db.models import session_scope

    with tenancy.as_user(1), session_scope() as s:
        got = connections.overview(s)
    assert [g["name"] for g in got["assistant_guides"]] == ["Claude", "ChatGPT", "Gemini", "Grok", "Meta Muse"]
    assert got["claude"]["assistants"] == []
