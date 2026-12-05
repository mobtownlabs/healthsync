from datetime import datetime

from healthsync.collectors.clarity_pdf import parse_text

SAMPLE = """
Tue, Dec 1, 2026
  Time                 Device           Event                            Details

  8:10 AM              CGM              Meal                             25 g • Toast, banana, coffee                    --              131 mg/dL

                                                                         86 g • - White rice - Chicken - Black beans
  10:00 PM             CGM              Meal                                                                                             --              138 mg/dL
                                                                         dressing Salsa, sour cream

  11:02 PM             CGM              Activity                         21 min                                                          --
"""


def test_parse_meals_including_wrapped():
    meals = parse_text(SAMPLE)
    assert len(meals) == 2
    assert meals[0].ts == datetime(2026, 12, 1, 8, 10)
    assert meals[0].carbs_g == 25
    assert meals[0].description == "Toast, banana, coffee"
    assert meals[1].carbs_g == 86
    assert meals[1].description.startswith("- White rice")
    assert meals[1].description.endswith("Salsa, sour cream")
