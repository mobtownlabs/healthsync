"""Storing glucose readings from any source, under the rules in db/dedupe.py.

Across devices, one reading per two-minute window, and a better-ranked source
(queries.SOURCE_PRIORITY["glucose"]) replaces worse ones. Within one device only exact
repeats are skipped. Used by the Clarity import and the Libre collector.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import delete, select

from healthsync.db import dedupe
from healthsync.db.models import GlucoseReading


def store_readings(session, readings: list[dict]) -> tuple[int, int]:
    """Store what is new. Each reading has ts, mg_dl, device, source and flag. Returns (added, replaced)."""
    if not readings:
        return 0, 0
    pad = timedelta(minutes=5)
    lo = min(r["ts"] for r in readings) - pad
    hi = max(r["ts"] for r in readings) + pad
    index = dedupe.TimeIndex()
    for row in session.execute(
        select(GlucoseReading.id, GlucoseReading.ts, GlucoseReading.device, GlucoseReading.source).where(
            GlucoseReading.ts.between(lo, hi)
        )
    ):
        index.add("g", row.ts, {"id": row.id, "ts": row.ts, "device": row.device, "source": row.source})
    new, drop = [], []
    for r in readings:
        repeat, rivals = dedupe.glucose_rivals(index, r)
        rank = dedupe.glucose_rank(r["source"])
        if repeat or any(dedupe.glucose_rank(n["source"]) <= rank for n in rivals):
            continue
        for n in rivals:  # every rival here ranks below this reading
            index.remove("g", n)
            if n.get("id"):
                drop.append(n["id"])
            else:
                new = [x for x in new if x is not n]
        index.add("g", r["ts"], r)
        new.append(r)
    for i in range(0, len(drop), 500):
        session.execute(delete(GlucoseReading).where(GlucoseReading.id.in_(drop[i : i + 500])))
    if new:
        from healthsync.db.upsert import insert_ignore

        # Another run (the first sync after connecting, and the timer) may have stored the same reading
        # since it was read above; the unique key then skips it instead of failing the whole sync.
        insert_ignore(session, GlucoseReading, new)
    return len(new), len(drop)

