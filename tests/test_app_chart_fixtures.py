"""The app's chart tests render fixtures built by charts.build. Fail when charts.build changes
shape, so the app is never tested against specs the server no longer sends."""

import json

from tests import app_chart_fixtures as fx


def _committed() -> dict[str, list[dict]]:
    return {tab: json.loads((fx.FIXTURE_DIR / f"{tab}.json").read_text()) for tab in fx.TABS}


def test_app_chart_fixtures_match_charts_build(db):
    fx.seed()
    fresh = fx.spec_shapes(fx.build_all())
    assert fresh == fx.spec_shapes(_committed()), (
        "Chart specs changed shape. Run `python -m tests.app_chart_fixtures` and check the app's renderer in apps/app/src/charts."
    )


def test_fixtures_cover_every_chart_type():
    types = {spec["type"] for specs in _committed().values() for spec in specs}
    assert types == {"tiles", "line", "hbar", "dumbbell", "scatter", "heading", "table"}
