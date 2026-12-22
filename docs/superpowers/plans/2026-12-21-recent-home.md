# Recent view on Home Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Home opens on a Today, 3 days, Week switch with Glucose, Sleep, Activity and Meals cards (each a ladder of Today, 3, 7 and 30 days), and each card opens a full-screen zoomable timeline.

**Architecture:** Two new read functions in a new module `src/healthsync/recent.py` (`recent_view` for the cards, `timeline` for the zoomable chart), built on the helpers in `queries.py`, exposed as `GET /api/v1/recent` and `GET /api/v1/timeline`. The app rebuilds `HomeScreen` around `/recent` and adds a `/timeline/[card]` route with a gesture-driven time chart built on the existing `Plot` frame.

**Tech Stack:** Python 3.12, Flask, pydantic, SQLAlchemy; Expo SDK 58, React Native, TypeScript, react-native-svg, react-native-gesture-handler 3.3, react-native-reanimated 4.7, jest with @testing-library/react-native.

**Spec:** `docs/superpowers/specs/2026-12-21-recent-home-design.md` (read it, including "Decisions made after the builder check").

## Global Constraints

- The repo is public. Tests use made-up data only. No names, hostnames, health values or account ids in code, tests or commits.
- Now and today are the user's local time, `timefmt.now_local()` with the tzinfo dropped. Readings, meals and phone samples are stored as naive local wall-clock time.
- Sources follow `queries.SOURCE_PRIORITY` through the existing queries (`sleep_recovery`, `steps`, `meal_days`, `workouts`, `_readings`). No new priority rules.
- 30 days (the usual) is the 30 complete days ending yesterday (30 nights ending last night for sleep).
- Steady bands: glucose time in range 2 points; sleep 0.25 h; steps 7% of the usual; meals kcal 10% of the usual.
- Coverage: a glucose Today cell needs at least 12 readings; a 3, 7 or 30 day glucose cell needs readings on at least half its days. Otherwise the cell value is null and shows "–" (an en dash).
- Steps by-this-time usual needs at least 7 baseline days with phone steps; meals by-this-time usual needs at least 5 baseline days with a logged meal; any verdict needs at least 3 baseline days or nights.
- Timeline spans: end after start, at most 31 local calendar days. Up to 3 days (72 hours) inclusive is `raw` resolution, longer is `hour` resolution.
- `/recent` answers within 1 second on production data (checked in Task 8).
- Writing style for every UI string and doc: no colons or double hyphens used as dashes.
- After any API change: `.venv/bin/healthsync openapi`, then in `apps/app` `npm run api:types`. Commit both generated files.
- App version 0.7.0.
- Commits end with the two trailer lines:
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and
  `Claude-Session: https://claude.ai/code/session_014nacBmyvH6LS9wZt8Dgvbh`.

## Review Focus

- Early morning before the 8 am sync: no sleep row for today yet. The Sleep card must say "Waiting for last night" and give no verdict, not compare an empty night (Task 1 test `test_sleep_waiting_before_sync`).
- A person with Garmin steps but no phone samples: the Today activity cell shows the Garmin total with no verdict, never "worse" (Task 2 test `test_steps_without_phone_samples_has_no_verdict`).
- Midnight to 1 am: almost no glucose readings yet today. Below 12 readings the Today glucose cell is null, not 0% or 100% (Task 1 test `test_glucose_today_needs_twelve_readings`).
- A pan that asks for an end in the future or a span over 31 days must answer 400, and the app must clamp before asking (Task 4 test `test_timeline_rejects_long_and_backwards_spans`, Task 7 test `clamps the window to now and 31 days`).
- Dark mode and large text on the new cards and chart: colors come from `useTheme()` and `useChartPalette()`, text sizes from the existing `AppText` variants and `useChartTextSize()` (Task 6 and Task 7 reviews).

---

### Task 1: Glucose and Sleep cards (server)

**Files:**
- Create: `src/healthsync/recent.py`
- Test: `tests/test_recent.py`

**Interfaces:**
- Produces:
  - `WINDOWS = ("today", "3d", "7d")`, `HEADLINE = {"today": 0, "3d": 1, "7d": 2}`.
  - `glucose_card(session, window: str, now: datetime) -> dict` and `sleep_card(session, window: str, now: datetime) -> dict`.
  - Card dict shape, used by every later task:
    ```python
    {"key": "glucose", "title": "Glucose",
     "cells": [{"label": str, "value": float | None, "display": str, "note": str}] * 4,
     "headline": int,                     # HEADLINE[window]
     "verdict": "better" | "worse" | "usual" | "more" | "less" | None,
     "verdict_text": str,                 # "better", "worse", "usual", "more than usual", "less than usual", or ""
     "footnote": str,
     "series": [[str, float]]}            # glucose: today's readings [iso minute, mg/dL]; sleep: last 7 nights [day, hours]
    ```
  - Helper `_verdict(value, usual, steady, better: str, rel: bool = False, zone: str | None = None) -> str | None`, `better` one of "up", "range", "neutral" ("neutral" gives "more", "less" or "usual").

- [ ] **Step 1: Write the failing tests** in `tests/test_recent.py`, seeding rows directly with `session_scope()` under the `db` fixture (made-up values). Use `NOW = datetime(2026, 12, 21, 13, 40)`.

```python
def test_glucose_ladder_and_verdict(db):
    # 30 baseline days at 80% in range (4 of every 5 readings at 100, 1 at 180), today all at 100.
    seed_glucose(days=31, today_until=NOW)
    c = recent.glucose_card(s, "today", NOW)
    assert [x["label"] for x in c["cells"]] == ["Today", "3 days", "7 days", "30 days"]
    assert c["cells"][0]["value"] == 100.0 and c["cells"][0]["display"] == "100%" and c["cells"][0]["note"] == "in range"
    assert c["cells"][3]["value"] == 80.0 and c["cells"][3]["note"] == "usual"
    assert c["headline"] == 0 and c["verdict"] == "better"
    assert c["footnote"] == "As of 1:35 pm"          # time of the latest reading
    assert c["series"][-1][0] == "2026-12-21T13:35"

def test_glucose_today_needs_twelve_readings(db):
    seed_glucose(days=31, today_until=datetime(2026, 12, 21, 0, 50))   # 11 readings today
    c = recent.glucose_card(s, "today", datetime(2026, 12, 21, 0, 55))
    assert c["cells"][0]["value"] is None and c["cells"][0]["display"] == "–" and c["verdict"] is None

def test_glucose_window_needs_half_its_days(db):
    seed_glucose(days=2, today_until=NOW)   # readings on 2 of the last 7 days
    assert recent.glucose_card(s, "7d", NOW)["cells"][2]["value"] is None

def test_sleep_ladder_uses_nights(db):
    seed_oura_nights(last_night=6.67, earlier=7.33, nights=31)
    c = recent.sleep_card(s, "today", NOW)
    assert [x["label"] for x in c["cells"]] == ["Last night", "3 nights", "7 nights", "30 nights"]
    assert c["cells"][0]["display"] == "6 h 40 m"
    assert c["verdict"] == "worse"         # further from 7 to 9 h than the usual
    assert c["footnote"].startswith("From Oura")

def test_sleep_waiting_before_sync(db):
    seed_oura_nights(last_night=None, earlier=7.33, nights=31)   # no row for today yet
    c = recent.sleep_card(s, "today", datetime(2026, 12, 21, 7, 30))
    assert c["cells"][0]["value"] is None and c["verdict"] is None
    assert c["footnote"] == "Waiting for last night"

def test_week_moves_the_headline(db):
    seed_glucose(days=31, today_until=NOW)
    assert recent.glucose_card(s, "7d", NOW)["headline"] == 2
```

Seed helpers live in the test file: `seed_glucose` adds a `GlucoseReading` every 5 minutes; `seed_oura_nights` uses `db.upsert.upsert_raw` with Oura `sleep` rows (`type` "long_sleep", `total_sleep_duration` seconds) and calls `set_profile(sex="male", birth_date="1980-01-01", height_cm=180)` so the sleep zone exists.

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_recent.py -q`
Expected: FAIL, `ModuleNotFoundError: healthsync.recent`.

- [ ] **Step 3: Implement `glucose_card` and `sleep_card` in `src/healthsync/recent.py`**

Glucose values are time in range 70 to 140 (`queries.glucose_stats_from(...)["time_70_140_pct"]`) over readings from `queries._readings`. Windows: Today is midnight to now; 3 and 7 days start at midnight 2 and 6 days ago and end now; 30 days is the 30 complete days ending yesterday. Sleep reads `queries.sleep_recovery(session, today - 31 days, today)`, `sleep_hours`; the footnote names the winning `source` ("From Oura", "From Garmin", "From your phone") and the time of the source's last sync from `queries.sync_status` ("From Oura, synced 8:01 am"). Sleep verdict judges toward the healthy range with `queries._distance_to_good("sleep_hours", v)`, as `home_highlights` does. Displays: glucose "94%", sleep "6 h 40 m". Times in text are "1:35 pm" style (lower-case am and pm, no leading zero).

- [ ] **Step 4: Run them to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_recent.py -q && .venv/bin/ruff check src tests`
Expected: all pass, ruff clean.

- [ ] **Step 5: Commit** `src/healthsync/recent.py tests/test_recent.py` as "Recent view: glucose and sleep cards".

### Task 2: Activity and Meals cards, by-this-time usual (server)

**Files:**
- Modify: `src/healthsync/recent.py`
- Test: `tests/test_recent.py`

**Interfaces:**
- Consumes: the card shape and `_verdict` from Task 1.
- Produces: `activity_card(session, window, now) -> dict`, `meals_card(session, window, now) -> dict`, and `_usual_by_time(totals_by_day: dict[date, list[tuple[datetime, float]]], at: time) -> float | None` (mean over days of the running total up to `at`).

- [ ] **Step 1: Write the failing tests**

```python
def test_steps_compared_by_this_time(db):
    # phone steps: 30 baseline days of 300 steps an hour from 7 am, today 400 an hour from 7 am
    seed_phone_steps(days=30, per_hour=300, today_per_hour=400, until=NOW)
    c = recent.activity_card(s, "today", NOW)
    assert c["cells"][0]["display"] == "2,800" and c["cells"][0]["note"] == "usual 2,100 by 1:40 pm"
    assert c["verdict"] == "better"
    assert c["cells"][1]["note"] == "a day"     # 3 complete days ending yesterday

def test_steps_without_phone_samples_has_no_verdict(db):
    seed_garmin_steps(days=31, steps=9000)      # steps_daily rows, today included
    c = recent.activity_card(s, "today", NOW)
    assert c["cells"][0]["display"] == "9,000" and c["verdict"] is None

def test_steps_by_time_needs_seven_days(db):
    seed_phone_steps(days=5, per_hour=300, today_per_hour=400, until=NOW)
    assert recent.activity_card(s, "today", NOW)["verdict"] is None

def test_activity_footnote_lists_todays_workouts(db):
    seed_phone_workout(start=datetime(2026, 12, 21, 10, 30), minutes=52, activity="running")
    assert "1 workout today" in recent.activity_card(s, "today", NOW)["footnote"]

def test_meals_today_against_usual_by_time(db):
    seed_meals(days=10, per_day=[(8, 500), (13, 700), (19, 900)], today=[(8, 500), (12, 600)])
    c = recent.meals_card(s, "today", NOW)
    assert c["cells"][0]["display"] == "1,100 kcal" and c["cells"][0]["note"] == "2 meals"
    assert c["verdict"] == "usual"              # 1,100 against 1,200 by 1:40 pm is within 10%
    assert c["cells"][3]["note"] == "usual"

def test_no_meals_yet(db):
    seed_meals(days=10, per_day=[(8, 500)], today=[])
    c = recent.meals_card(s, "today", datetime(2026, 12, 21, 7, 0))
    assert c["cells"][0]["display"] == "No meals yet" and c["verdict"] is None

def test_meals_week_is_neutral(db):
    seed_meals(days=40, per_day=[(8, 1000), (13, 1000)], today=[], last_week_per_day=[(8, 1500), (13, 1500)])
    c = recent.meals_card(s, "7d", NOW)
    assert c["verdict"] == "more" and c["verdict_text"] == "more than usual"
```

`seed_meals` adds `HealthEvent(kind="meal", source="app", est_kcal=...)` rows. The biggest rise footnote is covered when glucose exists: `test_meals_footnote_names_the_biggest_rise` seeds glucose and one meal and asserts `"Biggest rise today"` in the footnote.

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_recent.py -q`
Expected: the new tests FAIL with `AttributeError` for `activity_card` and `meals_card`.

- [ ] **Step 3: Implement**

Today's phone steps and the by-this-time usual come from `queries._phone` step rows, summed per (platform, day, source_app, device) with the largest kept, as `_phone_totals` does, but cut at the clock time `now.time()` on each baseline day. When there are no phone steps today, the Today cell is today's row from `queries.steps` (Garmin) with no verdict. 3, 7 and 30 day cells are means of `queries.steps` over complete days ending yesterday. Meals use `queries.meal_days` for complete days with a logged meal and the meals' `ts` and `est_kcal` for the by-this-time usual; the biggest rise today comes from `queries.meal_responses` for today. Footnotes: "1 workout today, Running 52 min. Steps as of 1:35 pm" (activity, workouts from `queries.workouts` for today); "Biggest rise today, Bagel, +58 mg/dL" (meals; empty when no meal today has glucose).

- [ ] **Step 4: Run to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_recent.py -q && .venv/bin/ruff check src tests`
Expected: all pass.

- [ ] **Step 5: Commit** as "Recent view: activity and meals cards, compared by this time of day".

### Task 3: `recent_view`, summary, warning and `GET /api/v1/recent`

**Files:**
- Modify: `src/healthsync/recent.py`, `src/healthsync/web/api.py`, `src/healthsync/web/api_models.py`, `docs/api.md`, `CLAUDE.md` (Layout gains a `recent.py` line), `apps/api/openapi.json`, `apps/app/src/api/schema.ts`
- Test: `tests/test_recent.py`, `tests/test_api.py`

**Interfaces:**
- Consumes: the four card functions.
- Produces:
  - `recent_view(session, window: str = "today", now: datetime | None = None) -> dict` returning `{"window": str, "as_of": "2026-12-21T13:40", "summary": str, "warning": {"source": str, "text": str} | None, "cards": [glucose, sleep, activity, meals]}`. A window outside `WINDOWS` raises `ValueError`.
  - Pydantic models `RecentCell`, `RecentCard`, `RecentWarning`, `RecentView` and query model `RecentQuery(window: Literal["today", "3d", "7d"] = "today")`.
  - Endpoint `GET /api/v1/recent`, tag "Home", response `RecentView`.

- [ ] **Step 1: Write the failing tests**

```python
def test_summary_today_speaks_of_each_card(db):
    seed_everything_typical(today_better_glucose=True, short_last_night=True)
    v = recent.recent_view(s, "today", NOW)
    assert [c["key"] for c in v["cards"]] == ["glucose", "sleep", "activity", "meals"]
    assert v["summary"].startswith("Slept 6 h 40 m")
    assert "glucose" in v["summary"].lower() and ":" not in v["summary"] and "--" not in v["summary"]

def test_summary_week_speaks_of_the_week(db):
    seed_everything_typical()
    assert recent.recent_view(s, "7d", NOW)["summary"].startswith("This week")

def test_summary_without_data(db):
    assert recent.recent_view(s, "today", NOW)["summary"] == "Not enough recent data yet. Connect your devices and check back tomorrow."

def test_warning_only_when_a_source_is_failing(db):
    seed_sync_state("oura", last_success=NOW - timedelta(days=2))
    w = recent.recent_view(s, "today", NOW)["warning"]
    assert w["source"] == "oura" and w["text"] == "Oura has not synced since Dec 19. Open Connections to check it."
    seed_sync_state("oura", last_success=NOW - timedelta(hours=5))
    assert recent.recent_view(s, "today", NOW)["warning"] is None

def test_unknown_window(db):
    with pytest.raises(ValueError):
        recent.recent_view(s, "month", NOW)
```

In `tests/test_api.py`: `test_recent_endpoint` signs in as in the file's other tests, calls `GET /api/v1/recent?window=3d`, asserts 200 and four cards with headline 1; `GET /api/v1/recent?window=month` gives 400; and the existing other-user check covers `/recent` (add it to that test's path list).

The warning uses `queries.sync_status` with `queries.connection_health`; level "error" gives "<Label> needs fixing. Open Connections to check it."; level "stale" gives "<Label> has not synced since <Mon D>. Open Connections to check it."; the first such source in `sync_status` order wins.

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_recent.py tests/test_api.py -q -k "recent or summary or warning or window"`
Expected: FAIL.

- [ ] **Step 3: Implement** `recent_view`, the models, the endpoint (calls `recent.recent_view(s, q.window, timefmt.now_local().replace(tzinfo=None))` inside `session_scope()`, maps `ValueError` to 400 as other endpoints do), the `docs/api.md` section, the `CLAUDE.md` Layout line, then regenerate: `.venv/bin/healthsync openapi && (cd apps/app && npm run api:types)`.

- [ ] **Step 4: Run to verify they pass**

Run: `.venv/bin/python -m pytest -q && .venv/bin/ruff check src tests && (cd apps/app && npm run api:check)`
Expected: all pass.

- [ ] **Step 5: Commit** as "GET /api/v1/recent: the Home cards and summary".

### Task 4: `timeline` and `GET /api/v1/timeline`

**Files:**
- Modify: `src/healthsync/recent.py`, `src/healthsync/web/api.py`, `src/healthsync/web/api_models.py`, `docs/api.md`, `apps/api/openapi.json`, `apps/app/src/api/schema.ts`
- Test: `tests/test_recent.py`, `tests/test_api.py`

**Interfaces:**
- Produces:
  - `MAX_SPAN_DAYS = 31`, `RAW_SPAN = timedelta(days=3)`.
  - `timeline(session, start: datetime, end: datetime) -> dict` returning:
    ```python
    {"start": iso, "end": iso, "resolution": "raw" | "hour",
     "glucose": [{"t": iso, "v": float, "lo": float | None, "hi": float | None}],   # lo and hi only at "hour"
     "heart_rate": [{"t": iso, "v": float, "lo": float | None, "hi": float | None}],
     "steps": [{"start": iso, "end": iso, "steps": int}],                           # per hour at "raw", per day at "hour"
     "meals": [{"id": int, "t": iso, "description": str, "kcal": float | None,
                "pre_mg_dl": float | None, "peak_mg_dl": float | None, "rise_mg_dl": float | None}],
     "workouts": [{"start": iso, "end": iso | None, "activity": str | None, "source": str}],
     "sleep": [{"day": iso_date, "start": iso | None, "end": iso | None, "hours": float | None, "source": str}]}
    ```
    Times are ISO to the minute, naive local. Raises `ValueError` when `end <= start` or the span is over 31 local calendar days.
  - `TimelineQuery(start: datetime, end: datetime)`, models `TimelinePoint`, `TimelineSteps`, `TimelineMeal`, `TimelineWorkout`, `TimelineNight`, `Timeline`; endpoint `GET /api/v1/timeline`, tag "Home".

- [ ] **Step 1: Write the failing tests**

```python
def test_timeline_raw_up_to_three_days(db):
    seed_glucose(days=4, today_until=NOW)
    t = recent.timeline(s, NOW - timedelta(hours=6), NOW)
    assert t["resolution"] == "raw" and len(t["glucose"]) == 72 and t["glucose"][0]["lo"] is None

def test_timeline_hourly_beyond_three_days(db):
    seed_glucose(days=8, today_until=NOW)
    t = recent.timeline(s, NOW - timedelta(days=7), NOW)
    assert t["resolution"] == "hour" and all(p["lo"] <= p["v"] <= p["hi"] for p in t["glucose"])
    assert {x["end"][11:] for x in t["steps"]} <= {"00:00"}            # steps per day

def test_timeline_rejects_long_and_backwards_spans(db):
    for start, end in ((NOW, NOW), (NOW, NOW - timedelta(hours=1)), (NOW - timedelta(days=32), NOW)):
        with pytest.raises(ValueError):
            recent.timeline(s, start, end)

def test_timeline_sleep_bands_from_the_winning_source(db):
    seed_oura_night(day=date(2026, 12, 21), start="2026-12-20T23:56:30.000-05:00", end="2026-12-21T06:40:00.000-05:00", hours=6.67)
    set_profile(timezone="America/New_York")
    n = recent.timeline(s, datetime(2026, 12, 20, 12), NOW)["sleep"][0]
    assert n == {"day": "2026-12-21", "start": "2026-12-20T23:56", "end": "2026-12-21T06:40", "hours": 6.67, "source": "oura"}

def test_timeline_garmin_sleep_times(db):
    # sleepStartTimestampLocal and sleepEndTimestampLocal are epoch milliseconds of local wall time
    seed_garmin_sleep(day=date(2026, 12, 21), start_local_ms=..., end_local_ms=...)
    assert recent.timeline(s, datetime(2026, 12, 20, 12), NOW)["sleep"][0]["source"] == "garmin"

def test_timeline_layers_clip_to_the_span(db):
    seed_meals(days=2, per_day=[(8, 500)], today=[(12, 600)])
    t = recent.timeline(s, datetime(2026, 12, 21, 10), NOW)
    assert [m["t"] for m in t["meals"]] == ["2026-12-21T12:00"]
```

(Fill `start_local_ms` and `end_local_ms` with the epoch milliseconds of 2026-12-20 23:30 and 2026-12-21 06:30 read as UTC, which is how Garmin writes local wall time.)

In `tests/test_api.py`: `test_timeline_endpoint` asserts 200 for a 6-hour span and 400 for a 40-day span, and adds `/timeline` to the other-user check.

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_recent.py tests/test_api.py -q -k timeline`
Expected: FAIL.

- [ ] **Step 3: Implement**

Glucose from `queries._readings`; heart rate from phone `heart_rate` samples (`queries._phone`, by `start_ts`); at `hour` resolution both become hourly mean with min and max. Steps per hour (or day) from phone step samples bucketed by `start_ts`, per app and device with the largest kept, as `_phone_totals` does; at `hour` resolution use `queries.steps` per day so Garmin days count. Meals from `queries.meal_responses(..., without_glucose=True)` filtered to the span. Workouts from `queries.workouts`, `end` = start plus `duration_min`, `source` = first of `sources`. Sleep: the nights from `queries.sleep_recovery` whose day falls in the span (or whose night overlaps it); times from the winning source's raw record as the spec's builder-check decisions say (Oura `long_sleep` `bedtime_start` and `bedtime_end` through `queries._local_dt`; Garmin `sleep_daily` epoch-ms local fields read with `datetime.utcfromtimestamp`-equivalent `datetime.fromtimestamp(ms / 1000, timezone.utc).replace(tzinfo=None)`; phone sessions from `queries._phone_nights`). Then the endpoint, models, docs and the regenerated OpenAPI and schema.

- [ ] **Step 4: Run to verify they pass**

Run: `.venv/bin/python -m pytest -q && .venv/bin/ruff check src tests && (cd apps/app && npm run api:check)`
Expected: all pass.

- [ ] **Step 5: Commit** as "GET /api/v1/timeline: layers for the zoomable chart".

### Task 5: Time scale and window logic (app, pure functions)

**Files:**
- Create: `apps/app/src/timeline/window.ts`
- Test: `apps/app/src/__tests__/timelineWindow.test.ts`

**Interfaces:**
- Produces (all times are epoch milliseconds of local wall time, the way `parseDay` treats server times):
  - `type Range = '6h' | '24h' | '3d' | '7d' | '30d'`; `RANGE_MS: Record<Range, number>`.
  - `type Win = { start: number; end: number }`.
  - `rangeWindow(range: Range, now: number): Win` (ends at now).
  - `clampWindow(w: Win, now: number): Win`: width between 1 hour and 31 days, end never past now (shift, keeping the width).
  - `zoomWindow(w: Win, factor: number, focus: number, now: number): Win`: scales the width around `focus`, then clamps.
  - `panWindow(w: Win, deltaMs: number, now: number): Win`.
  - `fetchWindow(w: Win, now: number): Win`: the window plus one width each side, clamped to now and to 31 days.
  - `needsFetch(visible: Win, loaded: Win | null, loadedResolution: 'raw' | 'hour' | null): boolean`: true when visible leaves loaded, or when the resolution the visible width needs (`raw` at 3 days or less) differs from the loaded one.
  - `startRange(card: 'glucose' | 'sleep' | 'activity' | 'meals', window: 'today' | '3d' | '7d'): Range` (spec: 24 h for Today, 3 days for 3 days, 7 days for Week; Sleep 7 days for Today and 3 days, 7 days for Week).
  - `toLocalIso(ms: number): string` ("2026-12-21T13:40", for the query string).

- [ ] **Step 1: Write the failing tests** covering each function, including `it('clamps the window to now and 31 days')` (a pan past now shifts back to end at now; a zoom out past 31 days stops at 31 days; a zoom in stops at 1 hour) and `it('asks again when crossing the 3-day line')`.
- [ ] **Step 2: Run** `cd apps/app && npx jest src/__tests__/timelineWindow.test.ts`. Expected: FAIL, module not found.
- [ ] **Step 3: Implement** `window.ts`.
- [ ] **Step 4: Run** the same command. Expected: PASS. Then `npm run typecheck && npm run lint && npm run format:check`.
- [ ] **Step 5: Commit** as "Timeline window logic".

### Task 6: Home rebuilt around the recent view (app)

**Files:**
- Modify: `apps/app/src/screens/home/HomeScreen.tsx`
- Create: `apps/app/src/screens/home/RecentCard.tsx`, `apps/app/src/screens/home/WindowSwitch.tsx`
- Modify: `apps/app/src/api/types.ts` (export `RecentView`, `RecentCard` from the schema, as the file does for other types)
- Test: `apps/app/src/__tests__/HomeScreen.test.tsx`

**Interfaces:**
- Consumes: `GET /api/v1/recent?window=…` (Task 3), the existing `/api/v1/dashboard`, `startRange` is not needed here; card taps push `{ pathname: '/timeline/[card]', params: { card: key, window } }`.
- Produces: `WindowSwitch({ value, onChange })` with options Today, 3 days, Week (accessibilityRole "tab" each, selected state); `RecentCard({ card, window })`.

- [ ] **Step 1: Write the failing tests** in `HomeScreen.test.tsx` (made-up responses for both endpoints, mocked as the file mocks the dashboard today):
  - `it('opens on Today with the four cards and the summary')`: texts "Today", "3 days", "Week", the summary text, "Glucose", "Sleep", "Activity", "Meals", the headline cell's display.
  - `it('switching to Week asks for 7d')`: press "Week", expect a request with `window=7d` and the 7d summary shown.
  - `it('tapping a card opens its timeline')`: press the Glucose card, expect `router.push` with `{ pathname: '/timeline/[card]', params: { card: 'glucose', window: 'today' } }`.
  - `it('shows the warning only when there is one')`.
  - `it('no longer shows Connections or Recent uploads')`: `queryByText('Recent uploads')` and the Connections section header are null.
  - `it('keeps the next dose, the other highlight tiles, recent doses and the readout link')`: HRV tile present; the "Glucose in range", "Sleep" and "Steps" highlight tiles are not rendered as tiles.
  - The verdict badge reads "▲ better", "▼ worse", "● usual", "▲ more than usual", "▼ less than usual"; the headline cell has `accessibilityState={{ selected: true }}`.
- [ ] **Step 2: Run** `npx jest src/__tests__/HomeScreen.test.tsx`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.** Layout from the spec: switch, summary, caption ("Today, 1:40 pm. Arrows compare with your last 30 days."), cards (glucose and sleep draw `series` with the existing `Sparkline`; two cards to a row at `WIDE_BREAKPOINT` and above), warning line, next dose, remaining highlight tiles (keys other than `tir`, `sleep`, `steps`), Recent doses, readout link. The switch keeps its choice in component state for the session. Colors from `useTheme()`; badge colors use the theme's status colors with the text label always shown.
- [ ] **Step 4: Run** `npx jest && npm run typecheck && npm run lint && npm run format:check`. Expected: PASS.
- [ ] **Step 5: Commit** as "Home: Today, 3 days and Week cards".

### Task 7: The zoomable timeline screen (app)

**Files:**
- Create: `apps/app/src/app/(tabs)/timeline/[card].tsx` (hidden from the tab bar with `tabBarButton: () => null` in `(tabs)/_layout.tsx`, never `href: null`), `apps/app/src/screens/TimelineScreen.tsx`, `apps/app/src/timeline/TimeChart.tsx`, `apps/app/src/timeline/SleepNights.tsx`
- Modify: `apps/app/src/app/_layout.tsx` (wrap in `GestureHandlerRootView` with `style={{ flex: 1 }}`), `apps/app/src/app/(tabs)/_layout.tsx`, `apps/app/src/navigation/tabs.ts` only if the hidden route must be listed for types
- Test: `apps/app/src/__tests__/TimelineScreen.test.tsx`, `apps/app/src/__tests__/returnRoutes.test.ts` untouched

**Interfaces:**
- Consumes: `GET /api/v1/timeline?start&end` (Task 4), everything in `window.ts` (Task 5), `Plot`, `dateTicks`, `niceTicks`, `useChartPalette`, `useChartTextSize`, `Legend`.
- Produces: `TimeChart({ data, win, layers, onWindowChange })` where `layers` is a list from `'glucose' | 'steps' | 'heart_rate' | 'meals' | 'workouts' | 'sleep'`.

- [ ] **Step 1: Write the failing tests** (mock the API; made-up data):
  - `it('starts at the range for the card and window')`: glucose from Today shows "24 h" selected and requests a window of 72 hours ending now (the fetch window).
  - `it('range buttons change the window')`: press "6 h", the visible caption reads "Today 7:40 am to now" (with a fixed now of 1:40 pm) and no new request is made when the loaded data covers it.
  - `it('draws meals, workouts and sleep on the glucose chart and lists the legend')`: legend texts "Glucose", "Meal", "Workout", "Sleep", "70 to 140".
  - `it('holding the chart shows the reading')`: `fireEvent(responderGrant)` on the chart's `-hit` layer at an x over a reading shows "138 mg/dL" and the time in the `-tip`.
  - `it('tapping a meal shows what was eaten and the rise')`.
  - `it('shows the visible data as a table')`: press "Show as a table", see a row with the reading's time and value.
  - `it('sleep hides the short ranges')`: for card sleep, "6 h", "24 h" and "3 days" are absent.
  - `it('activity leaves out heart rate when there is none')`.
  - `it('back goes Home')`.
- [ ] **Step 2: Run** `npx jest src/__tests__/TimelineScreen.test.tsx`. Expected: FAIL.
- [ ] **Step 3: Implement.** Gestures with `Gesture.Pinch()` (zoom around the focal x via `zoomWindow`), `Gesture.Pan().activeOffsetX([-10, 10]).failOffsetY([-12, 12])` (pan via `panWindow`, so a vertical swipe still scrolls), and the existing `Plot` responder for press and hold; combine with `Gesture.Simultaneous(pinch, pan)`. Update the window on the JS thread with `runOnJS` (no animated drawing needed). On the web, a `wheel` handler zooms. Refetch with `needsFetch` debounced 250 ms; keep the last data on screen while loading. Panels: glucose (y 40 to 250 or the data's range, 70 to 140 band), steps bars, heart rate line, each with its own y-axis; workouts and sleep as shaded bands; meals as markers. Overview strip of the loaded span with a box around the visible window. `SleepNights` draws one bar per night with the 7 to 9 h band. Caption texts follow the mock ("Today 10:00 am to now, every reading" at raw, "hourly averages" at hour).
- [ ] **Step 4: Run** `npx jest && npm run typecheck && npm run lint && npm run format:check && npx expo export --platform web`. Expected: all pass.
- [ ] **Step 5: Commit** as "Timeline: zoomable chart for each Home card".

### Task 8: Emulator test, version, release note, speed check

**Files:**
- Modify: `apps/app/scripts/android-e2e/signed_in_test.py`, `apps/app/scripts/android-e2e/server.py` (seed: phone step samples today and the 30 days before, and a meal today, made up), `apps/app/app.config.ts` (0.7.0), `apps/app/src/__tests__/healthService.test.ts` (version), `apps/app/README.md` if it lists Home's contents
- Create: `apps/app/store/release-notes/0.7.0.txt`

- [ ] **Step 1:** In `every_screen`, Home reads "Today", "3 days", "Week", "Glucose", "Sleep", "Activity", "Meals", "Recent doses", the scheduled drug and "Open the readout" (drop "Glucose in range" and "Steps", which are no longer tiles). Add a step that taps the Glucose card, waits for "24 h", saves a screenshot `timeline-glucose`, and goes back to Home.
- [ ] **Step 2:** Version 0.7.0 and the release note, in the house style: "Home now opens on Today, 3 days and Week, with glucose, sleep, activity and meals each compared with your last 30 days. Tap a card to zoom into the hours and days behind it." Connections and uploads are under More.
- [ ] **Step 3:** Run every local check: `.venv/bin/python -m pytest -q`, `.venv/bin/ruff check src tests`, and in `apps/app` `npm run typecheck`, `npm run lint`, `npm run format:check`, `npm run api:check`, `npx jest`. Expected: all pass.
- [ ] **Step 4: Commit** as "0.7.0: emulator test, version and release note".
- [ ] **Step 5 (controller, after merge approval is asked, before merge):** time `recent.recent_view` for each window on production through the usual SSM script route (decode a script into `/tmp`, `docker compose cp` into `web`, `exec -T web python`, remove it), as the owner, printing only elapsed milliseconds. Expected: each under 1,000 ms. If not, add the `phone_samples (user_id, type, day)` index through Alembic and measure again.
