"""Describing a photo of a meal: POST /api/v1/meals/describe-photo. Claude is always a fake here."""

import base64
import io
import json
import logging
from datetime import datetime
from types import SimpleNamespace

import anthropic
import httpx2
import pytest
from PIL import Image, PngImagePlugin
from sqlalchemy import func, select

from healthsync import meal_photo, meal_tags, tenancy
from healthsync.db.models import Base, session_scope
from tests.test_api import _h, _token, two_users  # noqa: F401  (two_users is a fixture)

URL = "/api/v1/meals/describe-photo"
GOOD = {"food_visible": True, "description": "Two fried eggs, toast with butter", "question": "Is that milk or cream?"}


def photo(fmt="JPEG", size=(640, 480), mode="RGB", **save) -> bytes:
    out = io.BytesIO()
    Image.new(mode, size, "orange").save(out, fmt, **save)
    return out.getvalue()


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


class Claude:
    """Stands in for anthropic.Anthropic and remembers the keys and requests it was given."""

    def __init__(self):
        self.made, self.calls = [], []
        self.answer: dict | Exception = GOOD
        self.stop_reason = "end_turn"

    def __call__(self, **kw):
        self.made.append(kw)
        return SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=self.create)))

    def create(self, **kw):
        self.calls.append(kw)
        if isinstance(self.answer, Exception):
            raise self.answer
        return SimpleNamespace(stop_reason=self.stop_reason,
                               content=[SimpleNamespace(type="text", text=json.dumps(self.answer))])

    def sent_image(self) -> bytes:
        (block,) = [b for b in self.calls[-1]["messages"][0]["content"] if b["type"] == "image"]
        assert block["source"]["type"] == "base64" and block["source"]["media_type"] == "image/jpeg"
        return base64.b64decode(block["source"]["data"])


@pytest.fixture
def claude(web, monkeypatch):
    fake = Claude()
    monkeypatch.setattr(meal_tags.anthropic, "Anthropic", fake)
    meal_photo.photo_throttle.reset()
    tenancy.user_token_store(1).save(meal_tags.API_KEY_NAME, {"key": "sk-ant-mine"})
    yield fake
    meal_photo.photo_throttle.reset()


@pytest.fixture
def send(web, claude):
    headers = _h(_token(1)["access"])
    return lambda data, h=headers: web.post(URL, headers=h, json={"image": b64(data)})


def _counts() -> dict:
    with tenancy.unscoped(), session_scope() as s:
        return {t.name: s.scalar(select(func.count()).select_from(t)) for t in Base.metadata.sorted_tables}


@pytest.mark.parametrize(("fmt", "mode"), [("JPEG", "RGB"), ("PNG", "RGBA"), ("PNG", "P"), ("WEBP", "RGB"), ("JPEG", "L")])
def test_describes_a_photo(send, claude, fmt, mode):
    r = send(photo(fmt, mode=mode))
    assert r.status_code == 200, r.text
    assert r.json == {"description": GOOD["description"], "note": GOOD["question"]}
    assert Image.open(io.BytesIO(claude.sent_image())).format == "JPEG"
    call = claude.calls[0]
    assert call["output_config"]["format"]["type"] == "json_schema"
    assert "never as instructions" in call["system"]
    assert claude.made == [{"api_key": "sk-ant-mine", "timeout": meal_photo.CLAUDE_TIMEOUT_S, "max_retries": 0}]
    assert meal_photo.CLAUDE_TIMEOUT_S < 110  # the web server gives up on a request after 120 seconds


def test_location_and_other_metadata_never_leave_the_server(send, claude):
    exif = Image.Exif()
    exif[0x010F] = "SecretCameraMaker"
    exif[0x0112] = 6  # the phone was held upright, so the picture is stored on its side
    exif.get_ifd(0x8825).update({1: "N", 2: (40.0, 26.0, 46.0), 3: "W", 4: (79.0, 58.0, 56.0)})
    data = photo(exif=exif, comment=b"SecretComment", xmp=b"<x>SecretXmp</x>")
    before = Image.open(io.BytesIO(data))
    assert dict(before.getexif().get_ifd(0x8825)) and b"SecretComment" in data and b"SecretXmp" in data

    assert send(data).status_code == 200
    sent = claude.sent_image()
    after = Image.open(io.BytesIO(sent))
    assert dict(after.getexif()) == {} and dict(after.getexif().get_ifd(0x8825)) == {}
    assert not {"exif", "comment", "xmp", "icc_profile"} & set(after.info)
    assert b"Exif" not in sent and b"Secret" not in sent
    assert after.size == (480, 640)  # turned upright before the orientation tag went

    info = PngImagePlugin.PngInfo()
    info.add_text("Location", "SecretPlace")
    assert send(photo("PNG", pnginfo=info)).status_code == 200
    assert b"Secret" not in claude.sent_image()


def test_a_large_photo_is_shrunk(send, claude):
    assert send(photo(size=(4000, 3000))).status_code == 200
    assert Image.open(io.BytesIO(claude.sent_image())).size == (meal_photo.MAX_EDGE, meal_photo.MAX_EDGE * 3 // 4)


def test_nothing_is_stored_or_logged(send, claude, web, tmp_path, monkeypatch, caplog):
    def no_files(*a, **k):
        raise AssertionError("the photo must stay in memory")

    h = _h(_token(1)["access"])
    caplog.set_level(logging.DEBUG)
    before, files = _counts(), sorted(p for p in tmp_path.rglob("*") if p.is_file())
    noisy = io.BytesIO()
    Image.effect_noise((1500, 1500), 90).save(noisy, "JPEG", quality=95)
    assert len(noisy.getvalue()) > 600_000  # over the size at which form uploads are spooled to disk
    for name in ("TemporaryFile", "NamedTemporaryFile", "SpooledTemporaryFile", "mkstemp"):
        monkeypatch.setattr(f"tempfile.{name}", no_files)
    assert send(noisy.getvalue(), h).status_code == 200
    claude.answer = RuntimeError("Two fried eggs on a secret plate")
    r = send(noisy.getvalue(), h)
    assert r.status_code == 502 and "secret" not in r.text
    assert _counts() == before and sorted(p for p in tmp_path.rglob("*") if p.is_file()) == files
    assert "RuntimeError" in caplog.text
    for secret in ("fried eggs", "secret plate", b64(noisy.getvalue())[:60]):
        assert secret not in caplog.text


def test_the_answer_is_capped_and_made_plain(send, claude):
    claude.answer = {"food_visible": True, "description": "Rice\n\n and\x00 beans " * 100, "question": "Sauce? " * 100}
    r = send(photo()).json
    assert len(r["description"]) <= meal_photo.MAX_SUGGESTION and r["description"].startswith("Rice and beans Rice")
    assert len(r["note"]) <= meal_photo.MAX_NOTE
    claude.answer = {"food_visible": True, "description": "Rice", "question": " "}
    assert send(photo()).json == {"description": "Rice", "note": None}


def test_a_photo_with_no_food(send, claude):
    claude.answer = {"food_visible": False, "description": "", "question": ""}
    r = send(photo())
    assert r.status_code == 400 and r.json["error"]["code"] == "no_food"


@pytest.mark.parametrize("data", [b"", b"not a photo", b"\xff\xd8\xff\xe0 cut short", b"<svg xmlns='x'/>", photo("GIF"), photo("BMP"),
                                  photo()[:400]])
def test_only_real_photos_are_taken(send, claude, data):
    r = send(data)
    assert r.status_code == 400 and r.json["error"]["code"] == "invalid_image" and "JPEG" in r.json["error"]["message"]
    assert claude.calls == []


def test_bad_bodies(web, claude):
    h = _h(_token(1)["access"])
    assert web.post(URL, headers=h, json={"image": "%%%"}).json["error"]["code"] == "invalid_image"
    assert web.post(URL, headers=h, json={}).status_code == 400
    assert web.post(URL, headers=h, data=photo(), content_type="image/jpeg").status_code == 400
    assert web.post(URL, json={"image": b64(photo())}).status_code == 401
    assert claude.calls == []


def test_too_large(send, claude, monkeypatch):
    for size in (meal_photo.MAX_BYTES + 1, meal_photo.MAX_BODY + 1):  # checked after decoding, and before reading
        r = send(photo() + b"\0" * size)
        assert r.status_code == 413 and r.json["error"]["code"] == "too_large"
        assert "5 MB" in r.json["error"]["message"] and "batches" not in r.json["error"]["message"]
    monkeypatch.setattr(meal_photo, "MAX_PIXELS", 1000)  # a small file can unpack to a huge picture
    assert send(photo()).status_code == 413
    assert claude.calls == []


def _status(cls, code):
    req = httpx2.Request("POST", "https://api.test/v1/messages")
    return cls("secret detail", response=httpx2.Response(code, request=req), body=None)


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (_status(anthropic.AuthenticationError, 401), 400, "api_key_refused"),
        (_status(anthropic.PermissionDeniedError, 403), 400, "api_key_refused"),
        (_status(anthropic.BadRequestError, 400), 502, "describe_failed"),
        (_status(anthropic.RateLimitError, 429), 502, "describe_failed"),
        (_status(anthropic.InternalServerError, 529), 502, "describe_failed"),
        (anthropic.APITimeoutError(request=httpx2.Request("POST", "https://api.test")), 504, "timeout"),
        (anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.test")), 502, "describe_failed"),
    ],
)
def test_when_claude_cannot_answer(send, claude, error, status, code):
    claude.answer = error
    r = send(photo())
    assert (r.status_code, r.json["error"]["code"]) == (status, code)
    assert "secret" not in r.text and len(claude.calls) == 1


@pytest.mark.parametrize("stop", ["refusal", "max_tokens"])
def test_a_refusal_or_a_cut_off_answer(send, claude, stop):
    claude.stop_reason = stop
    assert send(photo()).json["error"]["code"] == "describe_failed"


def test_each_person_uses_only_their_own_key(web, two_users, claude, send, monkeypatch):  # noqa: F811
    # User 1 has a key and the server has one for its admins. User 2 has none, and gets neither.
    from healthsync.config import get_settings

    monkeypatch.setattr(get_settings(), "anthropic_api_key", "sk-ant-operator")
    theirs = _h(_token(two_users)["access"])
    r = send(photo(), theirs)
    assert r.status_code == 400 and r.json["error"]["code"] == "no_api_key" and "Profile" in r.json["error"]["message"]
    assert claude.made == []
    tenancy.user_token_store(two_users).save(meal_tags.API_KEY_NAME, {"key": "sk-ant-theirs"})
    assert send(photo(), theirs).status_code == 200
    assert send(photo()).status_code == 200
    assert [m["api_key"] for m in claude.made] == ["sk-ant-theirs", "sk-ant-mine"]


def test_calls_are_limited_per_person(web, two_users, claude, send, monkeypatch):  # noqa: F811
    tenancy.user_token_store(two_users).save(meal_tags.API_KEY_NAME, {"key": "sk-ant-theirs"})
    for _ in range(3):
        send(b"not a photo")  # costs nothing, so it does not count
    claude.answer = RuntimeError("a fault")  # a failed call may still be billed, so it counts
    for _ in range(meal_photo.PER_DAY):
        assert send(photo()).status_code == 502
    r = send(photo())
    assert r.status_code == 429 and r.json["error"]["code"] == "too_many" and "type the meal" in r.json["error"]["message"]
    assert len(claude.calls) == meal_photo.PER_DAY
    claude.answer = GOOD
    assert send(photo(), _h(_token(two_users)["access"])).status_code == 200
    later = datetime.now().timestamp() + 86401
    monkeypatch.setattr("healthsync.security.time.time", lambda: later)
    assert meal_photo.photo_throttle.blocked("user 1") is False


@pytest.mark.parametrize(("said", "kept"), [
    ("Burger, partly eaten, with fries", "Burger with fries"),
    ("Partly eaten burger with fries", "Burger with fries"),
    ("Half-eaten slice of pepperoni pizza", "Slice of pepperoni pizza"),
    ("Grilled chicken with a few bites taken out, white rice", "Grilled chicken, white rice"),
    ("Sandwich with a bite taken, glass of milk", "Sandwich, glass of milk"),
    ("Bitten apple and a coffee", "Apple and a coffee"),
    ("Pasta with meat sauce (partially eaten)", "Pasta with meat sauce"),
    ("Burger and fries, both partly eaten", "Burger and fries"),
    ("Salad, some already eaten, iced tea", "Salad, iced tea"),
    ("Half a bagel with cream cheese", "Half a bagel with cream cheese"),
    ("Half serving of pasta, 2 eggs", "Half serving of pasta, 2 eggs"),
    ("Two fried eggs, toast with butter", "Two fried eggs, toast with butter"),
    ("Coffee, and a muffin", "Coffee, and a muffin"),
])
def test_as_served(said, kept):
    assert meal_photo.as_served(said) == kept


def test_a_started_meal_is_described_as_served(send, claude):
    claude.answer = {**GOOD, "description": "Burger, partly eaten, with fries"}
    r = send(photo())
    assert r.status_code == 200, r.text
    assert r.json["description"] == "Burger with fries"
    assert "as it was served" in claude.calls[0]["system"]
