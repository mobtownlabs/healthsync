# Recent view on Home, with zoomable timelines

Date: 2026-12-21. App version 0.7.0.

## Why

Every chart in healthsync shows the long term: weekly means, daily values over 90 days. Nothing
shows the last few hours or days, though the data underneath is fine grained (glucose every
5 minutes, steps and heart rate from the phone several times an hour).

The owner's main use is a morning check and then glances through the day:

- In the morning, how last night's sleep was and how sleep is trending. That stays fixed through
  the day.
- Through the day, as meals are logged, steps add up and glucose arrives from the phone, how
  today is going.
- Then a 3-day and 7-day view against the month, to see whether things are getting better or worse.

And then the ability to zoom in on any of it, down to single readings.

## Goals

- Home opens on a **Today, 3 days, Week** switch with four cards: **Glucose, Sleep, Activity,
  Meals**.
- Each card has a **ladder**: Today (or last night), 3 days, 7 days and 30 days side by side, so
  the trend reads left to right. The switch picks which cell is the headline (blue), and the card's
  verdict and the summary sentence follow the headline.
- Each card says how fresh its data is and where it came from.
- Tapping a card opens a **full-screen zoomable chart** for that card, with quick ranges (6 h,
  24 h, 3 days, 7 days, 30 days), pinch to zoom, drag to move back in time, and press and hold to
  read a value.
- Connections and Recent uploads leave Home.

## Non-goals

- The Charts tab and its charts stay as they are. The new full-screen chart may later open from
  Charts too, but not in this work.
- The Flask website's home page does not change.
- No MCP tool for the recent view in this work (the query is in `queries.py`, so one is easy later).
- No single combined score.

## Anti-goals (what would make this a failure even if it works)

- A half day judged against whole days. 4,000 steps at 10 am must not read as "worse".
- A gap in data read as a bad day. Data that has not synced yet must say so, not show as low.
- A Home that is slow to open. The recent view must come back in about the time the dashboard does
  today.
- A zoomed chart that fights the screen's scrolling, or that loads every reading for a month.

## Approaches considered

Where it lives:

- **A. Home becomes the recent view (chosen).** Home already compares the last 7 days with the
  4 weeks before. The phone tab bar is full (Home, Charts, Meals, Doses, More), so a new tab
  would push one out.
- B. A new Today tab beside Home. Costs a tab, and overlaps Home.
- C. Short ranges on Charts. Cheapest, but Charts is for the long term and it is not a glance.

How the comparison reads:

- **A. A ladder on every card, Today, 3, 7 and 30 days (chosen).** One glance shows the direction.
- B. Each window against a fixed 30-day baseline, the switch changes the whole screen.
- C. Each window against the next one up.

How zooming works:

- **A. Tap a card for a full-screen chart (chosen).** Home stays a glance; zooming happens where
  there is room, without fighting the page's scroll.
- B. Pinch on the Home cards. Fights the page scroll; cramped.
- C. Range buttons only. Cannot hunt for "what happened around 2 pm".

## The design

The mock screenshots the owner approved: Home on Today at 1:40 pm, Home on Week, and the glucose
chart zoomed to 6 hours.

### Definitions

- **Now and today** are in the user's time zone (`timefmt.now_local()`). Readings, meals and phone
  samples are stored as local wall-clock time, so they compare directly.
- **Today** is midnight to now. **Last night** is the night that ended this morning (the sleep row
  whose `day` is today).
- **3 days** and **7 days**: for measures that are averages of readings (glucose time in range),
  the window ends now and includes today. For nightly measures (sleep), the last 3 or 7 nights. For
  measures that add up through the day (steps, calories), the average of the last 3 or 7
  **complete** days, ending yesterday, so a partial today does not drag the average down.
- **30 days** is the person's **usual**: the 30 complete days ending yesterday (30 nights ending
  last night for sleep). It is the fourth cell of every ladder and the baseline every verdict is
  judged against.
- **Today against usual, for measures that add up:** the usual is the average, over the baseline
  days, of the total **by the same clock time** on each day. "By 1:40 pm, 3,600 usual". It needs
  time-stamped samples, so it comes from the phone's step samples. Without them (a Garmin-only
  person), the Today cell shows the latest Garmin total with its sync time and no verdict.

### The four cards

| Card | Today cell | 3 and 7 day cells | 30 days (usual) | Verdict |
|---|---|---|---|---|
| Glucose | time in range 70 to 140 since midnight | time in range, windows ending now | 30 complete days | higher is better |
| Sleep | last night's hours | mean hours of the last 3 and 7 nights | mean of the 30 nights | toward the healthy range, as Home highlights judge sleep today |
| Activity | steps so far, and "by this time" usual | mean steps a day, complete days | mean steps a day | higher is better |
| Meals | meals logged and kcal so far | kcal a day over complete days that have a logged meal | same, 30 days | no better or worse; "more than usual", "less than usual" or "usual" |

- Glucose and Sleep also draw a small line on the card (today's readings since midnight, or the
  last 7 nights). Activity and Meals show the ladder only.
- Each card has a footnote: Glucose "As of 1:35 pm, from your phone"; Sleep "From Oura, synced
  8:01 am", or before the morning sync "Waiting for last night" ("No sleep recorded last night"
  after noon); Activity the workouts today and
  "Steps as of 1:35 pm"; Meals the biggest rise after a meal today.
- A "steady" band reuses each measure's band from `HIGHLIGHTS` (2 points for time in range,
  15 minutes for sleep, 7% for steps). Meals use 10%.
- A cell with no data shows a dash. A verdict needs the headline cell and at least 3 baseline days
  (nights); otherwise no badge.
- Sources follow `SOURCE_PRIORITY` exactly as the existing queries do: `sleep_recovery`, `steps`,
  `glucose_by_period`, `meal_days`, `workouts`. No new priority rules.

### The summary sentence

One sentence on top, built on the server from the four verdicts for the selected window, for
example "Slept 6 h 40 m, a bit under your usual. Glucose steadier than usual so far, and you are
ahead on steps for this time of day." For 3 days and Week it speaks of the window ("This week…").
Without enough data it says so ("Not enough recent data yet…").

### What else stays on Home

From the top: the switch, the summary, the four cards, then a one-line connection warning **only
when** a source's light is amber or red ("Oura has not synced since yesterday, open Connections"),
the next dose line, the other highlight tiles (HRV, resting heart rate, weight, blood pressure; the
glucose, sleep and steps tiles drop because the cards cover them), Recent doses, and the readout
link. Connections and Recent uploads are removed; both stay under More.

### The full-screen chart

A new route, `/timeline/[card]` (glucose, sleep, activity, meals), with a back link to Home.

- **Range buttons:** 6 h, 24 h, 3 days, 7 days, 30 days. Opening a card starts at 24 h for Today,
  3 days for 3 days and 7 days for Week (Sleep starts at 7 days for Today and 3 days).
- **Gestures (phones):** pinch zooms in time around the fingers, drag pans back and forward in
  time, press and hold shows a crosshair and the value. Zoom limits: 1 hour to 31 days, never past
  now. On the web: drag pans, the mouse wheel zooms, hover reads values. The buttons work everywhere
  and are how screen readers move.
- **Overview strip:** under the chart, the whole loaded period small, with a box around the visible
  part.
- **Glucose chart:** the glucose line, the 70 to 140 band shaded, meals as markers (tap one for what
  was eaten, kcal, the peak and rise after it), workouts and sleep as shaded bands, and steps per
  hour (per day beyond 3 days) as bars in their own panel below on the same time axis.
- **Activity chart:** steps per hour (per day beyond 3 days) as bars, heart rate as a line in its
  own panel below, workouts shaded in both.
- **Sleep chart:** one bar per night (hours asleep) with the healthy range shaded; holding a bar
  shows bedtime, wake time, hours and the source. Ranges 7 and 30 days only (6 h, 24 h and 3 days
  are hidden for Sleep).
- **Meals chart:** the glucose chart with meals emphasised, and the meals in the visible range
  listed below it.
- Each chart follows the dataviz rules: one y-axis per panel, a legend (two or more series) plus
  direct labels, a "Show as a table" view of what is visible, tooltips, and light and dark from the
  existing chart palette.

### Data resolution

The server picks the resolution from the span asked for, so a 30-day view never loads every reading:

- Spans up to 3 days: every glucose reading, heart rate samples as stored, steps per hour.
- Longer spans, up to 31 days: hourly glucose means (with min and max for the hold tooltip),
  hourly heart rate means, steps per day.
- The app asks for the visible span plus one span either side, and asks again (debounced) when a
  pan or zoom reaches past what it has, or crosses the 3-day line.

### API

Both in `queries.py` first, then `web/api.py` with pydantic models in `api_models.py`, and
`healthsync openapi` regenerated.

- `GET /api/v1/recent?window=today|3d|7d` returns the summary sentence, the four cards (ladder
  cells with value, display text and label; headline index; verdict; footnote; small series) and
  the connection warning. Home loads it beside `/dashboard`. Computed on every request, nothing
  stored.
- `GET /api/v1/timeline?start=…&end=…` (local ISO times, span at most 31 days) returns the
  resolution used and the layers: glucose points, heart rate points, steps buckets, meals (time,
  description, kcal, pre, peak, rise), workouts (start, end, activity, source) and sleep periods
  (start, end, hours, source). Every layer is clipped to the span. Bedtimes come from the source
  that won the night (Oura `bedtime_start` and `bedtime_end`, the phone's session times, Garmin's
  sleep times when its payload has them); a night without times shows on the sleep chart without a
  band on the glucose chart.

### App

- `HomeScreen` is rebuilt around the switch and the four cards. The switch remembers the last
  choice for the session.
- A new `TimelineScreen` with the chart, built on the existing `Plot` frame and scale helpers.
  `react-native-gesture-handler` and `react-native-reanimated` are already installed; the root
  layout gains `GestureHandlerRootView`.
- The Android emulator test reads Home on new text (the cards' titles and the switch) and opens the
  glucose chart once.
- Version 0.7.0 with a release note.

## What is left to the builder

- Layout details, spacing and component split, matching the mocks and the existing design system.
- The wording of the summary sentence beyond the example, within the writing-style rule (no colons
  or double hyphens as dashes).
- How the app caches timeline responses while panning.
- Gesture implementation details, as long as a vertical swipe outside the chart still scrolls and
  the chart never scrolls the page while panning.

## Decisions made after the builder check

These settle what the first draft left open. Each is the designer's call, not something the owner
decided.

- **Heart rate is phone only.** No collector stores intraday heart rate from Oura or Garmin, and
  this work adds none. The Activity chart's heart rate panel is left out when the span has no
  samples. Glucose "from your phone" means Health Connect (or Apple Health) through the app;
  Clarity uploads are the other glucose source, as today.
- **Bedtimes come from raw records in the new query.** `sleep_recovery` and the collectors are not
  changed. The timeline query reads Oura `sleep` rows (`bedtime_start`, `bedtime_end`, the
  `long_sleep` one, with offsets converted to local wall time as `_local_dt` does), Garmin
  `sleep_daily` rows (`sleepStartTimestampLocal`, `sleepEndTimestampLocal`, epoch milliseconds in
  local time) and phone sleep sessions (`start_ts`, `end_ts`). The night comes from `_nights` in
  `recent.py`, in the `SOURCE_PRIORITY["sleep"]` order (Oura, Garmin, the phone), skipping a
  source's night that has no hours. The Sleep card reads the same nights, so card and chart agree.
- **Steps, today against usual.** Both the Today cell and its by-this-time usual come from phone
  step samples (summed per app and device, largest kept, as `_phone_totals` does), so they never
  mix sources. The by-this-time usual needs at least 7 baseline days with phone steps; with fewer,
  the Today cell shows the total with no verdict. The 3, 7 and 30 day cells use `steps()`, the
  usual daily priority, over complete days.
- **Glucose coverage.** A Today cell needs at least 12 readings (an hour); a 3, 7 or 30 day cell
  needs readings on at least half its days. Below that the cell shows a dash and the footnote says
  when the last reading arrived. The partial today counts reading by reading, like every other
  reading in the window.
- **Meals, today against usual.** Today's kcal so far is compared with the usual kcal **by this
  time**, from meal times on the baseline days that have a logged meal. A verdict needs at least
  5 such days. Before the first meal of the day the Today cell says "No meals yet" with no verdict.
- **Mixed windows are intended.** Sleep counts nights ending last night, glucose counts readings to
  now, steps and kcal count complete days for 3 and 7. The summary for 3 days and Week speaks of
  those windows and does not mention today's steps.
- **Every layout.** Phones, tablets and the web get the same cards. Wide screens (the existing
  `WIDE_BREAKPOINT`) put them two to a row.
- **Local time throughout.** Timeline `start` and `end` are naive local wall-clock times, as
  readings are stored. The 31-day limit is counted in local calendar days. On a DST day the
  stored wall-clock times are drawn as stored.
- **The timeline ends at the person's now, not the phone's.** Home passes its `as_of` (moved on by
  the minutes since it arrived) as the `now` route param. The timeline keeps its gap from the device
  clock for later visits, so a phone in another time zone still ends at the profile zone's now.
  Without the param it uses the device clock.
- **Home refreshes by itself.** It reloads the recent view and the dashboard when it comes back
  into view, when the app returns to the foreground (both skipped if the last answer is under a
  minute old) and as soon as a Health Connect sync finishes.
- **Empty panels say why.** Hourly steps with none: "No hourly steps here. Garmin sends a daily
  total, choose 7 days." Glucose with none: "No glucose readings in this period."
- **Home warns only about connected sources**, using the Connections page's own test
  (`connections.connected_sources`), read only when a source looks wrong.
- **Speed.** `/recent` must answer within 1 second on the owner's production data, measured on the
  server before merge. No caching; if the phone step query is too slow, add an index on
  `phone_samples (user_id, type, day)` through Alembic if one is missing.
