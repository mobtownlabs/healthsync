"""Chart specs for the web Charts tabs, computed from live data on every page view.

Each function returns plain dicts: a chart `type` the browser renderer knows (line, hbar,
dumbbell, scatter), its data, and a `table` with the same numbers for the table view. Titles
state what the data shows in general terms; nothing personal is written into the code.
"""

from __future__ import annotations

import re
import statistics
from collections import defaultdict
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from healthsync import queries
from healthsync.db.models import FoodGroup, GlucoseReading, HealthEvent, LabResult, MedicationDose
from healthsync.words import count

TABS = {"glucose": "Glucose", "meals": "Meals", "body": "Body and fitness", "labs": "Labs"}
CLARITY_TOP = queries.HIGH_CLARITY


def _r(x, nd=1):
    return None if x is None else round(float(x), nd)


def _week(d: date) -> date:
    return d - timedelta(days=(d.weekday() + 1) % 7)  # weeks start Sunday, like Clarity


def _zoned(spec: dict, metric: str) -> dict:
    """Attach researched healthy-range zones (body_references) to a chart spec."""
    from healthsync.body_references import zones_for
    from healthsync.tenancy import current_profile

    ref = zones_for(metric, current_profile())
    if ref:
        spec.update(zones=ref["zones"], zone_source=ref["source"], zone_url=ref["url"], zone_note=ref.get("note", ""))
        spec["refs"] = []
    return spec


def _zone_of(metric: str, value) -> str:
    from healthsync.body_references import zones_for
    from healthsync.tenancy import current_profile

    ref = zones_for(metric, current_profile())
    if not ref or value is None:
        return ""
    for z in ref["zones"]:
        if (z.get("min") is None or value >= z["min"]) and (z.get("max") is None or value < z["max"]):
            return z["label"]
    return ""


def glucose_span(session: Session) -> tuple[date, date] | None:
    lo, hi = session.execute(select(func.min(GlucoseReading.ts), func.max(GlucoseReading.ts))).one()
    return (lo.date(), hi.date()) if lo else None


def _stat_tiles(session: Session, end: date) -> dict:
    now = queries.glucose_stats(session, end - timedelta(days=89), end)
    before = queries.glucose_stats(session, end - timedelta(days=179), end - timedelta(days=90))

    def tile(label, key, unit, metric, fmt="{:.0f}"):
        v, p = now.get(key), before.get(key)
        return {
            "label": label,
            "value": fmt.format(v) + unit if v is not None else "none",
            "context": f"previous 90 days {fmt.format(p)}{unit}" if p is not None else "no earlier data",
            "status": _zone_of(metric, v),
        }

    return {
        "type": "tiles",
        "id": "glucose-tiles",
        "title": f"Last 90 days, to {end:%b %-d}",
        "subtitle": "Zone labels compare with CGM studies of people without diabetes and with prediabetes; see each chart below for sources",
        "tiles": [
            tile("Mean glucose", "mean_mg_dl", " mg/dL", "mean_glucose"),
            tile("GMI", "gmi_pct", "%", "gmi", "{:.1f}"),
            tile("Time in 70 to 140", "time_70_140_pct", "%", "tir_pct"),
            tile("Variability (CV)", "cv_pct", "%", "cv_pct"),
        ],
    }


def _dose_gaps(session: Session) -> list[dict]:
    """Stretches with no logged dose, for drugs taken on a schedule: a gap over twice the usual interval."""
    spans = []
    by_drug: dict[str, list[datetime]] = defaultdict(list)
    for d in session.scalars(select(MedicationDose).order_by(MedicationDose.ts)):
        by_drug[d.drug].append(d.ts)
    for drug, times in by_drug.items():
        usual, gaps = queries.dose_gaps(times)  # daily drugs get none: their gaps are logging lapses, not pauses
        for a, b in gaps:
            spans.append({"x0": (a + timedelta(days=usual)).date().isoformat(), "x1": b.date().isoformat(), "label": f"No {drug} doses"})
    return spans


def glucose_tab(session: Session) -> list[dict]:
    span = glucose_span(session)
    if not span:
        return []
    first, end = span
    start90 = max(first, end - timedelta(days=89))
    hours = queries.glucose_by_hour(session, start90, end)
    hour_label = lambda h: "12am" if h == 0 else "12pm" if h == 12 else f"{h % 12}{'am' if h < 12 else 'pm'}"  # noqa: E731
    by_hour = {
        "type": "line",
        "id": "glucose-by-hour",
        "title": "Glucose by hour of day",
        "subtitle": f"Mean (line) and middle 50% of readings (band), {start90:%b %-d} to {end:%b %-d}, mg/dL",
        "x": {"kind": "hour", "ticks": [0, 3, 6, 9, 12, 15, 18, 21], "labels": {h: hour_label(h) for h in range(24)}},
        "y": {"unit": "mg/dL"},
        "series": [{"name": "Mean", "role": "primary", "points": [[h["hour"], _r(h["mean"])] for h in hours]}],
        "band": {"name": "Middle 50%", "points": [[h["hour"], _r(h["p25"]), _r(h["p75"])] for h in hours]},
        "table": {
            "columns": ["Hour", "Mean", "25th pct", "Median", "75th pct", "Readings"],
            "rows": [[hour_label(h["hour"]), _r(h["mean"]), _r(h["p25"]), _r(h["median"]), _r(h["p75"]), h["n"]] for h in hours],
        },
    }
    _zoned(by_hour, "glucose_level")
    weeks = queries.glucose_by_period(session, first, end, "week")
    gaps = _dose_gaps(session)
    weekly = _zoned(
        {
            "type": "line",
            "id": "glucose-weekly",
            "title": "Weekly mean glucose",
            "subtitle": "Mean of all readings each week, mg/dL; weeks start Sunday",
            "x": {"kind": "date"},
            "y": {"unit": "mg/dL"},
            "series": [{"name": "Weekly mean", "role": "primary", "points": [[w["period_start"], w.get("mean_mg_dl")] for w in weeks]}],
            "spans": gaps,
            "table": {
                "columns": ["Week of", "Mean", "Time in 70 to 140", "Readings"],
                "rows": [[w["period_start"], w.get("mean_mg_dl"), w.get("time_70_140_pct"), w["readings"]] for w in weeks],
            },
        },
        "mean_glucose",
    )
    overnight = _zoned(
        {
            "type": "line",
            "id": "glucose-overnight",
            "title": "Weekly overnight glucose",
            "subtitle": "Median of readings from 2 to 6 am each week, mg/dL",
            "x": {"kind": "date"},
            "y": {"unit": "mg/dL"},
            "series": [
                {
                    "name": "Overnight median",
                    "role": "primary",
                    "points": [[w["period_start"], w.get("overnight_median_mg_dl")] for w in weeks if w.get("overnight_median_mg_dl")],
                }
            ],
            "spans": gaps,
            "table": {
                "columns": ["Week of", "Overnight median", "Readings"],
                "rows": [[w["period_start"], w.get("overnight_median_mg_dl"), w["readings"]] for w in weeks],
            },
        },
        "overnight_median",
    )
    days = queries.glucose_by_period(session, start90, end, "day")
    daily = {
        "type": "line",
        "id": "glucose-tir-daily",
        "title": "Daily time in range",
        "subtitle": "Share of readings in 70 to 140 mg/dL each day, %, the range Stelo recommends with prediabetes",
        "x": {"kind": "date"},
        "y": {"unit": "%", "min": 0, "max": 100},
        "series": [{"name": "Time in range", "role": "primary", "points": [[d["period_start"], d.get("time_70_140_pct")] for d in days]}],
        "table": {
            "columns": ["Day", "Time in 70 to 140", "Mean", "Readings"],
            "rows": [[d["period_start"], d.get("time_70_140_pct"), d.get("mean_mg_dl"), d["readings"]] for d in days],
        },
    }
    _zoned(daily, "tir_pct")
    return [_stat_tiles(session, end), by_hour, weekly, overnight, daily]


def _meal_slot(ts: str) -> str:
    hour = int(ts[11:13])
    return "Breakfast" if hour < 11 else "Lunch" if hour < 16 else "Dinner"


SMALL_SAMPLE = 3


def _rise_by_food(session: Session, meals: list[dict], overall: float, first: date, end: date) -> dict:
    """Tiered rows: each food group, then every food in it. Small samples stay, marked as such."""
    group_of = {g.tag: g.group_name for g in session.scalars(select(FoodGroup))}
    by_food: dict[str, list[float]] = defaultdict(list)
    by_group: dict[str, list[float]] = defaultdict(list)
    for m in meals:
        tags = m.get("food_tags") or []
        for tag in tags:
            by_food[tag].append(m["rise_mg_dl"])
        for group in {group_of.get(t, "Not grouped yet") for t in tags}:
            by_group[group].append(m["rise_mg_dl"])
    foods_in: dict[str, list[str]] = defaultdict(list)
    for tag in by_food:
        foods_in[group_of.get(tag, "Not grouped yet")].append(tag)

    rows, table = [], []
    for group in sorted(by_group, key=lambda g: (g == "Not grouped yet", -statistics.median(by_group[g]))):
        g_vals = by_group[group]
        g_med = _r(statistics.median(g_vals))
        rows.append({"label": group, "value": g_med, "note": count(len(g_vals), "meal"), "level": 0, "few": len(g_vals) < SMALL_SAMPLE,
                     "detail": count(len(foods_in[group]), "food")})
        table.append([group, "All foods in the group", g_med, len(g_vals)])
        for tag in sorted(foods_in[group], key=lambda t: (len(by_food[t]) < SMALL_SAMPLE, -statistics.median(by_food[t]))):
            vals = by_food[tag]
            med = _r(statistics.median(vals))
            rows.append({"label": tag[:1].upper() + tag[1:], "value": med, "note": count(len(vals), "meal"), "level": 1,
                         "few": len(vals) < SMALL_SAMPLE, "group": group})
            table.append([group, tag[:1].upper() + tag[1:], med, len(vals)])
    untagged = sum(1 for m in meals if m.get("description") and not m.get("food_tags"))
    return {
        "type": "hbar",
        "id": "rise-by-food",
        "title": "Glucose rise by food group and food",
        "subtitle": "Median rise from before the meal to the 2-hour peak, mg/dL, for each group (bold) and each food in it; "
        f"a meal counts in every group it includes; {first:%b %-d} to {end:%b %-d}",
        "rows": rows,
        "ref": {"value": _r(overall), "label": f"{'All ' if len(meals) != 1 else ''}{count(len(meals), 'meal')}, median {overall:g}"},
        "legend_note": f"Lighter bars: fewer than {SMALL_SAMPLE} meals, so read them as single examples rather than a pattern.",
        "empty": "Foods appear here once meal descriptions are grouped. Upload the Clarity PDF report"
        + (" and set the Claude API key." if untagged else "."),
        "note": f"{count(untagged, 'meal')} not grouped yet." if untagged and rows else "",
        "table": {"columns": ["Group", "Food", "Median rise", "Meals"], "rows": table},
    }


def meals_tab(session: Session) -> list[dict]:
    charts = _meal_day_charts(session)
    span = glucose_span(session)
    if not span:
        return charts
    first, end = span
    meals = queries.meal_responses(session, first, end)
    if not meals:
        return charts
    overall = statistics.median(m["rise_mg_dl"] for m in meals)
    charts.append({"type": "heading", "id": "meal-glucose", "title": "Meals and glucose"})

    charts.append(_rise_by_food(session, meals, overall, first, end))

    slots: dict[str, list[dict]] = defaultdict(list)
    for m in meals:
        slots[_meal_slot(m["ts"])].append(m)
    dumb = [
        {
            "label": s,
            "note": count(len(slots[s]), "meal"),
            "a": _r(statistics.median(m["pre_mg_dl"] for m in slots[s])),
            "b": _r(statistics.median(m["peak_mg_dl"] for m in slots[s])),
        }
        for s in ("Breakfast", "Lunch", "Dinner")
        if slots[s]
    ]
    charts.append(
        {
            "type": "dumbbell",
            "id": "meal-slots",
            "title": "Before and after, by meal",
            "subtitle": "Median glucose just before the meal and at the 2-hour peak, mg/dL; breakfast before 11 am, lunch to 4 pm",
            "names": ["Before the meal", "2-hour peak"],
            "rows": dumb,
            "ref": {"value": queries.HIGH_STRICT, "label": f"{queries.HIGH_STRICT}, top of the strict range"},
            "table": {"columns": ["Meal", "Before", "Peak", "Meals"], "rows": [[r["label"], r["a"], r["b"], r["note"]] for r in dumb]},
        }
    )

    pts = [m for m in meals if m["carbs_g"] is not None]
    if len(pts) >= 5:
        xs, ys = [m["carbs_g"] for m in pts], [m["rise_mg_dl"] for m in pts]
        try:
            r = statistics.correlation(xs, ys)
            slope, intercept = statistics.linear_regression(xs, ys)
        except statistics.StatisticsError:
            r, slope, intercept = None, None, None
        charts.append(
            {
                "type": "scatter",
                "id": "carbs-vs-rise",
                "title": "Logged carbs and the glucose rise",
                "subtitle": f"{count(len(pts), 'meal')} with a carb count"
                + (f"; correlation {r:.2f}, the trend line rises {slope * 50:.1f} mg/dL per 50 g" if r is not None else ""),
                "x": {"unit": "g carbs"},
                "y": {"unit": "mg/dL rise"},
                "points": [{"x": m["carbs_g"], "y": m["rise_mg_dl"], "label": (m["description"] or "Meal")[:80], "when": m["ts"]} for m in pts],
                "trend": {"slope": slope, "intercept": intercept} if slope is not None else None,
                "table": {
                    "columns": ["When", "Meal", "Carbs (g)", "Rise"],
                    "rows": [[m["ts"].replace("T", " "), m["description"], m["carbs_g"], m["rise_mg_dl"]] for m in pts],
                },
            }
        )

    charts.extend(_meal_trend_charts(session, first, end))

    top = sorted(meals, key=lambda m: -m["rise_mg_dl"])[:10]
    charts.append(
        {
            "type": "table",
            "id": "top-rises",
            "title": "Largest rises",
            "subtitle": "The 10 meals with the biggest rise to the 2-hour peak",
            "table": {
                "columns": ["When", "Meal", "Carbs (g)", "Before, peak", "Rise"],
                "rows": [
                    [
                        datetime.fromisoformat(m["ts"]).strftime("%b %-d, %-I:%M %p"),
                        m["description"],
                        m["carbs_g"],
                        f"{m['pre_mg_dl']:g}, {m['peak_mg_dl']:g}",
                        m["rise_mg_dl"],
                    ]
                    for m in top
                ],
            },
        }
    )
    return charts


DAY_CHART_DAYS = 90


def _meal_day_charts(session: Session) -> list[dict]:
    """Totals for each day with a logged meal, for the 90 days up to the last one."""
    last = session.scalar(select(func.max(HealthEvent.ts)).where(HealthEvent.kind == "meal", HealthEvent.est_kcal.is_not(None)))
    if last is None:
        return []
    first = last.date() - timedelta(days=DAY_CHART_DAYS - 1)
    days = [d for d in queries.meal_days(session, first, last.date()) if d["kcal"] is not None]
    note = "Estimated by Claude from your meal descriptions, with your own carb count when you gave one. Only logged meals count."

    def line(cid: str, name: str, unit: str, key: str) -> dict:
        subtitle = f"{'Grams' if unit == 'g' else 'Total'} in the meals logged each day"
        spec = _simple_line(cid, f"{name} each day", subtitle, name, unit, [[d["day"], d[key]] for d in days if d[key] is not None], list(columns))
        spec["table"]["rows"] = [[d[k] for k in columns.values()] for d in reversed(days)]
        spec["y"]["min"] = 0
        spec["note"] = note
        return spec

    columns = {"Day": "day", "Calories": "kcal", "Carbs (g)": "carbs_g", "Protein (g)": "protein_g", "Fat (g)": "fat_g",
               "Fiber (g)": "fiber_g", "Meals": "meals", "Meals with no estimate": "without_estimate"}
    return [
        {"type": "heading", "id": "meal-days", "title": "Totals by day"},
        line("meal-kcal-daily", "Calories", "kcal", "kcal"),
        line("meal-carbs-daily", "Carbs", "g", "carbs_g"),
        line("meal-protein-daily", "Protein", "g", "protein_g"),
        line("meal-fat-daily", "Fat", "g", "fat_g"),
        line("meal-fiber-daily", "Fiber", "g", "fiber_g"),
    ]


LOGGED_NOTE = ("Counts only logged meals, so a week with fewer meals logged reads lower per day. "
               "The per-meal line holds steady when logging is uneven. Compare with meals logged per day below.")


def _meal_trend_charts(session: Session, first: date, end: date) -> list[dict]:
    """Weekly trends: how meals affect glucose, and estimated intake per logged day."""
    weeks = queries.meal_trends(session, first, end, "week")
    if len(weeks) < 2:
        return []
    out: list[dict] = [{"type": "heading", "id": "meal-trends", "title": "Trends by week"}]

    def line(cid, title, subtitle, name, unit, key, columns, row, note=None, y=None, context=None):
        pts = [[w["period_start"], w[key]] for w in weeks if w[key] is not None]
        if len(pts) < 2:
            return
        spec = _simple_line(cid, title, subtitle, name, unit, pts, columns)
        if context:  # a second line in the same unit, drawn in gray behind the main one
            ctx_name, ctx_key = context
            spec["series"].append({"name": ctx_name, "role": "context",
                                   "points": [[w["period_start"], w[ctx_key]] for w in weeks if w[ctx_key] is not None]})
        spec["table"]["rows"] = [row(w) for w in weeks]
        if note:
            spec["note"] = note
        spec["y"].update(y or {})
        out.append(spec)

    line("meal-rise-weekly", "Glucose rise after meals",
         "Median rise from just before a meal to its 2-hour peak, each week, mg/dL; lower means gentler meals",
         "Median rise", "mg/dL", "median_rise_mg_dl",
         ["Week of", "Median rise (mg/dL)", "Meals peaking over 140 (%)", "Meals with glucose"],
         lambda w: [w["period_start"], w["median_rise_mg_dl"], w["pct_meals_peak_over_140"], w["meals_with_glucose"]])
    line("meal-over-140-weekly", "Meals peaking above 140",
         f"Share of each week's meals whose 2-hour peak passed {queries.HIGH_STRICT} mg/dL, %",
         "Above 140", "%", "pct_meals_peak_over_140",
         ["Week of", "Meals peaking over 140 (%)", "Meals with glucose"],
         lambda w: [w["period_start"], w["pct_meals_peak_over_140"], w["meals_with_glucose"]], y={"min": 0, "max": 100})
    line("meal-kcal-weekly", "Calories",
         "Estimated calories from logged meals each week, per logged day and per meal",
         "Per day", "kcal", "kcal_per_logged_day",
         ["Week of", "Calories per day", "Calories per meal", "Protein (g/day)", "Fat (g/day)", "Fiber (g/day)", "Days logged"],
         lambda w: [w["period_start"], w["kcal_per_logged_day"], w["kcal_per_meal"], w["protein_g_per_logged_day"],
                    w["fat_g_per_logged_day"], w["fiber_g_per_logged_day"], w["days_logged"]],
         note="Estimated by Claude from your meal descriptions. " + LOGGED_NOTE, context=("Per meal", "kcal_per_meal"))
    line("meal-carbs-weekly", "Carbs",
         "Grams of carbohydrate from logged meals each week, per logged day and per meal",
         "Per day", "g", "carbs_g_per_logged_day",
         ["Week of", "Carbs per day (g)", "Carbs per meal (g)", "Carb share of calories (%)", "Days logged"],
         lambda w: [w["period_start"], w["carbs_g_per_logged_day"], w["carbs_g_per_meal"], w["carb_share_of_kcal_pct"], w["days_logged"]],
         note="Uses the carb count you logged, or Claude's estimate when there is none. " + LOGGED_NOTE, context=("Per meal", "carbs_g_per_meal"))
    line("meal-count-weekly", "Meals logged per day",
         "Meals logged on each day with any meal logged, averaged per week; how complete the log is",
         "Meals per day", "meals", "meals_per_logged_day",
         ["Week of", "Meals per logged day", "Meals logged", "Days logged"],
         lambda w: [w["period_start"], w["meals_per_logged_day"], w["meals_logged"], w["days_logged"]])
    return out if len(out) > 1 else []


def _weekly_mean(points: list[tuple[date, float]]) -> list[list]:
    buckets: dict[date, list[float]] = defaultdict(list)
    for d, v in points:
        if v is not None:
            buckets[_week(d)].append(v)
    return [[k.isoformat(), _r(statistics.fmean(v))] for k, v in sorted(buckets.items())]


def _simple_line(cid, title, subtitle, name, unit, points, col_names) -> dict:
    return {
        "type": "line",
        "id": cid,
        "title": title,
        "subtitle": subtitle,
        "x": {"kind": "date"},
        "y": {"unit": unit},
        "series": [{"name": name, "role": "primary", "points": points}],
        "table": {"columns": col_names, "rows": points},
    }


PHONE_NAMES = {"apple_health": "Apple Health", "health_connect": "Health Connect"}


def _with_phone(subtitle: str, rows: list[dict]) -> str:
    """Say so in a subtitle when the phone filled days the named source missed."""
    names = [PHONE_NAMES[p] for p in queries.PHONE if any(r.get("source") == p for r in rows)]
    return f"{subtitle}; {' and '.join(names)} on other days" if names else subtitle


def body_tab(session: Session, today: date | None = None) -> list[dict]:
    end = today or date.today()
    start = date(2000, 1, 1)
    charts: list[dict] = []

    def section(title: str) -> None:
        charts.append({"type": "heading", "id": f"body-{len(charts)}", "title": title})

    weights = queries.weight(session, start, end)
    if weights:
        section("Weight and body composition")
        series = [
            ("weight", "Weight", "Garmin Index scale weigh-ins, lb", "Weight", "lb", "weight_lb", "weight_lb"),
            ("bmi", "BMI", "From the scale, using your height, kg/m²", "BMI", "kg/m²", "bmi", "bmi"),
            ("body-fat", "Body fat", "Scale estimate (bioimpedance), %; best read as a trend", "Body fat", "%", "body_fat_pct", "body_fat_pct"),
            ("muscle", "Muscle mass", "Scale estimate (bioimpedance), lb; best read as a trend", "Muscle mass", "lb", "muscle_mass_lb", "muscle_mass_lb"),
            ("body-water", "Body water", "Scale estimate (bioimpedance), %", "Body water", "%", "body_water_pct", "body_water_pct"),
            ("bone", "Bone mass", "Scale estimate (bioimpedance), lb; not a bone density test", "Bone mass", "lb", "bone_mass_lb", "bone_mass_lb"),
        ]
        for cid, title, sub_, name, unit, key, metric in series:
            every = [[w["day"], w[key]] for w in weights if w.get(key) is not None]
            per_day: dict[str, list[float]] = defaultdict(list)
            for day, v in every:
                per_day[day].append(v)
            pts = [[d, _r(statistics.fmean(v))] for d, v in sorted(per_day.items())]  # one point a day; table keeps all
            if len(pts) >= 2:
                spec = _simple_line(cid, title, _with_phone(sub_, weights) + ("; daily average when weighed more than once" if len(every) > len(pts) else ""),
                                    name, unit, pts, ["Day", f"{name} ({unit})"])
                spec["table"]["rows"] = every
                charts.append(_zoned(spec, metric))

    bp = queries.blood_pressure(session, start, end)
    if bp:
        section("Blood pressure")
        for key, title in (("systolic", "Systolic blood pressure"), ("diastolic", "Diastolic blood pressure")):
            pts = [[r["ts"][:10], r[key]] for r in bp]
            spec = _simple_line(f"bp-{key}", title, f"{count(len(bp), 'reading')}, mmHg", title.split()[0], "mmHg", pts, ["Day", "mmHg"])
            spec["series"][0]["markers"] = True
            spec["table"] = {"columns": ["When", "Systolic", "Diastolic", "Pulse", "Source"],
                             "rows": [[r["ts"].replace("T", " "), r["systolic"], r["diastolic"], r["pulse"], r["source"]] for r in bp]}
            charts.append(_zoned(spec, key))

    fit = queries.fitness(session, start, end)
    nights = queries.sleep_recovery(session, start, end)
    as_day = lambda n: date.fromisoformat(n["day"])  # noqa: E731
    vo2 = [[f["day"], f["vo2max"]] for f in fit if f.get("vo2max")]
    rhr = _weekly_mean([(as_day(n), n.get("lowest_hr_bpm")) for n in nights])
    hrv = _weekly_mean([(as_day(n), n.get("avg_hrv_ms")) for n in nights])
    if vo2 or rhr or hrv:
        section("Heart and fitness")
    if vo2:
        charts.append(_zoned(_simple_line("vo2max", "VO2 max", _with_phone("Garmin estimate, ml/kg/min", fit), "VO2 max", "ml/kg/min", vo2, ["Day", "VO2 max"]), "vo2max"))
    if rhr:
        charts.append(_zoned(_simple_line("resting-hr", "Resting heart rate", _with_phone("Oura lowest overnight heart rate, weekly mean, bpm", nights),
                                          "Resting HR", "bpm", rhr, ["Week of", "bpm"]), "lowest_hr"))
    if hrv:
        charts.append(_zoned(_simple_line("hrv", "Heart rate variability", _with_phone("Oura overnight average HRV (RMSSD), weekly mean, ms", nights),
                                          "HRV", "ms", hrv, ["Week of", "ms"]), "hrv"))

    sleep = _weekly_mean([(as_day(n), n.get("sleep_hours")) for n in nights])
    stages = queries.sleep_stages(session, start, end)
    oxygen = queries.spo2(session, start, end)
    step_days = queries.steps(session, start, end)
    intensity = queries.intensity_minutes(session, start, end)
    training: dict[date, float] = defaultdict(float)
    for w in queries.workouts(session, start, end):
        if w.get("duration_min"):
            training[_week(date.fromisoformat(w["day"]))] += w["duration_min"] / 60
    if sleep or stages or oxygen:
        section("Sleep")
    if sleep:
        charts.append(_zoned(_simple_line("sleep", "Sleep", _with_phone("Oura total sleep per night, weekly mean, hours", nights), "Sleep", "h", sleep,
                                          ["Week of", "Hours"]), "sleep_hours"))
    if stages:
        for key, cid, title, metric in (("deep_pct", "deep-sleep", "Deep sleep", "deep_pct"), ("rem_pct", "rem-sleep", "REM sleep", "rem_pct")):
            pts = _weekly_mean([(date.fromisoformat(n["day"]), n[key]) for n in stages])
            spec = _simple_line(cid, title, _with_phone("Oura estimate, share of total sleep, weekly mean, %", stages), title, "%", pts, ["Week of", "%"])
            minutes = key.replace("_pct", "_min")
            spec["table"] = {"columns": ["Night", "% of sleep", "Minutes"], "rows": [[n["day"], n[key], n[minutes]] for n in stages]}
            charts.append(_zoned(spec, metric))
    if oxygen:
        pts = _weekly_mean([(date.fromisoformat(o["day"]), o["spo2_avg_pct"]) for o in oxygen])
        if pts:
            spec = _simple_line("spo2", "Overnight blood oxygen", _with_phone("Oura nightly average SpO2, weekly mean, %", oxygen), "SpO2", "%", pts, ["Week of", "%"])
            spec["table"] = {"columns": ["Night", "Average SpO2 %", "Breathing disturbance index"],
                             "rows": [[o["day"], o["spo2_avg_pct"], o["breathing_disturbance_index"]] for o in oxygen]}
            charts.append(_zoned(spec, "spo2"))
        bdi = _weekly_mean([(date.fromisoformat(o["day"]), o["breathing_disturbance_index"]) for o in oxygen])
        if bdi:
            spec = _simple_line("bdi", "Breathing disturbances", "Oura breathing disturbance index (events per hour), weekly mean",
                                "Breathing disturbance index", "", bdi, ["Week of", "Index"])
            spec["y"]["min"] = 0
            charts.append(_zoned(spec, "bdi"))

    if step_days or intensity or training:
        section("Activity")
    if step_days:
        pts = _weekly_mean([(date.fromisoformat(d["day"]), d["steps"]) for d in step_days])
        spec = _simple_line("steps", "Daily steps", _with_phone("Garmin, average steps per day each week", step_days), "Steps", "steps", pts, ["Week of", "Steps per day"])
        spec["y"]["min"] = 0
        charts.append(_zoned(spec, "steps"))
    if intensity:
        weekly: dict[date, float] = defaultdict(float)
        for d in intensity:
            weekly[_week(date.fromisoformat(d["day"]))] += d["equivalent"]
        pts = [[k.isoformat(), v] for k, v in sorted(weekly.items())]
        spec = _simple_line("intensity", "Intensity minutes", "Garmin moderate minutes plus vigorous minutes counted twice, per week",
                            "Intensity minutes", "min", pts, ["Week of", "Minutes"])
        spec["y"]["min"] = 0
        charts.append(_zoned(spec, "intensity_minutes"))
    if training:
        weeks, d = [], min(training)
        while d <= _week(end):
            weeks.append([d.isoformat(), _r(training.get(d, 0.0))])
            d += timedelta(days=7)
        spec = _simple_line("training", "Training time", "Workouts from Garmin and Oura, merged, hours per week", "Training", "h",
                            weeks, ["Week of", "Hours"])
        spec["y"]["min"] = 0
        charts.append(_zoned(spec, "training_hours"))
    return charts


def _ref_lines(ref: str) -> list[dict]:
    """Reference lines from a range like '<100', 'under 5.7', '65-99' or '>=40'."""
    ref = (ref or "").lower().replace(" to ", "-")
    nums = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", ref)]
    if not nums:
        return []
    if re.search(r"-", ref) and len(nums) >= 2:
        return [{"y": nums[0], "label": f"low end {nums[0]:g}"}, {"y": nums[1], "label": f"high end {nums[1]:g}"}]
    if re.search(r"<|under|below|less", ref):
        return [{"y": nums[0], "label": f"under {nums[0]:g}"}]
    if re.search(r">|over|above|or more", ref):
        return [{"y": nums[0], "label": f"{nums[0]:g} or more"}]
    return []


def _calculated_non_hdl(by_analyte: dict[str, list[LabResult]]) -> list[LabResult]:
    total = {r.collected: r for r in by_analyte.get("Total cholesterol", []) if r.value_num is not None}
    hdl = {r.collected: r for r in by_analyte.get("HDL cholesterol", []) if r.value_num is not None}
    have = {r.collected for r in by_analyte.get("Non-HDL cholesterol", []) if r.value_num is not None}
    out = []
    for day in sorted(set(total) & set(hdl) - have):
        t, h = total[day], hdl[day]
        if labs_unit_ok(t.units, h.units):
            v = round(t.value_num - h.value_num, 1)
            out.append(LabResult(collected=day, test=t.test, analyte="Non-HDL cholesterol", value=f"{v:g}", value_num=v,
                                 units=t.units, ref_range="", flag=None, ordering_doctor="", source="calculated"))
    return out


def labs_unit_ok(a: str, b: str) -> bool:
    from healthsync.labs import unit_key

    return unit_key(a) == unit_key(b)


def _zone_label(r: LabResult, sex: str) -> str:
    from healthsync import labs

    ref = labs.reference_for(r.analyte, r.units, sex)
    if not ref or r.value_num is None:
        return ""
    for z in ref["zones"]:
        if (z.get("min") is None or r.value_num >= z["min"]) and (z.get("max") is None or r.value_num < z["max"]):
            return f"{z['label']} ({ref['source'].split(';')[0]})"
    return ""


def labs_tab(session: Session) -> list[dict]:
    """Every analyte with two or more numeric results gets its own chart, in sections; analytes
    measured once are listed in a table. Analytes are matched by their exact (standard) name."""
    from healthsync import labs
    from healthsync.tenancy import current_profile

    sex = current_profile().sex
    rows = session.scalars(select(LabResult).order_by(LabResult.collected)).all()
    by_analyte: dict[str, list[LabResult]] = defaultdict(list)
    for r in rows:
        by_analyte[r.analyte].append(r)
    # Non-HDL cholesterol is total minus HDL; fill in the panels where the lab did not print it.
    calculated = _calculated_non_hdl(by_analyte)
    for r in calculated:
        by_analyte["Non-HDL cholesterol"].append(r)
    charts, once, section = [], [], None
    for analyte in sorted(by_analyte, key=lambda a: (labs.category_of(a)[:2], a.lower())):
        results = by_analyte[analyte]
        numeric = [r for r in results if r.value_num is not None]
        if len({r.collected for r in numeric}) < 2:
            once.extend(results)
            continue
        cat = labs.category_of(analyte)[2]
        if cat != section:
            charts.append({"type": "heading", "id": f"labs-{len(charts)}", "title": cat})
            section = cat
        by_day: dict[date, LabResult] = {}
        for r in numeric:
            by_day[r.collected] = r  # one per day; the importer keeps one row per test and day
        units = sorted({r.units for r in numeric if r.units})
        ref = next((r.ref_range for r in reversed(results) if r.ref_range), "")
        pts = [[d.isoformat(), r.value_num] + (["calc"] if r.source == "calculated" else []) for d, r in sorted(by_day.items())]
        ref_zones = labs.reference_for(analyte, units[0] if len(units) == 1 else "", sex)
        charts.append(
            {
                "type": "line",
                "id": "lab-" + re.sub(r"[^a-z0-9]+", "-", analyte.lower()).strip("-"),
                "title": analyte,
                "subtitle": f"{count(len(pts), 'result')}, {sorted(by_day)[0]:%b %Y} to {sorted(by_day)[-1]:%b %Y}"
                + (f", {' / '.join(units)}" if units else "")
                + (f"; lab reference {ref}" if ref else "")
                + ("; units differ between results" if len(units) > 1 else "")
                + ("; hollow points are calculated as total minus HDL" if calculated and analyte == "Non-HDL cholesterol" else ""),
                "x": {"kind": "date"},
                "y": {"unit": units[0] if len(units) == 1 else ""},
                "series": [{"name": analyte, "role": "primary", "points": pts, "markers": True}],
                "refs": [] if ref_zones else _ref_lines(ref),
                "zones": ref_zones["zones"] if ref_zones else [],
                "zone_source": ref_zones["source"] if ref_zones else "",
                "zone_url": ref_zones.get("url", "") if ref_zones else "",
                "zone_note": ref_zones.get("note", "") if ref_zones else "",
                "table": {
                    "columns": ["Collected", "Result", "Units", "Reference", "Flag"],
                    "rows": [
                        [d.isoformat(), r.value, r.units, r.ref_range, "calculated" if r.source == "calculated" else (r.flag or "")]
                        for d, r in sorted(by_day.items())
                    ],
                },
            }
        )
    if once:
        once.sort(key=lambda r: (labs.category_of(r.analyte)[:2], r.analyte.lower(), r.collected))
        charts.append(
            {
                "type": "table",
                "id": "labs-once",
                "title": "Measured once",
                "subtitle": "Tests with a single result so far; each gets a chart once it is measured again",
                "table": {
                    "columns": ["Test", "Collected", "Result", "Units", "Zone", "Lab reference", "Flag"],
                    "rows": [
                        [r.analyte, r.collected.isoformat(), r.value, r.units, _zone_label(r, sex), r.ref_range, r.flag or ""]
                        for r in once
                    ],
                },
            }
        )
    return charts


def build(session: Session, tab: str) -> list[dict]:
    specs = {"glucose": glucose_tab, "meals": meals_tab, "body": body_tab, "labs": labs_tab}[tab](session)
    for spec in specs:
        # A weekly point sits at the week's first day (a Sunday). Mark it so the chart says
        # "Week of Nov 29 to Dec 5" rather than leaving "Nov 29" to read as the last day of data.
        cols = (spec.get("table") or {}).get("columns") or []
        if spec.get("type") == "line" and cols[:1] == ["Week of"]:
            spec.setdefault("x", {})["period"] = "week"
    return specs


EMPTY = {
    "glucose": "No glucose readings yet. Upload a Clarity CSV export.",
    "meals": "No meals with glucose readings yet. Log a meal here, or upload the Clarity CSV, then the PDF report.",
    "body": "No Oura or Garmin data yet. Connect them on the Connections page.",
    "labs": "No lab results yet. Upload a lab results CSV.",
}


def page(session: Session, tab: str) -> dict:
    """One Charts tab: its specs, the glucose date span, when Oura and Garmin last synced, and the
    message for when there is nothing to draw. The web page and the app both use it."""
    specs = build(session, tab)
    span = glucose_span(session)
    synced = max((r["last_success"] for r in queries.sync_status(session) if r["last_success"]), default=None)
    return {
        "tab": tab,
        "label": TABS[tab],
        "specs": specs,
        "glucose_span": [span[0].isoformat(), span[1].isoformat()] if span else None,
        "last_synced": synced,
        "empty_message": EMPTY[tab],
    }
