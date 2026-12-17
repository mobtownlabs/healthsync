"""Duplicate rules, shared by the importers, migration 0002 and `healthsync dedupe-report`.

- Events: same kind within EVENT_WINDOW are one event. Keep the row with a description, then the
  CSV row, then the oldest. Fill its blanks from the others, never blank a filled field.
- Meals from Clarity and meals logged in healthsync (healthsync.meals): one of each within
  MEAL_WINDOW is one meal when their descriptions clearly overlap (`same_meal`) or one has none. The
  logged row stays, with the richer description and the logged carbs. Two meals from the same side
  only ever collapse by the EVENT_WINDOW rule. This is applied as meals arrive. The planners below
  do not propose it, so `dedupe-report` never deletes by it.
- Doses: names are trimmed, case-folded and mapped through DRUG_ALIASES. A second dose of the same
  drug within DOSE_WINDOW is a duplicate. The first one stays.
- Glucose: readings from different devices within GLUCOSE_WINDOW are one reading. The
  higher-priority source wins (queries.SOURCE_PRIORITY["glucose"]: clarity_csv first, phone
  platforms last), then the older row. One device's own readings only collapse on an exact
  repeat: a Stelo export can hold two differing values seconds apart, and nothing says which one
  is right. Phone glucose (Apple Health, Health Connect) only fills gaps: it is skipped when any
  reading is within the window, and a later Clarity upload replaces it.
- Blood pressure: a phone reading within BP_WINDOW of another reading is the same reading. The
  cuff or manual entry wins: a phone copy is skipped, and a later cuff reading replaces it.

The planners are pure functions over plain dicts, so the dry-run report can run them against
production without changing anything.
"""

from __future__ import annotations

import re
import unicodedata
from bisect import bisect_left
from datetime import datetime, timedelta
from typing import Callable, Iterable

EVENT_WINDOW = timedelta(minutes=2)
DOSE_WINDOW = timedelta(hours=6)
GLUCOSE_WINDOW = timedelta(minutes=2)
BP_WINDOW = timedelta(minutes=5)
MEAL_WINDOW = timedelta(minutes=30)

# HealthEvent.source of a meal logged in healthsync. Every other meal was imported.
LOGGED_MEAL_SOURCES = ("web", "app", "mcp")

# Platforms the healthsync app sends samples from (healthsync.ingest).
PHONE_PLATFORMS = ("apple_health", "health_connect")


def glucose_rank(source: str) -> int:
    """Lower is better, from queries.SOURCE_PRIORITY["glucose"]."""
    from healthsync.queries import source_rank

    return source_rank("glucose", source)


def normalize_drug(name: str, aliases: dict[str, str] | None = None) -> str:
    key = " ".join((name or "").split()).casefold()
    return (aliases or {}).get(key, key)


# Words that do not say what the food was.
_NOT_FOOD = frozenset(
    "a an the and or with without of on in for from to at my some few plus half one two three "
    "breakfast lunch dinner supper snack meal small medium large big cup bowl plate piece slice glass g gram oz ounce ml "
    "tbsp tsp tablespoon teaspoon".split()
)


def _singular(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith("oes"):
        return word[:-2]
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def meal_words(text: str | None) -> set[str]:
    """The food words of a meal description, without accents, plurals, amounts or filler words."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", (text or "").casefold()) if not unicodedata.combining(c))
    words = {_singular(w) for w in re.findall(r"[^\W\d_]+", plain)}
    return (words - _NOT_FOOD) or words


def same_meal(a: str | None, b: str | None) -> bool:
    """Do two descriptions clearly overlap? More than half of the shorter one's food words must be in
    the other. A missing description agrees with anything."""
    if not (a or "").strip() or not (b or "").strip():
        return True
    x, y = meal_words(a), meal_words(b)
    if not x or not y:
        return a.split() == b.split()
    return len(x & y) * 2 > min(len(x), len(y))


def richer(kept: str | None, other: str | None) -> str:
    """The description that names more foods. `kept` wins a tie."""
    if not (other or "").strip():
        return kept or ""
    return other if not (kept or "").strip() or len(meal_words(other)) > len(meal_words(kept)) else kept


class TimeIndex:
    """Sorted timestamps per key, for "anything within the window?" checks."""

    def __init__(self) -> None:
        self._ts: dict[str, list[datetime]] = {}
        self._rows: dict[str, list[dict]] = {}

    def add(self, key: str, ts: datetime, row: dict) -> None:
        times = self._ts.setdefault(key, [])
        rows = self._rows.setdefault(key, [])
        i = bisect_left(times, ts)
        times.insert(i, ts)
        rows.insert(i, row)

    def remove(self, key: str, row: dict) -> None:
        rows = self._rows.get(key, [])
        for i, r in enumerate(rows):
            if r is row:
                del rows[i]
                del self._ts[key][i]
                return

    def near(self, key: str, ts: datetime, window: timedelta) -> list[dict]:
        times = self._ts.get(key, [])
        rows = self._rows.get(key, [])
        out = []
        i = bisect_left(times, ts - window)
        while i < len(times) and times[i] <= ts + window:
            out.append(rows[i])
            i += 1
        return out


def _clusters(rows: list[dict], key: Callable[[dict], str], window: timedelta) -> Iterable[list[dict]]:
    """Group rows by key, then into runs where each row is within `window` of the run's first row."""
    by_key: dict[str, list[dict]] = {}
    for r in rows:
        by_key.setdefault(key(r), []).append(r)
    for group in by_key.values():
        group.sort(key=lambda r: (r["ts"], r["id"]))
        run: list[dict] = []
        for r in group:
            if run and r["ts"] - run[0]["ts"] > window:
                yield run
                run = []
            run.append(r)
        if run:
            yield run


def plan_events(rows: list[dict]) -> tuple[list[int], dict[int, dict]]:
    """Rows need id, ts, kind, detail, carbs_g, source. Returns (ids to delete, updates by id)."""
    delete: list[int] = []
    updates: dict[int, dict] = {}
    for run in _clusters(rows, lambda r: r["kind"], EVENT_WINDOW):
        if len(run) < 2:
            continue
        keep = min(run, key=lambda r: (not r.get("detail"), r.get("source") != "clarity_csv", r["id"]))
        fill: dict = {}
        for r in run:
            if r is keep:
                continue
            delete.append(r["id"])
            if not keep.get("detail") and not fill.get("detail") and r.get("detail"):
                fill["detail"] = r["detail"]
            if keep.get("carbs_g") is None and fill.get("carbs_g") is None and r.get("carbs_g") is not None:
                fill["carbs_g"] = r["carbs_g"]
        if fill:
            updates[keep["id"]] = fill
    return delete, updates


def plan_doses(rows: list[dict], aliases: dict[str, str] | None = None) -> tuple[list[int], dict[int, dict]]:
    """Rows need id, ts, drug, dose_mg. Returns (ids to delete, updates by id)."""
    delete: list[int] = []
    updates: dict[int, dict] = {}
    for r in rows:
        canonical = normalize_drug(r["drug"], aliases)
        if canonical != r["drug"]:
            updates.setdefault(r["id"], {})["drug"] = canonical
    normalized = [r | {"drug": normalize_drug(r["drug"], aliases)} for r in rows]
    by_drug: dict[str, list[dict]] = {}
    for r in normalized:
        by_drug.setdefault(r["drug"], []).append(r)
    for group in by_drug.values():
        group.sort(key=lambda r: (r["ts"], r["id"]))
        kept: dict | None = None
        for r in group:
            if kept and r["ts"] - kept["ts"] <= DOSE_WINDOW:
                delete.append(r["id"])
                updates.pop(r["id"], None)
                if kept.get("dose_mg") is None and r.get("dose_mg") is not None:
                    kept["dose_mg"] = r["dose_mg"]
                    updates.setdefault(kept["id"], {})["dose_mg"] = r["dose_mg"]
            else:
                kept = r
    return delete, updates


def glucose_rivals(index: TimeIndex, reading: dict) -> tuple[bool, list[dict]]:
    """(exact repeat from the same device?, readings from other devices within the window)."""
    near = index.near("g", reading["ts"], GLUCOSE_WINDOW)
    repeat = any(n["device"] == reading["device"] and n["ts"] == reading["ts"] for n in near)
    return repeat, [n for n in near if n["device"] != reading["device"]]


def plan_glucose(rows: list[dict]) -> list[int]:
    """Rows need id, ts, device, source. Returns ids to delete."""
    delete: list[int] = []
    index = TimeIndex()
    for r in sorted(rows, key=lambda r: (r["ts"], r["id"])):
        repeat, rivals = glucose_rivals(index, r)
        if repeat:
            delete.append(r["id"])
            continue
        if rivals and all((glucose_rank(r["source"]), r["id"]) < (glucose_rank(n["source"]), n["id"]) for n in rivals):
            for n in rivals:
                index.remove("g", n)
                delete.append(n["id"])
        elif rivals:
            delete.append(r["id"])
            continue
        index.add("g", r["ts"], r)
    return delete


# ---------------------------------------------------------------- Garmin weigh-ins


def split_weight_summary(summary: dict) -> list[tuple[str, str | None, dict]]:
    """One Garmin daily weight summary becomes one (record_id, day, payload) per weigh-in.

    Each weigh-in is keyed by its samplePk, or its timestamp, so same-day weigh-ins stay apart.
    When Garmin lists no individual metrics, the latest weigh-in is the only one available.
    """
    metrics = [m for m in summary.get("allWeightMetrics") or [] if isinstance(m, dict)]
    if not metrics and isinstance(summary.get("latestWeight"), dict):
        metrics = [summary["latestWeight"]]
    out = []
    for m in metrics:
        day = m.get("calendarDate") or summary.get("summaryDate")
        if m.get("samplePk") is not None:
            ident = str(m["samplePk"])
        elif m.get("timestampGMT") is not None:
            ident = f"t{m['timestampGMT']}"
        else:
            ident = str(day)
        out.append((f"weight_range:{ident}", day, m))
    return out


# ---------------------------------------------------------------- whole-database plan


def plan_database(conn, aliases: dict[str, str] | None = None, user_id: int | None = None) -> dict:
    """Read the tables through a SQLAlchemy connection and plan every cleanup. Changes nothing.

    With user_id, only that user's rows are read, so one user's rows are never matched against
    another's. Without it (migration 0002, before tables had a user_id) every row is read."""
    import sqlalchemy as sa

    def mine(t):
        return [sa.column("user_id", sa.Integer) == int(user_id)] if user_id is not None else []

    events_t = sa.table(
        "health_events",
        sa.column("id", sa.Integer),
        sa.column("ts", sa.DateTime),
        sa.column("kind", sa.String),
        sa.column("detail", sa.Text),
        sa.column("carbs_g", sa.Float),
        sa.column("source", sa.String),
    )
    doses_t = sa.table(
        "medication_doses",
        sa.column("id", sa.Integer),
        sa.column("ts", sa.DateTime),
        sa.column("drug", sa.String),
        sa.column("dose_mg", sa.Float),
    )
    glucose_t = sa.table(
        "glucose_readings",
        sa.column("id", sa.Integer),
        sa.column("ts", sa.DateTime),
        sa.column("device", sa.String),
        sa.column("source", sa.String),
    )
    raw_t = sa.table(
        "raw_records", sa.column("id", sa.Integer), sa.column("source", sa.String), sa.column("kind", sa.String), sa.column("payload", sa.JSON)
    )

    def rows(stmt):
        return [dict(r._mapping) for r in conn.execute(stmt)]

    event_del, event_upd = plan_events(rows(sa.select(events_t).where(*mine(events_t))))
    dose_del, dose_upd = plan_doses(rows(sa.select(doses_t).where(*mine(doses_t))), aliases)
    glucose_del = plan_glucose(rows(sa.select(glucose_t).where(*mine(glucose_t))))
    weight_rows = rows(sa.select(raw_t.c.id, raw_t.c.payload).where(raw_t.c.source == "garmin", raw_t.c.kind == "weight_range", *mine(raw_t)))
    summaries = [r for r in weight_rows if isinstance(r["payload"], dict) and "summaryDate" in r["payload"]]
    return {
        "events": (event_del, event_upd),
        "doses": (dose_del, dose_upd),
        "glucose": glucose_del,
        "weight_summaries": summaries,
    }


def summarize(plan: dict) -> dict:
    hidden = sum(
        max(0, (s["payload"].get("numOfWeightEntries") or 0) - len(split_weight_summary(s["payload"])))
        for s in plan["weight_summaries"]
    )
    return {
        "health_events_removed": len(plan["events"][0]),
        "health_events_filled_in": len(plan["events"][1]),
        "medication_doses_removed": len(plan["doses"][0]),
        "medication_doses_renamed": sum(1 for u in plan["doses"][1].values() if "drug" in u),
        "glucose_readings_removed": len(plan["glucose"]),
        "garmin_weight_days_split": len(plan["weight_summaries"]),
        "garmin_weigh_ins_after_split": sum(len(split_weight_summary(s["payload"])) for s in plan["weight_summaries"]),
        "garmin_weigh_ins_not_listed_by_garmin": hidden,
    }
