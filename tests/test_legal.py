"""Terms of Use and Privacy Policy: the public pages, sign-up acceptance and the generated docs."""

import re

from healthsync import accounts, legal
from tests.test_accounts_pages import _signup, keys_ok  # noqa: F401  (keys_ok is a fixture)
from tests.test_web import login


def test_terms_and_privacy_pages_are_public(web):
    terms = web.get("/terms")
    assert terms.status_code == 200
    for phrase in ("Terms of Use", "HIPAA", "not liable", "at your own risk", "business associate",
                   "My Health My Data Act", "Limitation of liability", "Indemnification", legal.EFFECTIVE_DATE):
        assert phrase in terms.text, phrase
    assert "<li>store or process another person" in terms.text  # the prohibited uses are a list

    privacy = web.get("/privacy")
    assert privacy.status_code == 200
    for phrase in ("Privacy Policy", "HIPAA", "not liable", "120 days", "session cookie", "never sell", "Anthropic"):
        assert phrase in privacy.text, phrase
    assert 'href="https://github.com/mobtownlabs/healthsync"' in privacy.text


def test_footer_links(web):
    login(web)
    page = web.get("/profile").text
    for href in ("/disclaimer", "/terms", "/privacy"):
        assert f'href="{href}"' in page


def test_sign_up_records_terms_version(web, keys_ok):  # noqa: F811
    token = accounts.create_invite(1)
    page = web.get(f"/invite/{token}").text
    assert 'href="/terms"' in page and 'href="/privacy"' in page and "Terms of Use" in page
    _signup(web, token)
    user = accounts.find("pat@example.com")
    assert user.terms_accepted_at is not None and user.terms_version == legal.TERMS_VERSION


def test_docs_match_generator():
    """docs/terms.md and docs/privacy-policy.md are generated. Run `python -m healthsync.legal --write-docs`."""
    from pathlib import Path

    docs = Path(__file__).resolve().parents[1] / "docs"
    for name, text in legal.docs_markdown().items():
        assert (docs / name).read_text(encoding="utf-8") == text, f"{name} is stale, regenerate it"


def test_text_style():
    """Docs and UI text use no double hyphens, and a colon only to introduce a list."""
    for _, paragraphs in legal.TERMS + legal.PRIVACY:
        for para in paragraphs:
            for text in para if isinstance(para, list) else [para]:
                assert "--" not in text
                assert not re.search(r":(?!//)(?!$)", text), text
