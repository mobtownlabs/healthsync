"""The JSON API, version 1, for the healthsync app (iOS, Android and web) at /api/v1.

Every endpoint except a few public ones (invites, password reset, legal text, the OpenAPI
document) needs `Authorization: Bearer <access token>` from the OAuth server, issued to the
built-in client `healthsync-app` for the resource `{PUBLIC_URL}/api/v1`. Claude's MCP tokens
are refused here, and these tokens are refused on /mcp (see mcp_server/oauth.py). The request
runs as the token's user, so every query sees only that user's data (healthsync.tenancy).
Cookies are never read, so there is no CSRF to guard against.

Endpoints are declared with `@endpoint`, which also records them for the OpenAPI 3.1 document
at /api/v1/openapi.json (committed as apps/api/openapi.json; `healthsync openapi` rewrites it).
Request bodies and query strings are pydantic models. Responses are the plain dicts and lists
from queries.py, accounts.py, charts.py and connections.py, the same ones the web pages and the
MCP tools use. Response models only describe them (those for health data are in api_models.py), and
nothing is converted on the way out. Errors are always {"error": {"code": ..., "message": ...}}.
"""

from __future__ import annotations

import re
import tempfile
import types
import typing
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Callable, Literal
from zoneinfo import ZoneInfo, available_timezones

from flask import Blueprint, Response, after_this_request, current_app, jsonify, request, send_file, url_for
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, TypeAdapter, ValidationError
from werkzeug.exceptions import RequestEntityTooLarge

from healthsync import (
    accounts,
    charts,
    connections,
    ingest,
    legal,
    meal_estimate,
    meal_photo,
    meal_tags,
    meal_text,
    queries,
    recent,
    saved_meals,
    schedules,
    setup,
    tenancy,
    timefmt,
    uploads,
)
from healthsync import meals as meal_log
from healthsync.db.models import session_scope
from healthsync.labs import MAX_ROWS as MAX_LAB_ROWS
from healthsync.labs import LabRow
from healthsync.vitals import MAX_READINGS as MAX_BP_READINGS
from healthsync.vitals import BPReading
from healthsync.web.api_models import (
    ActivityDay,
    BloodPressureReading,
    BodyAndFitness,
    DailySummary,
    Dose,
    GlucoseHour,
    GlucosePeriod,
    GlucoseStats,
    MealDay,
    MealFood,
    MealResponse,
    MealTrends,
    NoGlucose,
    Readout,
    RecentView,
    SleepNight,
    Timeline,
    Workout,
)

bp = Blueprint("api", __name__, url_prefix="/api/v1")
PREFIX = "/api/v1"


# ---------------------------------------------------------------- errors


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def error_response(status: int, code: str, message: str, headers: dict | None = None):
    resp = jsonify({"error": {"code": code, "message": message}})
    resp.status_code = status
    for k, v in (headers or {}).items():
        resp.headers[k] = v
    return resp


def too_large():
    return error_response(413, "too_large", f"File is larger than the {uploads.MAX_UPLOAD_MB} MB limit. Nothing was imported.")


def _unauthorized(message: str = "Sign in again.") -> ApiError:
    return ApiError(401, "unauthorized", message)


def _validation_message(exc: ValidationError) -> str:
    parts = []
    for e in exc.errors()[:5]:
        where = ".".join(str(x) for x in e.get("loc", ()) if x != "__root__")
        parts.append(f"{where}: {e.get('msg', 'invalid')}" if where else e.get("msg", "invalid"))
    return "; ".join(parts) or "The request is not valid."


# ---------------------------------------------------------------- JSON


def jsonable(value: Any) -> Any:
    """Dates and datetimes as ISO text, tuples as lists, all the way down."""
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [jsonable(v) for v in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, BaseModel):
        return jsonable(value.model_dump())
    return value


# ---------------------------------------------------------------- auth


def _bearer_user() -> tuple[int, str | None]:
    """The user id and session of a valid app access token, or ApiError 401. Fail closed: the
    token must exist, be unexpired, belong to the app client, be for this API and name a user."""
    from healthsync.mcp_server import oauth

    header = request.headers.get("Authorization", "")
    if not header.lower().startswith("bearer ") or not header[7:].strip():
        raise _unauthorized("Sign in first. Send the access token as Authorization: Bearer <token>.")
    raw = header[7:].strip()
    tok = oauth.access_token_info(raw)
    if tok is None:
        raise _unauthorized("This access token is not valid or has expired. Refresh it or sign in again.")
    if tok.client_id != oauth.APP_CLIENT_ID or not oauth.same_resource(tok.resource, oauth.api_resource()):
        raise _unauthorized("This token was not issued for the healthsync API.")
    if oauth.SCOPE not in (tok.scopes or []) or not (tok.subject and str(tok.subject).isdigit()):
        raise _unauthorized("This token was not issued for the healthsync API.")
    uid = int(tok.subject)
    user = accounts.get(uid)
    if user is None or user.dormant:
        raise _unauthorized("This account no longer exists or is not active.")
    return uid, oauth.session_of(raw)


# ---------------------------------------------------------------- the endpoint registry


@dataclass
class Route:
    method: str
    path: str
    name: str
    summary: str
    tag: str
    auth: str
    query: type[BaseModel] | None
    body: type[BaseModel] | None
    response: Any
    status: int
    multipart: dict | None
    produces: str | None
    description: str = ""
    errors: list[int] = field(default_factory=list)
    max_body: int | None = None


ROUTES: list[Route] = []


def endpoint(method: str, path: str, *, summary: str, tag: str, auth: Literal["user", "admin", "none"] = "user",
             query: type[BaseModel] | None = None, body: type[BaseModel] | None = None, response: Any = None,
             status: int = 200, multipart: dict | None = None, produces: str | None = None, errors: list[int] | None = None,
             max_body: int | None = None, too_large: str | None = None):
    """Declare an API endpoint. The view gets path parameters, plus `q` (the parsed query model)
    and `body` (the parsed JSON body model) when declared, and `uid` and `session` for signed-in
    endpoints. It returns plain data (sent as JSON) or a Flask Response. With max_body, a larger
    request body is refused with 413 before it is read, with the message too_large if given."""

    def deco(fn: Callable) -> Callable:
        flask_path = re.sub(r"\{(\w+)\}", r"<\1>", path)

        def view(**kwargs):
            try:
                if auth != "none":
                    uid, sess = _bearer_user()
                    if auth == "admin" and not accounts.get(uid).is_admin:
                        raise ApiError(403, "forbidden", "Only an admin can do this.")
                    with tenancy.as_user(uid):
                        result = _call(fn, kwargs, uid, sess)
                else:
                    result = _call(fn, kwargs, None, None)
            except ApiError as exc:
                headers = {"WWW-Authenticate": 'Bearer error="invalid_token"'} if exc.status == 401 else None
                return error_response(exc.status, exc.code, exc.message, headers)
            if isinstance(result, Response):
                return result
            data = jsonable(result)
            if current_app.testing and response is not None:
                TypeAdapter(response).validate_python(data)  # the OpenAPI document must match what is sent
            resp = jsonify(data)
            resp.status_code = status
            return resp

        def _call(fn, kwargs, uid, sess):
            args = dict(kwargs)
            try:
                if query is not None:
                    args["q"] = query.model_validate({k: v for k, v in request.args.items() if v != ""})
                if body is not None:
                    if max_body is not None:
                        if (request.content_length or 0) > max_body:
                            raise RequestEntityTooLarge()
                        request.max_content_length = max_body  # also bounds a body sent without a length
                    payload = request.get_json(silent=True)
                    if not isinstance(payload, dict):
                        raise ApiError(400, "invalid_request", "Send a JSON object body with Content-Type: application/json.")
                    args["body"] = body.model_validate(payload)
                if auth != "none":
                    args["uid"], args["session"] = uid, sess
                return fn(**args)
            except ValidationError as exc:
                raise ApiError(400, "invalid_request", _validation_message(exc)) from None
            except accounts.PermissionDenied as exc:
                raise ApiError(403, "forbidden", str(exc)) from None
            except accounts.AccountError as exc:
                raise ApiError(400, "invalid", str(exc)) from None
            except RequestEntityTooLarge:
                if max_body is not None:
                    raise ApiError(413, "too_large", too_large or f"The request is larger than {max_body // (1024 * 1024)} MB. "
                                                                  "Send it in smaller batches.") from None
                raise ApiError(413, "too_large", uploads.record_too_large(request.content_length) if uid else
                               f"File is larger than the {uploads.MAX_UPLOAD_MB} MB limit.") from None

        view.__name__ = fn.__name__
        bp.add_url_rule(flask_path, endpoint=fn.__name__, view_func=view, methods=[method])
        ROUTES.append(Route(method, path, fn.__name__, summary, tag, auth, query, body, response, status, multipart, produces,
                            description=(fn.__doc__ or "").strip(), errors=errors or [], max_body=max_body))
        return fn

    return deco


# ---------------------------------------------------------------- request and response models


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Message(BaseModel):
    message: str


class ErrorDetail(BaseModel):
    code: str = Field(description="Stable, machine-readable, e.g. unauthorized, invalid_request, not_found")
    message: str = Field(description="A sentence to show the user")


class ErrorBody(BaseModel):
    error: ErrorDetail


class Range(Strict):
    start: date | None = Field(None, description="First day, YYYY-MM-DD, in the user's time zone")
    end: date | None = Field(None, description="Last day, YYYY-MM-DD. Default today")


def _span(q: Range, days: int) -> tuple[date, date]:
    end = q.end or date.today()
    start = q.start or end - timedelta(days=days - 1)
    if start > end:
        raise ApiError(400, "invalid_request", "start is after end.")
    return start, end


class Me(BaseModel):
    id: int
    email: str
    name: str
    role: Literal["owner", "admin", "member"]
    is_admin: bool = Field(description="Owners and admins, who can use the admin endpoints")
    sex: str = Field(description="female, male, or empty when not set")
    birth_date: str = Field(description="YYYY-MM-DD, or empty")
    height_cm: float = Field(description="0 when not set")
    timezone: str
    medications: str = Field(description="Comma-separated, as typed")
    drug_aliases: str = Field(description="alias=standard name pairs, comma-separated")
    medication_list: list[str]
    age: int | None
    has_api_key: bool = Field(description="Always true. Kept for app builds older than 0.9, which showed a key form when false")
    terms_version: str | None
    setup_done: bool = Field(description="Whether the first sign-in walkthrough was finished or skipped")


def _me(uid: int) -> dict:
    user = accounts.get(uid)
    prof = tenancy.profile_of(user)
    return {"id": user.id, "email": user.email, "name": user.name or "", "role": user.role, "is_admin": bool(user.is_admin),
            "sex": user.sex or "", "birth_date": user.birth_date or "", "height_cm": user.height_cm or 0.0,
            "timezone": user.timezone or "UTC", "medications": user.medications or "", "drug_aliases": user.drug_aliases or "",
            "medication_list": prof.medication_list, "age": prof.age, "has_api_key": True,
            "terms_version": user.terms_version, "setup_done": user.setup_done_at is not None}


class SetupItem(BaseModel):
    key: Literal["profile", "source", "phone", "claude"]
    title: str
    done: bool
    link: str = Field(description="Where in the walkthrough this step is, e.g. setup/profile")


class SetupStatus(BaseModel):
    done: bool = Field(description="The walkthrough was finished or skipped")
    card_hidden: bool = Field(description="The Home checklist card was dismissed")
    items: list[SetupItem] = Field(description="The four steps in order, each done from what is already stored")


class SetupUpdate(Strict):
    done: bool | None = Field(None, description="true records the walkthrough as finished or skipped. It cannot be undone")
    card_hidden: bool | None = Field(None, description="true hides the Home checklist card. It cannot be undone")


class ProfilePatch(Strict):
    name: str | None = None
    sex: Literal["", "female", "male"] | None = None
    birth_date: str | None = Field(None, description="YYYY-MM-DD, or empty to clear")
    height_cm: float | None = Field(None, description="90 to 250, or 0 to clear")
    timezone: str | None = Field(None, description="An IANA time zone, e.g. America/New_York")
    medications: str | None = Field(None, description="Comma-separated")
    drug_aliases: str | None = Field(None, description="alias=standard name pairs, comma-separated")


class TimeZones(BaseModel):
    common: list[str]
    all: list[str]


class PasswordChange(Strict):
    current_password: str
    new_password: str = Field(description=f"At least {accounts.MIN_PASSWORD} characters")
    new_password_again: str


class ApiKeyIn(Strict):
    api_key: str = Field(description="Ignored")


class DeleteAccount(Strict):
    email: str = Field(description="The account's own email, typed to confirm")
    password: str


class AuthConfig(BaseModel):
    client_id: str
    authorization_endpoint: str
    token_endpoint: str
    revocation_endpoint: str
    scope: str
    resource: str
    code_challenge_method: str
    redirect_uris: list[str] = Field(description="Allowed redirect URIs. Entries ending :// allow any URI with that scheme; "
                                                 "http://localhost and http://127.0.0.1 allow any port")


class InviteInfo(BaseModel):
    email: str
    email_locked: bool
    inviter: str
    min_password: int
    disclaimer_short: str
    accept_label: str


class SignUp(Strict):
    email: str = Field("", description="Ignored when the invite is for one address")
    name: str = ""
    password: str
    password_again: str
    api_key: str = Field("", description="Ignored. No key is needed any more")
    accept_terms: bool = Field(description="Accepts the Terms of Use, Privacy Policy and disclaimer")


class SignedUp(BaseModel):
    id: int
    email: str
    message: str


class EmailIn(Strict):
    email: str


class ResetInfo(BaseModel):
    email: str


class NewPassword(Strict):
    password: str
    password_again: str


class LegalSection(BaseModel):
    heading: str
    paragraphs: list[str | list[str]] = Field(description="A paragraph, or a list of bullet items")


class LegalText(BaseModel):
    disclaimer_short: str
    disclaimer: list[str]
    terms: list[LegalSection]
    privacy: list[LegalSection]
    accept_label: str
    effective_date: str
    version: str
    copyright: str


class Light(BaseModel):
    level: Literal["ok", "stale", "error", "off"]
    label: str


class SyncSource(BaseModel):
    source: str
    label: str
    brings: str
    last_success: str | None
    last_error: str | None
    fix: str
    data_through: str | None
    health: Light | None = None


class UploadRecord(BaseModel):
    uploaded_at: str | None
    kind: str
    filename: str
    size_bytes: int | None
    status: Literal["ok", "failed"]
    summary: str
    error: str


DoseState = Literal["ok", "due", "overdue"]


class NextDose(BaseModel):
    id: int
    drug: str
    next_due: str = Field(description="Local time, YYYY-MM-DDTHH:MM")
    next_due_at: str = Field(description="The same moment with its UTC offset, for counting down")
    next_due_text: str = Field(description="For example 'Sunday 8:00 am' or 'tomorrow 8:00 am'")
    state: DoseState = Field(description="ok, due (from an hour before to two hours after) or overdue")
    seconds_until_next: int = Field(description="Negative once the due time has passed")
    last_dose: str | None
    summary: str = Field(description="For example 'Next dose in 2 days 20 hours, Sunday 8:00 am'")


class DashboardGlucose(BaseModel):
    latest_reading: str | None
    last_upload: str | None
    stale: bool = Field(description="True when the newest reading is 7 or more days old: time to upload a Clarity export")
    last_7_days: GlucoseStats | None = Field(description="glucose_stats for the 7 days ending at the newest reading")


class HighlightZone(BaseModel):
    label: str
    level: str = Field(description="good, warning, serious or critical")


class HighlightMetric(BaseModel):
    key: str = Field(description="tir, sleep, hrv, resting_hr, steps, weight or systolic")
    label: str
    unit: str
    link: str = Field(description="Where the tile leads, for example charts/glucose or charts/body")
    chart: str = Field(description="The id of the tile's chart on that tab, to scroll to")
    value: float | None = Field(description="Average over the recent window, or null with no recent data")
    baseline: float | None = Field(description="Average over the baseline window just before it")
    change: float | None
    direction: Literal["better", "worse", "steady"] | None = Field(description="Null when there is no baseline or no healthy range to judge by")
    display: str = Field(description="The value ready to show, or 'No recent data'")
    change_text: str = Field(description="For example 'up 4 ms from your previous 4 weeks'")
    zone: HighlightZone | None
    as_of: str | None = Field(description="The latest day with data; the windows end here")
    spark: list[tuple[str, float]] = Field(description="Daily values over both windows, for a sparkline")


class HighlightSummary(BaseModel):
    improving: int
    worse: int
    steady: int
    total: int
    text: str


class HighlightWindow(BaseModel):
    recent_days: int
    baseline_days: int


class Highlights(BaseModel):
    window: HighlightWindow
    summary: HighlightSummary
    metrics: list[HighlightMetric]


class Dashboard(BaseModel):
    sync: list[SyncSource]
    glucose: DashboardGlucose
    highlights: Highlights = Field(description="Key measures against the person's own recent baseline, for the home screen")
    recent_uploads: list[UploadRecord]
    recent_doses: list[Dose] = Field(description="Up to 5 doses from the last 60 days, newest first")
    next_dose: NextDose | None = Field(None, description="The active schedule due soonest (or most overdue), or null with none")
    schedule: str
    next_sync: str


class ChartTab(BaseModel):
    key: str
    label: str


class ChartsPage(BaseModel):
    tab: str
    label: str
    specs: list[dict] = Field(description="Chart specs as charts.build returns them, drawn by web/static/charts.js")
    glucose_span: list[str] | None
    last_synced: str | None
    empty_message: str


class ReadoutQuery(Strict):
    days: int = Field(90, ge=queries.READOUT_MIN_DAYS, le=queries.READOUT_MAX_DAYS)
    end: date | None = None


class RecentQuery(Strict):
    window: Literal["today", "3d", "7d"] = Field("today", description="Which cell of each card leads")


class TimelineQuery(Strict):
    start: datetime = Field(description="First moment, local time, YYYY-MM-DDTHH:MM")
    end: datetime = Field(description="Last moment, local time, after start and at most 31 calendar days later")


class DayQuery(Strict):
    day: date | None = Field(None, description="Default today")


class TrendQuery(Range):
    period: Literal["day", "week"] = "week"


class MealsQuery(Range):
    sort: Literal["time", "rise"] = "time"
    without_glucose: bool = Field(False, description="Also list meals with no glucose readings around them, such as one just "
                                                     "logged. Their glucose values are null")


def _known_zone(name: str | None) -> str | None:
    if name is not None and name not in available_timezones():
        raise ValueError("not a time zone this server knows, such as Europe/Paris")
    return name


PhoneZone = Annotated[str | None, AfterValidator(_known_zone), Field(
    None, description="The time zone the phone is in, such as Asia/Tokyo. Local times sent are on its clock, and "
                                     "the meal is saved at the same moment on the profile's clock. Default the profile's zone")]


def _on_phone_clock(fields: dict) -> dict:
    """Give `when` the phone's zone, so meals.py moves it to the profile's clock."""
    zone, when = fields.pop("timezone", None), fields.get("when")
    if zone and when is not None and when.tzinfo is None:
        fields["when"] = when.replace(tzinfo=ZoneInfo(zone))
    return fields


class MealFoodIn(Strict):
    """A food the person approved. The server checks the list as a whole (1 to 12 foods, no negative numbers,
    sums a real meal could have) and answers 400 "Check the foods" when it is wrong."""

    food: str = Field(max_length=100, pattern=r"\S")
    amount: str = Field(max_length=60)
    kcal: float
    carbs_g: float
    protein_g: float
    fat_g: float
    fiber_g: float


_FOODS = Field(None, description="The estimate the person approved, food by food. It is stored as the meal's estimate and "
                                 "Claude is not asked to price the meal. Without it the meal is estimated as before")


class MealIn(Strict):
    description: str = Field(max_length=meal_log.MAX_DESCRIPTION, description="What was eaten, in a few words")
    when: datetime | None = Field(None, description="Local time, e.g. 2026-12-05T12:30. Default now")
    carbs_g: float | None = Field(None, ge=0, le=meal_log.MAX_CARBS_G, description="Carbs in grams, if counted")
    more_to_come: bool = Field(False, description="Another meal follows at once. Foods and nutrition are then worked out with the last one")
    timezone: PhoneZone
    foods: list[MealFoodIn] | None = _FOODS
    from_meal: int | None = Field(None, ge=1, description="An earlier meal this one repeats, from GET /meals/saved. Its food tags "
                                                         "are reused when the foods are the same, so grouping makes no Claude call")


class MealPatch(Strict):
    description: str | None = Field(None, max_length=meal_log.MAX_DESCRIPTION)
    when: datetime | None = Field(None, description="Local time")
    carbs_g: float | None = Field(None, ge=0, le=meal_log.MAX_CARBS_G, description="null clears the carb count")
    timezone: PhoneZone
    foods: list[MealFoodIn] | None = _FOODS


class LoggedMeal(BaseModel):
    id: int
    ts: str = Field(description="Local time, YYYY-MM-DDTHH:MM")
    description: str
    carbs_g: float | None = Field(description="Carbs the person counted")
    food_tags: list[str]
    est_kcal: float | None
    est_carbs_g: float | None
    est_protein_g: float | None
    est_fat_g: float | None
    est_fiber_g: float | None
    est_foods: list[MealFood]
    carbs_used_g: float | None = Field(description="The counted carbs, or the estimate when there are none")
    source: str = Field(description="Where it was logged: web, app or mcp (Claude)")


class MealLogged(BaseModel):
    logged: bool
    duplicate: bool = Field(description="True when a meal was already logged here within 2 minutes; nothing was added")
    message: str
    meal: LoggedMeal = Field(description="The meal as stored, or the earlier one when duplicate is true")
    day: MealDay = Field(description="That day's totals with this meal in them")


class SavedMeal(BaseModel):
    key: str = Field(description="The meal's identity, from its foods and amounts. Send it to hide or unhide the meal")
    meal_id: int = Field(description="The latest log of it. Send as from_meal when logging it again")
    description: str
    foods: list[MealFood] = Field(description="The approved foods of the latest log, to open the check already priced")
    kcal: float | None
    count: int = Field(description="How many times it was logged in the last 90 days")
    last_logged: str = Field(description="Local time of the latest log, YYYY-MM-DDTHH:MM")
    group: Literal["breakfast", "lunch", "snack", "dinner"] = Field(description="The meal time it is usually eaten at")


class SavedMeals(BaseModel):
    group_now: Literal["breakfast", "lunch", "snack", "dinner"] = Field(description="The meal time it is now, on the profile's clock")
    meals: list[SavedMeal] = Field(description="Most logged first, at most 20 for each meal time")
    hidden: list[SavedMeal] = Field(description="Meals the person asked not to see, latest first")


class SavedMealKey(Strict):
    key: str = Field(pattern=r"^[0-9a-f]{64}$")


class MealPhotoIn(Strict):
    image: str = Field(description="The photo as base64 (no data: prefix). JPEG, PNG or WebP, at most 5 MB before encoding")


class MealSuggestion(BaseModel):
    description: str = Field(description="What the photo seems to show, for the person to check and edit")
    note: str | None = Field(description="A short question about something unclear, or null")


class MealTextIn(Strict):
    text: str = Field(max_length=meal_text.MAX_TEXT, description="What the person typed or said, e.g. eggs at 8, then a latte at 10")
    timezone: PhoneZone = Field(None, description="The time zone the phone is in. Today and yesterday are counted there, and the "
                                                  "times returned are on its clock. Send the same zone with POST /meals")


class FoodName(Strict):
    food: str = Field(max_length=100, pattern=r"\S")
    amount: str = Field(max_length=60)


class EstimateItem(Strict):
    description: str = Field(min_length=1, max_length=meal_log.MAX_DESCRIPTION)
    carbs_g: float | None = Field(None, ge=0, le=meal_log.MAX_CARBS_G, description="Carbs in grams, if counted")
    foods: list[FoodName] | None = Field(None, max_length=meal_tags.MAX_FOODS,
                                         description="Foods and amounts to price exactly as given, instead of Claude choosing them")


class MealEstimateIn(Strict):
    meals: list[EstimateItem] = Field(min_length=1, max_length=meal_text.MAX_MEALS)


class MealTotals(BaseModel):
    kcal: float
    carbs_g: float
    protein_g: float
    fat_g: float
    fiber_g: float


class MealEstimated(BaseModel):
    foods: list[MealFood] = Field(description="Empty when no estimate could be made for this meal")
    totals: MealTotals | None = Field(description="The sums of the foods, rounded to 0.1. Null when there is no estimate")


class MealsEstimated(BaseModel):
    meals: list[MealEstimated] = Field(description="In the order sent")


class MealRead(BaseModel):
    description: str
    when: str | None = Field(description="Local time, YYYY-MM-DDTHH:MM, or null when the text gives none")
    time_sure: bool = Field(description="False when the time is a guess, such as 8 without am or pm, or the usual time of breakfast")
    day_said: bool = Field(description="True when the text names the day or date. Otherwise a date the person picked should win")
    carbs_g: float | None = Field(description="Carbs the person mentioned")


class MealsRead(BaseModel):
    meals: list[MealRead]


class MealTrendsQuery(Range):
    period: Literal["day", "week", "month"] = "week"


class DosesQuery(Range):
    drug: str | None = None
    limit: int = Field(200, ge=1, le=5000)


class DoseIn(Strict):
    drug: str
    when: datetime = Field(description="Local time, e.g. 2026-12-05T08:00")
    dose_mg: float | None = Field(None, ge=0)
    note: str = Field("", max_length=500)
    timezone: PhoneZone = Field(None, description="The time zone the phone is in, such as Asia/Tokyo. A local time sent is on its clock, "
                                                  "and the dose is saved at the same moment on the profile's clock. Default the profile's zone")


class DoseLogged(BaseModel):
    logged: bool
    duplicate: bool = Field(description="True when the same drug was already logged within 6 hours; nothing was added")
    drug: str
    ts: str
    dose_mg: float | None
    message: str


Pattern = Literal["daily", "every_n_days", "weekly"]
TIME_OF_DAY = r"^\d{1,2}:\d{2}$"


class ScheduleFields(Strict):
    pattern: Pattern | None = Field(None, description="daily, every_n_days or weekly")
    every_n_days: int | None = Field(None, ge=1, le=90, description="For every_n_days")
    weekday: int | None = Field(None, ge=0, le=6, description="For weekly. 0 is Monday, 6 is Sunday")
    time_of_day: str | None = Field(None, pattern=TIME_OF_DAY, description="Local time, HH:MM")
    dose_mg: float | None = Field(None, ge=0)
    notes: str | None = Field(None, max_length=500)
    active: bool | None = None
    remind_before: list[int] | None = Field(None, max_length=4,
                                            description="Heads-up reminders, minutes before the due time, such as [60, 720]")
    overdue_after_hours: float | None = Field(None, gt=0, le=72,
                                              description="One nudge this many hours after the due time; null for none")
    show_name: bool | None = Field(None, description="Show the drug's name in notification text. Off by default")


class ScheduleIn(ScheduleFields):
    drug: str = Field(max_length=64)
    pattern: Pattern
    time_of_day: str = Field(pattern=TIME_OF_DAY, description="Local time, HH:MM")
    remind_before: list[int] = Field([60], max_length=4, description="Heads-up reminders, minutes before the due time")
    overdue_after_hours: float | None = Field(4, gt=0, le=72,
                                              description="One nudge this many hours after the due time; null for none")
    show_name: bool = Field(False, description="Show the drug's name in notification text")
    active: bool = True
    notes: str = Field("", max_length=500)


class SchedulePatch(ScheduleFields):
    drug: str | None = Field(None, max_length=64)


class Schedule(BaseModel):
    id: int
    drug: str
    pattern: Pattern
    every_n_days: int | None
    weekday: int | None = Field(description="0 is Monday, 6 is Sunday")
    time_of_day: str
    dose_mg: float | None
    notes: str
    active: bool
    remind_before: list[int]
    overdue_after_hours: float | None
    show_name: bool
    description: str = Field(description="For example 'Every Sunday at 8:00 am'")


class Reminder(BaseModel):
    kind: Literal["heads_up", "due", "overdue"]
    at: str = Field(description="When to notify, ISO time with its UTC offset")
    due: str = Field(description="The due time it is for, local YYYY-MM-DDTHH:MM")
    minutes_before: int | None
    title: str
    body: str = Field(description="Names the drug only when the schedule's show_name is true")


class ScheduleStatus(Schedule):
    last_dose: str | None = Field(description="Local time of the latest dose, or null")
    last_dose_mg: float | None
    next_due: str = Field(description="Local time, YYYY-MM-DDTHH:MM")
    next_due_at: str = Field(description="The same moment with its UTC offset, for counting down")
    next_due_text: str
    state: DoseState
    seconds_since_last: int | None
    seconds_until_next: int = Field(description="Negative once the due time has passed")
    progress: float | None = Field(description="0 to 1, how far from the last dose to the next; null with no dose yet")
    since_text: str
    summary: str
    reminders: list[Reminder] = Field(description="Notifications to schedule on the phone, soonest first, up to 7 days ahead")


class DoseStatus(BaseModel):
    now: str
    timezone: str
    schedules: list[ScheduleStatus] = Field(description="Active schedules, soonest due first")


class ScheduleSuggestion(BaseModel):
    drug: str
    pattern: Pattern
    every_n_days: int | None
    weekday: int | None
    time_of_day: str
    dose_mg: float | None
    based_on_doses: int
    median_interval_days: float
    description: str
    scheduled: bool = Field(description="True when the drug already has a schedule")


class LabsQuery(Strict):
    analyte: str | None = None


class LabResultRow(BaseModel):
    collected: str
    test: str | None
    analyte: str
    value: str
    units: str | None
    ref_range: str | None
    flag: str | None
    ordering_doctor: str | None


class Rejected(BaseModel):
    row: int
    reason: str


class LabsIn(Strict):
    results: list[LabRow] = Field(max_length=MAX_LAB_ROWS)
    dry_run: bool = False


class LabsAdded(BaseModel):
    dry_run: bool
    received: int
    added: int
    already_stored: int
    rejected: list[Rejected]
    renamed_to_standard: list[str]
    dates: list[str]


class BPIn(Strict):
    readings: list[BPReading] = Field(max_length=MAX_BP_READINGS)
    dry_run: bool = False


class BPAdded(BaseModel):
    dry_run: bool
    received: int
    added: int
    already_stored: int
    rejected: list[Rejected]
    span: list[str]


class UploadsQuery(Strict):
    limit: int = Field(20, ge=1, le=200)


class UploadsPage(BaseModel):
    uploads: list[UploadRecord]
    kinds: dict[str, str] = Field(description="Kinds a file upload may be, with labels")
    log_kinds: dict[str, str] = Field(description="Labels for every kind in the upload log")
    max_mb: int
    latest_glucose_reading: str | None
    last_clarity_upload: str | None


class UploadResult(BaseModel):
    ok: bool
    message: str
    upload: UploadRecord | None


class ClaudeConnection(BaseModel):
    """AI assistant sign-ins (Claude, ChatGPT, Gemini, Grok, Meta Muse and others), not only Claude's."""
    connected: bool
    clients: int
    assistants: list[str] = Field(description="Names of the connected assistants, such as Claude or ChatGPT")


class AssistantGuide(BaseModel):
    name: str
    steps: list[str]
    note: str


class LibreGuide(BaseModel):
    steps: list[str] = Field(description="Setting up LibreLinkUp, in order")
    notes: list[str] = Field(description="What to know about the connection")


class Connections(BaseModel):
    status: dict[str, SyncSource]
    connected: dict[str, bool]
    health: dict[str, Light]
    summary: Literal["ok", "stale", "error"]
    garmin_key_saved: str | None
    garmin_bp_code_pending: bool = Field(description="Garmin sent a one-time code; send it to /connections/garmin-bp/code")
    claude: ClaudeConnection
    assistant_guides: list[AssistantGuide] = Field(description="How to add healthsync to each AI assistant, in order")
    libre_guide: LibreGuide = Field(description="How to connect FreeStyle Libre through LibreLinkUp")
    next_sync: str
    mcp_url: str
    strava_available: bool = Field(description="Show the Strava card; false until Strava is configured and open to this account")


class UrlOut(BaseModel):
    url: str


class GarminKeyIn(Strict):
    key: str


class GarminLogin(Strict):
    email: str
    password: str = Field(description="Passed to Garmin and never stored")


class LibreLogin(Strict):
    email: str
    password: str = Field(description="Passed to Abbott once to sign in, and never stored")


class GarminLoginResult(BaseModel):
    status: Literal["ok", "needs_code"]
    message: str


class CodeIn(Strict):
    code: str


class AdminUser(BaseModel):
    id: int
    email: str
    name: str
    role: Literal["owner", "admin", "member"]
    is_admin: bool
    dormant: bool
    disabled_at: str | None
    created_at: str | None
    can_manage: bool = Field(description="Whether the signed-in admin may send a reset link, make dormant, reactivate or delete it")
    can_change_role: bool = Field(description="Only owners change roles, and not their own")
    passkeys: int = Field(description="How many passkeys the account has. Only the count is shown")
    password_signin: bool = Field(description="False when the person turned password sign-in off")


class RoleIn(Strict):
    role: Literal["owner", "admin", "member"]


class ConfirmEmail(Strict):
    email: str = Field(description="The account's email, typed to confirm")


class AccountEvent(BaseModel):
    at: str | None
    actor_email: str
    action: str = Field(description="role, dormant, reactivated, deleted, reset link, passkeys removed or password sign-in on")
    detail: str
    target_email: str


def _admin_user(actor, u) -> dict:
    return {"id": u.id, "email": u.email, "name": u.name or "", "role": u.role, "is_admin": bool(u.is_admin),
            "dormant": bool(u.dormant), "disabled_at": u.disabled_at, "created_at": u.created_at,
            "can_manage": accounts.can_manage(actor, u), "can_change_role": bool(actor.is_owner and actor.id != u.id),
            "passkeys": accounts.passkey_count_for(u.id), "password_signin": bool(u.password_signin)}


def _user_id(user_id: str) -> int:
    if not user_id.isdigit():
        raise ApiError(404, "not_found", "No such account.")
    return int(user_id)


class PendingInvite(BaseModel):
    id: str = Field(description="Use to cancel the invite")
    email: str = Field(description="Empty when anyone with the link may use it")
    expires: str


class InviteIn(Strict):
    email: str = Field("", description="Optional. Locks the invite to this address and emails it when mail is set up")


class LinkOut(BaseModel):
    sent_to: str | None = Field(description="Set when the link was emailed")
    link: str | None = Field(description="Set when it was not emailed. Show it once for the admin to copy")


class PasskeysLink(BaseModel):
    url: str = Field(description="Open it at once in the browser sheet the app signs in with. It works once")
    expires_in: int = Field(description="Seconds until the link stops working")


# ---------------------------------------------------------------- auth and account


@endpoint("GET", "/auth/config", summary="OAuth settings the app signs in with", tag="Auth", auth="none", response=AuthConfig)
def auth_config():
    """Everything the app needs to run the OAuth 2.1 authorization code flow with PKCE (S256)."""
    from healthsync.config import get_settings
    from healthsync.mcp_server import oauth

    base = get_settings().public_url.rstrip("/")
    return {"client_id": oauth.APP_CLIENT_ID, "authorization_endpoint": base + "/authorize", "token_endpoint": base + "/token",
            "revocation_endpoint": base + "/revoke", "scope": oauth.SCOPE, "resource": oauth.api_resource(),
            "code_challenge_method": "S256", "redirect_uris": oauth.app_redirects()}


@endpoint("POST", "/auth/revoke", summary="Sign out", tag="Auth", response=Message)
def revoke(uid, session):
    """Ends this sign-in session. Its access token and refresh token stop working. Other devices stay signed in."""
    from healthsync.mcp_server import oauth

    raw = request.headers.get("Authorization", "")[7:].strip()
    if session:
        oauth.end_sessions(uid, client_id=oauth.APP_CLIENT_ID, family=session)
    else:
        oauth._drop(raw)
    return {"message": "Signed out."}


@endpoint("GET", "/me", summary="The signed-in account and profile", tag="Account", response=Me)
def me(uid, session):
    return _me(uid)


@endpoint("GET", "/setup", summary="The first sign-in checklist", tag="Account", response=SetupStatus)
def setup_status(uid, session):
    """Four steps (about you, a data source, phone health data, Claude), each done from what is stored."""
    with session_scope() as s:
        return setup.status(s, uid)


@endpoint("POST", "/setup", summary="Finish or skip the walkthrough, or hide its Home card", tag="Account",
          body=SetupUpdate, response=SetupStatus)
def setup_update(uid, session, body: SetupUpdate):
    """Only sets, never clears: send `done` or `card_hidden` as true."""
    setup.mark(uid, done=bool(body.done), card_hidden=bool(body.card_hidden))
    with session_scope() as s:
        return setup.status(s, uid)


@endpoint("GET", "/timezones", summary="Time zones the profile accepts", tag="Account", response=TimeZones)
def timezones(uid, session):
    return {"common": accounts.COMMON_ZONES, "all": accounts.time_zones()}


@endpoint("PATCH", "/me", summary="Change profile fields", tag="Account", body=ProfilePatch, response=Me)
def update_me(uid, session, body: ProfilePatch):
    """Send only the fields to change. Checked as on the Profile page."""
    fields = body.model_dump(exclude_unset=True)
    if any(v is None for v in fields.values()):
        raise ApiError(400, "invalid_request", "Send a value for each field, or leave the field out.")
    if fields:
        accounts.update_profile(uid, **fields)
    return _me(uid)


@endpoint("POST", "/me/password", summary="Change the password", tag="Account", body=PasswordChange, response=Message)
def change_password(uid, session, body: PasswordChange):
    """Other app sign-ins and browsers are signed out. This session stays signed in."""
    accounts.change_password(uid, body.current_password, body.new_password, confirm=body.new_password_again, keep_session=session)
    return {"message": "Password changed. Your other devices and browsers are signed out."}


@endpoint("PUT", "/me/api-key", summary="No longer used: meal help needs no key", tag="Account", body=ApiKeyIn,
          response=Message)
def save_api_key(uid, session, body: ApiKeyIn):
    """Always 400. healthsync's own key is used for every account. Kept so app builds older than 0.9 get a
    sentence to show rather than a missing page."""
    raise ApiError(400, "not_needed", "No API key is needed any more. healthsync takes care of meal help for you.")


@endpoint("GET", "/me/export", summary="Download all of my data", tag="Account", produces="application/zip")
def export(uid, session):
    """A zip with one CSV per kind of data and profile.json. Tokens and the password are left out."""
    tmp = tempfile.NamedTemporaryFile(suffix=".zip", delete=False)
    tmp.close()
    accounts.export_zip(uid, tmp.name)

    @after_this_request
    def cleanup(resp):
        import os

        try:
            os.unlink(tmp.name)
        except OSError:
            pass
        return resp

    return send_file(tmp.name, mimetype="application/zip", as_attachment=True,
                     download_name=f"healthsync-export-{datetime.now():%Y-%m-%d}.zip")


@endpoint("POST", "/me/delete", summary="Delete the account and all its data", tag="Account", body=DeleteAccount, response=Message)
def delete_me(uid, session, body: DeleteAccount):
    """Needs the account's own email and password. Cannot be undone; every sign-in ends."""
    accounts.delete_confirmed(uid, body.email, body.password)
    return {"message": "Your account and its data are deleted."}


@endpoint("POST", "/passkeys/session", summary="A short link to the Passkeys page", tag="Account", response=PasskeysLink)
def passkeys_session(uid, session):
    """A single-use link for this account, valid for two minutes, that opens the website's Passkeys page
    in the app's browser sheet. It starts a web session that reaches only the Passkeys page and ends
    after 15 minutes. The page's Back to the app link opens healthsync://passkeys/done."""
    from healthsync import passkeys
    from healthsync.config import get_settings

    url = get_settings().public_url.rstrip("/") + "/passkeys/open/" + passkeys.app_link(uid)
    return {"url": url, "expires_in": passkeys.APP_LINK_SECONDS}


# ---------------------------------------------------------------- public: invites, reset, legal


def _link(endpoint_name: str, token: str) -> str:
    from healthsync.config import get_settings

    return get_settings().public_url.rstrip("/") + url_for(endpoint_name, token=token)


@endpoint("GET", "/invites/{token}", summary="Check an invite link", tag="Sign-up", auth="none", response=InviteInfo, errors=[410])
def invite(token: str):
    info = accounts.invite_info(token)
    if info is None:
        raise ApiError(410, "expired", "This invite link has expired or was already used. Ask for a new one.")
    return {**info, "min_password": accounts.MIN_PASSWORD, "disclaimer_short": legal.DISCLAIMER_SHORT,
            "accept_label": legal.ACCEPT_LABEL}


@endpoint("POST", "/invites/{token}/accept", summary="Create an account from an invite", tag="Sign-up", auth="none",
          body=SignUp, response=SignedUp, status=201, errors=[410])
def accept_invite(token: str, body: SignUp):
    """Creates the account. The app then signs in with the OAuth flow as usual."""
    if accounts.invite_info(token) is None:
        raise ApiError(410, "expired", "This invite link has expired or was already used. Ask for a new one.")
    user = accounts.sign_up(token, body.email, body.name, body.password, body.password_again, body.accept_terms)
    return {"id": user.id, "email": user.email, "message": "Account created. Sign in to continue."}


@endpoint("POST", "/password/forgot", summary="Email a password reset link", tag="Sign-up", auth="none", body=EmailIn,
          response=Message, status=202)
def forgot(body: EmailIn):
    """The same answer whether or not the email has an account. Without email set up, ask an admin for a link."""
    from healthsync import mailer
    from healthsync.security import client_ip

    ip = client_ip(request.headers.get("X-Forwarded-For"), request.remote_addr)
    accounts.request_reset(body.email, ip, lambda t: _link("reset_password", t))
    if not mailer.enabled():
        return {"message": "Ask an admin of this healthsync server for a password reset link."}
    return {"message": "If that email has an account, a link to reset the password is on its way."}


@endpoint("GET", "/password/reset/{token}", summary="Check a password reset link", tag="Sign-up", auth="none",
          response=ResetInfo, errors=[410])
def reset_info(token: str):
    user = accounts.reset_user(token)
    if user is None:
        raise ApiError(410, "expired", "This reset link has expired or was already used. Ask for a new one.")
    return {"email": user.email}


@endpoint("POST", "/password/reset/{token}", summary="Choose a new password with a reset link", tag="Sign-up", auth="none",
          body=NewPassword, response=Message, errors=[410])
def reset_password(token: str, body: NewPassword):
    """Every sign-in of the account ends, Claude's and the app's included."""
    if accounts.reset_user(token) is None:
        raise ApiError(410, "expired", "This reset link has expired or was already used. Ask for a new one.")
    accounts.redeem_reset_checked(token, body.password, body.password_again)
    return {"message": "Password saved. Sign in with it now."}


@endpoint("GET", "/legal", summary="Disclaimer, Terms of Use and Privacy Policy", tag="Sign-up", auth="none", response=LegalText)
def legal_text():
    def sections(items):
        return [{"heading": h, "paragraphs": list(p)} for h, p in items]

    return {"disclaimer_short": legal.DISCLAIMER_SHORT, "disclaimer": legal.DISCLAIMER, "terms": sections(legal.TERMS),
            "privacy": sections(legal.PRIVACY), "accept_label": legal.ACCEPT_LABEL, "effective_date": legal.EFFECTIVE_DATE,
            "version": legal.TERMS_VERSION, "copyright": legal.COPYRIGHT}


# ---------------------------------------------------------------- home, charts, readout


@endpoint("GET", "/dashboard", summary="What the home page shows", tag="Home", response=Dashboard)
def dashboard(uid, session):
    """Sync status with traffic lights, glucose freshness and the last 7 days, recent uploads and doses, next sync."""
    with session_scope() as s:
        return queries.dashboard(s)


@endpoint("GET", "/charts", summary="The chart tabs", tag="Charts", response=list[ChartTab])
def chart_tabs(uid, session):
    return [{"key": k, "label": v} for k, v in charts.TABS.items()]


@endpoint("GET", "/charts/{tab}", summary="One tab of charts", tag="Charts", response=ChartsPage, errors=[404])
def chart_tab(tab: str, uid, session):
    """The same chart specs the web Charts page draws, built from the current data."""
    if tab not in charts.TABS:
        raise ApiError(404, "not_found", f"No chart tab {tab}. Use one of {', '.join(charts.TABS)}.")
    with session_scope() as s:
        return charts.page(s, tab)


@endpoint("GET", "/recent", summary="Today, 3 days or the week against the usual", tag="Home", query=RecentQuery,
          response=RecentView)
def recent_cards(uid, session, q: RecentQuery):
    """Glucose, sleep, activity and meals cards, each a ladder of today, 3, 7 and 30 days (the usual), with a
    one sentence summary and a warning when a source has failed or gone quiet."""
    with session_scope() as s:
        return recent.recent_view(s, q.window, timefmt.now_local().replace(tzinfo=None))


@endpoint("GET", "/timeline", summary="Readings and events between two times, for the zoomable chart", tag="Home",
          query=TimelineQuery, response=Timeline)
def timeline(uid, session, q: TimelineQuery):
    """Glucose, heart rate, steps, meals, workouts and sleep between `start` and `end` (local time, at most 31
    calendar days). Up to 3 days gives every reading, longer spans hourly figures."""
    try:
        with session_scope() as s:
            return recent.timeline(s, q.start.replace(tzinfo=None), q.end.replace(tzinfo=None))
    except ValueError as exc:
        raise ApiError(400, "invalid_request", str(exc)) from None


@endpoint("GET", "/readout", summary="Visit readout for a clinician", tag="Home", query=ReadoutQuery, response=Readout)
def readout(uid, session, q: ReadoutQuery):
    """The last `days` days (7 to 730, default 90) compared with the period before. The Readout page and the
    visit_readout MCP tool show the same."""
    with session_scope() as s:
        return queries.readout_for(s, q.days, q.end or date.today())


@endpoint("GET", "/daily-summary", summary="Everything for one day", tag="Home", query=DayQuery, response=DailySummary)
def daily_summary(uid, session, q: DayQuery):
    with session_scope() as s:
        return queries.daily_summary(s, q.day or date.today())


# ---------------------------------------------------------------- health data


@endpoint("GET", "/glucose/summary", summary="CGM summary for a date range", tag="Glucose", query=Range, response=GlucoseStats | NoGlucose)
def glucose_summary(uid, session, q: Range):
    """Mean, GMI, SD, CV, time in 70 to 140 and 70 to 145, time above 180, overnight median. Default last 14 days."""
    with session_scope() as s:
        return queries.glucose_stats(s, *_span(q, 14))


@endpoint("GET", "/glucose/trend", summary="Glucose stats per day or week", tag="Glucose", query=TrendQuery, response=list[GlucosePeriod])
def glucose_trend(uid, session, q: TrendQuery):
    """Weeks start Sunday. Default last 90 days."""
    with session_scope() as s:
        return queries.glucose_by_period(s, *_span(q, 90), q.period)


@endpoint("GET", "/glucose/by-hour", summary="Glucose percentiles by hour of day", tag="Glucose", query=Range, response=list[GlucoseHour])
def glucose_by_hour(uid, session, q: Range):
    """25th, 50th and 75th percentile by hour. Default last 30 days."""
    with session_scope() as s:
        return queries.glucose_by_hour(s, *_span(q, 30))


@endpoint("GET", "/meals", summary="Meals with their glucose response", tag="Meals", query=MealsQuery, response=list[MealResponse])
def meals(uid, session, q: MealsQuery):
    """Pre-meal glucose, 2 hour peak, rise and minutes to peak, with estimated nutrition. Default last 30 days.
    `logged_here` is true for meals logged in healthsync, which can be changed and deleted by `id`."""
    with session_scope() as s:
        rows = queries.meal_responses(s, *_span(q, 30), without_glucose=q.without_glucose)
    return queries.largest_rise_first(rows) if q.sort == "rise" else rows


def _meal_call(fn, *args, **fields):
    try:
        result = fn(*args, **fields)
    except meal_log.MealError as exc:
        raise ApiError(400, "invalid", str(exc)) from None
    if result is None:
        raise ApiError(404, "not_found", "No such meal.")
    return result


def _meal_id(value: str) -> int:
    if not re.fullmatch(r"[0-9]{1,9}", value):
        raise ApiError(404, "not_found", "No such meal.")
    return int(value)


@endpoint("POST", "/meals", summary="Log a meal", tag="Meals", body=MealIn, response=MealLogged)
def log_meal(uid, session, body: MealIn):
    """Foods and nutrition are worked out with Claude, within the person's daily limits. The meal is saved whether or not that
    works, and message says so. A meal already imported from Clarity is joined rather than added twice."""
    return _meal_call(meal_log.log_and_group, **_on_phone_clock(body.model_dump()), source="app")


def _saved(db) -> dict:
    return saved_meals.saved(db, timefmt.now_local().replace(tzinfo=None))


@endpoint("GET", "/meals/saved", summary="Meals logged before, to log again", tag="Meals", response=SavedMeals)
def list_saved_meals(uid, session):
    """Meals logged here with approved foods in the last 90 days, one entry per set of foods and amounts. To log one
    again, show its foods in the check and send POST /meals with them and from_meal. Nothing here calls Claude."""
    with session_scope() as db:
        return _saved(db)


@endpoint("POST", "/meals/saved/hide", summary="Stop suggesting a saved meal", tag="Meals", body=SavedMealKey, response=SavedMeals)
def hide_saved_meal(uid, session, body: SavedMealKey):
    with session_scope() as db:
        saved_meals.hide(db, body.key)
        return _saved(db)


@endpoint("POST", "/meals/saved/unhide", summary="Suggest a hidden meal again", tag="Meals", body=SavedMealKey, response=SavedMeals)
def unhide_saved_meal(uid, session, body: SavedMealKey):
    with session_scope() as db:
        saved_meals.unhide(db, body.key)
        db.flush()
        return _saved(db)


@endpoint("POST", "/meals/describe-photo", summary="Suggest a meal description from a photo", tag="Meals", body=MealPhotoIn,
          response=MealSuggestion, max_body=meal_photo.MAX_BODY, too_large=meal_photo.TOO_LARGE, errors=[413, 429, 502, 504])
def describe_meal_photo(uid, session, body: MealPhotoIn):
    """Asks Claude, within the person's daily limit, and logs nothing. Show the description in a form, then save it
    with POST /meals. The photo is not stored, and its location and other metadata are removed before it is sent."""
    try:
        return meal_photo.describe(body.image)
    except meal_photo.PhotoError as exc:
        raise ApiError(exc.status, exc.code, exc.message) from None


@endpoint("POST", "/meals/read-text", summary="Read meals and their times from a sentence", tag="Meals", body=MealTextIn,
          response=MealsRead, errors=[429, 502, 504])
def read_meal_text(uid, session, body: MealTextIn):
    """Asks Claude, within the person's daily limit, and logs nothing. Show the meals for the person to check, then
    save each with POST /meals. Only the text is sent, and the server works out the dates."""
    try:
        return {"meals": meal_text.read(body.text, ZoneInfo(body.timezone) if body.timezone else None)}
    except meal_text.MealHelpError as exc:
        raise ApiError(exc.status, exc.code, exc.message) from None


@endpoint("POST", "/meals/estimate", summary="Estimate the foods and calories of meals", tag="Meals", body=MealEstimateIn,
          response=MealsEstimated, errors=[429, 502, 504])
def estimate_meals(uid, session, body: MealEstimateIn):
    """Asks Claude, within the person's daily limit, and stores nothing. Show the foods for the person to check, then
    save with POST /meals. Send foods to have exactly those priced. A meal Claude gave no usable foods for has empty foods."""
    try:
        priced = meal_estimate.estimate([m.model_dump() for m in body.meals])
    except meal_estimate.MealHelpError as exc:
        raise ApiError(exc.status, exc.code, exc.message) from None
    return {"meals": [{"foods": foods or [], "totals": meal_estimate.totals(foods) if foods else None} for foods in priced]}


@endpoint("PATCH", "/meals/{meal_id}", summary="Change a logged meal", tag="Meals", body=MealPatch, response=LoggedMeal,
          errors=[404])
def update_meal(meal_id: str, uid, session, body: MealPatch):
    """Send only the fields to change. Only meals logged in healthsync can be changed, not imported ones."""
    fields = _on_phone_clock(body.model_dump(exclude_unset=True))
    return _meal_call(meal_log.change_and_group, _meal_id(meal_id), **fields)


@endpoint("DELETE", "/meals/{meal_id}", summary="Delete a logged meal", tag="Meals", response=Message, errors=[404])
def delete_meal(meal_id: str, uid, session):
    """Only meals logged in healthsync can be deleted, not imported ones."""
    ident = _meal_id(meal_id)
    with session_scope() as s:
        return {"message": _meal_call(meal_log.delete, s, ident)}


@endpoint("GET", "/meals/days", summary="Calories and nutrients per day", tag="Meals", query=Range, response=list[MealDay])
def meal_days(uid, session, q: Range):
    """What the logged meals of each day add up to, oldest first, for days with a meal. Default last 30 days."""
    with session_scope() as s:
        return queries.meal_days(s, *_span(q, 30))


@endpoint("GET", "/meals/trends", summary="Eating and meal responses over time", tag="Meals", query=MealTrendsQuery,
          response=MealTrends)
def meal_trends(uid, session, q: MealTrendsQuery):
    """Per day, week or month. Read `note` before drawing conclusions. Default last 90 days."""
    with session_scope() as s:
        rows = queries.meal_trends(s, *_span(q, 90), q.period)
    return {"note": queries.MEAL_TREND_NOTE, "period": q.period, "rows": rows}


@endpoint("GET", "/sleep", summary="Sleep and recovery per night", tag="Body", query=Range, response=list[SleepNight])
def sleep(uid, session, q: Range):
    """From Oura: sleep score, readiness, hours, HRV, heart rate, temperature deviation. Default last 30 days."""
    with session_scope() as s:
        return queries.sleep_recovery(s, *_span(q, 30))


@endpoint("GET", "/activity", summary="Activity per day", tag="Body", query=Range, response=list[ActivityDay])
def activity(uid, session, q: Range):
    """Steps, active calories, Garmin stress and resting heart rate. Default last 30 days."""
    with session_scope() as s:
        return queries.activity(s, *_span(q, 30))


@endpoint("GET", "/workouts", summary="Workouts from Oura and Garmin", tag="Body", query=Range, response=list[Workout])
def workouts(uid, session, q: Range):
    with session_scope() as s:
        return queries.workouts(s, *_span(q, 30))


@endpoint("GET", "/body", summary="Weight, body composition and fitness", tag="Body", query=Range, response=BodyAndFitness)
def body(uid, session, q: Range):
    """Weight and body fat (Garmin scale), VO2 max and HRV. Default last 180 days."""
    a, b = _span(q, 180)
    with session_scope() as s:
        return {"weight": queries.weight(s, a, b), "fitness": queries.fitness(s, a, b)}


@endpoint("GET", "/blood-pressure", summary="Blood pressure readings", tag="Body", query=Range, response=list[BloodPressureReading])
def blood_pressure(uid, session, q: Range):
    """Default the last 365 days."""
    with session_scope() as s:
        return queries.blood_pressure(s, *_span(q, 365))


@endpoint("POST", "/blood-pressure", summary="Add blood pressure readings", tag="Body", body=BPIn, response=BPAdded)
def add_blood_pressure(uid, session, body: BPIn):
    """Each reading is checked; invalid ones come back in `rejected`, and one at the time of a stored reading is skipped.
    With dry_run nothing is saved."""
    from healthsync import vitals

    with session_scope() as s:
        return vitals.add_and_log(s, [r.model_dump() for r in body.readings], dry_run=body.dry_run, kind="bp_app")


@endpoint("GET", "/doses", summary="Logged medication doses, newest first", tag="Doses", query=DosesQuery, response=list[Dose])
def doses(uid, session, q: DosesQuery):
    with session_scope() as s:
        rows = queries.doses(s, q.start, q.end, q.drug)
    return list(reversed(rows))[: q.limit]


@endpoint("POST", "/doses", summary="Log a dose", tag="Doses", body=DoseIn, response=DoseLogged)
def log_dose(uid, session, body: DoseIn):
    """Brand and generic names are stored under one name. If the same drug was logged within 6 hours nothing is
    added and duplicate is true."""
    try:
        with session_scope() as s:
            when = _on_phone_clock(body.model_dump())["when"]
            if body.timezone and when.tzinfo is not None:
                when = when.astimezone(timefmt.tz())
            when = when.replace(tzinfo=None)
            return queries.log_dose(s, body.drug, when, body.dose_mg, body.note, "app")
    except ValueError as exc:
        raise ApiError(400, "invalid", str(exc)) from None


@endpoint("GET", "/doses/status", summary="Countdown and reminders for each scheduled drug", tag="Doses",
          response=DoseStatus)
def dose_status(uid, session):
    """For each active schedule, the last dose, when the next is due, the state (ok, due or overdue), seconds since and
    until, and the reminders to schedule on the phone. The next due time counts from the last logged dose."""
    with session_scope() as s:
        return schedules.status(s)


@endpoint("GET", "/schedules", summary="Medication schedules", tag="Doses", response=list[Schedule])
def list_schedules(uid, session):
    with session_scope() as s:
        return schedules.list_schedules(s)


@endpoint("GET", "/schedules/suggestions", summary="Schedules suggested from dose history", tag="Doses",
          response=list[ScheduleSuggestion])
def schedule_suggestions(uid, session):
    """A drug is suggested once it has at least 3 doses whose gaps are regular: daily, every N days or weekly, at the
    usual time of day and dose."""
    with session_scope() as s:
        return schedules.suggestions(s)


def _schedule_id(value: str) -> int:
    if not value.isdigit():
        raise ApiError(404, "not_found", "No such schedule.")
    return int(value)


def _schedule_call(fn, *args, **fields):
    try:
        with session_scope() as s:
            result = fn(s, *args, **fields)
    except schedules.ScheduleError as exc:
        raise ApiError(400, "invalid", str(exc)) from None
    if not result:
        raise ApiError(404, "not_found", "No such schedule.")
    return result


@endpoint("POST", "/schedules", summary="Add a medication schedule", tag="Doses", body=ScheduleIn, response=Schedule,
          status=201)
def create_schedule(uid, session, body: ScheduleIn):
    """One schedule per drug. The name is stored the way doses are, so brand and generic names match."""
    return _schedule_call(schedules.create, **body.model_dump())


@endpoint("PATCH", "/schedules/{schedule_id}", summary="Change a medication schedule", tag="Doses", body=SchedulePatch,
          response=Schedule, errors=[404])
def update_schedule(schedule_id: str, uid, session, body: SchedulePatch):
    """Send only the fields to change. overdue_after_hours null turns the overdue reminder off."""
    return _schedule_call(schedules.update, _schedule_id(schedule_id), **body.model_dump(exclude_unset=True))


@endpoint("DELETE", "/schedules/{schedule_id}", summary="Delete a medication schedule", tag="Doses", response=Message,
          errors=[404])
def delete_schedule(schedule_id: str, uid, session):
    """Logged doses are kept."""
    _schedule_call(schedules.delete, _schedule_id(schedule_id))
    return {"message": "Schedule deleted. Logged doses are kept."}


@endpoint("GET", "/labs", summary="Lab results", tag="Labs", query=LabsQuery, response=list[LabResultRow])
def lab_results(uid, session, q: LabsQuery):
    """Oldest first, optionally filtered by analyte name (e.g. A1c, LDL)."""
    with session_scope() as s:
        return queries.labs(s, q.analyte)


@endpoint("POST", "/labs", summary="Add lab results", tag="Labs", body=LabsIn, response=LabsAdded)
def add_labs(uid, session, body: LabsIn):
    """One row per analyte per collection date. Invalid rows come back in `rejected`; results already stored are
    skipped. With dry_run nothing is saved."""
    from healthsync import labs

    with session_scope() as s:
        return labs.add_and_log(s, [r.model_dump() for r in body.results], dry_run=body.dry_run, kind="labs_app")


@endpoint("GET", "/labs/guide", summary="The lab extraction prompt", tag="Labs", produces="text/markdown")
def lab_guide(uid, session):
    """The prompt to give Claude with lab reports, so it writes a CSV to upload. Same as the web download."""
    from healthsync import labs

    return current_app.response_class(labs.guide("csv"), mimetype="text/markdown",
                                      headers={"Content-Disposition": "attachment; filename=healthsync-lab-prompt.md"})


# ---------------------------------------------------------------- samples from the phone


@endpoint("POST", "/ingest", summary="Send health samples from Apple Health or Health Connect", tag="Ingest",
          body=ingest.IngestIn, response=ingest.IngestResult, max_body=ingest.MAX_BYTES, errors=[413])
def ingest_samples(uid, session, body: ingest.IngestIn):
    """A batch of up to 2,000 samples from one platform, at most 5 MB. Each sample is checked on its own. Unknown
    types and bad values come back in `rejected`, and the rest are stored. Units are converted (mmol/L to mg/dL, kg to
    lb, kJ to kcal). A sample whose external_id is already stored counts as a duplicate, so re-sending is safe.
    Glucose and blood pressure join the CGM and blood pressure data. The daily series prefer Oura and Garmin and use
    the phone for days they miss. See docs/api.md for every type and unit."""
    with session_scope() as s:
        return ingest.ingest(s, body.platform, [x.model_dump() for x in body.samples], body.app_version,
                             request.content_length)


# ---------------------------------------------------------------- uploads


@endpoint("GET", "/uploads", summary="Upload history", tag="Uploads", query=UploadsQuery, response=UploadsPage)
def upload_history(uid, session, q: UploadsQuery):
    """Newest first, failures included, with what each kind of file is."""
    with session_scope() as s:
        rows = queries.upload_history(s, q.limit)
        fresh = queries.glucose_freshness(s)
    return {"uploads": rows, "kinds": uploads.KINDS, "log_kinds": uploads.log_kinds(), "max_mb": uploads.MAX_UPLOAD_MB,
            "latest_glucose_reading": fresh["latest_reading"], "last_clarity_upload": fresh["last_upload"]}


@endpoint("POST", "/uploads", summary="Upload a Clarity CSV or PDF, or a lab results CSV", tag="Uploads", response=UploadResult,
          multipart={"file": "The file", "kind": "auto (detect from the file), clarity_csv, clarity_pdf or labs_csv"},
          errors=[413])
def upload(uid, session):
    """The same import as the web Upload page. The type is checked against the file, the attempt is logged, and after a
    Clarity upload meals are grouped into foods. ok is false when the import failed, and message says why."""
    f = request.files.get("file")
    if not f or not f.filename:
        raise ApiError(400, "invalid_request", "Send the file as multipart/form-data in the field named file.")
    ok, message = uploads.handle_upload(f.filename, f.save, request.form.get("kind") or "auto")
    with session_scope() as s:
        latest = queries.upload_history(s, 1)
    return {"ok": ok, "message": message, "upload": latest[0] if latest else None}


# ---------------------------------------------------------------- connections


@endpoint("GET", "/connections", summary="Oura, Garmin and AI assistant connections", tag="Connections", response=Connections)
def connections_status(uid, session):
    with session_scope() as s:
        return connections.overview(s)


@endpoint("POST", "/connections/oura/start", summary="Start connecting Oura", tag="Connections", response=UrlOut)
def oura_start(uid, session):
    """Open the returned URL in an in-app browser (an auth session that returns to healthsync://oura/callback).
    After the person approves, Oura sends the browser to this server, which stores nothing and sends it on to
    healthsync://oura/callback?code=...&state=... . The app then calls /connections/oura/finish with both.
    The sign-in works once, for 15 minutes, and only for the session that started it."""
    return {"url": connections.oura_start_for_app(session)}


class OuraFinish(Strict):
    code: str
    state: str


@endpoint("POST", "/connections/oura/finish", summary="Finish connecting Oura", tag="Connections", body=OuraFinish,
          response=Message)
def oura_finish(uid, session, body: OuraFinish):
    """With the code and state from healthsync://oura/callback. The state must be unexpired, unused and started by this
    same signed-in session; it is used up before the code is exchanged."""
    try:
        return {"message": connections.oura_finish_for_app(body.code, body.state, session)}
    except connections.OuraStateError as exc:
        raise ApiError(400, "invalid_state", str(exc)) from None


@endpoint("POST", "/connections/strava/start", summary="Start connecting Strava", tag="Connections", response=UrlOut)
def strava_start(uid, session):
    """Like /connections/oura/start, returning to healthsync://strava/callback. Refused with 403 when Strava is not
    available to this account (`strava_available` in /connections)."""
    return {"url": connections.strava_start_for_app(session)}


@endpoint("POST", "/connections/strava/finish", summary="Finish connecting Strava", tag="Connections", body=OuraFinish,
          response=Message)
def strava_finish(uid, session, body: OuraFinish):
    """With the code and state from healthsync://strava/callback. The state must be unexpired, unused and started by
    this same signed-in session. If Strava refuses the code the answer is 400 `invalid_state` with a plain message."""
    try:
        return {"message": connections.strava_finish_for_app(body.code, body.state, session)}
    except connections.StravaStateError as exc:
        raise ApiError(400, "invalid_state", str(exc)) from None


@endpoint("DELETE", "/connections/strava", summary="Disconnect Strava and remove its workouts", tag="Connections",
          response=Message)
def strava_disconnect(uid, session):
    """Deletes the token and every Strava workout of this account, even if Strava cannot be told."""
    return {"message": connections.strava_disconnect()}


@endpoint("PUT", "/connections/garmin/key", summary="Save the Garmin personal API key", tag="Connections", body=GarminKeyIn,
          response=Message)
def garmin_key(uid, session, body: GarminKeyIn):
    try:
        return {"message": connections.save_garmin_key(body.key)}
    except ValueError as exc:
        raise ApiError(400, "invalid", str(exc)) from None


@endpoint("POST", "/connections/garmin-bp/start", summary="Sign in to Garmin Connect for blood pressure", tag="Connections",
          body=GarminLogin, response=GarminLoginResult)
def garmin_bp_start(uid, session, body: GarminLogin):
    """When status is needs_code, Garmin has sent a one-time code. Send it to /connections/garmin-bp/code within 10 minutes."""
    from healthsync.collectors import garmin_bp

    try:
        status_, message = connections.garmin_bp_start(body.email, body.password)
    except garmin_bp.LoginError as exc:
        raise ApiError(400, "garmin_login_failed", str(exc)) from None
    return {"status": status_, "message": message}


@endpoint("POST", "/connections/garmin-bp/code", summary="Finish the Garmin sign-in with its one-time code", tag="Connections",
          body=CodeIn, response=Message)
def garmin_bp_code(uid, session, body: CodeIn):
    from healthsync.collectors import garmin_bp

    try:
        return {"message": connections.garmin_bp_finish(body.code)}
    except garmin_bp.LoginError as exc:
        raise ApiError(400, "garmin_login_failed", str(exc)) from None


@endpoint("POST", "/connections/garmin-bp/cancel", summary="Cancel a Garmin sign-in waiting for its code", tag="Connections",
          response=Message)
def garmin_bp_cancel(uid, session):
    connections.garmin_bp_cancel()
    return {"message": "Garmin sign-in cancelled."}


@endpoint("DELETE", "/connections/garmin-bp", summary="Sign out of Garmin Connect", tag="Connections", response=Message)
def garmin_bp_disconnect(uid, session):
    return {"message": connections.garmin_bp_disconnect()}


@endpoint("POST", "/connections/libre/start", summary="Connect FreeStyle Libre with a LibreLinkUp account", tag="Connections",
          body=LibreLogin, response=Message)
def libre_start(uid, session, body: LibreLogin):
    """The LibreLinkUp account must follow exactly one person, the one signing in. The first sync starts at once."""
    from healthsync.collectors import libre
    from healthsync.security import client_ip

    ip = client_ip(request.headers.get("X-Forwarded-For"), request.remote_addr)
    try:
        return {"message": connections.libre_start(body.email, body.password, ip)}
    except libre.LoginError as exc:
        raise ApiError(400, "libre_login_failed", str(exc)) from None


@endpoint("DELETE", "/connections/libre", summary="Disconnect FreeStyle Libre", tag="Connections", response=Message)
def libre_disconnect(uid, session):
    """Readings already stored stay."""
    return {"message": connections.libre_disconnect()}


# ---------------------------------------------------------------- admin


@endpoint("GET", "/admin/users", summary="Every account", tag="Admin", auth="admin", response=list[AdminUser], errors=[403])
def admin_users(uid, session):
    """Owners change roles and manage anyone; admins invite people and manage members. Nobody sees another
    person's health data."""
    me = accounts.get(uid)
    return [_admin_user(me, u) for u in accounts.all_users()]


@endpoint("PUT", "/admin/users/{user_id}/role", summary="Change an account's role", tag="Admin", auth="admin", body=RoleIn,
          response=AdminUser, errors=[403, 404])
def admin_set_role(user_id: str, uid, session, body: RoleIn):
    """Owners only. There is always at least one active owner."""
    target = _user_id(user_id)
    accounts.set_role(uid, target, body.role)
    return _admin_user(accounts.get(uid), accounts.get(target))


@endpoint("POST", "/admin/users/{user_id}/dormant", summary="Make an account dormant", tag="Admin", auth="admin",
          response=AdminUser, errors=[403, 404])
def admin_make_dormant(user_id: str, uid, session):
    """The account cannot sign in, sync or use Claude, and every sign-in ends. Its data is kept."""
    target = _user_id(user_id)
    accounts.set_dormant(uid, target, True)
    return _admin_user(accounts.get(uid), accounts.get(target))


@endpoint("POST", "/admin/users/{user_id}/reactivate", summary="Reactivate a dormant account", tag="Admin", auth="admin",
          response=AdminUser, errors=[403, 404])
def admin_reactivate(user_id: str, uid, session):
    target = _user_id(user_id)
    accounts.set_dormant(uid, target, False)
    return _admin_user(accounts.get(uid), accounts.get(target))


@endpoint("POST", "/admin/users/{user_id}/delete", summary="Delete another account and all its data", tag="Admin",
          auth="admin", body=ConfirmEmail, response=Message, errors=[403, 404])
def admin_delete_user(user_id: str, uid, session, body: ConfirmEmail):
    """Needs the account's email typed to confirm. Cannot be undone."""
    accounts.admin_delete(uid, _user_id(user_id), body.email)
    return {"message": "Account and its data deleted."}


@endpoint("GET", "/admin/events", summary="The account log", tag="Admin", auth="admin", response=list[AccountEvent], errors=[403])
def admin_events(uid, session):
    """Role changes, dormant and reactivated accounts, deletions and reset links, newest first."""
    return [{"at": e.at, "actor_email": e.actor_email, "action": e.action, "detail": e.detail, "target_email": e.target_email}
            for e in accounts.recent_events()]


@endpoint("GET", "/admin/invites", summary="Invites not yet used", tag="Admin", auth="admin", response=list[PendingInvite],
          errors=[403])
def admin_invites(uid, session):
    return [{"id": i.token_hash, "email": i.email or "", "expires": datetime.fromtimestamp(i.expires_at).astimezone()}
            for i in accounts.pending_invites()]


@endpoint("POST", "/admin/invites", summary="Create an invite link", tag="Admin", auth="admin", body=InviteIn, response=LinkOut,
          status=201, errors=[403])
def admin_invite(uid, session, body: InviteIn):
    """Emailed when an email is given and mail is set up; otherwise `link` is shown once to copy. Works once, for 7 days."""
    sent = accounts.issue_invite(uid, body.email, lambda t: _link("signup", t))
    return {"sent_to": sent["sent_to"], "link": sent["link"]}


@endpoint("DELETE", "/admin/invites/{invite_id}", summary="Cancel an invite", tag="Admin", auth="admin", response=Message,
          errors=[403])
def admin_revoke_invite(invite_id: str, uid, session):
    accounts.revoke_invite(invite_id)
    return {"message": "Invite cancelled."}


@endpoint("POST", "/admin/users/{user_id}/reset-link", summary="Create a password reset link", tag="Admin", auth="admin",
          response=LinkOut, status=201, errors=[403])
def admin_reset_link(user_id: str, uid, session):
    """Emailed when mail is set up; otherwise `link` is shown once to copy. Works once, for 1 hour when emailed and 24 hours when shown to copy."""
    sent = accounts.issue_reset_link(uid, _user_id(user_id), lambda t: _link("reset_password", t))
    return {"sent_to": sent["sent_to"], "link": sent["link"]}


@endpoint("POST", "/admin/users/{user_id}/passkeys/remove", summary="Remove all of an account's passkeys", tag="Admin",
          auth="admin", response=Message, errors=[403])
def admin_remove_passkeys(user_id: str, uid, session):
    """For someone locked out. Turns their password sign-in on, signs their browsers out and emails them. Their passkeys are never shown."""
    n = accounts.admin_remove_passkeys(uid, _user_id(user_id))
    return {"message": f"Removed {n} passkey{'s' if n != 1 else ''}. Password sign-in is on."}


@endpoint("POST", "/admin/users/{user_id}/password-signin", summary="Turn an account's password sign-in back on", tag="Admin",
          auth="admin", response=Message, errors=[403])
def admin_password_signin(user_id: str, uid, session):
    """Their passkeys stay. Signs their browsers out and emails them."""
    accounts.admin_password_signin_on(uid, _user_id(user_id))
    return {"message": "Password sign-in turned on."}


# Endpoints kept in their own modules. Importing one declares its endpoints.
from healthsync.web import visit_reports_api  # noqa: E402, F401

# ---------------------------------------------------------------- OpenAPI


def _is_model(tp) -> bool:
    return isinstance(tp, type) and issubclass(tp, BaseModel)


def openapi() -> dict:
    """The OpenAPI 3.1 document for every endpoint above, built from the registry and the models."""
    from pydantic.json_schema import models_json_schema

    models: dict[str, type[BaseModel]] = {"ErrorBody": ErrorBody}

    def remember(tp) -> None:
        if _is_model(tp):
            models[tp.__name__] = tp
        else:  # a list or a union
            for a in typing.get_args(tp):
                remember(a)

    for r in ROUTES:
        remember(r.body)
        remember(r.response)
    _, top = models_json_schema([(m, "validation") for m in models.values()], ref_template="#/components/schemas/{model}")
    schemas = top.get("$defs", {})

    def schema_of(tp) -> dict:
        if tp is None or tp is dict:
            return {"type": "object"}
        if _is_model(tp):
            return {"$ref": f"#/components/schemas/{tp.__name__}"}
        if typing.get_origin(tp) is list:
            (inner,) = typing.get_args(tp) or (dict,)
            return {"type": "array", "items": schema_of(inner)}
        if typing.get_origin(tp) is types.UnionType:
            return {"anyOf": [schema_of(a) for a in typing.get_args(tp)]}
        return TypeAdapter(tp).json_schema(ref_template="#/components/schemas/{model}")

    def err(desc: str) -> dict:
        return {"description": desc, "content": {"application/json": {"schema": {"$ref": "#/components/schemas/ErrorBody"}}}}

    paths: dict[str, dict] = {}
    for r in ROUTES:
        op: dict[str, Any] = {"operationId": r.name, "summary": r.summary, "tags": [r.tag]}
        if r.description:
            op["description"] = " ".join(r.description.split())
        params = [{"name": n, "in": "path", "required": True, "schema": {"type": "string"}} for n in re.findall(r"\{(\w+)\}", r.path)]
        if r.query is not None:
            qs = r.query.model_json_schema(ref_template="#/components/schemas/{model}")
            required = set(qs.get("required", []))
            for name, prop in qs.get("properties", {}).items():
                prop = dict(prop)
                desc = prop.pop("description", None)
                prop.pop("title", None)
                p = {"name": name, "in": "query", "required": name in required, "schema": prop}
                if desc:
                    p["description"] = desc
                params.append(p)
        if params:
            op["parameters"] = params
        if r.body is not None:
            op["requestBody"] = {"required": True, "content": {"application/json": {"schema": schema_of(r.body)}}}
        elif r.multipart:
            op["requestBody"] = {"required": True, "content": {"multipart/form-data": {"schema": {
                "type": "object", "required": ["file"],
                "properties": {"file": {"type": "string", "format": "binary", "description": r.multipart["file"]},
                               "kind": {"type": "string", "enum": ["auto", *uploads.KINDS], "default": "auto",
                                        "description": r.multipart["kind"]}}}}}}
        if r.produces:
            ok = {"description": "OK", "content": {r.produces: {"schema": {"type": "string", "format": "binary"}
                                                                if r.produces in ("application/zip", "application/pdf") else {"type": "string"}}}}
        else:
            ok = {"description": "OK", "content": {"application/json": {"schema": schema_of(r.response)}}}
        responses = {str(r.status): ok}
        if r.body is not None or r.query is not None or r.multipart:
            responses["400"] = err("The request is not valid; message says why")
        if r.auth != "none":
            responses["401"] = err("Missing, expired or wrong access token")
            op["security"] = [{"oauth2": ["health"]}]
        else:
            op["security"] = []
        for code in r.errors:
            limit = f"{r.max_body // (1024 * 1024)} MB" if r.max_body else f"{uploads.MAX_UPLOAD_MB} MB"
            responses[str(code)] = err({403: "Admins only", 404: "Not found", 410: "Expired or already used",
                                        413: f"Larger than {limit}", 429: "Too many requests",
                                        502: "Anthropic could not answer", 504: "Anthropic took too long"}.get(code, "Error"))
        op["responses"] = responses
        paths.setdefault(PREFIX + r.path, {})[r.method.lower()] = op

    return {
        "openapi": "3.1.0",
        "info": {
            "title": "healthsync API",
            "version": "1",
            "description": "JSON API for the healthsync app. Sign in with OAuth 2.1, authorization code with PKCE (S256), "
                           "as the public client healthsync-app with resource {PUBLIC_URL}/api/v1, and send the access token "
                           "as a Bearer token. Errors are {\"error\": {\"code\", \"message\"}}. See docs/api.md.",
        },
        "servers": [{"url": "/"}],
        "tags": [{"name": t} for t in dict.fromkeys(r.tag for r in ROUTES)],
        "paths": paths,
        "components": {
            "schemas": dict(sorted(schemas.items())),
            "securitySchemes": {"oauth2": {"type": "oauth2", "flows": {"authorizationCode": {
                "authorizationUrl": "/authorize", "tokenUrl": "/token", "refreshUrl": "/token",
                "scopes": {"health": "Read and change your healthsync data"}}}}},
        },
    }


def openapi_text() -> str:
    """The OpenAPI document as committed in apps/api/openapi.json."""
    import json

    return json.dumps(openapi(), indent=2, ensure_ascii=False) + "\n"


_LOOPBACK_ORIGIN = re.compile(r"^http://(localhost|127\.0\.0\.1)(:\d+)?$")


@bp.after_request
def dev_cors(resp):
    """Let the app's web build in development (Expo on a localhost port) call the API. The
    production web build is served from this origin and needs nothing. Safe because the API reads
    only bearer tokens, never cookies."""
    origin = request.headers.get("Origin", "")
    if _LOOPBACK_ORIGIN.match(origin):
        resp.headers["Access-Control-Allow-Origin"] = origin
        resp.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
        resp.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, PATCH, DELETE, OPTIONS"
        resp.headers["Access-Control-Max-Age"] = "600"
        resp.headers.add("Vary", "Origin")
    return resp


@bp.get("/openapi.json")
def openapi_json():
    return current_app.response_class(openapi_text(), mimetype="application/json")


@bp.route("/<path:anything>", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
def not_found(anything: str):
    return error_response(404, "not_found", "No such API endpoint.")


@bp.errorhandler(Exception)
def unexpected(exc: Exception):
    from werkzeug.exceptions import HTTPException

    if isinstance(exc, HTTPException):
        return error_response(exc.code or 500, (exc.name or "error").lower().replace(" ", "_"), exc.description or exc.name)
    current_app.logger.exception("API error")
    return error_response(500, "server_error", "Something went wrong on the server.")
