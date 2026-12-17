"""The numbers in a visit report. Everything here comes from healthsync.queries; this module only picks
date ranges, groups rows and takes medians and means of them, so the text can be checked against it."""

from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy.orm import Session

from healthsync import queries
from healthsync.charts import _meal_slot
from healthsync.labs import reference_for, unit_key
from healthsync.tenancy import Profile, current_profile

# How much data a statement needs. Below these the report says there is too little, or says nothing.
MIN_GLUCOSE_DAYS = 7  # days with readings in a period, to describe or compare it
MIN_STRETCH_DAYS = 3  # days with readings in one stretch around a dose gap
MIN_WEEK_DAYS = 2  # days with readings for a point on the weekly chart
MIN_MEALS = 5  # meals with readings before and after
MIN_GROUP_MEALS = 3  # meals of one kind or food
MIN_NIGHTS = 5  # nights in a month, or in a period to compare
MAX_FOODS = 8
LIPIDS = ("LDL cholesterol", "Triglycerides", "HDL cholesterol")


def clock(hour: int) -> str:
    h = hour % 24
    return f"{h % 12 or 12} {'am' if h < 12 else 'pm'}"


@dataclass
class Drug:
    """One drug's logged doses in the report's chart range (the period and the one before it)."""

    name: str
    days: list[date]
    amounts: list[tuple[date, float]]  # the first day of each different dose
    usual: float | None  # usual days between doses, None under four doses
    gaps: list[tuple[date, date]]  # stretches with no logged dose; the last may run to the end of the report
    open_gap: bool = False

    @property
    def scheduled(self) -> bool:
        """Taken every few days, so single doses and gaps can be shown. Daily drugs are not."""
        return self.usual is not None and self.usual >= 2

    @property
    def longest_gap(self) -> tuple[date, date] | None:
        return max(self.gaps, key=lambda g: (g[1] - g[0]).days, default=None)


@dataclass
class Facts:
    start: date
    end: date
    days: int
    prior: tuple[date, date]
    long_start: date  # a year or more back, for the slow measures
    profile: Profile
    readout: dict
    daily_glucose: dict[date, dict] = field(default_factory=dict)  # from prior[0] to end
    weeks: list[dict] = field(default_factory=list)
    hours: list[dict] = field(default_factory=list)
    drugs: list[Drug] = field(default_factory=list)
    stretches: list[dict] = field(default_factory=list)
    listed_only: list[str] = field(default_factory=list)
    meals: list[dict] = field(default_factory=list)
    labs: list[dict] = field(default_factory=list)
    weights: list[dict] = field(default_factory=list)
    nights: list[dict] = field(default_factory=list)
    workouts: list[dict] = field(default_factory=list)
    vo2max: list[tuple[date, float]] = field(default_factory=list)
    blood_pressure: list[dict] = field(default_factory=list)
    sync: list[dict] = field(default_factory=list)

    def glucose_days(self, a: date, b: date) -> int:
        return sum(a <= d <= b for d in self.daily_glucose)

    @property
    def focal(self) -> Drug | None:
        """The drug the glucose comparison is about, the scheduled one with the most logged doses."""
        return max((d for d in self.drugs if d.scheduled), key=lambda d: len(d.days), default=None)

    @property
    def enough_glucose(self) -> bool:
        return self.glucose_days(self.start, self.end) >= MIN_GLUCOSE_DAYS

    @property
    def enough_prior_glucose(self) -> bool:
        return self.glucose_days(*self.prior) >= MIN_GLUCOSE_DAYS


def gather(session: Session, start: date, end: date) -> Facts:
    readout = queries.visit_readout(session, start, end)
    days = (end - start).days + 1
    prior = (start - timedelta(days=days), start - timedelta(days=1))
    f = Facts(start=start, end=end, days=days, prior=prior, long_start=end - timedelta(days=max(365, 2 * days) - 1),
              profile=current_profile(), readout=readout)
    f.daily_glucose = {date.fromisoformat(r["period_start"]): r for r in queries.glucose_by_period(session, prior[0], end, "day")}
    f.weeks = queries.glucose_by_period(session, prior[0], end, "week")
    f.hours = queries.glucose_by_hour(session, start, end)
    f.drugs = _drugs(session, prior[0], end, f.profile)
    logged = {queries.normalize_drug(d.name) for d in f.drugs}
    f.listed_only = [m for m in f.profile.medication_list if queries.normalize_drug(m) not in logged]
    if f.focal:
        f.stretches = _stretches(session, f)
    f.meals = queries.meal_responses(session, start, end)
    f.labs = [r for r in queries.labs(session) if r["collected"] <= end.isoformat()]
    f.weights = queries.weight(session, f.long_start, end)
    f.nights = queries.sleep_recovery(session, f.long_start, end)
    f.workouts = queries.workouts(session, f.long_start, end)
    f.vo2max = [(date.fromisoformat(x["day"]), x["vo2max"]) for x in queries.fitness(session, f.long_start, end) if x.get("vo2max") is not None]
    f.blood_pressure = queries.blood_pressure(session, f.long_start, end)
    f.sync = queries.sync_status(session)
    return f


# ---------------------------------------------------------------- medication


def _drugs(session: Session, first: date, end: date, profile: Profile) -> list[Drug]:
    typed = {queries.normalize_drug(m): m for m in profile.medication_list}
    by_drug: dict[str, list[dict]] = defaultdict(list)
    for d in queries.doses(session, first, end):
        by_drug[d["drug"]].append(d)
    out = []
    for name, rows in by_drug.items():
        times = [datetime.fromisoformat(r["ts"]) for r in rows]
        usual, gaps = queries.dose_gaps(times)
        spans = [(a.date(), b.date()) for a, b in gaps]
        amounts: list[tuple[date, float]] = []
        for t, r in zip(times, rows, strict=True):
            if r["dose_mg"] is not None and (not amounts or amounts[-1][1] != r["dose_mg"]):
                amounts.append((t.date(), r["dose_mg"]))
        last = times[-1].date()
        # The same rule as queries.dose_gaps, for a stretch that had not ended when the report was made.
        still_open = usual is not None and usual >= 2 and (end - last).days > max(2 * usual, 10)
        if still_open:
            spans.append((last, end))
        out.append(Drug(typed.get(name) or name[:1].upper() + name[1:], [t.date() for t in times], amounts, usual, spans, still_open))
    return sorted(out, key=lambda d: (not d.scheduled, -len(d.days), d.name.lower()))


def _stretches(session: Session, f: Facts) -> list[dict]:
    """The chart range cut at the focal drug's longest gap: before it, during it and after it."""
    gap = f.focal.longest_gap
    if gap is None:
        return []
    a, b = gap
    gap_end = b if f.focal.open_gap and b == f.end else b - timedelta(days=1)
    spans = [("before", f.prior[0], a - timedelta(days=1)), ("gap", a, gap_end), ("after", b, f.end)]
    out = []
    for key, x, y in spans:
        if y < x or (key == "after" and gap_end == f.end):
            continue
        n = f.glucose_days(x, y)
        out.append({"key": key, "from": x, "to": y, "days": n, "enough": n >= MIN_STRETCH_DAYS,
                    "stats": queries.glucose_stats(session, x, y) if n else {"readings": 0}})
    return out


# ---------------------------------------------------------------- series for the charts


def weekly_points(f: Facts) -> list[list]:
    """[week start, mean], with None for weeks that have readings on fewer than two days."""
    means = {date.fromisoformat(w["period_start"]): w["mean_mg_dl"] for w in f.weeks}
    if not means:
        return []
    out, week = [], min(means)
    while week <= max(means):
        enough = f.glucose_days(week, week + timedelta(days=6)) >= MIN_WEEK_DAYS
        out.append([week.isoformat(), means[week] if enough and week in means else None])
        week += timedelta(days=7)
    while out and out[0][1] is None:
        out.pop(0)
    while out and out[-1][1] is None:
        out.pop()
    return out


def _group(rows: list[dict], group: str, label: str) -> dict:
    return {"group": group, "label": label, "n": len(rows), "before": statistics.median(r["pre_mg_dl"] for r in rows),
            "peak": statistics.median(r["peak_mg_dl"] for r in rows), "rise": statistics.median(r["rise_mg_dl"] for r in rows)}


def meal_groups(f: Facts) -> tuple[list[dict], list[dict]]:
    """Median glucose before and at the 2-hour peak, by meal of the day and by food, largest rise first."""
    slots: dict[str, list[dict]] = defaultdict(list)
    foods: dict[str, list[dict]] = defaultdict(list)
    for m in f.meals:
        slots[_meal_slot(m["ts"])].append(m)
        for tag in set(m["food_tags"]):
            foods[tag].append(m)

    def rows(groups: dict[str, list[dict]], name: str) -> list[dict]:
        made = [_group(v, name, k[:1].upper() + k[1:]) for k, v in groups.items() if len(v) >= MIN_GROUP_MEALS]
        return sorted(made, key=lambda r: (-r["rise"], r["label"]))

    return rows(slots, "By meal"), rows(foods, "By food")[:MAX_FOODS]


def lab_number(value: str) -> float | None:
    """The result as a number, or None for text and for limits such as <0.5, which are not measurements."""
    try:
        return float(str(value).strip())
    except ValueError:
        return None


def lab_series(f: Facts, analyte: str) -> tuple[list[tuple[date, float]], str]:
    """One analyte's numeric results in the units of its latest one, one per day, oldest first."""
    rows = [r for r in f.labs if r["analyte"] == analyte and lab_number(r["value"]) is not None]
    if not rows:
        return [], ""
    units = rows[-1]["units"]
    by_day = {date.fromisoformat(r["collected"]): lab_number(r["value"]) for r in rows if unit_key(r["units"]) == unit_key(units)}
    return sorted(by_day.items()), units


def first_boundary(f: Facts, analyte: str, units: str) -> tuple[float, str] | None:
    """Where the first guideline zone ends (5.7 for A1c, 100 for LDL) and the name of the zone after it."""
    ref = reference_for(analyte, units, f.profile.sex)
    zones = (ref or {}).get("zones", [])
    return (zones[0]["max"], zones[1]["label"]) if len(zones) > 1 and zones[0].get("max") is not None else None


def daily_weights(f: Facts) -> list[tuple[date, float]]:
    by_day: dict[str, list[float]] = defaultdict(list)
    for w in f.weights:
        if w.get("weight_lb"):
            by_day[w["day"]].append(w["weight_lb"])
    return [(date.fromisoformat(d), round(statistics.fmean(v), 1)) for d, v in sorted(by_day.items())]


def monthly_nights(f: Facts) -> tuple[str, list[dict]]:
    """Monthly means of lowest overnight heart rate and HRV, from the one source with the most nights,
    since devices measure these differently. Months with fewer than five nights are left out."""
    count = Counter(n["source"] for n in f.nights if n.get("lowest_hr_bpm") or n.get("avg_hrv_ms"))
    if not count:
        return "", []
    source = count.most_common(1)[0][0]
    months: dict[date, dict[str, list[float]]] = defaultdict(lambda: {"hr": [], "hrv": []})
    for n in f.nights:
        if n["source"] == source:
            month = date.fromisoformat(n["day"]).replace(day=1)
            for key, name in (("hr", "lowest_hr_bpm"), ("hrv", "avg_hrv_ms")):
                if n.get(name):
                    months[month][key].append(n[name])
    out = [{"month": m, **{k: round(statistics.fmean(v), 1) if len(v) >= MIN_NIGHTS else None for k, v in x.items()}}
           for m, x in sorted(months.items())]
    return source, [x for x in out if x["hr"] is not None or x["hrv"] is not None]


def workout_hours(f: Facts, a: date, b: date) -> float:
    """Hours of workouts a week between two days."""
    minutes = sum(w["duration_min"] or 0 for w in f.workouts if a.isoformat() <= w["day"] <= b.isoformat())
    return minutes / 60 * 7 / ((b - a).days + 1)


def weekly_workouts(f: Facts) -> list[list]:
    """[week start, hours], from the week of the first workout on file to the end."""
    if not f.workouts:
        return []
    hours: dict[date, float] = defaultdict(float)
    for w in f.workouts:
        hours[queries._period_key(date.fromisoformat(w["day"]), "week")] += (w["duration_min"] or 0) / 60
    out, week = [], min(hours)
    while week <= f.end:
        out.append([week.isoformat(), round(hours.get(week, 0.0), 2)])
        week += timedelta(days=7)
    return out
