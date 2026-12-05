import urllib.parse

from healthsync.collectors import oura


def test_authorize_url_requests_all_current_scopes():
    url, state = oura.authorize_url()
    q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    assert url.startswith("https://cloud.ouraring.com/oauth/authorize?")
    assert set(q["scope"][0].split()) == {
        "email", "personal", "daily", "heartrate", "workout", "tag", "session", "spo2", "heart_health", "stress"
    }
    assert q["state"] == [state]


def test_token_request_sends_user_agent(monkeypatch):
    seen = {}

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"access_token": "a", "refresh_token": "r", "expires_in": 86400}

    def fake_post(url, data=None, headers=None, timeout=None):
        seen["headers"] = headers
        return Resp()

    monkeypatch.setattr(oura.httpx, "post", fake_post)
    oura._token_request({"grant_type": "refresh_token", "refresh_token": "x"})
    assert seen["headers"]["User-Agent"].startswith("healthsync/")
