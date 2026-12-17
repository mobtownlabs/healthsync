"""The report as a structured document, written by fixed rules from facts.py.

The rules say what the data shows and nothing more. They give no causes, advice or diagnosis, they
name the range or guideline a figure is set against, they say when there is too little data, and they
leave a line out rather than guess. Differences are taken between the rounded figures on the page, so
the reader can check them. All text is plain. pdf.py escapes it when it draws the page.

A document is {title, name, prepared, period, summary: {paragraph, bullets, wants}, sections, footer}.
A section is {key, title, blocks}. Block kinds are text, subheading, bullets, table, chart,
questions and checklist. Tables with the same `set` are drawn with the same column widths.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Callable

from sqlalchemy.orm import Session

from healthsync import queries
from healthsync.visit_report import facts as fx
from healthsync.visit_report.reports import ReportIn, title_of
from healthsync.words import noun

# Changes smaller than these are called about the same.
STEADY = {"glucose": 5, "weight": 2, "vo2max": 1, "heart_rate": 2, "a1c": 0.2}
MEAL_LEAD = 5  # mg/dL by which one meal's rise must lead the next before a title names it
FLAGS = {"H": "high", "HH": "high", "L": "low", "LL": "low", "A": "outside the lab's range", "C": "critical"}
CHART_DATA = ("panels", "markers", "bands", "hours", "rows", "range", "x0", "x1")


# ---------------------------------------------------------------- words


def day(d: date | str) -> str:
    d = date.fromisoformat(d[:10]) if isinstance(d, str) else d
    return f"{d:%b} {d.day}, {d.year}"


def short(d: date) -> str:
    return f"{d:%b} {d.day}"


def span(a: date, b: date) -> str:
    if a == b:
        return day(a)
    return f"{short(a) if a.year == b.year else day(a)} to {day(b)}"


def pct(v: float) -> str:
    return f"{v:.1f}%" if 0 < v < 1 or 99 < v < 100 else f"{v:.0f}%"


def plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n:,} {noun(n, one, many)}"


def join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}" if items else ""


def capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def clip(text: str, n: int = 140) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def text(value: str, small: bool = False) -> dict:
    return {"kind": "text", "text": value, "small": small}


def bullets(items: list[tuple[str, str] | None]) -> list[dict]:
    rows = [{"label": i[0], "text": i[1]} for i in items if i]
    return [{"kind": "bullets", "items": rows}] if rows else []


def table(columns: list[str], rows: list[list[str]]) -> dict:
    return {"kind": "table", "columns": columns, "rows": rows}


def chart(name: str, title: str, subtitle: str, note: str = "", **data: Any) -> dict:
    return {"kind": "chart", "name": name, "title": title, "subtitle": subtitle, "note": note, **data}


def points(rows: list[tuple[date, float]]) -> list[list]:
    return [[d.isoformat(), v] for d, v in rows]


def moved(now: float, before: float, steady: float, shown: Callable[[float], str]) -> str:
    """How a figure compares with an earlier one, from the two as printed."""
    diff = round(float(shown(now)) - float(shown(before)), 4)
    if abs(diff) < steady:
        return f"about the same as {shown(before)}"
    return f"{'up' if diff > 0 else 'down'} from {shown(before)}"


def a1c(v: float) -> str:
    """6.0 rather than 6, and a second decimal only when the lab gave one."""
    return f"{v:.1f}" if round(v, 1) == v else f"{v:g}"


# ---------------------------------------------------------------- medication


def _dose_words(d: fx.Drug) -> str:
    return "None logged" if not d.amounts else ", ".join(f"{mg:g} mg from {short(x)}" for x, mg in d.amounts[-4:]) \
        if len(d.amounts) > 1 else f"{d.amounts[0][1]:g} mg"


def _interval(d: fx.Drug) -> str:
    if d.usual is None:
        return "Too few to say"
    return "Daily or more often" if d.usual <= 1 else f"{d.usual:g} days"


def _gap_bands(f: fx.Facts) -> list[dict]:
    drug = f.focal
    return [{"from": a.isoformat(), "to": b.isoformat(), "label": f"No doses logged, {(b - a).days} days"} for a, b in drug.gaps] if drug else []


def _weekly_chart(f: fx.Facts) -> dict | None:
    pts = fx.weekly_points(f)
    known = [v for _, v in pts if v is not None]
    if len(known) < 2:
        return None
    drug = f.focal
    by_key = {s["key"]: s for s in f.stretches if s["enough"]}
    if drug and "gap" in by_key:
        a, b = drug.longest_gap
        title = f"Mean glucose was {by_key['gap']['stats']['mean_mg_dl']:.0f} mg/dL in {(b - a).days} days with no doses logged"
        if "before" in by_key:
            title += f" and {by_key['before']['stats']['mean_mg_dl']:.0f} before"
    else:
        title = f"Weekly mean glucose ran between {min(known):.0f} and {max(known):.0f} mg/dL"
    subtitle = "Weekly mean glucose, mg/dL, weeks starting Sunday." + (f" Triangles are logged {drug.name} doses." if drug else "")
    left_out = any(v is None for _, v in pts)
    return chart(
        "weekly_glucose", title, subtitle, "Weeks with readings on fewer than two days are left out." if left_out else "",
        x0=f.prior[0].isoformat() if not drug else min(f.prior[0], drug.days[0]).isoformat(), x1=f.end.isoformat(),
        panels=[{"label": "", "mark": "line", "points": pts, "digits": 0}],
        markers=[{"label": "Doses", "dates": [d.isoformat() for d in drug.days]}] if drug else [], bands=_gap_bands(f))


def _medication(f: fx.Facts) -> list[dict]:
    if not f.drugs:
        return []
    blocks, drug = [], f.focal
    window = span(f.prior[0], f.end)
    if drug:
        opener = (f"From {window} the log has {plural(len(drug.days), drug.name + ' dose')}, usually {drug.usual:g} days apart.")
        gap = drug.longest_gap
        if gap:
            length = (gap[1] - gap[0]).days
            if drug.open_gap and gap[1] == f.end:
                opener += f" The last one was on {day(gap[0])}, {length} days before the end of this report."
            else:
                opener += f" The longest stretch without one was {length} days, {span(*gap)}."
    else:
        opener = f"From {window} the log has doses of {join([d.name for d in f.drugs])}."
    blocks.append(text(opener))
    if drug and (c := _weekly_chart(f)):
        blocks.append(c)
    if len([s for s in f.stretches if s["enough"]]) > 1:
        rows = []
        for s in f.stretches:
            g = s["stats"]
            logged = "None logged" if s["key"] == "gap" else "Logged"
            rows.append([span(s["from"], s["to"]), logged] + ([
                f"{g['mean_mg_dl']:.0f}", f"{g['gmi_pct']:.1f}%", pct(g["time_70_140_pct"]),
                f"{g['overnight_median_mg_dl']:.0f}" if g.get("overnight_median_mg_dl") is not None else "No readings",
            ] if s["enough"] else ["Too little data", "", "", ""]))
        blocks.append(table(["Period", f"{drug.name} doses", "Mean glucose (mg/dL)", "GMI", "Time in 70 to 140", "Median, 2 to 6 am (mg/dL)"], rows))
    blocks.append(table(["Medication", "Doses logged", "Usual time between", "First and last", "Dose"],
                        [[d.name, str(len(d.days)), _interval(d), span(d.days[0], d.days[-1]), _dose_words(d)] for d in f.drugs]))
    by_key = {s["key"]: s["stats"] for s in f.stretches if s["enough"]}
    around = None
    if "gap" in by_key and len(by_key) > 1:
        mean = {k: f"{v['mean_mg_dl']:.0f}" for k, v in by_key.items()}
        gap_words = f"the {(drug.longest_gap[1] - drug.longest_gap[0]).days} days without a logged dose"
        if len(mean) == 3:
            around = f"{mean['before']} mg/dL before {gap_words}, {mean['gap']} during them and {mean['after']} after"
        elif "before" in mean:
            around = f"{mean['before']} mg/dL before {gap_words} and {mean['gap']} during them"
        else:
            around = f"{mean['gap']} mg/dL during {gap_words} and {mean['after']} after"
    blocks += bullets([
        ("Glucose around the gap.", f"Mean glucose was {around}.") if around else None,
        ("What this cannot show.", "Meals, activity, sleep and the sensor can change over the same weeks, so the comparison does "
         "not show what caused a difference.") if around else None,
        ("On the profile without a logged dose.", f"{join(f.listed_only)}.") if f.listed_only else None,
    ])
    return blocks


# ---------------------------------------------------------------- glucose


def _glucose_rows(f: fx.Facts) -> list[list[str]]:
    g = f.readout["glucose"]
    stats = ([g["prior"]] if f.enough_prior_glucose else []) + [g["current"]]
    covered = ([f.glucose_days(*f.prior)] if f.enough_prior_glucose else []) + [f.glucose_days(f.start, f.end)]

    def night(s: dict) -> str:
        return f"{s['overnight_median_mg_dl']:.0f} mg/dL" if s.get("overnight_median_mg_dl") is not None else "No readings"

    return [
        ["Mean glucose", *(f"{s['mean_mg_dl']:.0f} mg/dL" for s in stats)],
        ["GMI", *(f"{s['gmi_pct']:.1f}%" for s in stats)],
        ["Time in 70 to 140", *(pct(s["time_70_140_pct"]) for s in stats)],
        ["Time above 180", *(pct(s["time_above_180_pct"]) for s in stats)],
        ["Time below 70", *(pct(s["time_below_70_pct"]) for s in stats)],
        ["SD and CV", *(f"{s['sd_mg_dl']:.0f} mg/dL, {s['cv_pct']:.0f}%" for s in stats)],
        ["Median from 2 to 6 am", *(night(s) for s in stats)],
        ["Days with readings", *(f"{n} of {f.days}" for n in covered)],
    ]


def _glucose(f: fx.Facts) -> list[dict]:
    g = f.readout["glucose"]
    if not g["has_data"]:
        return []
    now, n = g["current"], f.glucose_days(f.start, f.end)
    if not f.enough_glucose:
        return [text(f"There are glucose readings on {n} of {f.days} days, too few to describe a pattern.")]
    opener = f"Glucose averaged {now['mean_mg_dl']:.0f} mg/dL"
    if f.enough_prior_glucose:
        diff = int(f"{now['mean_mg_dl']:.0f}") - int(f"{g['prior']['mean_mg_dl']:.0f}")
        opener += (f", about the same as the {g['prior']['mean_mg_dl']:.0f} in the {f.days} days before." if abs(diff) < STEADY["glucose"]
                   else f", {abs(diff)} {'higher' if diff > 0 else 'lower'} than in the {f.days} days before.")
    else:
        opener += "."
        before = f.glucose_days(*f.prior)
        opener += f" The {f.days} days before had readings on {plural(before, 'day')}, too few to compare." if before else ""
    blocks = [text(opener)]
    if not f.focal and (c := _weekly_chart(f)):
        blocks.append(c)
    top = low = None
    if len(f.hours) == 24:
        top, low = max(f.hours, key=lambda h: h["median"]), min(f.hours, key=lambda h: h["median"])
        spread = top["median"] - low["median"]
        title = (f"Glucose is highest around {fx.clock(top['hour'])} and lowest around {fx.clock(low['hour'])}" if spread >= 10
                 else f"Median glucose stays between {low['median']:.0f} and {top['median']:.0f} mg/dL through the day")
        blocks.append(chart(
            "glucose_by_hour", title, f"Glucose by hour of the day, mg/dL, {span(f.start, f.end)}.",
            f"{now['readings']:,} readings on {n} of {f.days} days.", range=[queries.LOW, queries.HIGH_STRICT],
            hours=[{k: h[k] for k in ("hour", "p5", "p25", "median", "p75", "p95")} for h in f.hours]))
    columns = ["Measure", *([span(*f.prior)] if f.enough_prior_glucose else []), span(f.start, f.end)]
    blocks.append(table(columns, _glucose_rows(f)))
    below, above = now["time_below_70_pct"], now["time_above_180_pct"]
    night, before_night = now.get("overnight_median_mg_dl"), g["prior"].get("overnight_median_mg_dl")
    compare = f", {moved(night, before_night, STEADY['glucose'], '{:.0f}'.format)} in the {f.days} days before" \
        if night is not None and before_night is not None and f.enough_prior_glucose else ""
    blocks += bullets([
        ("Overnight.", f"The median from 2 to 6 am was {night:.0f} mg/dL{compare}.") if night is not None else None,
        ("Highest hour.", f"From {fx.clock(top['hour'])} to {fx.clock(top['hour'] + 1)} the median was {top['median']:.0f} mg/dL, and a quarter "
         f"of readings were above {top['p75']:.0f}.") if top else None,
        ("Below 70.", f"{pct(below)} of readings were below 70 mg/dL. The lowest was {now['min_mg_dl']:.0f}." if now["min_mg_dl"] < queries.LOW
         else "No readings were below 70 mg/dL."),
        ("Above 180.", f"{pct(above)} of readings were above 180 mg/dL. The highest was {now['max_mg_dl']:.0f}." if now["max_mg_dl"] > 180
         else "No readings were above 180 mg/dL."),
    ])
    return blocks


# ---------------------------------------------------------------- meals


def _meals(f: fx.Facts) -> list[dict]:
    m = f.readout["meals"]
    if not m["has_data"]:
        return []
    opener = f"The log has {plural(m['meals_logged'], 'meal')} on {plural(m['days_logged'], 'day')}."
    if len(f.meals) < fx.MIN_MEALS:
        return [text(opener + f" {capital(plural(len(f.meals), 'meal')) if f.meals else 'None'} of them "
                     f"{'has' if len(f.meals) == 1 else 'have'} glucose readings before and after, too few to compare.")]
    if len(f.meals) < m["meals_logged"]:
        opener += f" Glucose readings before and after are on file for {len(f.meals)} of them."
    opener += (f" Glucose rose a median of {m['median_rise_mg_dl']:.0f} mg/dL in the two hours after eating, and "
               f"{m['pct_peak_over_140']}% of the meals peaked above 140 mg/dL.")
    blocks = [text(opener)]
    slots, foods = fx.meal_groups(f)
    if slots:
        lead = len(slots) > 1 and round(slots[0]["rise"]) - round(slots[1]["rise"]) >= MEAL_LEAD
        title = (f"Glucose rose most after {slots[0]['label'].lower()}, a median of {slots[0]['rise']:.0f} mg/dL" if lead
                 else f"Glucose rose a median of {m['median_rise_mg_dl']:.0f} mg/dL after meals")
        blocks.append(chart(
            "meals", title, "Median glucose before eating and at the 2-hour peak, mg/dL. Number of meals in brackets.",
            "Breakfast is before 11 am, lunch from 11 am to 4 pm and dinner after 4 pm. Each figure is its own median, so the rise may "
            "not equal the peak minus the start." + (" A meal can count under more than one food." if foods else ""), rows=slots + foods))
    largest = sorted(f.meals, key=lambda r: -r["rise_mg_dl"])[:5]
    blocks.append({"kind": "subheading", "text": "The five largest rises" if len(largest) == 5 else "The largest rises"})
    blocks.append(table(
        ["When", "Meal", "Carbs (g)", "Before, peak (mg/dL)", "Rise"],
        [[f"{short(date.fromisoformat(r['ts'][:10]))}, {_time(r['ts'])}", clip(r["description"]) or "No description",
          f"{r['carbs_used_g']:.0f}" if r["carbs_used_g"] is not None else "", f"{r['pre_mg_dl']:.0f}, {r['peak_mg_dl']:.0f}",
          f"{r['rise_mg_dl']:.0f}"] for r in largest]))
    small = [g for g in foods if g["n"] < 8]
    blocks += bullets([("Small groups.", f"{plural(len(small), 'food')} in the chart {'has' if len(small) == 1 else 'have'} fewer than 8 meals, "
                        "so read that order as a hint.") if small else None])
    return blocks


def _time(ts: str) -> str:
    h, m = int(ts[11:13]), ts[14:16]
    return f"{h % 12 or 12}:{m} {'am' if h < 12 else 'pm'}"


# ---------------------------------------------------------------- exercise


def _fitness_chart(f: fx.Facts) -> dict | None:
    weeks = fx.weekly_workouts(f)
    vo2 = [(d, round(v, 1)) for d, v in f.vo2max]
    panels = []
    if len(vo2) > 1:
        panels.append({"label": "VO2 max, estimated", "mark": "line", "points": points(vo2), "digits": 1})
        first, last = vo2[0], vo2[-1]
        title = f"VO2 max was {last[1]:.1f} on {day(last[0])}, {moved(last[1], first[1], STEADY['vo2max'], '{:.1f}'.format)} on {day(first[0])}"
    if len(weeks) > 1:
        panels.append({"label": "Workouts, hours a week", "mark": "bars", "points": weeks, "digits": 1})
        if len(panels) == 1:
            title = f"Workouts averaged {fx.workout_hours(f, f.start, f.end):.1f} hours a week in the last {f.days} days"
    if not panels:
        return None
    x0 = min(date.fromisoformat(p["points"][0][0]) for p in panels)
    return chart("fitness", title, f"{span(x0, f.end)}.", "Weeks start on Sunday. The last week may be part of a week." if len(weeks) > 1 else "",
                 x0=x0.isoformat(), x1=f.end.isoformat(), panels=panels, markers=[], bands=[])


def _exercise(f: fx.Facts) -> list[dict]:
    a = f.readout["activity"]
    c = _fitness_chart(f)
    if not a["has_data"] and not c:
        return []
    now, before = a.get("current") or {}, a.get("prior") or {}
    n = now.get("workouts") or 0
    hours, hours_before = fx.workout_hours(f, f.start, f.end), fx.workout_hours(f, *f.prior)
    n_before = sum(f.prior[0].isoformat() <= w["day"] <= f.prior[1].isoformat() for w in f.workouts)
    if n:
        opener = f"The last {f.days} days have {plural(n, 'workout')}, {hours:.1f} hours a week."
        opener += f" The {f.days} days before had {n_before}, {hours_before:.1f} hours a week." if n_before else ""
    else:
        opener = f"No workouts are on file for the last {f.days} days."
    blocks = [text(opener)] + ([c] if c else [])
    rows = []
    for label, key, fmt in (("Steps a day", "avg_steps", "{:,.0f}"), ("Intensity minutes a week", "intensity_minutes_per_week", "{:,.0f}")):
        if now.get(key) is not None or before.get(key) is not None:
            rows.append([label, *(fmt.format(x[key]) if x.get(key) is not None else "No data" for x in (before, now))])
    if n or n_before:
        rows.append(["Workouts", str(n_before), str(n)])
        rows.append(["Workout hours a week", f"{hours_before:.1f}", f"{hours:.1f}"])
    if rows:
        blocks.append(table(["Measure", span(*f.prior), span(f.start, f.end)], rows))
    kinds = now.get("workouts_by_type") or []
    blocks += bullets([("Kinds of workout.", join([f"{k['activity']} ({k['count']})" for k in kinds[:5]]).capitalize() + ".") if kinds else None])
    return blocks


# ---------------------------------------------------------------- labs


def _result(r: dict) -> str:
    units = r["units"] or ""
    value = f"{r['latest']}{units}" if units == "%" else f"{r['latest']} {units}".strip()
    flag = FLAGS.get((r["flag"] or "").upper())
    return f"{value} ({flag})" if flag else value


def _a1c_chart(f: fx.Facts) -> dict | None:
    rows, units = fx.lab_series(f, "Hemoglobin A1c")
    if len(rows) < 2 or units != "%":
        return None
    (d0, v0), (d1, v1) = rows[-2], rows[-1]
    edge = fx.first_boundary(f, "Hemoglobin A1c", units)
    return chart("a1c", f"A1c was {a1c(v1)}% on {day(d1)}, {moved(v1, v0, STEADY['a1c'], a1c)}% on {day(d0)}", f"Hemoglobin A1c, %, {len(rows)} results.",
                 "The dashed line is the ADA guideline boundary." if edge else "", x0=rows[0][0].isoformat(), x1=f.end.isoformat(),
                 panels=[{"label": "", "mark": "line", "points": points(rows), "digits": 1,
                          "ref": {"y": edge[0], "label": f"{edge[1]} range starts at {edge[0]:g}%"} if edge else None}], markers=[], bands=[])


def _lipid_chart(f: fx.Facts) -> dict | None:
    panels, title = [], ""
    for analyte in fx.LIPIDS:
        rows, units = fx.lab_series(f, analyte)
        if len(rows) < 2:
            continue
        edge = fx.first_boundary(f, analyte, units)
        floor = analyte == "HDL cholesterol"
        label = analyte + (f", guideline {edge[0]:g} or more" if edge and floor else f", guideline under {edge[0]:g}" if edge else "")
        panels.append({"label": label, "mark": "line", "points": points(rows), "digits": 0, "ref": {"y": edge[0], "label": ""} if edge else None})
        if edge and not title:
            n = sum(v >= edge[0] for _, v in rows)
            at = f"{edge[0]:g} {units}"
            title = (f"{analyte} was {at} or higher in {'all' if n == len(rows) else f'{n} of'} {len(rows)} tests" if n
                     else f"{analyte} was under {at} in all {len(rows)} tests")
    if not panels:
        return None
    dates = [p[0] for panel in panels for p in panel["points"]]
    return chart("lipids", title or "Lipid results over time", f"{span(date.fromisoformat(min(dates)), date.fromisoformat(max(dates)))}.",
                 "Dashed lines are general guideline levels. A personal target may differ." if any(p["ref"] for p in panels) else "",
                 x0=min(dates), x1=f.end.isoformat(), panels=panels, markers=[], bands=[])


def _labs(f: fx.Facts) -> list[dict]:
    labs = f.readout["labs"]
    if not labs["has_data"]:
        return []
    results = labs["results"]
    newest = max(r["latest_date"] for r in results)
    opener = f"The most recent results are from {day(newest)}."
    if not labs["in_period"]:
        opener += f" None were collected in the {f.days} days of this report."
    flagged = [r for r in results if (r["flag"] or "").upper() in FLAGS]
    opener += f" The lab marked the latest result of {plural(len(flagged), 'test')} out of {len(results)} as outside its range." if flagged else ""
    blocks = [text(opener)] + [c for c in (_a1c_chart(f), _lipid_chart(f)) if c]
    groups: dict[str, list[list[str]]] = {}
    for r in results:
        before = ""
        if r["previous"] is not None:
            units = r["previous_units"] or ""
            same = units == (r["units"] or "")
            before = f"{r['previous']}{units if units == '%' else '' if same else ' ' + units} on {day(r['previous_date'])}"
        groups.setdefault(r["category"], []).append([clip(r["analyte"], 80), _result(r), day(r["latest_date"]), before or "None", r["ref_range"] or "Not given"])
    for name, rows in groups.items():
        if len(groups) > 1:
            blocks.append({"kind": "subheading", "text": name})
        blocks.append({**table(["Test", "Latest", "Collected", "Result before", "Lab range"], rows), "set": "labs"})
    return blocks


# ---------------------------------------------------------------- weight, heart rate, blood pressure


def _weight_chart(f: fx.Facts) -> dict | None:
    rows = fx.daily_weights(f)
    if len(rows) < 2:
        return None
    (d0, v0), (d1, v1) = rows[0], rows[-1]
    title = (f"Weight went from {v0:g} lb on {day(d0)} to {v1:g} lb on {day(d1)}" if abs(v1 - v0) >= STEADY["weight"]
             else f"Weight was {v1:g} lb on {day(d1)}, about the same as {v0:g} on {day(d0)}")
    return chart("weight", title, "Weight, lb. Weigh-ins on the same day are averaged.", x0=d0.isoformat(), x1=f.end.isoformat(),
                 panels=[{"label": "", "mark": "line", "points": points(rows), "digits": 1}], markers=[], bands=[])


SOURCE_NAMES = {"oura": "Oura", "garmin": "Garmin", "apple_health": "Apple Health", "health_connect": "Health Connect"}


def _overnight_chart(f: fx.Facts) -> dict | None:
    source, months = fx.monthly_nights(f)
    hr = [(m["month"], m["hr"]) for m in months if m["hr"] is not None]
    hrv = [(m["month"], m["hrv"]) for m in months if m["hrv"] is not None]
    panels = [{"label": label, "mark": "line", "points": points(rows), "digits": digits}
              for label, rows, digits in (("Lowest overnight heart rate, bpm", hr, 1), ("Overnight heart rate variability, ms", hrv, 1)) if len(rows) > 1]
    if not panels:
        return None

    def month(d: date) -> str:
        return f"{d:%b %Y}"

    rows, what, unit = (hr, "Lowest overnight heart rate", "bpm") if len(hr) > 1 else (hrv, "Overnight heart rate variability", "ms")
    title = f"{what} averaged {rows[-1][1]:.1f} {unit} in {month(rows[-1][0])}, {moved(rows[-1][1], rows[0][1], STEADY['heart_rate'], '{:.1f}'.format)} in {month(rows[0][0])}"
    return chart("overnight", title, f"Monthly means from {SOURCE_NAMES.get(source, source)}.",
                 f"Months with fewer than {fx.MIN_NIGHTS} nights are left out. The first and last month may be part of a month.", monthly=True,
                 x0=min(p["points"][0][0] for p in panels), x1=max(p["points"][-1][0] for p in panels), panels=panels, markers=[], bands=[])


def _bp_words(f: fx.Facts) -> str | None:
    bp = f.readout["blood_pressure"]
    if not bp["has_data"]:
        return f"No readings in this period. The last one on file is from {day(f.blood_pressure[-1]['ts'])}." if f.blood_pressure else None
    rows = [r for r in f.blood_pressure if r["ts"][:10] >= f.start.isoformat()]
    if len(rows) == 1:
        return f"One reading, {rows[0]['systolic']} over {rows[0]['diastolic']} on {day(rows[0]['ts'])}."
    high = sum(r["systolic"] >= 130 or r["diastolic"] >= 80 for r in rows)
    out = (f"{bp['readings']} readings from {span(date.fromisoformat(bp['first']), date.fromisoformat(bp['last']))} average "
           f"{bp['avg_systolic']:.0f} over {bp['avg_diastolic']:.0f}. They range from {min(r['systolic'] for r in rows)} to "
           f"{max(r['systolic'] for r in rows)} systolic and {min(r['diastolic'] for r in rows)} to {max(r['diastolic'] for r in rows)} diastolic. "
           f"{high} of {len(rows)} readings {'was' if high == 1 else 'were'} at or above 130 systolic or 80 diastolic.")
    over = bp["above_180_or_120"]
    return out + (f" {plural(over, 'reading')} {'was' if over == 1 else 'were'} above 180 systolic or 120 diastolic." if over else "")


SLEEP_ROWS = (("Sleep a night", "sleep_hours", "{:.1f} h"), ("Lowest overnight heart rate", "lowest_overnight_hr_bpm", "{:.0f} bpm"),
              ("HRV, Oura", "hrv_ms_oura", "{:.0f} ms"), ("HRV, phone", "hrv_ms_phone", "{:.0f} ms"), ("HRV, Garmin", "hrv_ms_garmin", "{:.0f} ms"),
              ("Resting heart rate, Garmin", "resting_hr_bpm_garmin", "{:.0f} bpm"), ("Oura readiness score", "readiness_score", "{:.0f}"))


def _body(f: fx.Facts) -> tuple[str, list[dict]]:
    w, sleep, bp = f.readout["weight"], f.readout["sleep"], _bp_words(f)
    weight_chart, overnight = _weight_chart(f), _overnight_chart(f)
    parts = (["weight"] if w["has_data"] or weight_chart else []) + (["sleep", "heart rate"] if sleep["has_data"] or overnight else []) \
        + (["blood pressure"] if bp else [])
    if not parts:
        return "", []
    said = []
    if w["has_data"]:
        first, last = w["first"], w["latest"]
        if w["weigh_ins"] > 1 and first["day"] != last["day"]:
            same = abs(last["weight_lb"] - first["weight_lb"]) < STEADY["weight"]
            said.append(f"Weight was {last['weight_lb']:g} lb on {day(last['day'])}, " + (f"about the same as {first['weight_lb']:g}" if same else
                        f"{'up' if last['weight_lb'] > first['weight_lb'] else 'down'} {abs(last['weight_lb'] - first['weight_lb']):.1f} lb from {first['weight_lb']:g}")
                        + f" on {day(first['day'])}.")
        else:
            said.append(f"Weight was {last['weight_lb']:g} lb on {day(last['day'])}.")
    if sleep["has_data"] and sleep["current"]["sleep_hours"] is not None:
        said.append(f"Sleep averaged {sleep['current']['sleep_hours']:.1f} hours over {plural(sleep['current']['nights'], 'night')}.")
    blocks = [text(" ".join(said))] if said else []
    blocks += [c for c in (weight_chart, overnight) if c]
    if sleep["has_data"]:
        now, before = sleep["current"], sleep["prior"]
        compare = before["nights"] >= fx.MIN_NIGHTS
        rows = [[label, *(fmt.format(x[key]) if x[key] is not None else "No data" for x in ([before] if compare else []) + [now])]
                for label, key, fmt in SLEEP_ROWS if now[key] is not None or (compare and before[key] is not None)]
        blocks.append(table(["Measure", *([span(*f.prior)] if compare else []), span(f.start, f.end)], rows))
    fat = (w.get("latest") or {}).get("body_fat_pct")
    blocks += bullets([
        ("Body composition.", f"The scale estimated {fat:.1f}% body fat on {day(w['latest']['day'])}. Scales estimate this and can differ from a scan.") if fat else None,
        ("Blood pressure.", bp) if bp else None,
    ])
    return capital(join(parts)), blocks


# ---------------------------------------------------------------- what the person supplied


def _paragraphs(value: str) -> list[dict]:
    return [text(line) for line in value.split("\n") if line.strip()]


def _questions(inputs: ReportIn) -> list[dict]:
    groups: dict[str, list[str]] = {}
    for q in inputs.questions:
        groups.setdefault(q.topic, []).append(q.text)
    return [{"kind": "questions", "groups": [{"topic": t, "items": items} for t, items in groups.items()]}] if groups else []


# ---------------------------------------------------------------- summary, sources and the whole


def _summary_bullets(f: fx.Facts) -> list[tuple[str, str] | None]:
    r = f.readout
    out: list[tuple[str, str] | None] = []
    g = r["glucose"]
    if g["has_data"]:
        now = g["current"]
        if f.enough_glucose:
            said = (f"Mean {now['mean_mg_dl']:.0f} mg/dL, GMI {now['gmi_pct']:.1f}%, {pct(now['time_70_140_pct'])} of readings in 70 to 140, "
                    f"CV {now['cv_pct']:.0f}%.")
            if f.enough_prior_glucose:
                said += f" The {f.days} days before averaged {g['prior']['mean_mg_dl']:.0f} mg/dL and GMI {g['prior']['gmi_pct']:.1f}%."
        else:
            said = f"Readings on {f.glucose_days(f.start, f.end)} of {f.days} days, too few to describe a pattern."
        out.append((f"Glucose, last {f.days} days.", said))
    for d in [x for x in f.drugs if x.scheduled][:3]:
        said = f"{plural(len(d.days), 'dose')} logged from {span(d.days[0], d.days[-1])}."
        if d.longest_gap:
            a, b = d.longest_gap
            said += f" No doses logged for {(b - a).days} days, {short(a) if a.year == b.year else day(a)} to {short(b) if a.year == b.year else day(b)}."
        out.append((f"{d.name}.", said))
    m = r["meals"]
    if m["has_data"] and len(f.meals) >= fx.MIN_MEALS:
        out.append(("Meals.", f"{plural(m['meals_logged'], 'meal')} logged. Glucose rose a median of {m['median_rise_mg_dl']:.0f} mg/dL afterward, and "
                    f"{m['pct_peak_over_140']}% peaked above 140."))
    if r["weight"]["has_data"]:
        w, first = r["weight"]["latest"], r["weight"]["first"]
        said = f"{w['weight_lb']:g} lb on {day(w['day'])}" + (f" (BMI {w['bmi']:g})" if w.get("bmi") else "")
        if first["day"] != w["day"]:
            said += f", {moved(w['weight_lb'], first['weight_lb'], STEADY['weight'], '{:g}'.format)} on {day(first['day'])}"
        out.append(("Weight.", said + "."))
    bp = r["blood_pressure"]
    if bp["has_data"]:
        out.append(("Blood pressure.", f"{plural(bp['readings'], 'reading')}, averaging {bp['avg_systolic']:.0f} over {bp['avg_diastolic']:.0f}."))
    said = []
    if (r["activity"].get("current") or {}).get("workouts"):
        said.append(f"{plural(r['activity']['current']['workouts'], 'workout')}, {fx.workout_hours(f, f.start, f.end):.1f} hours a week.")
    if f.vo2max:
        said.append(f"VO2 max was {f.vo2max[-1][1]:.1f} on {day(f.vo2max[-1][0])}.")
    if said:
        out.append(("Exercise.", " ".join(said)))
    sleep = r["sleep"]
    if sleep["has_data"] and sleep["current"]["sleep_hours"] is not None:
        s = sleep["current"]
        hr = f", with a lowest heart rate of {s['lowest_overnight_hr_bpm']:.0f} bpm" if s["lowest_overnight_hr_bpm"] is not None else ""
        out.append(("Sleep.", f"{s['sleep_hours']:.1f} hours a night over {plural(s['nights'], 'night')}{hr}."))
    if r["labs"]["has_data"]:
        rows, units = fx.lab_series(f, "Hemoglobin A1c")
        newest = max(x["latest_date"] for x in r["labs"]["results"])
        said = f"The latest are from {day(newest)}."
        if rows and units == "%":
            said += f" A1c was {a1c(rows[-1][1])}% on {day(rows[-1][0])}."
        ldl, ldl_units = fx.lab_series(f, "LDL cholesterol")
        if ldl:
            said += f" LDL cholesterol was {ldl[-1][1]:g} {ldl_units} on {day(ldl[-1][0])}."
        out.append(("Labs.", said))
    return out


def _paragraph(f: fx.Facts, anything: bool) -> str:
    p = f.profile
    name = p.owner_name.strip()
    born = None
    try:
        born = date.fromisoformat(p.birth_date)
    except ValueError:
        pass
    who = ""
    if name and born:
        age = f.end.year - born.year - ((f.end.month, f.end.day) < (born.month, born.day))
        who = f"{name}, {age} (born {day(born)}). "
    elif born:
        who = f"Born {day(born)}. "
    period = f"This report covers {span(f.start, f.end)}"
    if not anything:
        return f"{who}healthsync has no health data for these dates, {span(f.start, f.end)}."
    meds = f" Medications on the profile are {join(p.medication_list)}." if p.medication_list else ""
    return f"{who}{period} and compares it with the {f.days} days before.{meds}"


def _sources(f: fx.Facts, inputs: ReportIn, source: str) -> list[dict]:
    r = f.readout
    items: list[tuple[str, str] | None] = []
    in_period = sorted(d for d in f.daily_glucose if d >= f.start)
    if in_period:
        items.append(("Glucose.", f"A continuous glucose monitor, {r['glucose']['current']['readings']:,} readings on {len(in_period)} of {f.days} days, "
                      f"{span(in_period[0], in_period[-1])}. Monitor readings can differ from a lab draw. GMI is worked out from the mean, not measured."))
    if f.meals:
        items.append(("Meals.", "Logged by hand with carb counts or estimates from the description. A meal that was not logged does not appear."))
    if f.drugs:
        items.append(("Doses.", "As logged. A dose that was taken but not logged looks the same as a missed one."))
    devices = sorted({SOURCE_NAMES.get(s, s) for s in [n["source"] for n in f.nights] + [w["source"] for w in f.weights]
                      + [x for w in f.workouts for x in w["sources"]]})
    if devices:
        items.append(("Wearables and scales.", f"{join(devices)}. Sleep, heart rate, HRV, VO2 max and body fat are estimates, best read as trends."))
    if r["labs"]["has_data"]:
        items.append(("Labs.", f"{plural(len(f.labs), 'result')} on file, {span(date.fromisoformat(f.labs[0]['collected']), date.fromisoformat(f.labs[-1]['collected']))}. "
                      "High and low marks and ranges are the lab's own."))
    if items:
        items.append(("Comparisons.", "Periods are compared as they are. Several things can change at once, so a difference here does not show its cause."))
    failed = [s["label"] for s in f.sync if s["last_error"]]
    if failed:
        items.append(("Sync.", f"The last sync of {join(failed)} did not finish, so recent days may be missing."))
    names = {"glucose": "glucose readings", "meals": "meals", "weight": "weight", "blood_pressure": "blood pressure", "sleep": "sleep",
             "activity": "activity", "labs": "lab results"}
    missing = [label for key, label in names.items() if not r[key]["has_data"]] + ([] if f.drugs else ["medication doses"])
    if missing:
        items.append(("Nothing on file for these dates.", capital(join(missing)) + "."))
    if inputs.summary or inputs.findings:
        parts = (["the opening paragraph of the summary"] if inputs.summary else []) + (["the notes marked as added"] if inputs.findings else [])
        by = "written with Claude" if source == "mcp" else "supplied"
        items.append(("Added text.", f"{capital(join(parts))} {'were' if inputs.findings else 'was'} {by} and not checked against the data by healthsync."))
    return bullets(items)


def build(session: Session, inputs: ReportIn, source: str = "web", today: date | None = None) -> dict:
    """The whole report for the signed-in user. It covers `inputs.days` days up to the visit, or up to
    today when the visit is still ahead."""
    from healthsync import timefmt

    today = today or timefmt.now_local().date()
    end = min(today, inputs.visit_date)
    f = fx.gather(session, end - timedelta(days=inputs.days - 1), end)
    body_title, body = _body(f)
    medication = _medication(f)
    glucose_too = any(b.get("name") == "weekly_glucose" for b in medication)
    sections = [
        ("medication", "Medication and glucose" if glucose_too else "Medication", medication),
        ("glucose", f"Glucose, last {f.days} days", _glucose(f)),
        ("meals", "Meals and glucose", _meals(f)),
        ("exercise", "Exercise and fitness", _exercise(f)),
        ("labs", "Labs", _labs(f)),
        ("body", body_title or "Weight, heart rate and blood pressure", body),
        ("symptoms", "Symptoms", _paragraphs(inputs.symptoms)),
    ]
    added = "Added with Claude." if source == "mcp" else "Added note."
    out = []
    for key, title, blocks in sections:
        notes = [(added, " ".join(n.text.split())) for n in inputs.findings if n.section == key]
        if blocks or notes:
            out.append({"key": key, "title": title, "blocks": blocks + bullets(notes)})
    summary = [b for b in _summary_bullets(f) if b]
    if inputs.questions:
        out.append({"key": "questions", "title": "Questions for the visit", "blocks": _questions(inputs)})
    if inputs.labs_to_request:
        out.append({"key": "labs_to_request", "title": "Labs to request", "blocks": [{"kind": "checklist", "items": inputs.labs_to_request}]})
    out.append({"key": "sources", "title": "Data sources and caveats", "blocks": _sources(f, inputs, source)})
    name = f.profile.owner_name.strip()
    first = name.split()[0] if name else ""
    return {
        "title": title_of(inputs.visit_kind, inputs.visit_date),
        "name": name,
        "prepared": day(today),
        "period": {k: f.readout["period"][k] for k in ("start", "end", "days", "prior_start", "prior_end")},
        "summary": {
            "paragraph": inputs.summary or _paragraph(f, bool(summary or f.drugs)),
            "bullets": [{"label": a, "text": b} for a, b in summary],
            "wants": {"label": f"What {first or 'the patient'} would like from this visit.", "text": inputs.goals} if inputs.goals else None,
        },
        "sections": out,
        "footer": "Prepared with healthsync. This report describes the data and is not a diagnosis.",
    }


def without_chart_data(doc: dict) -> dict:
    """The document for reading on a screen or by Claude. Charts keep their title, subtitle and note."""
    def lean(b: dict) -> dict:
        return {k: v for k, v in b.items() if k not in CHART_DATA and k != "monthly"} if b["kind"] == "chart" else b

    return {**doc, "sections": [{**s, "blocks": [lean(b) for b in s["blocks"]]} for s in doc["sections"]]}
